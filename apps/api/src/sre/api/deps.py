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
    SupabaseJwksCache,
    TokenVault,
    VaultError,
    resolve_auth_secret,
    verify_session_token,
    verify_supabase_token_async,
)
from sre.db.models import User, Workspace
from sre.services.analytics import AnalyticsService
from sre.services.api_keys import WorkspaceApiKeyService
from sre.services.byok import PlanQuotaService, WorkspaceByokService, WorkspaceNotFoundError
from sre.services.maintenance import QuotaGuard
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


def get_token_vault(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> TokenVault:
    """Construct AES-256-GCM TokenVault from configured active and legacy keys."""
    return TokenVault(
        active_key_id=settings.token_encryption_key_id,
        active_key_b64=settings.token_encryption_key.get_secret_value(),
        legacy_keys_b64=settings.token_encryption_legacy_keys or None,
    )


def get_byok_service(
    vault: Annotated[TokenVault, Depends(get_token_vault)],
) -> WorkspaceByokService:
    """Construct WorkspaceByokService backed by the AES-256-GCM TokenVault."""
    return WorkspaceByokService(vault)


def get_plan_quota_service(request: Request) -> PlanQuotaService:
    """Construct PlanQuotaService backed by the application QuotaGuard."""
    quota_guard: QuotaGuard = request.app.state.quota_guard
    return PlanQuotaService(quota_guard)


def get_api_key_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> WorkspaceApiKeyService:
    """Construct WorkspaceApiKeyService keyed with server auth secret pepper."""
    strict_auth = settings.auth_require_login or settings.app_env == "production"
    try:
        pepper = resolve_auth_secret(
            settings.auth_secret_key.get_secret_value(),
            fallback_seed=settings.token_encryption_key.get_secret_value(),
            require_explicit=strict_auth,
        )
    except SessionTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server authentication secret is not configured",
        ) from exc
    return WorkspaceApiKeyService(pepper=pepper)


def get_vault_service(
    vault: Annotated[TokenVault, Depends(get_token_vault)],
) -> SocialAccountVaultService:
    """Construct AES-256-GCM SocialAccountVaultService."""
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


async def resolve_authenticated_identity(
    request: Request,
    session: AsyncSession,
    settings: Settings,
    raw_token: str,
    *,
    strict_auth: bool,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Verify a studio HS256 JWT or Supabase Auth JWT (ES256/RS256/HS256) and ensure user/workspace."""
    try:
        secret = resolve_auth_secret(
            settings.auth_secret_key.get_secret_value(),
            fallback_seed=settings.token_encryption_key.get_secret_value(),
            require_explicit=strict_auth,
        )
        claims = verify_session_token(raw_token, secret=secret)
        return claims.user_id, claims.workspace_id
    except SessionTokenError as exc:
        sb_url = settings.supabase_url.strip()
        sb_secret = settings.supabase_jwt_secret.get_secret_value().strip()
        if not sb_url and not sb_secret:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc

        jwks_cache = getattr(request.app.state, "supabase_jwks_cache", None)
        if not isinstance(jwks_cache, SupabaseJwksCache):
            jwks_cache = SupabaseJwksCache()
            request.app.state.supabase_jwks_cache = jwks_cache

        try:
            auth_sub, email = await verify_supabase_token_async(
                raw_token,
                supabase_url=sb_url,
                jwt_secret=sb_secret,
                http_client=request.app.state.external_http,
                jwks_cache=jwks_cache,
            )
        except SessionTokenError as sb_exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(sb_exc),
            ) from sb_exc

        user_row = (
            await session.execute(select(User).where(User.auth_subject == auth_sub))
        ).scalar_one_or_none()
        if user_row is None and email:
            existing_by_email = (
                await session.execute(select(User).where(User.email == email))
            ).scalar_one_or_none()
            if existing_by_email is not None and existing_by_email.auth_subject is None:
                existing_by_email.auth_subject = auth_sub
                user_row = existing_by_email
                await session.flush()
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
        return user_row.id, ws_row.id


async def get_current_workspace_id(
    request: Request,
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
        user_id, default_ws_id = await resolve_authenticated_identity(
            request,
            session,
            settings,
            raw_token.strip(),
            strict_auth=strict_auth,
        )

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


async def get_workspace_llm_client(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    byok_service: Annotated[WorkspaceByokService, Depends(get_byok_service)],
    default_llm_client: Annotated[DualLLMClient, Depends(get_llm_client)],
) -> DualLLMClient:
    """Resolve a workspace-scoped DualLLMClient, preferring decrypted BYOK keys when set."""
    try:
        keys = await byok_service.get_decrypted_keys(session, workspace_id=workspace_id)
    except WorkspaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    except VaultError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to decrypt workspace AI credentials",
        ) from exc

    if keys.gemini_api_key is None and keys.groq_api_key is None:
        return default_llm_client

    return DualLLMClient(
        request.app.state.external_http,
        gemini_api_key=keys.gemini_api_key or settings.gemini_api_key.get_secret_value(),
        groq_api_key=keys.groq_api_key or settings.groq_api_key.get_secret_value(),
        gemini_chat_model=settings.gemini_chat_model,
        gemini_embed_model=settings.gemini_embed_model,
        groq_chat_model=settings.groq_chat_model,
        groq_whisper_model=settings.groq_whisper_model,
    )


def get_post_service(
    llm_client: Annotated[DualLLMClient, Depends(get_workspace_llm_client)],
    trend_service: Annotated[TrendService, Depends(get_trend_service)],
) -> PostService:
    """Construct PostService wired with ReachOptimizer, StyleMemory, and TrendService."""
    optimizer = ReachOptimizer(
        llm_client=llm_client,
        style_memory=StyleMemoryService(),
        trend_service=trend_service,
    )
    return PostService(optimizer=optimizer)
