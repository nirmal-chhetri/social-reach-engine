"""BYOK encrypted LLM key vault and multi-tenant plan-tier quota enforcement."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.core.security import TokenVault
from sre.db.models import SocialAccount, Workspace
from sre.services.maintenance import QuotaExceededError, QuotaGuard

logger = logging.getLogger(__name__)

BYOK_GEMINI_AAD_SCOPE = "byok_gemini"
BYOK_GROQ_AAD_SCOPE = "byok_groq"
MAX_BYOK_KEY_LENGTH = 1024


class WorkspaceNotFoundError(LookupError):
    """Raised when a target workspace does not exist."""


class ByokValidationError(ValueError):
    """Raised when a submitted BYOK API key fails basic structural validation."""


@dataclass(frozen=True)
class WorkspaceByokStatus:
    """Safe, non-secret status summary for a workspace's BYOK configuration."""

    workspace_id: uuid.UUID
    plan_tier: str
    has_gemini_key: bool
    has_groq_key: bool

    @property
    def has_any_key(self) -> bool:
        return self.has_gemini_key or self.has_groq_key


@dataclass(frozen=True)
class DecryptedByokKeys:
    """In-memory plaintext BYOK keys scoped strictly to a single workspace."""

    workspace_id: uuid.UUID
    gemini_api_key: str | None
    groq_api_key: str | None

    @property
    def has_any_key(self) -> bool:
        return self.gemini_api_key is not None or self.groq_api_key is not None

    def __repr__(self) -> str:
        return (
            f"DecryptedByokKeys(workspace_id={self.workspace_id!r}, "
            f"has_gemini_key={self.gemini_api_key is not None}, "
            f"has_groq_key={self.groq_api_key is not None})"
        )

    def __str__(self) -> str:
        return repr(self)


@dataclass(frozen=True)
class PlanLimits:
    """Operational ceilings associated with a workspace subscription plan tier."""

    tier: str
    max_connected_accounts: int
    daily_ai_prepares: int


PLAN_TIER_LIMITS: dict[str, PlanLimits] = {
    "free": PlanLimits(tier="free", max_connected_accounts=3, daily_ai_prepares=20),
    "pro": PlanLimits(tier="pro", max_connected_accounts=25, daily_ai_prepares=500),
    "agency": PlanLimits(tier="agency", max_connected_accounts=100, daily_ai_prepares=5000),
}


def get_plan_limits(plan_tier: str | None) -> PlanLimits:
    """Resolve plan-tier limits, failing closed to 'free' for unrecognized tiers."""
    normalized = (plan_tier or "free").strip().lower()
    return PLAN_TIER_LIMITS.get(normalized, PLAN_TIER_LIMITS["free"])


@dataclass(frozen=True)
class AccountQuotaStatus:
    """Snapshot of connected social account capacity for a workspace."""

    tier: str
    max_connected_accounts: int
    connected_accounts: int
    remaining_slots: int


@dataclass(frozen=True)
class QuotaDecision:
    """Result of a daily AI prepare quota check/consumption."""

    tier: str
    limit: int
    used: int
    remaining: int | None
    bypassed_via_byok: bool = False


