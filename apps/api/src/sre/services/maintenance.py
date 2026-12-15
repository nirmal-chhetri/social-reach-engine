"""Stage 4 PRR guardrails: daily free-tier quota enforcement & background token-refresh daemon."""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.registry import SocialAdapterRegistry
from sre.core.security import TokenVault
from sre.db.models import MediaAsset, PostMetric, PostVariant, PublishStatus, SocialAccount
from sre.services.vault import SocialAccountVaultService

if TYPE_CHECKING:
    from sre.services.analytics import AnalyticsService
    from sre.services.publisher import PublishOrchestrator

GROQ_DAILY_REQUEST_LIMIT = 100
GROQ_DAILY_AUDIO_SECONDS_LIMIT = 7200  # 2 hours/day free limit
YOUTUBE_DAILY_UNIT_LIMIT = 9500  # headroom under 10,000 units/day


class QuotaExceededError(RuntimeError):
    """Raised when a free-tier daily quota ceiling is reached."""


@dataclass(frozen=True)
class TokenRefreshSummary:
    """Audit counts produced by the daily OAuth token-refresh job."""

    scanned: int
    refreshed: int
    revoked: int
    skipped: int


async def retry_async_with_jitter[T](
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_delay_sec: float = 0.25,
    should_retry: Callable[[Exception], bool] | None = None,
) -> T:
    """Execute an async call with bounded exponential backoff and random jitter."""
    attempt = 0
    while True:
        attempt += 1
        try:
            return await fn()
        except Exception as exc:
            retry_allowed = should_retry(exc) if should_retry else True
            if attempt >= max_attempts or not retry_allowed:
                raise
            delay = base_delay_sec * (2 ** (attempt - 1))
            jitter = random.uniform(0.0, delay * 0.5)  # noqa: S311
            await asyncio.sleep(delay + jitter)


class QuotaGuard:
    """Enforces UTC daily usage ceilings via Upstash Redis (or in-memory fallback)."""

    def __init__(self, redis_client: Any | None = None) -> None:
        self._redis = redis_client
        self._local_counters: dict[str, int] = {}

    def _today_key(self, bucket: str) -> str:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        return f"quota:{day}:{bucket}"

    async def consume(self, *, bucket: str, amount: int, limit: int) -> int:
        """Atomically increment daily counter and fail fast if ceiling is exceeded."""
        if amount <= 0:
            raise ValueError("Quota amount must be positive")
        key = self._today_key(bucket)

        if self._redis is not None:
            new_val = int(await self._redis.incrby(key, amount))
            if new_val == amount:
                await self._redis.expire(key, 90_000)
            if new_val > limit:
                await self._redis.incrby(key, -amount)
                raise QuotaExceededError(
                    f"Daily quota exhausted for '{bucket}' ({new_val - amount}/{limit})"
                )
            return new_val

        current = self._local_counters.get(key, 0)
        if current + amount > limit:
            raise QuotaExceededError(f"Daily quota exhausted for '{bucket}' ({current}/{limit})")
        self._local_counters[key] = current + amount
        return self._local_counters[key]


