"""Stage 4 PRR guardrails: daily free-tier quota enforcement & background token-refresh daemon."""

from __future__ import annotations

import asyncio
import hashlib
import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy import case, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.r2 import StorageClientProtocol
from sre.core.security import TokenVault, VaultError
from sre.db.models import (
    MediaAsset,
    PlatformKind,
    PostMediaAsset,
    PostMetric,
    PostVariant,
    PublishStatus,
    SocialAccount,
)
from sre.services.publisher import FINALIZE_TIMEOUT
from sre.services.vault import SocialAccountVaultService

if TYPE_CHECKING:
    from sre.services.analytics import AnalyticsService
    from sre.services.publisher import PublishOrchestrator

GROQ_DAILY_REQUEST_LIMIT = 100
GROQ_DAILY_AUDIO_SECONDS_LIMIT = 7200  # 2 hours/day free limit
YOUTUBE_DAILY_UNIT_LIMIT = 9500  # headroom under 10,000 units/day


async def consume_worker_ticket(session: AsyncSession, *, path: str, ticket: str) -> bool:
    """Spend a short-lived, endpoint-specific Supabase Cron ticket once."""
    if session.get_bind().dialect.name != "postgresql" or len(ticket) != 36:
        return False
    request_id = await session.scalar(
        text("""
            UPDATE sre_ops.worker_requests
            SET consumed_at = CURRENT_TIMESTAMP
            WHERE ticket_digest = :digest AND path = :path AND consumed_at IS NULL
              AND issued_at >= CURRENT_TIMESTAMP - INTERVAL '2 minutes'
            RETURNING request_id
        """),
        {"digest": hashlib.sha256(ticket.encode()).digest(), "path": path},
    )
    await session.commit()
    return request_id is not None


async def workers_healthy(session: AsyncSession) -> bool:
    """Require recent receipts, allowing two minutes for in-flight requests."""
    if session.get_bind().dialect.name != "postgresql":
        return False
    return bool(
        await session.scalar(
            text("""
        SELECT
            count(*) FILTER (WHERE path = '/v1/internal/cron/dispatch-scheduled'
                AND issued_at > now() - interval '15 minutes') > 0
            AND count(*) FILTER (WHERE path = '/v1/internal/cron/refresh-tokens'
                AND issued_at > now() - interval '30 minutes') > 0
            AND count(*) FILTER (WHERE path = '/v1/internal/cron/sync-metrics') > 0
            AND bool_and(consumed_at IS NOT NULL AND status_code IS NOT DISTINCT FROM 200
                AND coalesce((counts->>'failed')::int, 0) = 0
                AND coalesce((counts->>'unknown_outcome')::int, 0) = 0
                AND coalesce((counts->>'revoked')::int, 0) = 0)
        FROM sre_ops.worker_status
        WHERE issued_at BETWEEN now() - interval '1 hour' AND now() - interval '2 minutes'
    """)
        )
    )


class QuotaExceededError(RuntimeError):
    """Raised when a free-tier daily quota ceiling is reached."""


@dataclass(frozen=True)
class TokenRefreshSummary:
    """Audit counts produced by the daily OAuth token-refresh job."""

    scanned: int
    refreshed: int
    revoked: int
    skipped: int
    failed: int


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


def _transient_refresh_error(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or status >= 500
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))


