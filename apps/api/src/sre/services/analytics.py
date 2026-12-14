"""Closed-loop Normalized Reach Score engine, analytics sync, and pattern leaderboards."""

from __future__ import annotations

import math
import statistics
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import DualLLMClient
from sre.adapters.social.base import RawPlatformMetrics
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.db.models import PlatformKind, PostMetric, PostVariant, PublishStatus
from sre.services.posts import PostNotFoundError
from sre.services.style_memory import StyleMemoryService
from sre.services.vault import SocialAccountVaultService

COLD_START_BASELINE: dict[PlatformKind, float] = {
    PlatformKind.LINKEDIN: 1.5,
    PlatformKind.INSTAGRAM: 2.0,
    PlatformKind.FACEBOOK: 1.2,
    PlatformKind.YOUTUBE: 2.2,
    PlatformKind.TIKTOK: 2.5,
    PlatformKind.X: 1.3,
}

PROMOTION_HORIZONS: frozenset[str] = frozenset({"T+72h", "T+7d"})
PROMOTION_SCORE_THRESHOLD = 1.5


@dataclass(frozen=True)
class PlatformOverviewStat:
    """Aggregated analytics metrics per platform over the requested lookback window."""

    platform: PlatformKind
    variants_measured: int
    total_impressions: int
    total_views: int
    total_likes: int
    total_comments: int
    total_shares_sends: int
    total_saves: int
    avg_normalized_score: float


@dataclass(frozen=True)
class StructurePatternStat:
    """Empirical performance grouped by platform, hook_type, and post format."""

    platform: PlatformKind
    hook_type: str
    post_format: str
    sample_count: int
    avg_normalized_score: float


@dataclass(frozen=True)
class WorkspaceAnalyticsOverview:
    """Workspace-level analytics summary + winning pattern leaderboard."""

    window_days: int
    platforms: list[PlatformOverviewStat]
    top_patterns: list[StructurePatternStat]


def compute_weighted_engagement(raw: RawPlatformMetrics) -> float:
    """Compute distribution-weighted engagement (RFC-001 §6.3)."""
    ew = (
        1.0 * max(0, raw.likes)
        + 3.0 * max(0, raw.comments)
        + 4.5 * max(0, raw.saves)
        + 5.0 * max(0, raw.shares_sends)
    )
    if raw.watch_time_avg_s is not None and raw.watch_time_avg_s > 0:
        retention_mult = min(2.0, max(1.0, 1.0 + raw.watch_time_avg_s / 30.0))
        ew *= retention_mult
    return ew


def compute_engagement_density(raw: RawPlatformMetrics) -> float:
    """Compute sqrt-dampened engagement density to prevent tiny-sample spikes."""
    exposure = max(raw.impressions, raw.views, 1)
    return compute_weighted_engagement(raw) / math.sqrt(float(exposure))


def compute_normalized_reach_score(
    raw: RawPlatformMetrics,
    *,
    platform: PlatformKind,
    historical_densities: list[float],
) -> float:
    """Normalize engagement density against workspace rolling 30d median or cold-start prior."""
    density = compute_engagement_density(raw)
    baseline = (
        statistics.median(historical_densities)
        if len(historical_densities) >= 5
        else COLD_START_BASELINE[platform]
    )
    score = density / max(baseline, 0.1)
    return round(min(5.0, max(0.0, score)), 4)


