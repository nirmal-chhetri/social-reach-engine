"""End-to-end integration & security tests for the mounted Streamable HTTP MCP server."""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import (
    PlatformKind,
    TrendSignal,
    User,
    Workspace,
    WorkspaceApiKey,
)
from sre.main import create_app
from sre.mcp.security import (
    McpAuthContext,
    McpAuthorizationError,
    build_api_key_service,
    mcp_auth_ctx,
)
from sre.mcp.server import McpRuntime, _authorize_and_verify
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage

_MCP_ACCEPT = "application/json, text/event-stream"


def _make_settings(
    db_path: Path,
    *,
    app_env: str = "test",
    mcp_rate_limit_daily: int = 2000,
    allowed_media_hosts: list[str] | None = None,
    r2_public_base_url: str = "https://media.example.invalid",
) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env=app_env,  # type: ignore[arg-type]
        database_url=f"sqlite+aiosqlite:///{db_path}",
        token_encryption_key_id="k1",
        token_encryption_key=SecretStr(key_b64),
        auth_secret_key=SecretStr("mcp-server-test-secret-pepper-32bytes"),
        auth_require_login=True,
        frontend_url="https://studio.example.com",
        api_public_base_url="https://api.example.com",
        r2_public_base_url=r2_public_base_url,
        allowed_media_hosts=allowed_media_hosts or ["media.example.invalid"],
        mcp_rate_limit_daily=mcp_rate_limit_daily,
    )


async def _seed_workspace_and_key(
    app,
    *,
    email: str,
    ws_name: str,
    scopes: list[str] | None = None,
    add_social_account: bool = False,
) -> tuple[uuid.UUID, str, uuid.UUID]:
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    key_service = build_api_key_service(app.state.settings)
    async with app.state.session_factory() as session:
        user = User(email=email, display_name=ws_name)
        session.add(user)
        await session.flush()
        workspace = Workspace(name=ws_name, owner_user_id=user.id)
        session.add(workspace)
        await session.flush()

        if add_social_account:
            vault = TokenVault(
                active_key_id=app.state.settings.token_encryption_key_id,
                active_key_b64=app.state.settings.token_encryption_key.get_secret_value(),
            )
            vault_svc = SocialAccountVaultService(vault)
            await vault_svc.upsert_account(
                session,
                workspace_id=workspace.id,
                platform=PlatformKind.LINKEDIN,
                external_account_id=f"urn:li:person:{workspace.id.hex[:8]}",
                display_name=f"{ws_name} LinkedIn",
                account_handle=f"@{ws_name.lower().replace(' ', '')}",
                access_token="oauth_super_secret_access_token_do_not_leak",
                refresh_token="oauth_super_secret_refresh_token_do_not_leak",
                scopes=["w_member_social"],
            )

        minted = await key_service.mint_key(
            session,
            workspace_id=workspace.id,
            name=f"{ws_name} Agent Key",
            scopes=scopes,
        )
        await session.commit()
        return workspace.id, minted.raw_key, minted.summary.id


async def _mcp_rpc(
    client: AsyncClient,
    *,
    token: str,
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
    path: str = "/mcp",
    extra_headers: dict[str, str] | None = None,
) -> httpx.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": _MCP_ACCEPT,
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post(path, headers=headers, json=payload)


def _extract_tool_json(rpc_response: dict[str, Any]) -> dict[str, Any]:
    result = rpc_response["result"]
    assert result.get("isError") is not True, f"Unexpected tool error: {result}"
    if "structuredContent" in result and result["structuredContent"] is not None:
        return dict(result["structuredContent"])
    text = result["content"][0]["text"]
    return dict(json.loads(text))