def _credential_rejected(exc: httpx.HTTPStatusError) -> bool:
    if exc.response.status_code not in (400, 401):
        return False
    try:
        payload = exc.response.json()
    except ValueError:
        return False
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        return error.get("code") == 190
    return error in ("invalid_grant", "invalid_token", "revoked")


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
        accounts = list((await session.execute(stmt.with_for_update(skip_locked=True))).scalars())

        refreshed = 0
        revoked = 0
        failed = 0
        skipped = 0

        for account in accounts:
            encrypted_source = account.encrypted_refresh_token
            if account.platform == PlatformKind.INSTAGRAM:
                encrypted_source = encrypted_source or account.encrypted_access_token
            if (
                account.platform in (PlatformKind.YOUTUBE, PlatformKind.TIKTOK)
                and account.token_expires_at
            ):
                expiry = account.token_expires_at
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=UTC)
                if expiry > datetime.now(UTC) + timedelta(minutes=20):
                    skipped += 1
                    continue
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
                bundle = await retry_async_with_jitter(
                    partial(adapter.refresh_token, refresh_secret),
                    should_retry=_transient_refresh_error,
                )
            except httpx.HTTPStatusError as exc:
                if _credential_rejected(exc):
                    account.status = "revoked"
                    revoked += 1
                else:
                    failed += 1
            except (httpx.RequestError, KeyError, ValueError, TypeError, VaultError):
                failed += 1
            else:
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

        await session.flush()
        return TokenRefreshSummary(
            scanned=len(accounts),
            refreshed=refreshed,
            revoked=revoked,
            failed=failed,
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
            select(PostVariant.workspace_id, PostVariant.id)
            .where(
                PostVariant.is_enabled.is_(True),
                (
                    PostVariant.publish_status.in_(
                        [PublishStatus.PENDING_MEDIA, PublishStatus.READY_TO_PUBLISH]
                    )
                    | (
                        (PostVariant.publish_status == PublishStatus.ARMING_FINALIZE)
                        & (PostVariant.updated_at <= cutoff - FINALIZE_TIMEOUT)
                    )
                    | (
                        (PostVariant.publish_status == PublishStatus.SCHEDULED)
                        & PostVariant.scheduled_for.is_not(None)
                        & (PostVariant.scheduled_for <= cutoff)
                    )
                ),
            )
            .order_by(PostVariant.updated_at, PostVariant.id)
            .limit(limit)
        )
        due_variants = (await session.execute(stmt)).all()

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
                now_utc=cutoff,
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
        # Apply the batch limit after excluding snapshots already taken. Only
        # label a sample with the latest elapsed horizon, never backfill old data.
        horizon = case(
            *(
                (PostVariant.published_at <= now - age, tag)
                for tag, age in reversed(_ANALYTICS_HORIZONS)
            )
        )
        recorded = (
            select(PostMetric.id)
            .where(
                PostMetric.workspace_id == PostVariant.workspace_id,
                PostMetric.variant_id == PostVariant.id,
                PostMetric.horizon_tag == horizon,
            )
            .exists()
        )
        stmt = select(PostVariant, horizon.label("horizon")).where(
            PostVariant.publish_status == PublishStatus.PUBLISHED,
            PostVariant.external_post_id.is_not(None),
            PostVariant.published_at >= since,
            horizon.is_not(None),
            ~recorded,
        )
        if workspace_id is not None:
            stmt = stmt.where(PostVariant.workspace_id == workspace_id)
        stmt = (
            stmt.order_by(PostVariant.published_at.desc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        variants = (await session.execute(stmt)).all()

        synced = 0
        skipped = 0
        for variant, target_horizon in variants:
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
    """Delete abandoned uploads only. Keep published assets and covers intact."""

    async def cleanup_expired_media(
        self,
        session: AsyncSession,
        *,
        storage: StorageClientProtocol,
        older_than_hours: int = 336,
        limit: int = 100,
    ) -> int:
        cutoff = datetime.now(UTC) - timedelta(hours=older_than_hours)
        candidates = (
            select(MediaAsset.workspace_id, MediaAsset.id)
            .where(
                MediaAsset.created_at <= cutoff,
                ~select(PostMediaAsset)
                .where(PostMediaAsset.media_asset_id == MediaAsset.id)
                .exists(),
                ~select(PostVariant).where(PostVariant.cover_asset_id == MediaAsset.id).exists(),
            )
            .order_by(MediaAsset.created_at, MediaAsset.id)
            .limit(limit)
        )
        purged = 0
        for workspace_id, asset_id in (await session.execute(candidates)).all():
            asset = await session.scalar(
                select(MediaAsset)
                .where(MediaAsset.workspace_id == workspace_id, MediaAsset.id == asset_id)
                .with_for_update(skip_locked=True)
            )
            if asset is None:
                continue
            # Recheck references after locking against concurrent FK inserts.
            still_unused = candidates.where(
                MediaAsset.workspace_id == workspace_id, MediaAsset.id == asset_id
            )
            if not await session.scalar(still_unused.exists().select()):
                await session.commit()
                continue
            prefix = f"workspaces/{workspace_id}/assets/{asset_id}/"
            keys = [key for key in (asset.subtitle_r2_key, asset.r2_key) if key]
            for key in keys:
                name = key.removeprefix(prefix)
                if name == key or name in ("", ".", "..") or "/" in name or "\\" in name:
                    raise ValueError("Media key outside the expected asset directory")
            await session.delete(asset)
            await session.flush()
            for key in keys:
                await asyncio.to_thread(storage.delete_object, r2_key=key)
            await session.commit()
            purged += 1
        return purged
