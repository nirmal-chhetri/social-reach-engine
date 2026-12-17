"""Defense-in-depth ASGI security middleware, tenant ContextVars, and Host/Origin checks for MCP."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import ASGIApp, Receive, Scope, Send

from sre.core.config import Settings
from sre.core.logging import workspace_id_ctx
from sre.core.security import SessionTokenError, resolve_auth_secret
from sre.services.api_keys import ApiKeyAuthError, WorkspaceApiKeyService
from sre.services.maintenance import QuotaExceededError, QuotaGuard

logger = logging.getLogger("sre.mcp.security")


class McpAuthorizationError(Exception):
    """Raised when an MCP tool/resource call lacks valid authentication or required scope."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class McpAuthContext:
    """Verified tenant identity and granted scopes for the active MCP invocation."""

    workspace_id: uuid.UUID
    api_key_id: uuid.UUID
    key_name: str
    scopes: frozenset[str]
    raw_key_recheck: str | None = None


mcp_auth_ctx: contextvars.ContextVar[McpAuthContext | None] = contextvars.ContextVar(
    "mcp_auth_ctx", default=None
)


def require_mcp_auth(required_scope: str) -> McpAuthContext:
    """Enforce server-side tenant binding and scope authorization for every MCP call."""
    ctx = mcp_auth_ctx.get()
    if ctx is None:
        raise McpAuthorizationError("UNAUTHORIZED", "MCP request is not authenticated")
    if required_scope not in ctx.scopes:
        raise McpAuthorizationError(
            "FORBIDDEN_SCOPE",
            f"API key lacks required '{required_scope}' scope",
        )
    return ctx


def build_api_key_service(settings: Settings) -> WorkspaceApiKeyService:
    """Construct WorkspaceApiKeyService with server HMAC pepper matching REST auth."""
    strict_auth = settings.auth_require_login or settings.app_env == "production"
    pepper = resolve_auth_secret(
        settings.auth_secret_key.get_secret_value(),
        fallback_seed=settings.token_encryption_key.get_secret_value(),
        require_explicit=strict_auth,
    )
    return WorkspaceApiKeyService(pepper=pepper)


def _extract_host_entries(url_value: str) -> list[str]:
    parsed = urlparse(url_value.strip())
    if not parsed.netloc:
        return []
    netloc = parsed.netloc.lower()
    entries = [netloc]
    if parsed.hostname and parsed.port is None:
        entries.append(f"{parsed.hostname.lower()}:*")
    return entries


def _extract_origin_entry(url_value: str) -> str | None:
    parsed = urlparse(url_value.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def build_transport_security_settings(settings: Settings) -> TransportSecuritySettings:
    """Build strict Host and Origin allowlists preventing DNS rebinding and CSRF probes."""
    allowed_hosts: list[str] = []
    allowed_origins: list[str] = []

    for url_value in (settings.api_public_base_url, settings.frontend_url):
        allowed_hosts.extend(_extract_host_entries(url_value))
        origin = _extract_origin_entry(url_value)
        if origin:
            allowed_origins.append(origin)

    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
    if render_host:
        allowed_hosts.append(render_host)
        allowed_origins.append(f"https://{render_host}")

    for custom_host in settings.mcp_allowed_hosts:
        cleaned = custom_host.strip().lower()
        if cleaned:
            allowed_hosts.append(cleaned)

    for custom_origin in settings.mcp_allowed_origins:
        cleaned = custom_origin.strip().rstrip("/").lower()
        if cleaned:
            allowed_origins.append(cleaned)

    if settings.app_env != "production":
        allowed_hosts.extend(
            [
                "127.0.0.1",
                "127.0.0.1:*",
                "localhost",
                "localhost:*",
                "[::1]",
                "[::1]:*",
            ]
        )
        allowed_origins.extend(
            [
                "http://127.0.0.1",
                "http://127.0.0.1:*",
                "http://localhost",
                "http://localhost:*",
                "http://[::1]",
                "http://[::1]:*",
            ]
        )

    if settings.app_env == "test":
        allowed_hosts.extend(["test", "test:*", "testserver", "testserver:*"])
        allowed_origins.extend(["http://test", "http://test:*", "http://testserver"])

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(dict.fromkeys(allowed_hosts)),
        allowed_origins=list(dict.fromkeys(allowed_origins)),
    )


def _matches_allowlist(value: str, allowlist: list[str]) -> bool:
    normalized = value.strip().lower()
    for allowed in allowlist:
        allowed_norm = allowed.strip().lower()
        if normalized == allowed_norm:
            return True
        if allowed_norm.endswith(":*"):
            base = allowed_norm[:-2]
            if normalized.startswith(base + ":"):
                return True
    return False


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    error: str,
    detail: str,
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = json.dumps({"error": error, "detail": detail}).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"cache-control", b"no-store"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _get_header(scope: Scope, target_name: bytes) -> str | None:
    headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
    for raw_name, raw_value in headers:
        if raw_name.lower() == target_name:
            return raw_value.decode("latin-1").strip()
    return None


