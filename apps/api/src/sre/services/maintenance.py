"""Stage 4 PRR guardrails: daily free-tier quota enforcement & background token-refresh daemon."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.registry import SocialAdapterRegistry
from sre.core.security import TokenVault
from sre.db.models import SocialAccount
from sre.services.vault import SocialAccountVaultService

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
        if amount < 0:
            raise ValueError("Quota amount must be non-negative")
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