def _validate_and_normalize_key(raw_key: str, *, provider: str) -> str:
    """Strip surrounding whitespace and reject malformed control characters or oversized keys."""
    cleaned = raw_key.strip()
    if not cleaned:
        return ""
    if len(cleaned) > MAX_BYOK_KEY_LENGTH:
        raise ByokValidationError(
            f"{provider} API key exceeds maximum length of {MAX_BYOK_KEY_LENGTH} characters"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ByokValidationError(f"{provider} API key contains invalid control characters")
    return cleaned


class WorkspaceByokService:
    """Encrypts, stores, decrypts, and purges per-workspace BYOK keys using AES-256-GCM + AAD."""

    def __init__(self, vault: TokenVault) -> None:
        self._vault = vault

    async def _load_workspace(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> Workspace:
        stmt = select(Workspace).where(Workspace.id == workspace_id)
        workspace = (await session.execute(stmt)).scalar_one_or_none()
        if workspace is None:
            raise WorkspaceNotFoundError(f"Workspace {workspace_id} not found")
        return workspace

    @staticmethod
    def _to_status(workspace: Workspace) -> WorkspaceByokStatus:
        return WorkspaceByokStatus(
            workspace_id=workspace.id,
            plan_tier=workspace.plan_tier,
            has_gemini_key=bool(workspace.encrypted_gemini_key),
            has_groq_key=bool(workspace.encrypted_groq_key),
        )

    async def get_status(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> WorkspaceByokStatus:
        """Return workspace plan tier and boolean key-presence indicators."""
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        return self._to_status(workspace)

    async def update_keys(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        gemini_api_key: str | None = None,
        groq_api_key: str | None = None,
    ) -> WorkspaceByokStatus:
        """Encrypt and persist optional BYOK keys (blank clears key; None leaves unchanged)."""
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        ws_id_str = str(workspace_id)

        if gemini_api_key is not None:
            cleaned_gemini = _validate_and_normalize_key(gemini_api_key, provider="Gemini")
            if cleaned_gemini == "":
                workspace.encrypted_gemini_key = None
            else:
                workspace.encrypted_gemini_key = self._vault.encrypt(
                    cleaned_gemini,
                    workspace_id=ws_id_str,
                    platform=BYOK_GEMINI_AAD_SCOPE,
                )

        if groq_api_key is not None:
            cleaned_groq = _validate_and_normalize_key(groq_api_key, provider="Groq")
            if cleaned_groq == "":
                workspace.encrypted_groq_key = None
            else:
                workspace.encrypted_groq_key = self._vault.encrypt(
                    cleaned_groq,
                    workspace_id=ws_id_str,
                    platform=BYOK_GROQ_AAD_SCOPE,
                )

        await session.flush()
        status = self._to_status(workspace)
        logger.info(
            "Updated workspace BYOK configuration",
            extra={
                "extra_fields": {
                    "event": "byok_keys_updated",
                    "workspace_id": ws_id_str,
                    "has_gemini_key": status.has_gemini_key,
                    "has_groq_key": status.has_groq_key,
                }
            },
        )
        return status

    async def delete_keys(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> WorkspaceByokStatus:
        """Purge both encrypted BYOK keys for a workspace."""
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        workspace.encrypted_gemini_key = None
        workspace.encrypted_groq_key = None
        await session.flush()
        status = self._to_status(workspace)
        logger.info(
            "Purged workspace BYOK configuration",
            extra={
                "extra_fields": {
                    "event": "byok_keys_purged",
                    "workspace_id": str(workspace_id),
                }
            },
        )
        return status

    async def get_decrypted_keys(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> DecryptedByokKeys:
        """Decrypt stored BYOK keys strictly bound to workspace_id via AAD."""
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        ws_id_str = str(workspace_id)

        gemini_key = (
            self._vault.decrypt(
                workspace.encrypted_gemini_key,
                workspace_id=ws_id_str,
                platform=BYOK_GEMINI_AAD_SCOPE,
            )
            if workspace.encrypted_gemini_key
            else None
        )
        groq_key = (
            self._vault.decrypt(
                workspace.encrypted_groq_key,
                workspace_id=ws_id_str,
                platform=BYOK_GROQ_AAD_SCOPE,
            )
            if workspace.encrypted_groq_key
            else None
        )
        return DecryptedByokKeys(
            workspace_id=workspace.id,
            gemini_api_key=gemini_key,
            groq_api_key=groq_key,
        )


class PlanQuotaService:
    """Enforces per-workspace subscription tier ceilings backed by QuotaGuard."""

    def __init__(self, quota_guard: QuotaGuard) -> None:
        self._quota_guard = quota_guard

    async def _load_workspace(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> Workspace:
        stmt = select(Workspace).where(Workspace.id == workspace_id)
        workspace = (await session.execute(stmt)).scalar_one_or_none()
        if workspace is None:
            raise WorkspaceNotFoundError(f"Workspace {workspace_id} not found")
        return workspace

    async def get_limits_for_workspace(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> PlanLimits:
        """Return effective plan limits for a workspace."""
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        return get_plan_limits(workspace.plan_tier)

    async def enforce_account_limit(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        additional: int = 1,
    ) -> AccountQuotaStatus:
        """Verify connecting `additional` active accounts does not exceed the plan ceiling."""
        if additional < 0:
            raise ValueError("additional connected accounts must be non-negative")
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        limits = get_plan_limits(workspace.plan_tier)

        count_stmt = select(func.count(SocialAccount.id)).where(
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.status == "active",
        )
        connected_count = int((await session.execute(count_stmt)).scalar_one())
        if connected_count + additional > limits.max_connected_accounts:
            raise QuotaExceededError(
                f"Plan tier '{limits.tier}' allows at most {limits.max_connected_accounts} "
                f"connected accounts (current={connected_count}, requested=+{additional})"
            )

        return AccountQuotaStatus(
            tier=limits.tier,
            max_connected_accounts=limits.max_connected_accounts,
            connected_accounts=connected_count,
            remaining_slots=max(0, limits.max_connected_accounts - connected_count),
        )

    async def consume_ai_prepare(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        amount: int = 1,
    ) -> QuotaDecision:
        """Consume daily AI prepare quota unless workspace BYOK keys are configured."""
        if amount <= 0:
            raise ValueError("AI prepare quota amount must be positive")
        workspace = await self._load_workspace(session, workspace_id=workspace_id)
        limits = get_plan_limits(workspace.plan_tier)
        has_byok = bool(workspace.encrypted_gemini_key) or bool(workspace.encrypted_groq_key)
        if has_byok:
            return QuotaDecision(
                tier=limits.tier,
                limit=limits.daily_ai_prepares,
                used=0,
                remaining=None,
                bypassed_via_byok=True,
            )

        used = await self._quota_guard.consume(
            bucket=f"ws:{workspace_id}:ai_prepare",
            amount=amount,
            limit=limits.daily_ai_prepares,
        )
        return QuotaDecision(
            tier=limits.tier,
            limit=limits.daily_ai_prepares,
            used=used,
            remaining=max(0, limits.daily_ai_prepares - used),
            bypassed_via_byok=False,
        )
