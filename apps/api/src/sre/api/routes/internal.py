"""Internal operational maintenance routes (daily token-refresh cron)."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.registry import SocialAdapterRegistry
from sre.api.deps import get_app_settings, get_db_session
from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.services.maintenance import TokenMaintenanceService

router = APIRouter(prefix="/v1/internal", tags=["internal"])


class TokenRefreshJobResponse(BaseModel):
    """Summary returned by the daily OAuth refresh daemon."""

    scanned: int
    refreshed: int
    revoked: int
    skipped: int


@router.post("/cron/refresh-tokens", response_model=TokenRefreshJobResponse)
async def run_token_refresh_cron(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    within_days: int = Query(default=7, ge=1, le=30),
    x_cron_secret: Annotated[str | None, Header(alias="X-Cron-Secret")] = None,
) -> TokenRefreshJobResponse:
    """Proactively refresh OAuth tokens expiring within `within_days`."""
    expected_secret = settings.cron_secret.get_secret_value()
    if expected_secret:
        if not x_cron_secret or not hmac.compare_digest(x_cron_secret, expected_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid cron authorization secret",
            )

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
        skipped=summary.skipped,
    )