class TokenMaintenanceService:
    """Background daemon refreshing expiring OAuth credentials within a lookahead window."""

    def __init__(
        self,
        *,
        registry: SocialAdapterRegistry,
        vault: TokenVault,
    ) -> None:
        self._registry = registry
        self._vault = vault
        self._vault_svc = SocialAccountVaultService(vault)

    async def refresh_expiring_accounts(
        self,
        session: AsyncSession,
        *,
        within_days: int = 7,
    ) -> TokenRefreshSummary:
        """Rotate encrypted tokens expiring within `within_days` cleanly."""
        cutoff = datetime.now(UTC) + timedelta(days=within_days)
        stmt = select(SocialAccount).where(
            SocialAccount.status == "active",
            SocialAccount.token_expires_at.is_not(None),
            SocialAccount.token_expires_at <= cutoff,
        )
        accounts = list((await session.execute(stmt)).scalars())

        refreshed = 0
        revoked = 0
        skipped = 0

        for account in accounts:
            encrypted_source = account.encrypted_refresh_token or account.encrypted_access_token
            if not encrypted_source:
                skipped += 1
                continue

            try:
                refresh_secret = self._vault.decrypt(
                    encrypted_source,
                    workspace_id=str(account.workspace_id),
                    platform=account.platform.value,
                )
                adapter = self._registry.get(account.platform)
                bundle = await adapter.refresh_token(refresh_secret)
                await self._vault_svc.upsert_account(
                    session,
                    workspace_id=account.workspace_id,
                    platform=account.platform,
                    external_account_id=account.external_account_id,
                    display_name=account.display_name,
                    account_handle=account.account_handle,
                    access_token=bundle.access_token,
                    refresh_token=bundle.refresh_token or refresh_secret,
                    token_expires_at=bundle.expires_at,
                    scopes=account.scopes,
                )
                refreshed += 1
            except Exception:
                account.status = "revoked"
                revoked += 1

        await session.flush()
        return TokenRefreshSummary(
            scanned=len(accounts),
            refreshed=refreshed,
            revoked=revoked,
            skipped=skipped,
        )


@dataclass(frozen=True)
class ScheduledDispatchSummary:
    """Audit counts produced by dispatching due scheduled or pending-media variants."""

    scanned: int
    published: int
    pending: int
    assisted: int
    failed: int
    unknown_outcome: int


@dataclass(frozen=True)
class MetricsSyncSummary:
    """Audit counts produced by closed-loop analytics polling across published posts."""

    scanned: int
    synced: int
    skipped: int


_ANALYTICS_HORIZONS: tuple[tuple[str, timedelta], ...] = (
    ("T+6h", timedelta(hours=6)),
    ("T+24h", timedelta(hours=24)),
    ("T+72h", timedelta(hours=72)),
    ("T+7d", timedelta(days=7)),
)


class ScheduledDispatchService:
    """Executes due scheduled variants and resumes in-flight PENDING_MEDIA polling."""

    def __init__(self, *, orchestrator: PublishOrchestrator) -> None:
        self._orchestrator = orchestrator

    async def dispatch_due(
        self,
        session: AsyncSession,
        *,
        limit: int = 25,
        now_utc: datetime | None = None,
    ) -> ScheduledDispatchSummary:
        """Advance due SCHEDULED and PENDING_MEDIA variants safely and idempotently."""
        cutoff = now_utc or datetime.now(UTC)
        stmt = (
            select(PostVariant)
            .where(
                PostVariant.is_enabled.is_(True),
                (
                    (PostVariant.publish_status == PublishStatus.PENDING_MEDIA)
                    | (
                        (PostVariant.publish_status == PublishStatus.SCHEDULED)
                        & PostVariant.scheduled_for.is_not(None)
                        & (PostVariant.scheduled_for <= cutoff)
                    )
                ),
            )
            .order_by(PostVariant.scheduled_for.asc().nullsfirst())
            .limit(limit)
        )
        due_variants = list((await session.execute(stmt)).scalars())

        published = 0
        pending = 0
        assisted = 0
        failed = 0
        unknown_outcome = 0

        for variant in due_variants:
            updated = await self._orchestrator.execute_variant(
                session,
                workspace_id=variant.workspace_id,
                variant_id=variant.id,
            )
            if updated.publish_status == PublishStatus.PUBLISHED:
                published += 1
            elif updated.publish_status in (
                PublishStatus.PENDING_MEDIA,
                PublishStatus.READY_TO_PUBLISH,
                PublishStatus.ARMING_FINALIZE,
            ):
                pending += 1
            elif updated.publish_status == PublishStatus.ASSISTED_READY:
                assisted += 1
            elif updated.publish_status == PublishStatus.UNKNOWN_OUTCOME:
                unknown_outcome += 1
            else:
                failed += 1

        return ScheduledDispatchSummary(
            scanned=len(due_variants),
            published=published,
            pending=pending,
            assisted=assisted,
            failed=failed,
            unknown_outcome=unknown_outcome,
        )


