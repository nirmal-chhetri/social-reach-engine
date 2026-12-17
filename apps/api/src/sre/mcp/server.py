"""Thin, service-delegated MCP server exposing Social Reach Engine tools and resources."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.types import ToolAnnotations
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sre.adapters.llm.client import DualLLMClient
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.r2 import StorageClientProtocol, StorageNotConfiguredError
from sre.core.config import Settings
from sre.core.security import MediaUrlRejectedError, TokenVault, VaultError, validate_media_url
from sre.db.models import PlatformKind, Post, PostVariant, SocialAccount, UserMode
from sre.mcp.security import (
    McpAuthContext,
    McpAuthorizationError,
    build_api_key_service,
    require_mcp_auth,
)
from sre.services.analytics import AnalyticsService
from sre.services.api_keys import ApiKeyAuthError
from sre.services.byok import PlanQuotaService, WorkspaceByokService, WorkspaceNotFoundError
from sre.services.maintenance import QuotaExceededError, QuotaGuard
from sre.services.media import MediaService, MediaValidationError
from sre.services.optimizer import ReachOptimizer
from sre.services.posts import (
    BatchScheduleEntry,
    PostConflictError,
    PostNotFoundError,
    PostService,
    PostValidationError,
)
from sre.services.publisher import PublishOrchestrator
from sre.services.style_memory import StyleMemoryService
from sre.services.trends import TrendService
from sre.services.vault import SocialAccountVaultService

logger = logging.getLogger("sre.mcp.server")

_SERVER_INSTRUCTIONS = (
    "Social Reach Engine MCP server. All operations are strictly scoped to the workspace "
    "bound to your Bearer API key. Newly drafted posts respect user mode (EXACT mode never "
    "alters raw_text). Set made_with_ai=true for AI-generated videos/media. Live publishing "
    "or scheduling requires both the 'publish' API key scope and confirm_publish=true."
)


@dataclass(frozen=True)
class McpRuntime:
    """Live backend dependencies resolved dynamically from app.state or local CLI bootstrap."""

    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    storage: StorageClientProtocol
    social_registry: SocialAdapterRegistry
    external_http: httpx.AsyncClient
    llm_client: DualLLMClient
    quota_guard: QuotaGuard


def _tool_error(code: str, message: str) -> ToolError:
    return ToolError(json.dumps({"error": code, "message": message}))


def _resource_error(code: str, message: str) -> ResourceError:
    return ResourceError(json.dumps({"error": code, "message": message}))


def _parse_uuid(value: str, *, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(value.strip())
    except (ValueError, AttributeError) as exc:
        raise _tool_error("VALIDATION_ERROR", f"Invalid UUID for '{field_name}'") from exc


def _parse_mode(value: str) -> UserMode:
    try:
        return UserMode(value.strip().upper())
    except ValueError as exc:
        allowed = ", ".join(m.value for m in UserMode)
        raise _tool_error(
            "VALIDATION_ERROR", f"Invalid mode '{value}'. Allowed: {allowed}"
        ) from exc


def _parse_platform(value: str) -> PlatformKind:
    try:
        return PlatformKind(value.strip().lower())
    except ValueError as exc:
        allowed = ", ".join(p.value for p in PlatformKind)
        raise _tool_error(
            "VALIDATION_ERROR", f"Invalid platform '{value}'. Allowed: {allowed}"
        ) from exc


def _build_token_vault(settings: Settings) -> TokenVault:
    return TokenVault(
        active_key_id=settings.token_encryption_key_id,
        active_key_b64=settings.token_encryption_key.get_secret_value(),
        legacy_keys_b64=settings.token_encryption_legacy_keys or None,
    )


async def _resolve_workspace_llm(
    runtime: McpRuntime,
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
) -> DualLLMClient:
    vault = _build_token_vault(runtime.settings)
    byok_service = WorkspaceByokService(vault)
    keys = await byok_service.get_decrypted_keys(session, workspace_id=workspace_id)
    if keys.gemini_api_key is None and keys.groq_api_key is None:
        return runtime.llm_client
    return DualLLMClient(
        runtime.external_http,
        gemini_api_key=keys.gemini_api_key or runtime.settings.gemini_api_key.get_secret_value(),
        groq_api_key=keys.groq_api_key or runtime.settings.groq_api_key.get_secret_value(),
        gemini_chat_model=runtime.settings.gemini_chat_model,
        gemini_embed_model=runtime.settings.gemini_embed_model,
        groq_chat_model=runtime.settings.groq_chat_model,
        groq_whisper_model=runtime.settings.groq_whisper_model,
    )


def _build_post_service(runtime: McpRuntime, llm_client: DualLLMClient) -> PostService:
    trend_service = TrendService(
        runtime.external_http,
        youtube_api_key=runtime.settings.youtube_api_key.get_secret_value(),
    )
    optimizer = ReachOptimizer(
        llm_client=llm_client,
        style_memory=StyleMemoryService(),
        trend_service=trend_service,
    )
    return PostService(optimizer=optimizer)


def _format_variant(variant: PostVariant) -> dict[str, Any]:
    pending = variant.pending_data or {}
    raw_warnings = pending.get("packaging_warnings")
    packaging_warnings = [str(w) for w in raw_warnings] if isinstance(raw_warnings, list) else []
    raw_note = pending.get("delivery_note")
    delivery_note = str(raw_note) if isinstance(raw_note, str) and raw_note.strip() else None
    return {
        "id": str(variant.id),
        "platform": variant.platform.value,
        "social_account_id": str(variant.social_account_id) if variant.social_account_id else None,
        "is_enabled": variant.is_enabled,
        "adapted_text": variant.adapted_text,
        "title": variant.title,
        "seo_keywords": list(variant.seo_keywords),
        "alt_text": variant.alt_text,
        "cover_asset_id": str(variant.cover_asset_id) if variant.cover_asset_id else None,
        "thumb_offset_ms": variant.thumb_offset_ms,
        "structure_tags": dict(variant.structure_tags),
        "compatibility": dict(variant.compatibility),
        "publish_status": variant.publish_status.value,
        "idempotency_key": variant.idempotency_key,
        "scheduled_for": variant.scheduled_for.isoformat() if variant.scheduled_for else None,
        "external_post_id": variant.external_post_id,
        "release_url": variant.release_url,
        "error_code": variant.error_code,
        "error_message": variant.error_message,
        "packaging_warnings": packaging_warnings,
        "delivery_note": delivery_note,
    }


def _format_post(post: Post) -> dict[str, Any]:
    return {
        "id": str(post.id),
        "mode": post.mode.value,
        "raw_text": post.raw_text,
        "source_url": post.source_url,
        "made_with_ai": post.made_with_ai,
        "status": post.status,
        "created_at": post.created_at.isoformat(),
        "variants": [_format_variant(v) for v in post.variants],
    }


def _format_account(account: SocialAccount) -> dict[str, Any]:
    return {
        "id": str(account.id),
        "platform": account.platform.value,
        "external_account_id": account.external_account_id,
        "display_name": account.display_name,
        "account_handle": account.account_handle,
        "status": account.status,
        "token_expires_at": (
            account.token_expires_at.isoformat() if account.token_expires_at else None
        ),
    }


async def _authorize_and_verify(
    runtime: McpRuntime,
    session: AsyncSession,
    *,
    required_scope: str,
) -> McpAuthContext:
    """Enforce scope check and, for stdio sessions, re-verify key revocation/expiry."""
    auth = require_mcp_auth(required_scope)
    if auth.raw_key_recheck is not None:
        api_key_service = build_api_key_service(runtime.settings)
        try:
            refreshed = await api_key_service.authenticate_key(
                session, raw_key=auth.raw_key_recheck, touch_last_used=True
            )
        except ApiKeyAuthError as exc:
            raise McpAuthorizationError("UNAUTHORIZED", str(exc)) from exc
        if required_scope not in refreshed.scopes:
            raise McpAuthorizationError(
                "FORBIDDEN_SCOPE",
                f"API key lacks required '{required_scope}' scope",
            )
        return McpAuthContext(
            workspace_id=refreshed.workspace_id,
            api_key_id=refreshed.key_id,
            key_name=refreshed.name,
            scopes=refreshed.scopes,
            raw_key_recheck=auth.raw_key_recheck,
        )
    return auth


async def _fetch_accounts_payload(runtime: McpRuntime, *, required_scope: str) -> dict[str, Any]:
    async with runtime.session_factory() as session:
        auth = await _authorize_and_verify(runtime, session, required_scope=required_scope)
        stmt = (
            select(SocialAccount)
            .where(SocialAccount.workspace_id == auth.workspace_id)
            .order_by(SocialAccount.platform, SocialAccount.display_name)
        )
        rows = (await session.execute(stmt)).scalars().all()
        await session.commit()
        return {"accounts": [_format_account(row) for row in rows]}


async def _fetch_analytics_payload(
    runtime: McpRuntime, *, window_days: int, required_scope: str
) -> dict[str, Any]:
    async with runtime.session_factory() as session:
        auth = await _authorize_and_verify(runtime, session, required_scope=required_scope)
        vault_service = SocialAccountVaultService(_build_token_vault(runtime.settings))
        analytics = AnalyticsService(
            registry=runtime.social_registry,
            vault_service=vault_service,
            llm_client=runtime.llm_client,
            style_memory=StyleMemoryService(),
        )
        overview = await analytics.get_workspace_overview(
            session, workspace_id=auth.workspace_id, window_days=window_days
        )
        await session.commit()
        return {
            "window_days": overview.window_days,
            "platforms": [
                {
                    "platform": p.platform.value,
                    "variants_measured": p.variants_measured,
                    "total_impressions": p.total_impressions,
                    "total_views": p.total_views,
                    "total_likes": p.total_likes,
                    "total_comments": p.total_comments,
                    "total_shares_sends": p.total_shares_sends,
                    "total_saves": p.total_saves,
                    "avg_normalized_score": p.avg_normalized_score,
                }
                for p in overview.platforms
            ],
            "top_patterns": [
                {
                    "platform": pat.platform.value,
                    "hook_type": pat.hook_type,
                    "post_format": pat.post_format,
                    "sample_count": pat.sample_count,
                    "avg_normalized_score": pat.avg_normalized_score,
                }
                for pat in overview.top_patterns
            ],
        }


async def _fetch_trends_payload(
    runtime: McpRuntime, *, limit: int, required_scope: str
) -> dict[str, Any]:
    async with runtime.session_factory() as session:
        await _authorize_and_verify(runtime, session, required_scope=required_scope)
        trend_service = TrendService(
            runtime.external_http,
            youtube_api_key=runtime.settings.youtube_api_key.get_secret_value(),
        )
        signals = await trend_service.get_recent_signals(session, limit=limit)
        await session.commit()
        return {
            "trends": [
                {
                    "id": str(s.id),
                    "topic_cluster": s.topic_cluster,
                    "platform": s.platform.value,
                    "source": s.source,
                    "title_or_hook": s.title_or_hook,
                    "hook_pattern": s.hook_pattern,
                    "outlier_score": s.outlier_score,
                }
                for s in signals
            ]
        }


def build_mcp_server(*, runtime_provider: Callable[[], McpRuntime]) -> MCPServer:
    """Construct the Social Reach Engine MCPServer with scoped tools and resources."""
    mcp = MCPServer(
        name="social-reach-engine",
        title="Social Reach Engine",
        description="Distribution-first cross-platform social media management & analytics MCP server.",
        instructions=_SERVER_INSTRUCTIONS,
        version="0.1.0",
    )

    @mcp.tool(
        name="list_connected_accounts",
        description="List social accounts connected to the authenticated workspace (non-secret metadata only).",
        annotations=ToolAnnotations(
            title="List Connected Accounts",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def list_connected_accounts() -> dict[str, Any]:
        runtime = runtime_provider()
        try:
            return await _fetch_accounts_payload(runtime, required_scope="read")
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP list_connected_accounts failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to list connected accounts") from exc

    @mcp.tool(
        name="prepare_post_draft",
        description=(
            "Create a post draft with per-platform variants and compatibility checks. "
            "Supports EXACT (verbatim), OPTIMIZE (default reach/SEO), or GENERATE modes. "
            "Set made_with_ai=true for AI-generated videos or media."
        ),
        annotations=ToolAnnotations(
            title="Prepare Post Draft",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def prepare_post_draft(
        raw_text: str,
        mode: str = "OPTIMIZE",
        target_platforms: list[str] | None = None,
        target_account_ids: list[str] | None = None,
        media_asset_ids: list[str] | None = None,
        source_url: str | None = None,
        made_with_ai: bool = False,
        platform_titles: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not raw_text or not raw_text.strip():
            raise _tool_error("VALIDATION_ERROR", "raw_text must not be empty")
        if len(raw_text) > 10000:
            raise _tool_error("VALIDATION_ERROR", "raw_text exceeds 10,000 character limit")

        parsed_mode = _parse_mode(mode)
        parsed_platforms = (
            [_parse_platform(p) for p in target_platforms] if target_platforms else None
        )
        parsed_account_ids = (
            [_parse_uuid(a, field_name="target_account_ids") for a in target_account_ids]
            if target_account_ids
            else None
        )
        parsed_media_ids: list[uuid.UUID] = (
            [_parse_uuid(m, field_name="media_asset_ids") for m in media_asset_ids]
            if media_asset_ids
            else []
        )
        parsed_titles = (
            {_parse_platform(k): v for k, v in platform_titles.items()} if platform_titles else None
        )

        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="draft")

                if parsed_mode != UserMode.EXACT:
                    plan_quota = PlanQuotaService(runtime.quota_guard)
                    await plan_quota.consume_ai_prepare(
                        session, workspace_id=auth.workspace_id, amount=1
                    )

                llm_client = await _resolve_workspace_llm(
                    runtime, session, workspace_id=auth.workspace_id
                )
                post_service = _build_post_service(runtime, llm_client)
                post = await post_service.prepare_post(
                    session,
                    workspace_id=auth.workspace_id,
                    mode=parsed_mode,
                    raw_text=raw_text,
                    source_url=source_url,
                    media_asset_ids=parsed_media_ids,
                    target_platforms=parsed_platforms,
                    target_account_ids=parsed_account_ids,
                    made_with_ai=made_with_ai,
                    platform_titles=parsed_titles,
                )
                await session.commit()
                return _format_post(post)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except QuotaExceededError as exc:
            raise _tool_error("QUOTA_EXCEEDED", str(exc)) from exc
        except WorkspaceNotFoundError as exc:
            raise _tool_error("NOT_FOUND", "Workspace not found") from exc
        except PostValidationError as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except VaultError as exc:
            raise _tool_error(
                "CREDENTIAL_ERROR", "Failed to decrypt workspace AI credentials"
            ) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP prepare_post_draft failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to prepare post draft") from exc

    @mcp.tool(
        name="update_post_variant",
        description=(
            "Edit a single platform/account variant on a draft post and re-validate platform compatibility. "
            "Respects EXACT mode immutability."
        ),
        annotations=ToolAnnotations(
            title="Update Post Variant",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def update_post_variant(
        post_id: str,
        variant_id: str | None = None,
        platform: str | None = None,
        is_enabled: bool | None = None,
        adapted_text: str | None = None,
        title: str | None = None,
        seo_keywords: list[str] | None = None,
        alt_text: str | None = None,
        cover_asset_id: str | None = None,
        clear_cover: bool = False,
        thumb_offset_ms: int | None = None,
        clear_thumb_offset: bool = False,
    ) -> dict[str, Any]:
        parsed_post_id = _parse_uuid(post_id, field_name="post_id")
        parsed_variant_id = _parse_uuid(variant_id, field_name="variant_id") if variant_id else None
        parsed_cover_id = (
            _parse_uuid(cover_asset_id, field_name="cover_asset_id") if cover_asset_id else None
        )
        parsed_platform = _parse_platform(platform) if platform else None
        if parsed_variant_id is None and parsed_platform is None:
            raise _tool_error("VALIDATION_ERROR", "Either variant_id or platform must be provided")

        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="draft")
                post_service = _build_post_service(runtime, runtime.llm_client)
                variant = await post_service.update_variant(
                    session,
                    workspace_id=auth.workspace_id,
                    post_id=parsed_post_id,
                    platform=parsed_platform,
                    variant_id=parsed_variant_id,
                    is_enabled=is_enabled,
                    adapted_text=adapted_text,
                    title=title,
                    seo_keywords=seo_keywords,
                    alt_text=alt_text,
                    cover_asset_id=parsed_cover_id,
                    clear_cover=clear_cover,
                    thumb_offset_ms=thumb_offset_ms,
                    clear_thumb_offset=clear_thumb_offset,
                )
                await session.commit()
                return _format_variant(variant)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except PostValidationError as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP update_post_variant failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to update post variant") from exc

    @mcp.tool(
        name="list_posts",
        description="List recent posts and variant statuses for the authenticated workspace.",
        annotations=ToolAnnotations(
            title="List Workspace Posts",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def list_posts(limit: int = 20) -> dict[str, Any]:
        clamped_limit = max(1, min(limit, 100))
        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="read")
                post_service = _build_post_service(runtime, runtime.llm_client)
                posts = await post_service.list_posts(
                    session, workspace_id=auth.workspace_id, limit=clamped_limit
                )
                await session.commit()
                return {"posts": [_format_post(p) for p in posts]}
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP list_posts failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to list posts") from exc

    @mcp.tool(
        name="get_post",
        description="Retrieve full post details, per-platform variants, compatibility issues, and publish status.",
        annotations=ToolAnnotations(
            title="Get Post Details",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_post(post_id: str) -> dict[str, Any]:
        parsed_post_id = _parse_uuid(post_id, field_name="post_id")
        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="read")
                post_service = _build_post_service(runtime, runtime.llm_client)
                post = await post_service.get_post(
                    session, workspace_id=auth.workspace_id, post_id=parsed_post_id
                )
                await session.commit()
                return _format_post(post)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except Exception as exc:
            logger.exception("MCP get_post failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to fetch post") from exc

    @mcp.tool(
        name="publish_or_schedule_post",
        description=(
            "Schedule or immediately publish enabled variants of a post with deterministic idempotency keys. "
            "Requires BOTH the 'publish' API key scope AND explicit confirm_publish=true."
        ),
        annotations=ToolAnnotations(
            title="Publish or Schedule Post",
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def publish_or_schedule_post(
        post_id: str,
        confirm_publish: bool = False,
        execute_now: bool = False,
        scheduled_for: str | None = None,
    ) -> dict[str, Any]:
        parsed_post_id = _parse_uuid(post_id, field_name="post_id")
        parsed_schedule: datetime | None = None
        if scheduled_for is not None and scheduled_for.strip():
            try:
                parsed_schedule = datetime.fromisoformat(
                    scheduled_for.strip().replace("Z", "+00:00")
                )
            except ValueError as exc:
                raise _tool_error(
                    "VALIDATION_ERROR", "scheduled_for must be a valid ISO-8601 timestamp"
                ) from exc

        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="publish")
                if not confirm_publish:
                    raise _tool_error(
                        "CONFIRMATION_REQUIRED",
                        "Explicit confirm_publish=true is required to schedule or publish posts.",
                    )

                post_service = _build_post_service(runtime, runtime.llm_client)
                post = await post_service.schedule_post(
                    session,
                    workspace_id=auth.workspace_id,
                    post_id=parsed_post_id,
                    scheduled_for=parsed_schedule,
                )
                await session.commit()

                if execute_now:
                    vault_service = SocialAccountVaultService(_build_token_vault(runtime.settings))
                    orchestrator = PublishOrchestrator(
                        registry=runtime.social_registry,
                        vault_service=vault_service,
                        r2_public_base_url=runtime.settings.r2_public_base_url,
                        allowed_media_hosts=runtime.settings.allowed_media_hosts,
                        storage=runtime.storage,
                    )
                    for variant in post.variants:
                        if variant.is_enabled:
                            await orchestrator.execute_variant(
                                session, workspace_id=auth.workspace_id, variant_id=variant.id
                            )
                    post = await post_service.get_post(
                        session, workspace_id=auth.workspace_id, post_id=post.id
                    )
                    await session.commit()

                return _format_post(post)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except PostConflictError as exc:
            raise _tool_error("CONFLICT", str(exc)) from exc
        except PostValidationError as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP publish_or_schedule_post failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to publish or schedule post") from exc

    @mcp.tool(
        name="reschedule_post",
        description=(
            "Move a draft, scheduled, or failed post to a new future UTC ISO-8601 timestamp "
            "with deterministic idempotency key recalculation. Requires 'publish' scope and confirm_publish=true."
        ),
        annotations=ToolAnnotations(
            title="Reschedule Post",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=True,
        ),
    )
    async def reschedule_post(
        post_id: str,
        scheduled_for: str,
        confirm_publish: bool = False,
    ) -> dict[str, Any]:
        parsed_post_id = _parse_uuid(post_id, field_name="post_id")
        try:
            parsed_schedule = datetime.fromisoformat(scheduled_for.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise _tool_error(
                "VALIDATION_ERROR", "scheduled_for must be a valid ISO-8601 timestamp"
            ) from exc

        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="publish")
                if not confirm_publish:
                    raise _tool_error(
                        "CONFIRMATION_REQUIRED",
                        "Explicit confirm_publish=true is required to reschedule posts.",
                    )
                post_service = _build_post_service(runtime, runtime.llm_client)
                post = await post_service.reschedule_post(
                    session,
                    workspace_id=auth.workspace_id,
                    post_id=parsed_post_id,
                    scheduled_for=parsed_schedule,
                )
                await session.commit()
                return _format_post(post)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except PostConflictError as exc:
            raise _tool_error("CONFLICT", str(exc)) from exc
        except PostValidationError as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP reschedule_post failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to reschedule post") from exc

    @mcp.tool(
        name="unschedule_post",
        description=(
            "Cancel a scheduled post and move its SCHEDULED variants cleanly back to DRAFT "
            "(protects in-flight and already-published variants). Requires 'publish' scope."
        ),
        annotations=ToolAnnotations(
            title="Unschedule Post (Move to Draft)",
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def unschedule_post(post_id: str) -> dict[str, Any]:
        parsed_post_id = _parse_uuid(post_id, field_name="post_id")
        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="publish")
                post_service = _build_post_service(runtime, runtime.llm_client)
                post = await post_service.unschedule_post(
                    session,
                    workspace_id=auth.workspace_id,
                    post_id=parsed_post_id,
                )
                await session.commit()
                return _format_post(post)
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except PostConflictError as exc:
            raise _tool_error("CONFLICT", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP unschedule_post failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to unschedule post") from exc

    @mcp.tool(
        name="batch_schedule_posts",
        description=(
            "Atomically schedule 1..50 posts to future UTC ISO-8601 slots (all-or-nothing). "
            "Each item must be {'post_id': '<uuid>', 'scheduled_for': '<iso8601>'}. "
            "Requires 'publish' scope and confirm_publish=true."
        ),
        annotations=ToolAnnotations(
            title="Batch Schedule Posts",
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def batch_schedule_posts(
        items: list[dict[str, str]],
        confirm_publish: bool = False,
    ) -> dict[str, Any]:
        if not items or len(items) > 50:
            raise _tool_error("VALIDATION_ERROR", "items must contain between 1 and 50 entries")

        parsed_entries: list[BatchScheduleEntry] = []
        for idx, item in enumerate(items):
            raw_post_id = item.get("post_id", "")
            raw_scheduled = item.get("scheduled_for", "")
            pid = _parse_uuid(raw_post_id, field_name=f"items[{idx}].post_id")
            try:
                sched = datetime.fromisoformat(raw_scheduled.strip().replace("Z", "+00:00"))
            except (ValueError, AttributeError) as exc:
                raise _tool_error(
                    "VALIDATION_ERROR",
                    f"items[{idx}].scheduled_for must be a valid ISO-8601 timestamp",
                ) from exc
            parsed_entries.append(BatchScheduleEntry(post_id=pid, scheduled_for=sched))

        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="publish")
                if not confirm_publish:
                    raise _tool_error(
                        "CONFIRMATION_REQUIRED",
                        "Explicit confirm_publish=true is required to batch schedule posts.",
                    )
                post_service = _build_post_service(runtime, runtime.llm_client)
                posts = await post_service.batch_schedule_posts(
                    session,
                    workspace_id=auth.workspace_id,
                    entries=parsed_entries,
                )
                await session.commit()
                return {"posts": [_format_post(p) for p in posts]}
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except PostNotFoundError as exc:
            raise _tool_error("NOT_FOUND", str(exc)) from exc
        except PostConflictError as exc:
            raise _tool_error("CONFLICT", str(exc)) from exc
        except PostValidationError as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP batch_schedule_posts failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to batch schedule posts") from exc

    @mcp.tool(
        name="presign_media_upload",
        description=(
            "Issue a short-lived presigned upload URL for an image or video asset "
            "(strict MIME, byte size, and SSRF host validation)."
        ),
        annotations=ToolAnnotations(
            title="Presign Media Upload",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def presign_media_upload(
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> dict[str, Any]:
        runtime = runtime_provider()
        try:
            async with runtime.session_factory() as session:
                auth = await _authorize_and_verify(runtime, session, required_scope="draft")
                media_service = MediaService(
                    storage=runtime.storage,
                    max_upload_bytes=runtime.settings.max_upload_bytes,
                )
                result = await media_service.initiate_presigned_upload(
                    session,
                    workspace_id=auth.workspace_id,
                    filename=filename,
                    mime_type=mime_type,
                    byte_size=byte_size,
                )
                if runtime.settings.storage_backend != "local":
                    public_url = (
                        f"{runtime.settings.r2_public_base_url.rstrip('/')}/{result.r2_key}"
                    )
                    validate_media_url(
                        public_url,
                        allowed_hosts=runtime.settings.allowed_media_hosts,
                    )
                await session.commit()
                return {
                    "asset_id": str(result.asset_id),
                    "r2_key": result.r2_key,
                    "upload_url": result.upload_url,
                    "expires_in_sec": result.expires_in_sec,
                }
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except (MediaValidationError, MediaUrlRejectedError) as exc:
            raise _tool_error("VALIDATION_ERROR", str(exc)) from exc
        except StorageNotConfiguredError as exc:
            raise _tool_error("STORAGE_UNAVAILABLE", str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("MCP presign_media_upload failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to presign media upload") from exc

    @mcp.tool(
        name="get_analytics_overview",
        description="Get closed-loop workspace reach overview, normalized scores, and top winning content structures.",
        annotations=ToolAnnotations(
            title="Get Analytics Overview",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_analytics_overview(window_days: int = 30) -> dict[str, Any]:
        clamped_days = max(1, min(window_days, 365))
        runtime = runtime_provider()
        try:
            return await _fetch_analytics_payload(
                runtime, window_days=clamped_days, required_scope="read"
            )
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP get_analytics_overview failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to load analytics overview") from exc

    @mcp.tool(
        name="list_trends",
        description="List recent persisted trend hooks and outlier signals for reach optimization.",
        annotations=ToolAnnotations(
            title="List Trend Signals",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def list_trends(limit: int = 10) -> dict[str, Any]:
        clamped_limit = max(1, min(limit, 25))
        runtime = runtime_provider()
        try:
            return await _fetch_trends_payload(runtime, limit=clamped_limit, required_scope="read")
        except McpAuthorizationError as exc:
            raise _tool_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP list_trends failed")
            raise _tool_error("INTERNAL_ERROR", "Failed to load trend signals") from exc

    @mcp.resource(
        "sre://workspace/accounts",
        name="workspace_accounts",
        title="Connected Social Accounts",
        description="Connected social channels in the authenticated workspace (non-secret metadata).",
        mime_type="application/json",
    )
    async def resource_workspace_accounts() -> str:
        runtime = runtime_provider()
        try:
            payload = await _fetch_accounts_payload(runtime, required_scope="read")
            return json.dumps(payload, indent=2)
        except McpAuthorizationError as exc:
            raise _resource_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP resource sre://workspace/accounts failed")
            raise _resource_error("INTERNAL_ERROR", "Failed to read workspace accounts") from exc

    @mcp.resource(
        "sre://workspace/analytics/overview",
        name="workspace_analytics_overview",
        title="Workspace Analytics Overview",
        description="30-day closed-loop reach metrics and winning hook/format patterns.",
        mime_type="application/json",
    )
    async def resource_workspace_analytics() -> str:
        runtime = runtime_provider()
        try:
            payload = await _fetch_analytics_payload(runtime, window_days=30, required_scope="read")
            return json.dumps(payload, indent=2)
        except McpAuthorizationError as exc:
            raise _resource_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP resource sre://workspace/analytics/overview failed")
            raise _resource_error("INTERNAL_ERROR", "Failed to read analytics overview") from exc

    @mcp.resource(
        "sre://workspace/trends",
        name="workspace_trends",
        title="Recent Trend Signals",
        description="Recent trend hooks and outlier signals persisted for reach optimization.",
        mime_type="application/json",
    )
    async def resource_workspace_trends() -> str:
        runtime = runtime_provider()
        try:
            payload = await _fetch_trends_payload(runtime, limit=10, required_scope="read")
            return json.dumps(payload, indent=2)
        except McpAuthorizationError as exc:
            raise _resource_error(exc.code, exc.message) from exc
        except Exception as exc:
            logger.exception("MCP resource sre://workspace/trends failed")
            raise _resource_error("INTERNAL_ERROR", "Failed to read trend signals") from exc

    return mcp