class AnalyticsService:
    """Records normalized platform performance snapshots and feeds winners into StyleMemory."""

    def __init__(
        self,
        *,
        registry: SocialAdapterRegistry | None = None,
        vault_service: SocialAccountVaultService | None = None,
        llm_client: DualLLMClient | None = None,
        style_memory: StyleMemoryService | None = None,
    ) -> None:
        self._registry = registry
        self._vault_service = vault_service
        self._llm = llm_client
        self._style = style_memory or StyleMemoryService()

    async def _recent_platform_densities(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        exclude_variant_id: uuid.UUID,
    ) -> list[float]:
        since = datetime.now(UTC) - timedelta(days=30)
        stmt = select(PostMetric).where(
            PostMetric.workspace_id == workspace_id,
            PostMetric.platform == platform,
            PostMetric.variant_id != exclude_variant_id,
            PostMetric.captured_at >= since,
        )
        rows = list((await session.execute(stmt)).scalars())
        return [
            compute_engagement_density(
                RawPlatformMetrics(
                    impressions=r.impressions,
                    views=r.views,
                    watch_time_avg_s=r.watch_time_avg_s,
                    likes=r.likes,
                    comments=r.comments,
                    shares_sends=r.shares_sends,
                    saves=r.saves,
                )
            )
            for r in rows
        ]

    async def ingest_variant_metrics(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        variant_id: uuid.UUID,
        horizon_tag: str,
        raw: RawPlatformMetrics,
        embedding_override: list[float] | None = None,
    ) -> PostMetric:
        """Upsert PostMetric, compute normalized score, and promote outliers to StyleMemory."""
        stmt = select(PostVariant).where(
            PostVariant.id == variant_id,
            PostVariant.workspace_id == workspace_id,
        )
        variant = (await session.execute(stmt)).scalar_one_or_none()
        if variant is None:
            raise PostNotFoundError("Post variant not found in workspace")

        hist_densities = await self._recent_platform_densities(
            session,
            workspace_id=workspace_id,
            platform=variant.platform,
            exclude_variant_id=variant.id,
        )
        score = compute_normalized_reach_score(
            raw, platform=variant.platform, historical_densities=hist_densities
        )

        existing_stmt = select(PostMetric).where(
            PostMetric.variant_id == variant.id,
            PostMetric.horizon_tag == horizon_tag,
        )
        metric = (await session.execute(existing_stmt)).scalar_one_or_none()
        if metric is None:
            metric = PostMetric(
                workspace_id=workspace_id,
                variant_id=variant.id,
                platform=variant.platform,
                horizon_tag=horizon_tag,
            )
            session.add(metric)

        metric.captured_at = datetime.now(UTC)
        metric.impressions = raw.impressions
        metric.views = raw.views
        metric.watch_time_avg_s = raw.watch_time_avg_s
        metric.likes = raw.likes
        metric.comments = raw.comments
        metric.shares_sends = raw.shares_sends
        metric.saves = raw.saves
        metric.normalized_score = score
        await session.flush()

        if horizon_tag in PROMOTION_HORIZONS and score >= PROMOTION_SCORE_THRESHOLD:
            vec = embedding_override
            if vec is None and self._llm is not None:
                try:
                    vec = await self._llm.embed_768(
                        variant.adapted_text, task_type="RETRIEVAL_DOCUMENT"
                    )
                except Exception:
                    vec = None
            if vec is not None:
                await self._style.save_winner(
                    session,
                    workspace_id=workspace_id,
                    platform=variant.platform,
                    source_post_text=variant.adapted_text,
                    structure_tags=dict(variant.structure_tags),
                    embedding=vec,
                    performance_score=score,
                )

        return metric

    async def sync_variant_from_platform(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        variant_id: uuid.UUID,
        horizon_tag: str,
    ) -> PostMetric | None:
        """Pull live platform insights via adapter and persist normalized metrics."""
        if self._registry is None or self._vault_service is None:
            raise RuntimeError("Social registry and vault service required for live metric sync")

        stmt = select(PostVariant).where(
            PostVariant.id == variant_id,
            PostVariant.workspace_id == workspace_id,
        )
        variant = (await session.execute(stmt)).scalar_one_or_none()
        if variant is None:
            raise PostNotFoundError("Post variant not found in workspace")
        if (
            variant.publish_status != PublishStatus.PUBLISHED
            or not variant.external_post_id
            or variant.social_account_id is None
        ):
            return None

        creds = await self._vault_service.get_decrypted_credentials(
            session, workspace_id=workspace_id, account_id=variant.social_account_id
        )
        if creds is None:
            return None

        adapter = self._registry.get(variant.platform)
        raw = await adapter.fetch_metrics(variant.external_post_id, creds.access_token)
        if raw is None:
            return None

        return await self.ingest_variant_metrics(
            session,
            workspace_id=workspace_id,
            variant_id=variant.id,
            horizon_tag=horizon_tag,
            raw=raw,
        )

    async def get_workspace_overview(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        window_days: int = 30,
    ) -> WorkspaceAnalyticsOverview:
        """Aggregate latest horizon per variant and rank structural patterns empirically."""
        since = datetime.now(UTC) - timedelta(days=window_days)
        stmt = (
            select(PostMetric, PostVariant)
            .join(PostVariant, PostVariant.id == PostMetric.variant_id)
            .where(
                PostMetric.workspace_id == workspace_id,
                PostMetric.captured_at >= since,
            )
            .order_by(PostMetric.captured_at.desc())
        )
        rows = list(await session.execute(stmt))

        # Keep latest snapshot per variant so T+6h/24h/72h aren't double-counted
        latest_by_variant: dict[uuid.UUID, tuple[PostMetric, PostVariant]] = {}
        for metric, variant in rows:
            if variant.id not in latest_by_variant:
                latest_by_variant[variant.id] = (metric, variant)

        by_platform: dict[PlatformKind, list[PostMetric]] = {}
        by_pattern: dict[tuple[PlatformKind, str, str], list[float]] = {}
        for metric, variant in latest_by_variant.values():
            by_platform.setdefault(metric.platform, []).append(metric)
            tags: dict[str, Any] = variant.structure_tags or {}
            hook = str(tags.get("hook_type", "unknown"))
            fmt = str(tags.get("format", "unknown"))
            by_pattern.setdefault((metric.platform, hook, fmt), []).append(metric.normalized_score)

        platform_stats = [
            PlatformOverviewStat(
                platform=plat,
                variants_measured=len(items),
                total_impressions=sum(i.impressions for i in items),
                total_views=sum(i.views for i in items),
                total_likes=sum(i.likes for i in items),
                total_comments=sum(i.comments for i in items),
                total_shares_sends=sum(i.shares_sends for i in items),
                total_saves=sum(i.saves for i in items),
                avg_normalized_score=round(sum(i.normalized_score for i in items) / len(items), 3),
            )
            for plat, items in sorted(by_platform.items(), key=lambda kv: kv[0].value)
        ]

        patterns = [
            StructurePatternStat(
                platform=plat,
                hook_type=hook,
                post_format=fmt,
                sample_count=len(scores),
                avg_normalized_score=round(sum(scores) / len(scores), 3),
            )
            for (plat, hook, fmt), scores in by_pattern.items()
        ]
        patterns.sort(key=lambda p: (p.avg_normalized_score, p.sample_count), reverse=True)

        return WorkspaceAnalyticsOverview(
            window_days=window_days,
            platforms=platform_stats,
            top_patterns=patterns,
        )
