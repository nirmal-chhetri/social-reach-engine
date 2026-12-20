"""Internal operational maintenance routes (token refresh, dispatch, metrics sync)."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.r2 import StorageClientProtocol
from sre.api.deps import (
    get_analytics_service,
    get_app_settings,
    get_db_session,
    get_publish_orchestrator,
    get_storage_client,
)
from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.services.analytics import AnalyticsService
from sre.services.maintenance import (
    MediaCleanupService,
    MetricsSyncJobService,
    ScheduledDispatchService,
    TokenMaintenanceService,
    consume_worker_ticket,
)
from sre.services.publisher import PublishOrchestrator

router = APIRouter(prefix="/v1/internal", tags=["internal"])


async def _verify_cron_secret(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    x_worker_ticket: Annotated[str | None, Header(alias="X-Worker-Ticket")] = None,
    x_cron_secret: Annotated[str | None, Header(alias="X-Cron-Secret")] = None,
) -> None:
    expected_secret = settings.cron_secret.get_secret_value()
    if settings.app_env == "production" and not expected_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CRON_SECRET must be configured in production",
        )
    if not expected_secret or (
        x_cron_secret and hmac.compare_digest(x_cron_secret.encode(), expected_secret.encode())
    ):
        return
    if (
        x_worker_ticket
        and not request.url.query
        and await consume_worker_ticket(session, path=request.url.path, ticket=x_worker_ticket)
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid cron authorization",
    )


class TokenRefreshJobResponse(BaseModel):
    """Summary returned by the daily OAuth refresh daemon."""

    scanned: int
    refreshed: int
    revoked: int
    failed: int
    skipped: int


class ScheduledDispatchJobResponse(BaseModel):
    """Summary returned by the scheduled post & pending-media worker."""

    scanned: int
    published: int
    pending: int
    assisted: int
    failed: int
    unknown_outcome: int


class MetricsSyncJobResponse(BaseModel):
    """Summary returned by the analytics horizon sync job."""

    scanned: int
    synced: int
    skipped: int


@router.post("/cron/refresh-tokens", response_model=TokenRefreshJobResponse)
async def run_token_refresh_cron(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _auth: Annotated[None, Depends(_verify_cron_secret)],
    within_days: int = Query(default=7, ge=1, le=30),
) -> TokenRefreshJobResponse:
    """Proactively refresh OAuth tokens expiring within `within_days`."""
    registry: SocialAdapterRegistry = request.app.state.social_registry
    vault = TokenVault(
        active_key_id=settings.token_encryption_key_id,
        active_key_b64=settings.token_encryption_key.get_secret_value(),
        legacy_keys_b64=settings.token_encryption_legacy_keys or None,
    )
    svc = TokenMaintenanceService(registry=registry, vault=vault)
    summary = await svc.refresh_expiring_accounts(session, within_days=within_days)
    return TokenRefreshJobResponse(
        scanned=summary.scanned,
        refreshed=summary.refreshed,
        revoked=summary.revoked,
        failed=summary.failed,
        skipped=summary.skipped,
    )


@router.post("/cron/dispatch-scheduled", response_model=ScheduledDispatchJobResponse)
async def run_scheduled_dispatch_cron(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    orchestrator: Annotated[PublishOrchestrator, Depends(get_publish_orchestrator)],
    _auth: Annotated[None, Depends(_verify_cron_secret)],
    limit: int = Query(default=25, ge=1, le=100),
) -> ScheduledDispatchJobResponse:
    """Advance due SCHEDULED and PENDING_MEDIA variants via PublishOrchestrator."""
    svc = ScheduledDispatchService(orchestrator=orchestrator)
    summary = await svc.dispatch_due(session, limit=limit)
    return ScheduledDispatchJobResponse(
        scanned=summary.scanned,
        published=summary.published,
        pending=summary.pending,
        assisted=summary.assisted,
        failed=summary.failed,
        unknown_outcome=summary.unknown_outcome,
    )


@router.post("/cron/sync-metrics", response_model=MetricsSyncJobResponse)
async def run_metrics_sync_cron(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    _auth: Annotated[None, Depends(_verify_cron_secret)],
    limit: int = Query(default=30, ge=1, le=100),
) -> MetricsSyncJobResponse:
    """Poll live platform insights across due T+6h/24h/72h/7d horizons."""
    svc = MetricsSyncJobService(analytics=analytics_service)
    summary = await svc.sync_due_metrics(session, limit=limit)
    return MetricsSyncJobResponse(
        scanned=summary.scanned,
        synced=summary.synced,
        skipped=summary.skipped,
    )


@router.post("/cron/cleanup-media")
async def run_media_cleanup_cron(
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _auth: Annotated[None, Depends(_verify_cron_secret)],
    older_than_hours: int = Query(default=336, ge=1, le=720),
) -> dict[str, int]:
    """Prune expired MediaAsset records no longer attached to active drafts/scheduled posts."""
    svc = MediaCleanupService()
    purged = await svc.cleanup_expired_media(
        session, storage=storage, older_than_hours=older_than_hours
    )
    return {"purged": purged}
