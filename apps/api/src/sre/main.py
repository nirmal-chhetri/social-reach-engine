"""FastAPI application factory with structured logging, lifespan, and routers."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import redis.asyncio as redis_async
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from sre.adapters.llm.client import DualLLMClient
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.local import LocalDiskStorageClient
from sre.adapters.storage.r2 import R2StorageClient, StorageClientProtocol
from sre.api.routes import (
    analytics,
    api_keys,
    billing,
    byok,
    health,
    internal,
    media,
    oauth,
    posts,
    workspaces,
)
from sre.core.config import Settings, get_settings, validate_production_settings
from sre.core.logging import configure_logging, request_id_ctx, workspace_id_ctx
from sre.core.security import SupabaseJwksCache, resolve_auth_secret
from sre.db.base import Base
from sre.db.session import create_engine_and_sessionmaker
from sre.mcp.security import McpSecurityMiddleware, build_transport_security_settings
from sre.mcp.server import McpRuntime, build_mcp_server
from sre.services.maintenance import QuotaGuard
from sre.services.oauth import OAuthStateStore


def create_app(
    *,
    settings: Settings | None = None,
    storage_override: StorageClientProtocol | None = None,
    redis_override: object | None = None,
    social_http_client_override: httpx.AsyncClient | None = None,
    external_http_client_override: httpx.AsyncClient | None = None,
    enforce_r2_readiness: bool = False,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    app_ref: dict[str, FastAPI] = {}

    def _get_mcp_runtime() -> McpRuntime:
        active_app = app_ref["app"]
        return McpRuntime(
            settings=active_app.state.settings,
            session_factory=active_app.state.session_factory,
            storage=active_app.state.storage,
            social_registry=active_app.state.social_registry,
            external_http=active_app.state.external_http,
            llm_client=active_app.state.llm_client,
            quota_guard=active_app.state.quota_guard,
        )

    mcp_server = build_mcp_server(runtime_provider=_get_mcp_runtime)
    mcp_transport_security = build_transport_security_settings(resolved_settings)
    mcp_sub_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=mcp_transport_security,
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        validate_production_settings(
            resolved_settings, allow_test_overrides=(storage_override is not None)
        )
        engine, session_factory = create_engine_and_sessionmaker(resolved_settings.database_url)
        app_instance.state.settings = resolved_settings
        app_instance.state.engine = engine
        app_instance.state.session_factory = session_factory
        app_instance.state.enforce_r2_readiness = enforce_r2_readiness

        if (
            resolved_settings.database_url.startswith("sqlite")
            and resolved_settings.app_env == "development"
        ):
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        if storage_override is not None:
            app_instance.state.storage = storage_override
        elif resolved_settings.storage_backend == "local":
            if resolved_settings.app_env == "production":
                raise RuntimeError("STORAGE_BACKEND=local is forbidden in production")
            signing_secret = resolve_auth_secret(
                resolved_settings.auth_secret_key.get_secret_value(),
                fallback_seed=resolved_settings.token_encryption_key.get_secret_value(),
                require_explicit=False,
            )
            app_instance.state.storage = LocalDiskStorageClient(
                base_dir=resolved_settings.local_storage_dir,
                api_public_base_url=resolved_settings.api_public_base_url,
                signing_secret=signing_secret,
                presign_expiry_seconds=resolved_settings.presign_expiry_seconds,
            )
        else:
            app_instance.state.storage = R2StorageClient(
                account_id=resolved_settings.r2_account_id,
                access_key_id=resolved_settings.r2_access_key_id,
                secret_access_key=resolved_settings.r2_secret_access_key.get_secret_value(),
                bucket_name=resolved_settings.r2_bucket_name,
                public_base_url=resolved_settings.r2_public_base_url,
                allowed_media_hosts=resolved_settings.allowed_media_hosts,
                presign_expiry_seconds=resolved_settings.presign_expiry_seconds,
                endpoint_url=resolved_settings.s3_endpoint_url,
                region_name=resolved_settings.s3_region,
            )

        owned_redis: redis_async.Redis | None = None
        if redis_override is not None:
            app_instance.state.redis = redis_override
        elif resolved_settings.redis_url:
            owned_redis = redis_async.from_url(
                resolved_settings.redis_url,
                socket_connect_timeout=resolved_settings.readiness_timeout_seconds,
                socket_timeout=resolved_settings.readiness_timeout_seconds,
            )
            app_instance.state.redis = owned_redis
        else:
            app_instance.state.redis = None

        owned_http_client: httpx.AsyncClient | None = None
        if social_http_client_override is not None:
            social_http = social_http_client_override
        else:
            owned_http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5.0, read=15.0, write=30.0, pool=5.0)
            )
            social_http = owned_http_client
        app_instance.state.social_registry = SocialAdapterRegistry.build_default(
            social_http,
            allowed_media_hosts=resolved_settings.allowed_media_hosts,
            settings=resolved_settings,
        )
        external_http = external_http_client_override or social_http
        app_instance.state.external_http = external_http
        app_instance.state.llm_client = DualLLMClient(
            external_http,
            gemini_api_key=resolved_settings.gemini_api_key.get_secret_value(),
            groq_api_key=resolved_settings.groq_api_key.get_secret_value(),
            gemini_chat_model=resolved_settings.gemini_chat_model,
            gemini_embed_model=resolved_settings.gemini_embed_model,
            groq_chat_model=resolved_settings.groq_chat_model,
            groq_whisper_model=resolved_settings.groq_whisper_model,
        )
        app_instance.state.oauth_state_store = OAuthStateStore(app_instance.state.redis)
        app_instance.state.quota_guard = QuotaGuard(app_instance.state.redis)
        app_instance.state.supabase_jwks_cache = SupabaseJwksCache()

        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            if owned_http_client is not None:
                await owned_http_client.aclose()
            if owned_redis is not None:
                await owned_redis.aclose()
            await engine.dispose()

    is_prod = resolved_settings.app_env == "production"
    app = FastAPI(
        title="Social Reach Engine API",
        version="0.1.0",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=lifespan,
    )
    app_ref["app"] = app

    origin_candidates: list[str] = []
    if resolved_settings.frontend_url.strip():
        origin_candidates.append(resolved_settings.frontend_url.strip().rstrip("/"))
    origin_candidates.extend(resolved_settings.cors_allowed_origins)
    if not is_prod:
        origin_candidates.extend(["http://localhost:3000", "http://127.0.0.1:3000"])
    allowed_origins = list(dict.fromkeys(origin_candidates))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-Workspace-Id",
            "X-Request-Id",
            "Authorization",
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
        ],
    )

    @app.middleware("http")
    async def correlation_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        req_token = request_id_ctx.set(req_id)
        ws_token = workspace_id_ctx.set(None)
        try:
            response = await call_next(request)
            response.headers["X-Request-Id"] = req_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            return response
        finally:
            request_id_ctx.reset(req_token)
            workspace_id_ctx.reset(ws_token)

    app.include_router(health.router)
    app.include_router(workspaces.router)
    app.include_router(api_keys.router)
    app.include_router(byok.router)
    app.include_router(billing.router)
    app.include_router(media.router)
    app.include_router(posts.router)
    app.include_router(oauth.router)
    app.include_router(analytics.router)
    app.include_router(internal.router)

    secured_mcp_app = McpSecurityMiddleware(
        mcp_sub_app,
        settings=resolved_settings,
        transport_security=mcp_transport_security,
        session_factory_provider=lambda: app.state.session_factory,
        quota_guard_provider=lambda: app.state.quota_guard,
    )
    app.router.routes.append(
        Route("/mcp", endpoint=secured_mcp_app, methods=["GET", "POST", "DELETE"])
    )
    app.router.routes.append(
        Route("/mcp/", endpoint=secured_mcp_app, methods=["GET", "POST", "DELETE"])
    )
    return app


app = create_app()