@pytest.mark.asyncio
async def test_mcp_streamable_http_full_lifecycle_exact_mode_and_secrets(tmp_path: Path) -> None:
    llm_called = False

    async def fail_if_llm_called(request: httpx.Request) -> httpx.Response:
        nonlocal llm_called
        llm_called = True
        return httpx.Response(500, json={"error": "LLM should not be called in EXACT mode"})

    external_http = httpx.AsyncClient(transport=httpx.MockTransport(fail_if_llm_called))
    settings = _make_settings(tmp_path / "mcp_lifecycle.db")
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        external_http_client_override=external_http,
    )

    try:
        async with app.router.lifespan_context(app):
            ws_id, api_key, _ = await _seed_workspace_and_key(
                app,
                email="creator@test.dev",
                ws_name="Creator Studio",
                scopes=["read", "draft", "publish"],
                add_social_account=True,
            )
            async with app.state.session_factory() as session:
                session.add(
                    TrendSignal(
                        topic_cluster="ai_video",
                        platform=PlatformKind.YOUTUBE,
                        source="youtube_most_popular",
                        title_or_hook="Why 90% of AI videos fail in the first 3 seconds",
                        hook_pattern="contrarian",
                        outlier_score=2.4,
                    )
                )
                await session.commit()

            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                follow_redirects=False,
            ) as client:
                # 1. Initialize on /mcp (zero 307 redirect) AND verify /mcp/ also works
                init_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="initialize",
                    params={
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "pytest-mcp", "version": "1.0.0"},
                    },
                )
                assert init_resp.status_code == 200
                init_body = init_resp.json()
                assert init_body["result"]["serverInfo"]["name"] == "social-reach-engine"

                trailing_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    path="/mcp/",
                    method="tools/list",
                    req_id=2,
                )
                assert trailing_resp.status_code == 200
                tools = {t["name"]: t for t in trailing_resp.json()["result"]["tools"]}
                expected_tools = {
                    "list_connected_accounts",
                    "prepare_post_draft",
                    "update_post_variant",
                    "list_posts",
                    "get_post",
                    "publish_or_schedule_post",
                    "presign_media_upload",
                    "get_analytics_overview",
                    "list_trends",
                }
                assert expected_tools.issubset(tools.keys())
                assert tools["list_connected_accounts"]["annotations"]["readOnlyHint"] is True
                assert tools["publish_or_schedule_post"]["annotations"]["destructiveHint"] is True
                assert tools["publish_or_schedule_post"]["annotations"]["openWorldHint"] is True

                # 2. List connected accounts — zero secret token leakage
                acct_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={"name": "list_connected_accounts", "arguments": {}},
                    req_id=3,
                )
                assert acct_resp.status_code == 200
                assert "oauth_super_secret" not in acct_resp.text
                assert api_key not in acct_resp.text
                accts = _extract_tool_json(acct_resp.json())["accounts"]
                assert len(accts) == 1
                assert accts[0]["platform"] == "linkedin"
                assert "encrypted_access_token" not in accts[0]

                # 3. Presign media upload (valid MP4 + invalid MIME rejected)
                presign_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "presign_media_upload",
                        "arguments": {
                            "filename": "ai-short-01.mp4",
                            "mime_type": "video/mp4",
                            "byte_size": 2_500_000,
                        },
                    },
                    req_id=4,
                )
                assert presign_resp.status_code == 200
                presigned = _extract_tool_json(presign_resp.json())
                assert presigned["r2_key"].startswith(f"workspaces/{ws_id}/assets/")

                bad_mime = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "presign_media_upload",
                        "arguments": {
                            "filename": "exploit.exe",
                            "mime_type": "application/x-msdownload",
                            "byte_size": 1024,
                        },
                    },
                    req_id=5,
                )
                assert bad_mime.status_code == 200
                assert bad_mime.json()["result"]["isError"] is True

                # 4. Prepare EXACT mode post with made_with_ai=True -> byte-for-byte + zero LLM call
                verbatim_text = "Exact AI-video release notes — do not alter 1 byte! #BuildInPublic"
                prep_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "prepare_post_draft",
                        "arguments": {
                            "raw_text": verbatim_text,
                            "mode": "EXACT",
                            "target_platforms": ["x", "linkedin"],
                            "made_with_ai": True,
                        },
                    },
                    req_id=6,
                )
                assert prep_resp.status_code == 200
                post_data = _extract_tool_json(prep_resp.json())
                assert llm_called is False
                assert post_data["mode"] == "EXACT"
                assert post_data["made_with_ai"] is True
                for variant in post_data["variants"]:
                    assert variant["adapted_text"] == verbatim_text
                post_id = post_data["id"]

                # 5. update_post_variant refuses text edit in EXACT mode, allows disabling LinkedIn
                bad_edit = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "update_post_variant",
                        "arguments": {
                            "post_id": post_id,
                            "platform": "x",
                            "adapted_text": "Rewritten text",
                        },
                    },
                    req_id=7,
                )
                assert bad_edit.status_code == 200
                assert bad_edit.json()["result"]["isError"] is True

                disable_li = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "update_post_variant",
                        "arguments": {
                            "post_id": post_id,
                            "platform": "linkedin",
                            "is_enabled": False,
                        },
                    },
                    req_id=8,
                )
                assert disable_li.status_code == 200
                assert _extract_tool_json(disable_li.json())["is_enabled"] is False

                # 6. Publish gate: confirm_publish=False is rejected, True executes X Assisted Intent
                unconfirmed = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "publish_or_schedule_post",
                        "arguments": {
                            "post_id": post_id,
                            "confirm_publish": False,
                            "execute_now": True,
                        },
                    },
                    req_id=9,
                )
                assert unconfirmed.status_code == 200
                assert unconfirmed.json()["result"]["isError"] is True
                assert "CONFIRMATION_REQUIRED" in unconfirmed.text

                published_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={
                        "name": "publish_or_schedule_post",
                        "arguments": {
                            "post_id": post_id,
                            "confirm_publish": True,
                            "execute_now": True,
                        },
                    },
                    req_id=10,
                )
                assert published_resp.status_code == 200
                published_post = _extract_tool_json(published_resp.json())
                x_variant = next(v for v in published_post["variants"] if v["platform"] == "x")
                assert x_variant["publish_status"] == "ASSISTED_READY"
                assert x_variant["idempotency_key"] is not None
                assert "twitter.com/intent/tweet" in (x_variant["release_url"] or "")

                # 7. list_posts, get_post, analytics, trends, and MCP resources
                list_posts_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={"name": "list_posts", "arguments": {"limit": 5}},
                    req_id=11,
                )
                assert len(_extract_tool_json(list_posts_resp.json())["posts"]) == 1

                get_post_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={"name": "get_post", "arguments": {"post_id": post_id}},
                    req_id=12,
                )
                assert _extract_tool_json(get_post_resp.json())["id"] == post_id

                analytics_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={"name": "get_analytics_overview", "arguments": {"window_days": 30}},
                    req_id=13,
                )
                assert _extract_tool_json(analytics_resp.json())["window_days"] == 30

                trends_resp = await _mcp_rpc(
                    client,
                    token=api_key,
                    method="tools/call",
                    params={"name": "list_trends", "arguments": {"limit": 5}},
                    req_id=14,
                )
                assert len(_extract_tool_json(trends_resp.json())["trends"]) == 1

                res_list = await _mcp_rpc(client, token=api_key, method="resources/list", req_id=15)
                uris = {r["uri"] for r in res_list.json()["result"]["resources"]}
                assert uris == {
                    "sre://workspace/accounts",
                    "sre://workspace/analytics/overview",
                    "sre://workspace/trends",
                }

                for idx, uri in enumerate(sorted(uris), start=16):
                    res_read = await _mcp_rpc(
                        client,
                        token=api_key,
                        method="resources/read",
                        params={"uri": uri},
                        req_id=idx,
                    )
                    assert res_read.status_code == 200
                    assert "oauth_super_secret" not in res_read.text
                    contents = res_read.json()["result"]["contents"]
                    parsed = json.loads(contents[0]["text"])
                    assert isinstance(parsed, dict)
    finally:
        await external_http.aclose()


