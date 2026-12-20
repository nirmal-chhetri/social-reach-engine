"""Liveness (/healthz) and dependency readiness (/readyz) routes."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.storage.r2 import StorageClientProtocol
from sre.api.deps import get_app_settings, get_db_session, get_storage_client
from sre.api.schemas import HealthResponse, ReadinessResponse
from sre.core.config import Settings
from sre.db.session import check_db_ready
from sre.services.maintenance import workers_healthy

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    """Fast process-alive liveness probe."""
    return HealthResponse(status="ok")


@router.get("/readyz", response_model=ReadinessResponse)
async def readyz(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    workers: bool = False,
) -> ReadinessResponse:
    """Verify database, Cloudflare R2, and optional Redis connectivity."""
    checks: dict[str, str] = {}
    healthy = True

    try:
        db_ok = await asyncio.wait_for(
            check_db_ready(session), timeout=settings.readiness_timeout_seconds
        )
        checks["db"] = "ok" if db_ok else "error"
        if not db_ok:
            healthy = False
    except Exception:
        checks["db"] = "error"
        healthy = False

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        try:
            pong = await asyncio.wait_for(
                redis_client.ping(), timeout=settings.readiness_timeout_seconds
            )
            checks["redis"] = "ok" if pong else "error"
            if not pong:
                healthy = False
        except Exception:
            checks["redis"] = "error"
            healthy = False
    else:
        checks["redis"] = "not_configured"

    if (
        settings.r2_account_id
        or settings.s3_endpoint_url
        or getattr(request.app.state, "enforce_r2_readiness", False)
    ):
        try:
            r2_ok = await asyncio.to_thread(storage.check_bucket_accessible)
            checks["r2"] = "ok" if r2_ok else "error"
            if not r2_ok:
                healthy = False
        except Exception:
            checks["r2"] = "error"
            healthy = False
    else:
        checks["r2"] = "not_configured"

    if workers:
        try:
            workers_ok = await asyncio.wait_for(
                workers_healthy(session), timeout=settings.readiness_timeout_seconds
            )
        except Exception:
            workers_ok = False
        checks["workers"] = "ok" if workers_ok else "error"
        healthy = healthy and workers_ok

    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="degraded", checks=checks)

    return ReadinessResponse(status="ready", checks=checks)
