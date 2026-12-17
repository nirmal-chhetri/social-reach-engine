"""Scoped workspace API key management and constant-time verification for MCP."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.db.models import Workspace, WorkspaceApiKey

API_KEY_PREFIX = "sre_mcp_"
VALID_API_KEY_SCOPES: frozenset[str] = frozenset({"read", "draft", "publish"})
DEFAULT_API_KEY_SCOPES: tuple[str, ...] = ("read", "draft")
MAX_ACTIVE_KEYS_PER_WORKSPACE = 25


class ApiKeyError(Exception):
    """Base error for workspace API key operations."""


class ApiKeyValidationError(ApiKeyError):
    """Raised when key creation parameters fail validation."""


class ApiKeyNotFoundError(ApiKeyError):
    """Raised when a target workspace or API key cannot be found."""


class ApiKeyAuthError(ApiKeyError):
    """Raised when a bearer API key is missing, malformed, revoked, or expired."""


@dataclass(frozen=True)
class ApiKeySummary:
    """Non-secret metadata summary for a workspace API key."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class MintedApiKey:
    """Result returned exactly once upon creating a new workspace API key."""

    summary: ApiKeySummary
    raw_key: str

    def __repr__(self) -> str:
        return f"MintedApiKey(id={self.summary.id!s}, key_prefix={self.summary.key_prefix!r}, raw_key='[REDACTED]')"


@dataclass(frozen=True)
class AuthenticatedApiKey:
    """Verified workspace identity and granted scopes bound to an authenticated request."""

    key_id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    scopes: frozenset[str]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def hash_api_key(raw_key: str, *, pepper: bytes) -> str:
    """Compute keyed HMAC-SHA256 hex digest for a raw workspace API key."""
    return hmac.new(pepper, raw_key.encode("utf-8"), hashlib.sha256).hexdigest()


def _normalize_scopes(raw_scopes: list[str] | None) -> list[str]:
    if raw_scopes is None:
        return list(DEFAULT_API_KEY_SCOPES)
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_scopes:
        scope = item.strip().lower()
        if scope not in VALID_API_KEY_SCOPES:
            allowed = ", ".join(sorted(VALID_API_KEY_SCOPES))
            raise ApiKeyValidationError(f"Unsupported scope '{item}'. Allowed scopes: {allowed}")
        if scope not in seen:
            cleaned.append(scope)
            seen.add(scope)
    if not cleaned:
        raise ApiKeyValidationError("At least one scope must be granted")
    return cleaned


def _to_summary(row: WorkspaceApiKey) -> ApiKeySummary:
    return ApiKeySummary(
        id=row.id,
        workspace_id=row.workspace_id,
        name=row.name,
        key_prefix=row.key_prefix,
        scopes=list(row.scopes),
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


class WorkspaceApiKeyService:
    """Issues, lists, revokes, and verifies HMAC-SHA256 workspace API keys."""

    def __init__(self, *, pepper: bytes) -> None:
        if not pepper:
            raise ValueError("API key hashing pepper must not be empty")
        self._pepper = pepper

    async def _require_workspace(self, session: AsyncSession, *, workspace_id: uuid.UUID) -> None:
        existing = (
            await session.execute(select(Workspace.id).where(Workspace.id == workspace_id))
        ).scalar_one_or_none()
        if existing is None:
            raise ApiKeyNotFoundError(f"Workspace {workspace_id} not found")

    async def mint_key(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        name: str,
        scopes: list[str] | None = None,
        expires_in_days: int | None = None,
    ) -> MintedApiKey:
        """Mint a new scoped workspace API key; raw token is returned only once."""
        await self._require_workspace(session, workspace_id=workspace_id)

        cleaned_name = name.strip()
        if not cleaned_name or len(cleaned_name) > 80:
            raise ApiKeyValidationError("Key name must be between 1 and 80 characters")

        normalized_scopes = _normalize_scopes(scopes)

        expires_at: datetime | None = None
        if expires_in_days is not None:
            if expires_in_days < 1 or expires_in_days > 365:
                raise ApiKeyValidationError("expires_in_days must be between 1 and 365")
            expires_at = _utcnow() + timedelta(days=expires_in_days)

        active_count = int(
            (
                await session.execute(
                    select(func.count(WorkspaceApiKey.id)).where(
                        WorkspaceApiKey.workspace_id == workspace_id,
                        WorkspaceApiKey.revoked_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        if active_count >= MAX_ACTIVE_KEYS_PER_WORKSPACE:
            raise ApiKeyValidationError(
                f"Workspace reached maximum of {MAX_ACTIVE_KEYS_PER_WORKSPACE} active API keys"
            )

        raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
        key_prefix = raw_key[:12]
        key_hash = hash_api_key(raw_key, pepper=self._pepper)

        row = WorkspaceApiKey(
            workspace_id=workspace_id,
            name=cleaned_name,
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=normalized_scopes,
            expires_at=expires_at,
        )
        session.add(row)
        await session.flush()
        return MintedApiKey(summary=_to_summary(row), raw_key=raw_key)

    async def list_keys(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
    ) -> list[ApiKeySummary]:
        """List non-secret metadata for all API keys in a workspace."""
        await self._require_workspace(session, workspace_id=workspace_id)
        stmt = (
            select(WorkspaceApiKey)
            .where(WorkspaceApiKey.workspace_id == workspace_id)
            .order_by(WorkspaceApiKey.created_at.desc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [_to_summary(row) for row in rows]

    async def revoke_key(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        key_id: uuid.UUID,
    ) -> ApiKeySummary:
        """Soft-revoke an API key scoped strictly to the caller's workspace."""
        stmt = select(WorkspaceApiKey).where(
            WorkspaceApiKey.id == key_id,
            WorkspaceApiKey.workspace_id == workspace_id,
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise ApiKeyNotFoundError(f"API key {key_id} not found")
        if row.revoked_at is None:
            row.revoked_at = _utcnow()
            await session.flush()
        return _to_summary(row)

    async def authenticate_key(
        self,
        session: AsyncSession,
        *,
        raw_key: str,
        touch_last_used: bool = True,
    ) -> AuthenticatedApiKey:
        """Verify a raw Bearer API key using constant-time HMAC comparison."""
        candidate = raw_key.strip()
        if not candidate or not candidate.startswith(API_KEY_PREFIX) or len(candidate) < 24:
            raise ApiKeyAuthError("Invalid API key format")

        computed_hash = hash_api_key(candidate, pepper=self._pepper)
        stmt = select(WorkspaceApiKey).where(WorkspaceApiKey.key_hash == computed_hash)
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None or not hmac.compare_digest(row.key_hash, computed_hash):
            raise ApiKeyAuthError("Invalid API key")

        if row.revoked_at is not None:
            raise ApiKeyAuthError("API key has been revoked")

        now = _utcnow()
        if row.expires_at is not None and _ensure_utc(row.expires_at) <= now:
            raise ApiKeyAuthError("API key has expired")

        if touch_last_used:
            row.last_used_at = now
            await session.flush()

        return AuthenticatedApiKey(
            key_id=row.id,
            workspace_id=row.workspace_id,
            name=row.name,
            scopes=frozenset(row.scopes),
        )
