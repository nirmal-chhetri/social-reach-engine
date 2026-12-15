"""FastAPI dependencies and request-scoped workspace resolution."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import DualLLMClient
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.r2 import StorageClientProtocol
from sre.core.config import Settings
from sre.core.logging import workspace_id_ctx
from sre.core.security import (
    SessionTokenError,
    TokenVault,
    resolve_auth_secret,
    verify_session_token,
    verify_supabase_jwt,
)
from sre.db.models import User, Workspace
from sre.services.analytics import AnalyticsService
from sre.services.media import MediaService
from sre.services.oauth import OAuthService
from sre.services.optimizer import ReachOptimizer
from sre.services.posts import PostService
from sre.services.publisher import PublishOrchestrator
from sre.services.style_memory import StyleMemoryService
from sre.services.trends import TrendService
from sre.services.vault import SocialAccountVaultService


def get_app_settings(request: Request) -> Settings:
    """Retrieve application settings stored on app.state."""
    settings: Settings = request.app.state.settings
    return settings


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async database session with commit/rollback lifecycle."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_storage_client(request: Request) -> StorageClientProtocol:
    """Retrieve the configured R2 storage client (or test double)."""
    storage: StorageClientProtocol = request.app.state.storage
    return storage


def get_media_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
) -> MediaService:
    """Construct MediaService bound to active storage adapter and size limits."""
    return MediaService(storage, max_upload_bytes=settings.max_upload_bytes)


def get_llm_client(request: Request) -> DualLLMClient:
    """Retrieve the configured DualLLMClient (Gemini primary + Groq fallback)."""
    client: DualLLMClient = request.app.state.llm_client
    return client


def get_trend_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TrendService:
    """Construct TrendService using the shared async HTTP client."""
    return TrendService(
        request.app.state.external_http,
        youtube_api_key=settings.youtube_api_key.get_secret_value(),
    )


def get_post_service(
    llm_client: Annotated[DualLLMClient, Depends(get_llm_client)],
    trend_service: Annotated[TrendService, Depends(get_trend_service)],
) -> PostService:
    """Construct PostService wired with ReachOptimizer, StyleMemory, and TrendService."""
    optimizer = ReachOptimizer(
        llm_client=llm_client,
        style_memory=StyleMemoryService(),
        trend_service=trend_service,
    )
    return PostService(optimizer=optimizer)


def get_vault_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> SocialAccountVaultService:
    """Construct AES-256-GCM SocialAccountVaultService."""
    vault = TokenVault(
        active_key_id=settings.token_encryption_key_id,
        active_key_b64=settings.token_encryption_key.get_secret_value(),
        legacy_keys_b64=settings.token_encryption_legacy_keys or None,
    )
    return SocialAccountVaultService(vault)


def get_publish_orchestrator(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    vault_service: Annotated[SocialAccountVaultService, Depends(get_vault_service)],
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
) -> PublishOrchestrator:
    """Construct PublishOrchestrator backed by active social adapter registry and Vault."""
    registry: SocialAdapterRegistry = request.app.state.social_registry
    return PublishOrchestrator(
        registry=registry,
        vault_service=vault_service,
        r2_public_base_url=settings.r2_public_base_url,
        allowed_media_hosts=settings.allowed_media_hosts,
        storage=storage,
    )


def get_oauth_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    vault_service: Annotated[SocialAccountVaultService, Depends(get_vault_service)],
) -> OAuthService:
    """Construct PKCE-hardened OAuthService."""
    return OAuthService(
        settings=settings,
        http_client=request.app.state.external_http,
        vault_service=vault_service,
        state_store=request.app.state.oauth_state_store,
    )


def get_analytics_service(
    request: Request,
    vault_service: Annotated[SocialAccountVaultService, Depends(get_vault_service)],
    llm_client: Annotated[DualLLMClient, Depends(get_llm_client)],
) -> AnalyticsService:
    """Construct AnalyticsService for normalized scoring and style promotion."""
    return AnalyticsService(
        registry=request.app.state.social_registry,
        vault_service=vault_service,
        llm_client=llm_client,
        style_memory=StyleMemoryService(),
    )


async def get_current_workspace_id(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-Id")] = None,
) -> uuid.UUID:
    """Resolve and verify tenant workspace_id via signed JWT or dev X-Workspace-Id header."""
    strict_auth = settings.auth_require_login or settings.app_env == "production"

    if authorization:
        scheme, _, raw_token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not raw_token.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Authorization header format",
            )
        try:
            secret = resolve_auth_secret(
                settings.auth_secret_key.get_secret_value(),
                fallback_seed=settings.token_encryption_key.get_secret_value(),
                require_explicit=strict_auth,
            )
            claims = verify_session_token(raw_token, secret=secret)
            user_id = claims.user_id
            default_ws_id = claims.workspace_id
        except SessionTokenError as exc:
            sb_secret = settings.supabase_jwt_secret.get_secret_value().strip()
            if not sb_secret:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=str(exc),
                ) from exc
            try:
                auth_sub, email = verify_supabase_jwt(raw_token, jwt_secret=sb_secret)
            except SessionTokenError as sb_exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=str(sb_exc),
                ) from sb_exc
            user_row = (
                await session.execute(select(User).where(User.auth_subject == auth_sub))
            ).scalar_one_or_none()
            if user_row is None:
                user_row = User(
                    email=email or f"{auth_sub}@supabase.local",
                    display_name=(email.split("@")[0] if email else "Creator"),
                    auth_subject=auth_sub,
                )
                session.add(user_row)
                await session.flush()
            ws_row = (
                await session.execute(
                    select(Workspace).where(Workspace.owner_user_id == user_row.id).limit(1)
                )
            ).scalar_one_or_none()
            if ws_row is None:
                ws_row = Workspace(name="Primary Studio", owner_user_id=user_row.id)
                session.add(ws_row)
                await session.flush()
            user_id = user_row.id
            default_ws_id = ws_row.id

        requested_uuid = default_ws_id
        if x_workspace_id:
            try:
                requested_uuid = uuid.UUID(x_workspace_id)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid X-Workspace-Id UUID",
                ) from exc

        owner_stmt = select(Workspace.owner_user_id).where(Workspace.id == requested_uuid)
        owner_id = (await session.execute(owner_stmt)).scalar_one_or_none()
        if owner_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found",
            )
        if owner_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Workspace does not belong to authenticated user",
            )
        workspace_id_ctx.set(str(requested_uuid))
        return requested_uuid

    if strict_auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer session authentication required",
        )

    if not x_workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Workspace-Id header is required",
        )
    try:
        workspace_uuid = uuid.UUID(x_workspace_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-Workspace-Id UUID",
        ) from exc

    stmt = select(Workspace.id).where(Workspace.id == workspace_uuid)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    workspace_id_ctx.set(str(workspace_uuid))
    return workspace_uuid
