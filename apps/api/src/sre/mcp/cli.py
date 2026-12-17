"""Local stdio MCP entrypoint for Claude Desktop, Cursor, and local agent clients.

Usage:
    SRE_MCP_API_KEY="sre_mcp_..." uv run python -m sre.mcp.cli
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

import httpx
import redis.asyncio as redis_async

from sre.adapters.llm.client import DualLLMClient
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.local import LocalDiskStorageClient
from sre.adapters.storage.r2 import R2StorageClient, StorageClientProtocol
from sre.core.config import Settings, get_settings
from sre.core.logging import JsonFormatter, workspace_id_ctx
from sre.core.security import resolve_auth_secret
from sre.db.base import Base
from sre.db.session import create_engine_and_sessionmaker
from sre.mcp.security import McpAuthContext, build_api_key_service, mcp_auth_ctx
from sre.mcp.server import McpRuntime, build_mcp_server
from sre.services.api_keys import ApiKeyAuthError
from sre.services.maintenance import QuotaGuard


def _configure_stderr_logging(level: str) -> None:
    """Route structured logs strictly to stderr so stdout remains clean JSON-RPC for stdio MCP."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def _build_storage(settings: Settings) -> StorageClientProtocol:
    if settings.storage_backend == "local":
        if settings.app_env == "production":
            raise RuntimeError("STORAGE_BACKEND=local is forbidden in production")
        signing_secret = resolve_auth_secret(
            settings.auth_secret_key.get_secret_value(),
            fallback_seed=settings.token_encryption_key.get_secret_value(),
            require_explicit=False,
        )
        return LocalDiskStorageClient(
            base_dir=settings.local_storage_dir,
            api_public_base_url=settings.api_public_base_url,
            signing_secret=signing_secret,
            presign_expiry_seconds=settings.presign_expiry_seconds,
        )
    return R2StorageClient(
        account_id=settings.r2_account_id,
        access_key_id=settings.r2_access_key_id,
        secret_access_key=settings.r2_secret_access_key.get_secret_value(),
        bucket_name=settings.r2_bucket_name,
        public_base_url=settings.r2_public_base_url,
        allowed_media_hosts=settings.allowed_media_hosts,
        presign_expiry_seconds=settings.presign_expiry_seconds,
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
    )


async def run_stdio_server(
    *,
    raw_api_key: str | None = None,
    settings: Settings | None = None,
) -> None:
    """Authenticate via SRE_MCP_API_KEY and serve Social Reach Engine tools over stdio."""
    resolved_settings = settings or get_settings()
    _configure_stderr_logging(resolved_settings.log_level)

    token = (
        raw_api_key if raw_api_key is not None else os.environ.get("SRE_MCP_API_KEY", "")
    ).strip()
    if not token:
        raise SystemExit("SRE_MCP_API_KEY environment variable is required for stdio MCP mode.")

    engine, session_factory = create_engine_and_sessionmaker(resolved_settings.database_url)
    owned_redis: redis_async.Redis | None = None
    if resolved_settings.redis_url:
        owned_redis = redis_async.from_url(
            resolved_settings.redis_url,
            socket_connect_timeout=resolved_settings.readiness_timeout_seconds,
            socket_timeout=resolved_settings.readiness_timeout_seconds,
        )

    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=5.0, read=15.0, write=30.0, pool=5.0)
    )
    try:
        if (
            resolved_settings.database_url.startswith("sqlite")
            and resolved_settings.app_env == "development"
        ):
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        api_key_service = build_api_key_service(resolved_settings)
        async with session_factory() as session:
            try:
                authenticated = await api_key_service.authenticate_key(
                    session, raw_key=token, touch_last_used=True
                )
                await session.commit()
            except ApiKeyAuthError as exc:
                raise SystemExit(f"MCP authentication failed: {exc}") from exc

        runtime = McpRuntime(
            settings=resolved_settings,
            session_factory=session_factory,
            storage=_build_storage(resolved_settings),
            social_registry=SocialAdapterRegistry.build_default(
                http_client,
                allowed_media_hosts=resolved_settings.allowed_media_hosts,
                settings=resolved_settings,
            ),
            external_http=http_client,
            llm_client=DualLLMClient(
                http_client,
                gemini_api_key=resolved_settings.gemini_api_key.get_secret_value(),
                groq_api_key=resolved_settings.groq_api_key.get_secret_value(),
                gemini_chat_model=resolved_settings.gemini_chat_model,
                gemini_embed_model=resolved_settings.gemini_embed_model,
                groq_chat_model=resolved_settings.groq_chat_model,
                groq_whisper_model=resolved_settings.groq_whisper_model,
            ),
            quota_guard=QuotaGuard(owned_redis),
        )

        auth_ctx = McpAuthContext(
            workspace_id=authenticated.workspace_id,
            api_key_id=authenticated.key_id,
            key_name=authenticated.name,
            scopes=authenticated.scopes,
            raw_key_recheck=token,
        )
        auth_token = mcp_auth_ctx.set(auth_ctx)
        ws_token = workspace_id_ctx.set(str(authenticated.workspace_id))
        try:
            mcp_server = build_mcp_server(runtime_provider=lambda: runtime)
            await mcp_server.run_stdio_async()
        finally:
            mcp_auth_ctx.reset(auth_token)
            workspace_id_ctx.reset(ws_token)
    finally:
        await http_client.aclose()
        if owned_redis is not None:
            await owned_redis.aclose()
        await engine.dispose()


def main() -> None:
    """CLI entrypoint for `python -m sre.mcp.cli`."""
    asyncio.run(run_stdio_server())


if __name__ == "__main__":
    main()