class MetricsSyncJobService:
    """Polls platform metrics at T+6h, 24h, 72h, and 7d horizons for published posts."""

    def __init__(self, *, analytics: AnalyticsService) -> None:
        self._analytics = analytics

    async def sync_due_metrics(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None = None,
        limit: int = 30,
        now_utc: datetime | None = None,
    ) -> MetricsSyncSummary:
        """Fetch latest metrics for published variants that passed a new horizon window."""
        now = now_utc or datetime.now(UTC)
        since = now - timedelta(days=14)
        stmt = select(PostVariant).where(
            PostVariant.publish_status == PublishStatus.PUBLISHED,
            PostVariant.external_post_id.is_not(None),
            PostVariant.published_at.is_not(None),
            PostVariant.published_at >= since,
        )
        if workspace_id is not None:
            stmt = stmt.where(PostVariant.workspace_id == workspace_id)
        stmt = stmt.order_by(PostVariant.published_at.desc()).limit(limit)
        variants = list((await session.execute(stmt)).scalars())

        synced = 0
        skipped = 0
        for variant in variants:
            if variant.published_at is None:
                skipped += 1
                continue
            pub_ts = (
                variant.published_at.replace(tzinfo=UTC)
                if variant.published_at.tzinfo is None
                else variant.published_at.astimezone(UTC)
            )
            age = now - pub_ts
            due_tags = [tag for tag, min_age in _ANALYTICS_HORIZONS if age >= min_age]
            if not due_tags:
                skipped += 1
                continue

            existing_stmt = select(PostMetric.horizon_tag).where(
                PostMetric.variant_id == variant.id
            )
            existing_tags = set((await session.execute(existing_stmt)).scalars())
            target_horizon = due_tags[-1]
            if target_horizon in existing_tags:
                skipped += 1
                continue

            metric = await self._analytics.sync_variant_from_platform(
                session,
                workspace_id=variant.workspace_id,
                variant_id=variant.id,
                horizon_tag=target_horizon,
            )
            if metric is not None:
                synced += 1
            else:
                skipped += 1

        return MetricsSyncSummary(
            scanned=len(variants),
            synced=synced,
            skipped=skipped,
        )


class MediaCleanupService:
    """Purges old MediaAsset records no longer needed by in-flight posts (10 GB B2/R2 cap)."""

    async def cleanup_expired_media(
        self,
        session: AsyncSession,
        *,
        older_than_hours: int = 24,
        limit: int = 100,
    ) -> int:
        cutoff = datetime.now(UTC) - timedelta(hours=older_than_hours)
        in_flight_subq = (
            select(PostVariant.post_id)
            .where(
                PostVariant.publish_status.in_(
                    [
                        PublishStatus.DRAFT,
                        PublishStatus.SCHEDULED,
                        PublishStatus.PENDING_MEDIA,
                        PublishStatus.READY_TO_PUBLISH,
                        PublishStatus.ARMING_FINALIZE,
                    ]
                )
            )
            .scalar_subquery()
        )
        from sre.db.models import PostMediaAsset

        protected_assets = select(PostMediaAsset.media_asset_id).where(
            PostMediaAsset.post_id.in_(in_flight_subq)
        )
        stmt = (
            select(MediaAsset)
            .where(
                MediaAsset.created_at <= cutoff,
                ~MediaAsset.id.in_(protected_assets),
            )
            .limit(limit)
        )
        expired = list((await session.execute(stmt)).scalars())
        for asset in expired:
            await session.delete(asset)
        await session.flush()
        return len(expired)