class McpSecurityMiddleware:
    """ASGI security gate wrapping the mounted Streamable HTTP MCP sub-application.

    Enforces (in order, before touching MCP handlers):
    1. Origin allowlist validation (403 on untrusted browser origins).
    2. Host allowlist validation (421 on DNS rebinding / untrusted hosts).
    3. Bearer workspace API key verification (401 on missing/invalid/revoked/expired).
    4. Per-workspace QuotaGuard rate limiting (429 on runaway agent loops).
    5. Tenant ContextVar binding (`mcp_auth_ctx` + `workspace_id_ctx`).
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        transport_security: TransportSecuritySettings,
        session_factory_provider: Callable[[], async_sessionmaker[AsyncSession]],
        quota_guard_provider: Callable[[], QuotaGuard],
    ) -> None:
        self._app = app
        self._settings = settings
        self._transport_security = transport_security
        self._session_factory_provider = session_factory_provider
        self._quota_guard_provider = quota_guard_provider

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        # Normalize trailing slash so both /mcp and /mcp/ hit the Streamable HTTP route cleanly.
        if scope.get("path") == "/mcp/":
            scope = dict(scope)
            scope["path"] = "/mcp"

        # 1. Origin validation before any DB lookup (prevents cross-origin CSRF/rebinding probes)
        origin = _get_header(scope, b"origin")
        if origin and not _matches_allowlist(origin, self._transport_security.allowed_origins):
            logger.warning(
                "Rejected untrusted MCP Origin header", extra={"extra_fields": {"origin": origin}}
            )
            await _send_json_error(
                send,
                status_code=403,
                error="untrusted_origin",
                detail="Origin header is not allowed for MCP endpoint",
            )
            return

        # 2. Host validation (DNS rebinding protection)
        host = _get_header(scope, b"host")
        if not host or not _matches_allowlist(host, self._transport_security.allowed_hosts):
            logger.warning(
                "Rejected untrusted MCP Host header", extra={"extra_fields": {"host": host}}
            )
            await _send_json_error(
                send,
                status_code=421,
                error="invalid_host",
                detail="Host header is not allowed for MCP endpoint",
            )
            return

        # 3. Bearer API key extraction and constant-time HMAC verification
        auth_header = _get_header(scope, b"authorization")
        if not auth_header:
            await _send_json_error(
                send,
                status_code=401,
                error="unauthorized",
                detail="Bearer API key is required",
                extra_headers=[(b"www-authenticate", b'Bearer realm="sre-mcp"')],
            )
            return

        scheme, _, raw_token = auth_header.partition(" ")
        if scheme.lower() != "bearer" or not raw_token.strip():
            await _send_json_error(
                send,
                status_code=401,
                error="unauthorized",
                detail="Invalid Authorization header format",
                extra_headers=[(b"www-authenticate", b'Bearer realm="sre-mcp"')],
            )
            return

        try:
            api_key_service = build_api_key_service(self._settings)
        except SessionTokenError:
            await _send_json_error(
                send,
                status_code=500,
                error="server_misconfigured",
                detail="Authentication secret is not configured",
            )
            return

        session_factory = self._session_factory_provider()
        try:
            async with session_factory() as session:
                authenticated = await api_key_service.authenticate_key(
                    session, raw_key=raw_token.strip(), touch_last_used=True
                )
                await session.commit()
        except ApiKeyAuthError as exc:
            await _send_json_error(
                send,
                status_code=401,
                error="unauthorized",
                detail=str(exc),
                extra_headers=[(b"www-authenticate", b'Bearer realm="sre-mcp"')],
            )
            return
        except Exception:
            logger.exception("Unexpected error during MCP API key authentication")
            await _send_json_error(
                send,
                status_code=500,
                error="auth_error",
                detail="Authentication failed",
            )
            return

        # 4. Per-workspace rate limiting via QuotaGuard
        quota_guard = self._quota_guard_provider()
        try:
            await quota_guard.consume(
                bucket=f"ws:{authenticated.workspace_id}:mcp_requests",
                amount=1,
                limit=self._settings.mcp_rate_limit_daily,
            )
        except QuotaExceededError as exc:
            await _send_json_error(
                send,
                status_code=429,
                error="rate_limit_exceeded",
                detail=str(exc),
            )
            return

        # 5. Bind authenticated tenant context for downstream MCP tools/resources
        auth_ctx = McpAuthContext(
            workspace_id=authenticated.workspace_id,
            api_key_id=authenticated.key_id,
            key_name=authenticated.name,
            scopes=authenticated.scopes,
        )
        auth_token = mcp_auth_ctx.set(auth_ctx)
        ws_token = workspace_id_ctx.set(str(authenticated.workspace_id))
        try:
            await self._app(scope, receive, send)
        finally:
            mcp_auth_ctx.reset(auth_token)
            workspace_id_ctx.reset(ws_token)


def sanitize_mcp_exception(exc: Exception) -> dict[str, Any]:
    """Convert internal exceptions into safe structured error dictionaries."""
    if isinstance(exc, McpAuthorizationError):
        return {"error": exc.code, "message": exc.message}
    return {"error": "internal_error", "message": "Operation failed"}