@pytest.mark.asyncio
async def test_mcp_auth_security_matrix_origin_host_and_production_lockdown(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "mcp_sec.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        ws_id, active_key, key_id = await _seed_workspace_and_key(
            app, email="sec@test.dev", ws_name="Sec Studio", scopes=["read", "draft"]
        )
        key_service = build_api_key_service(settings)
        async with app.state.session_factory() as session:
            exp_minted = await key_service.mint_key(
                session, workspace_id=ws_id, name="Expired", expires_in_days=1
            )
            exp_row = (
                await session.execute(
                    select(WorkspaceApiKey).where(WorkspaceApiKey.id == exp_minted.summary.id)
                )
            ).scalar_one()
            exp_row.expires_at = datetime.now(UTC) - timedelta(seconds=10)
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Missing Authorization header -> 401
            no_auth = await client.post(
                "/mcp",
                headers={"Accept": _MCP_ACCEPT},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert no_auth.status_code == 401

            # Malformed Authorization header -> 401
            bad_scheme = await client.post(
                "/mcp",
                headers={"Authorization": "Basic dXNlcjpwYXNz", "Accept": _MCP_ACCEPT},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert bad_scheme.status_code == 401

            # Forged token -> 401
            forged = await _mcp_rpc(
                client,
                token="sre_mcp_forged_invalid_token_1234567890abcdef",
                method="tools/list",
            )
            assert forged.status_code == 401

            # Expired token -> 401
            expired = await _mcp_rpc(client, token=exp_minted.raw_key, method="tools/list")
            assert expired.status_code == 401

            # Untrusted Origin header -> 403 (even with valid key or no key)
            bad_origin = await _mcp_rpc(
                client,
                token=active_key,
                method="tools/list",
                extra_headers={"Origin": "https://evil.attacker.example"},
            )
            assert bad_origin.status_code == 403

            # Untrusted Host header (DNS rebinding) -> 421
            bad_host = await _mcp_rpc(
                client,
                token=active_key,
                method="tools/list",
                extra_headers={"Host": "evil.attacker.example"},
            )
            assert bad_host.status_code == 421

            # Revoke active key -> immediate 401
            async with app.state.session_factory() as session:
                await key_service.revoke_key(session, workspace_id=ws_id, key_id=key_id)
                await session.commit()

            revoked = await _mcp_rpc(client, token=active_key, method="tools/list")
            assert revoked.status_code == 401

    # Production mode strictly rejects localhost Host/Origin while accepting configured prod origin
    prod_settings = _make_settings(tmp_path / "mcp_prod.db", app_env="production")
    prod_app = create_app(settings=prod_settings, storage_override=InMemoryR2Storage())
    async with prod_app.router.lifespan_context(prod_app):
        _, prod_key, _ = await _seed_workspace_and_key(
            prod_app, email="prod@test.dev", ws_name="Prod Studio"
        )
        async with AsyncClient(
            transport=ASGITransport(app=prod_app), base_url="https://api.example.com"
        ) as client:
            loopback_host = await _mcp_rpc(
                client,
                token=prod_key,
                method="tools/list",
                extra_headers={"Host": "localhost:8000"},
            )
            assert loopback_host.status_code == 421

            loopback_origin = await _mcp_rpc(
                client,
                token=prod_key,
                method="tools/list",
                extra_headers={"Origin": "http://localhost:3000"},
            )
            assert loopback_origin.status_code == 403

            valid_prod = await _mcp_rpc(
                client,
                token=prod_key,
                method="tools/list",
                extra_headers={"Origin": "https://studio.example.com"},
            )
            assert valid_prod.status_code == 200


@pytest.mark.asyncio
async def test_mcp_tenant_isolation_scope_gates_and_rate_limits(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "mcp_tenant.db", mcp_rate_limit_daily=20)
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        _, key_a_draft, _ = await _seed_workspace_and_key(
            app,
            email="a@test.dev",
            ws_name="Workspace A",
            scopes=["read", "draft"],
            add_social_account=True,
        )
        ws_b, key_b_full, _ = await _seed_workspace_and_key(
            app,
            email="b@test.dev",
            ws_name="Workspace B",
            scopes=["read", "draft", "publish"],
            add_social_account=True,
        )
        key_service = build_api_key_service(settings)
        async with app.state.session_factory() as session:
            read_only_b = await key_service.mint_key(
                session, workspace_id=ws_b, name="ReadOnly B", scopes=["read"]
            )
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Workspace A creates a draft
            prep_a = await _mcp_rpc(
                client,
                token=key_a_draft,
                method="tools/call",
                params={
                    "name": "prepare_post_draft",
                    "arguments": {
                        "raw_text": "Workspace A confidential launch draft",
                        "mode": "EXACT",
                        "target_platforms": ["x"],
                    },
                },
                req_id=1,
            )
            post_a_id = _extract_tool_json(prep_a.json())["id"]

            # Draft-only key CANNOT call publish_or_schedule_post
            blocked_pub = await _mcp_rpc(
                client,
                token=key_a_draft,
                method="tools/call",
                params={
                    "name": "publish_or_schedule_post",
                    "arguments": {
                        "post_id": post_a_id,
                        "confirm_publish": True,
                        "execute_now": True,
                    },
                },
                req_id=2,
            )
            assert blocked_pub.status_code == 200
            assert blocked_pub.json()["result"]["isError"] is True
            assert "FORBIDDEN_SCOPE" in blocked_pub.text

            # Read-only key CANNOT prepare drafts
            blocked_draft = await _mcp_rpc(
                client,
                token=read_only_b.raw_key,
                method="tools/call",
                params={
                    "name": "prepare_post_draft",
                    "arguments": {
                        "raw_text": "Should fail",
                        "mode": "EXACT",
                        "target_platforms": ["x"],
                    },
                },
                req_id=3,
            )
            assert blocked_draft.json()["result"]["isError"] is True
            assert "FORBIDDEN_SCOPE" in blocked_draft.text

            # Cross-tenant isolation: Workspace B CANNOT get, update, or publish Workspace A's post
            cross_get = await _mcp_rpc(
                client,
                token=key_b_full,
                method="tools/call",
                params={"name": "get_post", "arguments": {"post_id": post_a_id}},
                req_id=4,
            )
            assert cross_get.json()["result"]["isError"] is True
            assert "NOT_FOUND" in cross_get.text

            cross_update = await _mcp_rpc(
                client,
                token=key_b_full,
                method="tools/call",
                params={
                    "name": "update_post_variant",
                    "arguments": {
                        "post_id": post_a_id,
                        "platform": "x",
                        "is_enabled": False,
                    },
                },
                req_id=5,
            )
            assert cross_update.json()["result"]["isError"] is True
            assert "NOT_FOUND" in cross_update.text

            cross_pub = await _mcp_rpc(
                client,
                token=key_b_full,
                method="tools/call",
                params={
                    "name": "publish_or_schedule_post",
                    "arguments": {
                        "post_id": post_a_id,
                        "confirm_publish": True,
                        "execute_now": True,
                    },
                },
                req_id=6,
            )
            assert cross_pub.json()["result"]["isError"] is True
            assert "NOT_FOUND" in cross_pub.text

            # Workspace B lists accounts -> sees ONLY Workspace B
            b_accts = _extract_tool_json(
                (
                    await _mcp_rpc(
                        client,
                        token=key_b_full,
                        method="tools/call",
                        params={"name": "list_connected_accounts", "arguments": {}},
                        req_id=7,
                    )
                ).json()
            )["accounts"]
            assert len(b_accts) == 1
            assert b_accts[0]["display_name"] == "Workspace B LinkedIn"

    # Rate limit enforcement returns HTTP 429 cleanly without crashing
    rl_settings = _make_settings(tmp_path / "mcp_rl.db", mcp_rate_limit_daily=2)
    rl_app = create_app(settings=rl_settings, storage_override=InMemoryR2Storage())
    async with rl_app.router.lifespan_context(rl_app):
        _, rl_key, _ = await _seed_workspace_and_key(
            rl_app, email="rl@test.dev", ws_name="RateLimit Studio"
        )
        async with AsyncClient(
            transport=ASGITransport(app=rl_app), base_url="http://test"
        ) as client:
            assert (
                await _mcp_rpc(client, token=rl_key, method="tools/list", req_id=1)
            ).status_code == 200
            assert (
                await _mcp_rpc(client, token=rl_key, method="tools/list", req_id=2)
            ).status_code == 200
            third = await _mcp_rpc(client, token=rl_key, method="tools/list", req_id=3)
            assert third.status_code == 429
            assert third.json()["error"] == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_mcp_stdio_recheck_blocks_revoked_key_immediately(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "mcp_stdio.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        ws_id, raw_key, key_id = await _seed_workspace_and_key(
            app, email="stdio@test.dev", ws_name="Stdio Studio", scopes=["read"]
        )
        runtime = McpRuntime(
            settings=app.state.settings,
            session_factory=app.state.session_factory,
            storage=app.state.storage,
            social_registry=app.state.social_registry,
            external_http=app.state.external_http,
            llm_client=app.state.llm_client,
            quota_guard=app.state.quota_guard,
        )
        token = mcp_auth_ctx.set(
            McpAuthContext(
                workspace_id=ws_id,
                api_key_id=key_id,
                key_name="Stdio Key",
                scopes=frozenset({"read"}),
                raw_key_recheck=raw_key,
            )
        )
        try:
            async with app.state.session_factory() as session:
                verified = await _authorize_and_verify(runtime, session, required_scope="read")
                assert verified.workspace_id == ws_id
                await session.commit()

            # Revoke key while stdio session is open -> next call immediately rejected
            key_service = build_api_key_service(settings)
            async with app.state.session_factory() as session:
                await key_service.revoke_key(session, workspace_id=ws_id, key_id=key_id)
                await session.commit()

            async with app.state.session_factory() as session:
                with pytest.raises(McpAuthorizationError, match="revoked"):
                    await _authorize_and_verify(runtime, session, required_scope="read")
        finally:
            mcp_auth_ctx.reset(token)
