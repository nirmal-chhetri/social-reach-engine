"""Closed-loop analytics overview, metrics ingestion, and legal trend ingestion routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.base import RawPlatformMetrics
from sre.api.deps import (
    get_analytics_service,
    get_current_workspace_id,
    get_db_session,
    get_trend_service,
)
from sre.api.schemas import (
    AnalyticsOverviewResponse,
    IngestMetricsRequest,
    IngestTrendsRequest,
    MetricSnapshotResponse,
    PlatformOverviewResponse,
    StructurePatternResponse,
    TrendSignalResponse,
)
from sre.db.models import TrendSignal
from sre.services.analytics import AnalyticsService
from sre.services.maintenance import (
    YOUTUBE_DAILY_UNIT_LIMIT,
    MetricsSyncJobService,
    QuotaExceededError,
    QuotaGuard,
)
from sre.services.posts import PostNotFoundError
from sre.services.trends import TrendService

router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


@router.get("/overview", response_model=AnalyticsOverviewResponse)
async def analytics_overview(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    window_days: int = Query(default=30, ge=1, le=365),
) -> AnalyticsOverviewResponse:
    """Return per-platform normalized scores and empirical structure pattern leaderboards."""
    overview = await analytics_service.get_workspace_overview(
        session, workspace_id=workspace_id, window_days=window_days
    )
    return AnalyticsOverviewResponse(
        window_days=overview.window_days,
        platforms=[
            PlatformOverviewResponse(
                platform=p.platform,
                variants_measured=p.variants_measured,
                total_impressions=p.total_impressions,
                total_views=p.total_views,
                total_likes=p.total_likes,
                total_comments=p.total_comments,
                total_shares_sends=p.total_shares_sends,
                total_saves=p.total_saves,
                avg_normalized_score=p.avg_normalized_score,
            )
            for p in overview.platforms
        ],
        top_patterns=[
            StructurePatternResponse(
                platform=pat.platform,
                hook_type=pat.hook_type,
                post_format=pat.post_format,
                sample_count=pat.sample_count,
                avg_normalized_score=pat.avg_normalized_score,
            )
            for pat in overview.top_patterns
        ],
    )


@router.post("/sync")
async def sync_workspace_metrics(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
) -> dict[str, int]:
    """Pull live metrics for recently published posts belonging to the current workspace."""
    job = MetricsSyncJobService(analytics=analytics_service)
    summary = await job.sync_due_metrics(session, workspace_id=workspace_id, limit=25)
    return {"scanned": summary.scanned, "synced": summary.synced, "skipped": summary.skipped}


@router.post("/variants/{variant_id}/metrics", response_model=MetricSnapshotResponse)
async def record_variant_metrics(
    variant_id: uuid.UUID,
    payload: IngestMetricsRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    analytics_service: Annotated[AnalyticsService, Depends(get_analytics_service)],
) -> MetricSnapshotResponse:
    """Record a horizon metric snapshot and compute platform-normalized reach score."""
    try:
        metric = await analytics_service.ingest_variant_metrics(
            session,
            workspace_id=workspace_id,
            variant_id=variant_id,
            horizon_tag=payload.horizon_tag,
            raw=RawPlatformMetrics(
                impressions=payload.impressions,
                views=payload.views,
                watch_time_avg_s=payload.watch_time_avg_s,
                likes=payload.likes,
                comments=payload.comments,
                shares_sends=payload.shares_sends,
                saves=payload.saves,
            ),
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return MetricSnapshotResponse(
        metric_id=metric.id,
        variant_id=metric.variant_id,
        platform=metric.platform,
        horizon_tag=metric.horizon_tag,
        normalized_score=metric.normalized_score,
        impressions=metric.impressions,
        views=metric.views,
        likes=metric.likes,
        comments=metric.comments,
        shares_sends=metric.shares_sends,
        saves=metric.saves,
    )


def _to_trend_response(s: TrendSignal) -> TrendSignalResponse:
    return TrendSignalResponse(
        id=s.id,
        topic_cluster=s.topic_cluster,
        platform=s.platform,
        source=s.source,
        title_or_hook=s.title_or_hook,
        hook_pattern=s.hook_pattern,
        outlier_score=s.outlier_score,
    )


@router.get("/trends", response_model=list[TrendSignalResponse])
async def list_trends(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    trend_service: Annotated[TrendService, Depends(get_trend_service)],
    limit: int = Query(default=10, ge=1, le=25),
) -> list[TrendSignalResponse]:
    """Return recent persisted trend signals so Analytics persists across reloads."""
    _ = workspace_id
    signals = await trend_service.get_recent_signals(session, limit=limit)
    return [_to_trend_response(s) for s in signals]


@router.post("/trends/ingest", response_model=list[TrendSignalResponse])
async def ingest_trends(
    request: Request,
    payload: IngestTrendsRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    trend_service: Annotated[TrendService, Depends(get_trend_service)],
) -> list[TrendSignalResponse]:
    """Ingest free legal trend signals from YouTube mostPopular or public RSS feeds."""
    _ = workspace_id
    quota_guard: QuotaGuard = request.app.state.quota_guard
    signals = []
    if payload.rss_feed_url:
        signals.extend(
            await trend_service.ingest_rss_feed(
                session,
                feed_url=payload.rss_feed_url,
                topic_cluster=payload.topic_cluster,
                platform=payload.rss_platform,
            )
        )
    else:
        try:
            await quota_guard.consume(
                bucket="youtube_units", amount=1, limit=YOUTUBE_DAILY_UNIT_LIMIT
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        signals.extend(
            await trend_service.ingest_youtube_most_popular(
                session,
                topic_cluster=payload.topic_cluster,
                video_category_id=payload.video_category_id,
                region_code=payload.region_code,
            )
        )

    return [_to_trend_response(s) for s in signals]
