"""Encrypted OAuth token persistence and retrieval scoped by workspace."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.core.security import TokenVault
from sre.db.models import PlatformKind, SocialAccount


@dataclass(frozen=True)
class DecryptedSocialCredentials:
    """In-memory plaintext OAuth credentials (never logged or persisted unencrypted)."""

    account_id: uuid.UUID
    workspace_id: uuid.UUID
    platform: PlatformKind
    external_account_id: str
    account_handle: str | None
    access_token: str
    refresh_token: str | None
    token_expires_at: datetime | None


class SocialAccountVaultService:
    """Manages encrypted OAuth tokens in PostgreSQL using AES-256-GCM + tenant AAD."""

    def __init__(self, vault: TokenVault) -> None:
        self._vault = vault

    async def upsert_account(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        external_account_id: str,
        display_name: str,
        account_handle: str | None,
        access_token: str,
        refresh_token: str | None = None,
        token_expires_at: datetime | None = None,
        scopes: list[str] | None = None,
    ) -> SocialAccount:
        """Create or update a workspace social account with encrypted OAuth tokens."""
        stmt = select(SocialAccount).where(
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == platform,
            SocialAccount.external_account_id == external_account_id,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()

        enc_access = self._vault.encrypt(
            access_token, workspace_id=str(workspace_id), platform=platform.value
        )
        enc_refresh = (
            self._vault.encrypt(
                refresh_token, workspace_id=str(workspace_id), platform=platform.value
            )
            if refresh_token
            else None
        )

        if existing is not None:
            existing.display_name = display_name
            if account_handle is not None:
                existing.account_handle = account_handle
            existing.encrypted_access_token = enc_access
            if enc_refresh is not None:
                existing.encrypted_refresh_token = enc_refresh
            existing.token_expires_at = token_expires_at
            existing.scopes = list(scopes or existing.scopes)
            existing.status = "active"
            await session.flush()
            return existing

        account = SocialAccount(
            workspace_id=workspace_id,
            platform=platform,
            external_account_id=external_account_id,
            display_name=display_name,
            account_handle=account_handle,
            encrypted_access_token=enc_access,
            encrypted_refresh_token=enc_refresh,
            token_expires_at=token_expires_at,
            scopes=list(scopes or []),
            status="active",
        )
        session.add(account)
        await session.flush()
        return account

    async def get_decrypted_credentials(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        account_id: uuid.UUID,
    ) -> DecryptedSocialCredentials | None:
        """Fetch and decrypt OAuth credentials strictly for the owning workspace."""
        stmt = select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.status == "active",
        )
        account = (await session.execute(stmt)).scalar_one_or_none()
        if account is None:
            return None

        access = self._vault.decrypt(
            account.encrypted_access_token,
            workspace_id=str(workspace_id),
            platform=account.platform.value,
        )
        refresh = (
            self._vault.decrypt(
                account.encrypted_refresh_token,
                workspace_id=str(workspace_id),
                platform=account.platform.value,
            )
            if account.encrypted_refresh_token is not None
            else None
        )
        return DecryptedSocialCredentials(
            account_id=account.id,
            workspace_id=account.workspace_id,
            platform=account.platform,
            external_account_id=account.external_account_id,
            account_handle=account.account_handle,
            access_token=access,
            refresh_token=refresh,
            token_expires_at=account.token_expires_at,
        )
