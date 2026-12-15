"""Integration tests for BYOK encrypted key vault, tenant isolation, and plan-tier quotas."""

from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from sre.core.config import Settings
from sre.core.logging import JsonFormatter
from sre.core.security import TokenVault, VaultError, create_session_token, resolve_auth_secret
from sre.db.base import Base
from sre.db.models import PlatformKind, SocialAccount, User, Workspace
from sre.main import create_app
from sre.services.byok import (
    BYOK_GEMINI_AAD_SCOPE,
    BYOK_GROQ_AAD_SCOPE,
    PLAN_TIER_LIMITS,
    PlanQuotaService,
    WorkspaceByokService,
    get_plan_limits,
)
from sre.services.maintenance import QuotaExceededError, QuotaGuard
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage


class _InMemoryRedisQuotaDouble:
    """Minimal async Redis double implementing incrby/expire for QuotaGuard tests."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.expiries: dict[str, int] = {}

    async def incrby(self, key: str, amount: int) -> int:
        self.counts[key] = self.counts.get(key, 0) + amount
        return self.counts[key]

    async def expire(self, key: str, ttl_seconds: int) -> bool:
        self.expiries[key] = ttl_seconds
        return True


def _make_settings(
    db_path: Path,
    *,
    auth_require_login: bool = False,
    gemini_api_key: str = "",
) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=SecretStr(key_b64),
        auth_secret_key=SecretStr("unit-test-session-secret-0123456789abcdef"),
        auth_require_login=auth_require_login,
        gemini_api_key=SecretStr(gemini_api_key),
    )


def _build_vault(settings: Settings) -> TokenVault:
    return TokenVault(
        active_key_id=settings.token_encryption_key_id,
        active_key_b64=settings.token_encryption_key.get_secret_value(),
    )


class _CapturingJsonLogHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@pytest.mark.asyncio
async def test_byok_http_lifecycle_zero_plaintext_leakage_and_partial_updates(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path / "byok_lifecycle.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())
    log_handler = _CapturingJsonLogHandler()
    byok_logger = logging.getLogger("sre.services.byok")
    byok_logger.addHandler(log_handler)

    gemini_secret = "AIzaSy-test-tenant-gemini-secret-987654321"
    groq_secret = "gsk_test_tenant_groq_secret_123456789"

    try:
        async with app.router.lifespan_context(app):
            async with app.state.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            async with app.state.session_factory() as session:
                user = User(email="byok-owner@example.com", display_name="BYOK Owner")
                session.add(user)
                await session.flush()
                ws = Workspace(name="BYOK Studio", owner_user_id=user.id, plan_tier="free")
                session.add(ws)
                await session.commit()
                ws_id = ws.id

            headers = {"X-Workspace-Id": str(ws_id)}
            vault = _build_vault(settings)
            byok_service = WorkspaceByokService(vault)

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 1. Initial GET shows unconfigured keys and free tier
                res = await client.get("/v1/workspaces/byok", headers=headers)
                assert res.status_code == 200
                assert res.headers.get("cache-control") == "no-store"
                assert res.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": False,
                    "has_groq_key": False,
                }

                # 2. Save Gemini key only (Groq omitted -> remains unset)
                put_gemini = await client.put(
                    "/v1/workspaces/byok",
                    headers=headers,
                    json={"gemini_api_key": f"  {gemini_secret}  "},
                )
                assert put_gemini.status_code == 200
                assert put_gemini.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": True,
                    "has_groq_key": False,
                }
                assert gemini_secret not in put_gemini.text

                # Verify encrypted ciphertext in DB contains zero plaintext
                async with app.state.session_factory() as session:
                    row = (
                        await session.execute(select(Workspace).where(Workspace.id == ws_id))
                    ).scalar_one()
                    assert row.encrypted_gemini_key is not None
                    assert row.encrypted_gemini_key.startswith(b"v1:k1:")
                    assert gemini_secret.encode("utf-8") not in row.encrypted_gemini_key
                    assert row.encrypted_groq_key is None

                    decrypted = await byok_service.get_decrypted_keys(session, workspace_id=ws_id)
                    assert decrypted.gemini_api_key == gemini_secret
                    assert decrypted.groq_api_key is None
                    assert gemini_secret not in repr(decrypted)
                    assert gemini_secret not in str(decrypted)

                # 3. Save Groq key while omitting Gemini (None leaves Gemini unchanged)
                put_groq = await client.put(
                    "/v1/workspaces/byok",
                    headers=headers,
                    json={"gemini_api_key": None, "groq_api_key": groq_secret},
                )
                assert put_groq.status_code == 200
                assert put_groq.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": True,
                    "has_groq_key": True,
                }
                assert groq_secret not in put_groq.text
                assert gemini_secret not in put_groq.text

                async with app.state.session_factory() as session:
                    row = (
                        await session.execute(select(Workspace).where(Workspace.id == ws_id))
                    ).scalar_one()
                    assert row.encrypted_groq_key is not None
                    assert groq_secret.encode("utf-8") not in row.encrypted_groq_key
                    decrypted = await byok_service.get_decrypted_keys(session, workspace_id=ws_id)
                    assert decrypted.gemini_api_key == gemini_secret
                    assert decrypted.groq_api_key == groq_secret

                # 4. Blank string clears Gemini cleanly; omitted Groq stays intact
                clear_gemini = await client.put(
                    "/v1/workspaces/byok",
                    headers=headers,
                    json={"gemini_api_key": "   "},
                )
                assert clear_gemini.status_code == 200
                assert clear_gemini.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": False,
                    "has_groq_key": True,
                }
                async with app.state.session_factory() as session:
                    row = (
                        await session.execute(select(Workspace).where(Workspace.id == ws_id))
                    ).scalar_one()
                    assert row.encrypted_gemini_key is None
                    assert row.encrypted_groq_key is not None
                    decrypted = await byok_service.get_decrypted_keys(session, workspace_id=ws_id)
                    assert decrypted.gemini_api_key is None
                    assert decrypted.groq_api_key == groq_secret

                # 5. Control characters rejected with 422 and never echoed back
                invalid_key = "bad-secret\nheader-injection"
                bad_put = await client.put(
                    "/v1/workspaces/byok",
                    headers=headers,
                    json={"gemini_api_key": invalid_key},
                )
                assert bad_put.status_code == 422
                assert invalid_key not in bad_put.text

                # 6. DELETE purges both keys cleanly
                del_res = await client.delete("/v1/workspaces/byok", headers=headers)
                assert del_res.status_code == 200
                assert del_res.headers.get("cache-control") == "no-store"
                assert del_res.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": False,
                    "has_groq_key": False,
                }
                async with app.state.session_factory() as session:
                    row = (
                        await session.execute(select(Workspace).where(Workspace.id == ws_id))
                    ).scalar_one()
                    assert row.encrypted_gemini_key is None
                    assert row.encrypted_groq_key is None

                final_get = await client.get("/v1/workspaces/byok", headers=headers)
                assert final_get.status_code == 200
                assert final_get.json() == {
                    "plan_tier": "free",
                    "has_gemini_key": False,
                    "has_groq_key": False,
                }
    finally:
        byok_logger.removeHandler(log_handler)

    # Zero plaintext leakage in structured logs
    all_logs = "\n".join(log_handler.lines)
    assert gemini_secret not in all_logs
    assert groq_secret not in all_logs


@pytest.mark.asyncio
async def test_byok_cross_tenant_isolation_and_aad_binding(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "byok_isolation.db", auth_require_login=True)
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())
    auth_secret = resolve_auth_secret(
        settings.auth_secret_key.get_secret_value(),
        fallback_seed=settings.token_encryption_key.get_secret_value(),
        require_explicit=True,
    )

    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with app.state.session_factory() as session:
            user_a = User(email="tenant-a@example.com", display_name="Tenant A")
            user_b = User(email="tenant-b@example.com", display_name="Tenant B")
            session.add_all([user_a, user_b])
            await session.flush()
            ws_a = Workspace(name="Workspace A", owner_user_id=user_a.id, plan_tier="pro")
            ws_b = Workspace(name="Workspace B", owner_user_id=user_b.id, plan_tier="free")
            session.add_all([ws_a, ws_b])
            await session.commit()
            ws_a_id, ws_b_id = ws_a.id, ws_b.id
            token_a = create_session_token(
                user_id=user_a.id, workspace_id=ws_a_id, email=user_a.email, secret=auth_secret
            )
            token_b = create_session_token(
                user_id=user_b.id, workspace_id=ws_b_id, email=user_b.email, secret=auth_secret
            )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Unauthenticated request rejected
            assert (await client.get("/v1/workspaces/byok")).status_code == 401

            # Tenant A configures keys
            save_a = await client.put(
                "/v1/workspaces/byok",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"gemini_api_key": "tenant-a-gemini-key", "groq_api_key": "tenant-a-groq-key"},
            )
            assert save_a.status_code == 200
            assert save_a.json() == {
                "plan_tier": "pro",
                "has_gemini_key": True,
                "has_groq_key": True,
            }

            # Tenant B sees only its own unconfigured state
            get_b = await client.get(
                "/v1/workspaces/byok",
                headers={"Authorization": f"Bearer {token_b}"},
            )
            assert get_b.status_code == 200
            assert get_b.json() == {
                "plan_tier": "free",
                "has_gemini_key": False,
                "has_groq_key": False,
            }

            # Tenant B cannot read, overwrite, or delete Tenant A's workspace keys
            cross_headers = {
                "Authorization": f"Bearer {token_b}",
                "X-Workspace-Id": str(ws_a_id),
            }
            assert (
                await client.get("/v1/workspaces/byok", headers=cross_headers)
            ).status_code == 403
            assert (
                await client.put(
                    "/v1/workspaces/byok",
                    headers=cross_headers,
                    json={"gemini_api_key": "hijacked"},
                )
            ).status_code == 403
            assert (
                await client.delete("/v1/workspaces/byok", headers=cross_headers)
            ).status_code == 403

        # Verify cryptographic AAD binding prevents cross-tenant and cross-provider blob swapping
        vault = _build_vault(settings)
        byok_service = WorkspaceByokService(vault)

        async with app.state.session_factory() as session:
            row_a = (
                await session.execute(select(Workspace).where(Workspace.id == ws_a_id))
            ).scalar_one()
            row_b = (
                await session.execute(select(Workspace).where(Workspace.id == ws_b_id))
            ).scalar_one()
            assert row_a.encrypted_gemini_key is not None
            assert row_a.encrypted_groq_key is not None

            # Direct TokenVault check verifies exact AAD format workspace_id:byok_gemini / :byok_groq
            assert (
                vault.decrypt(
                    row_a.encrypted_gemini_key,
                    workspace_id=str(ws_a_id),
                    platform=BYOK_GEMINI_AAD_SCOPE,
                )
                == "tenant-a-gemini-key"
            )
            assert (
                vault.decrypt(
                    row_a.encrypted_groq_key,
                    workspace_id=str(ws_a_id),
                    platform=BYOK_GROQ_AAD_SCOPE,
                )
                == "tenant-a-groq-key"
            )

            # Copy Tenant A's encrypted Gemini blob into Tenant B's row -> decryption MUST fail
            row_b.encrypted_gemini_key = row_a.encrypted_gemini_key
            await session.flush()
            with pytest.raises(VaultError, match="authentication tag mismatch"):
                await byok_service.get_decrypted_keys(session, workspace_id=ws_b_id)

            # Copy Tenant A's encrypted Gemini blob into Tenant A's Groq column -> MUST fail
            row_a.encrypted_groq_key = row_a.encrypted_gemini_key
            await session.flush()
            with pytest.raises(VaultError, match="authentication tag mismatch"):
                await byok_service.get_decrypted_keys(session, workspace_id=ws_a_id)


@pytest.mark.asyncio
async def test_workspace_llm_client_uses_byok_key_when_configured(tmp_path: Path) -> None:
    captured_keys: list[str] = []

    def llm_handler(request: httpx.Request) -> httpx.Response:
        if "generativelanguage.googleapis.com" in request.url.host:
            if request.url.path.endswith(":embedContent"):
                return httpx.Response(200, json={"embedding": {"values": [0.1] * 768}})
            if request.url.path.endswith(":generateContent"):
                captured_keys.append(request.headers.get("x-goog-api-key", ""))
                variant_json = json.dumps(
                    {
                        "adapted_text": "Optimized launch post using workspace credentials.",
                        "title": "Launch Post",
                        "seo_keywords": ["launch", "ai"],
                        "alt_text": None,
                    }
                )
                return httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": variant_json}]}}]},
                )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(llm_handler))
    settings = _make_settings(
        tmp_path / "byok_llm_routing.db",
        gemini_api_key="server-shared-gemini-key",
    )
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        external_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with app.state.session_factory() as session:
            user = User(email="router@example.com", display_name="Router")
            session.add(user)
            await session.flush()
            ws_a = Workspace(name="WS A", owner_user_id=user.id)
            ws_b = Workspace(name="WS B", owner_user_id=user.id)
            session.add_all([ws_a, ws_b])
            await session.commit()
            ws_a_id, ws_b_id = ws_a.id, ws_b.id

        prepare_body = {
            "mode": "OPTIMIZE",
            "raw_text": "Shipping our multi-tenant BYOK vault today.",
            "target_platforms": ["linkedin"],
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Without BYOK, WS A uses server-shared key
            res1 = await client.post(
                "/v1/posts/prepare",
                headers={"X-Workspace-Id": str(ws_a_id)},
                json=prepare_body,
            )
            assert res1.status_code == 201
            assert captured_keys[-1] == "server-shared-gemini-key"

            # 2. Configure BYOK Gemini key on WS A -> WS A uses tenant key
            put_res = await client.put(
                "/v1/workspaces/byok",
                headers={"X-Workspace-Id": str(ws_a_id)},
                json={"gemini_api_key": "ws-a-byok-gemini-key"},
            )
            assert put_res.status_code == 200

            res2 = await client.post(
                "/v1/posts/prepare",
                headers={"X-Workspace-Id": str(ws_a_id)},
                json=prepare_body,
            )
            assert res2.status_code == 201
            assert captured_keys[-1] == "ws-a-byok-gemini-key"

            # 3. WS B (unconfigured) still uses server-shared key
            res3 = await client.post(
                "/v1/posts/prepare",
                headers={"X-Workspace-Id": str(ws_b_id)},
                json=prepare_body,
            )
            assert res3.status_code == 201
            assert captured_keys[-1] == "server-shared-gemini-key"


@pytest.mark.asyncio
async def test_plan_quota_service_enforces_tier_ceilings_and_byok_bypass(tmp_path: Path) -> None:
    # Verify tier table and fail-closed unknown tier behavior
    assert PLAN_TIER_LIMITS["free"].max_connected_accounts == 3
    assert PLAN_TIER_LIMITS["free"].daily_ai_prepares == 20
    assert PLAN_TIER_LIMITS["pro"].max_connected_accounts == 25
    assert PLAN_TIER_LIMITS["pro"].daily_ai_prepares == 500
    assert PLAN_TIER_LIMITS["agency"].max_connected_accounts == 100
    assert PLAN_TIER_LIMITS["agency"].daily_ai_prepares == 5000
    assert get_plan_limits("unknown-tier") == PLAN_TIER_LIMITS["free"]
    assert get_plan_limits("PRO") == PLAN_TIER_LIMITS["pro"]

    settings = _make_settings(tmp_path / "plan_quotas.db")
    redis_double = _InMemoryRedisQuotaDouble()
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        redis_override=redis_double,
    )

    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        vault = _build_vault(settings)
        byok_service = WorkspaceByokService(vault)
        account_vault = SocialAccountVaultService(vault)
        quota_service = PlanQuotaService(app.state.quota_guard)

        async with app.state.session_factory() as session:
            user = User(email="quotas@example.com", display_name="Quotas")
            session.add(user)
            await session.flush()
            ws_a = Workspace(name="Free WS", owner_user_id=user.id, plan_tier="free")
            ws_b = Workspace(name="Peer Free WS", owner_user_id=user.id, plan_tier="free")
            session.add_all([ws_a, ws_b])
            await session.flush()

            # --- Connected account limits ---
            for idx in range(3):
                await quota_service.enforce_account_limit(session, workspace_id=ws_a.id)
                await account_vault.upsert_account(
                    session,
                    workspace_id=ws_a.id,
                    platform=PlatformKind.LINKEDIN,
                    external_account_id=f"li-ext-{idx}",
                    display_name=f"LinkedIn {idx}",
                    account_handle=f"li_{idx}",
                    access_token=f"tok-{idx}",
                )

            # 4th active account on free tier is rejected
            with pytest.raises(QuotaExceededError, match="at most 3 connected accounts"):
                await quota_service.enforce_account_limit(session, workspace_id=ws_a.id)

            # Revoked accounts do not consume active connected account slots
            revoked = SocialAccount(
                id=uuid.uuid4(),
                workspace_id=ws_a.id,
                platform=PlatformKind.FACEBOOK,
                external_account_id="fb-revoked",
                display_name="Revoked Page",
                encrypted_access_token=vault.encrypt(
                    "revoked-tok", workspace_id=str(ws_a.id), platform="facebook"
                ),
                status="revoked",
            )
            session.add(revoked)
            await session.flush()
            status_at_cap = await quota_service.enforce_account_limit(
                session, workspace_id=ws_a.id, additional=0
            )
            assert status_at_cap.connected_accounts == 3
            assert status_at_cap.remaining_slots == 0

            # Upgrade to pro (25 accounts): 22 slots remaining, +23 fails
            ws_a.plan_tier = "pro"
            await session.flush()
            pro_status = await quota_service.enforce_account_limit(
                session, workspace_id=ws_a.id, additional=22
            )
            assert pro_status.max_connected_accounts == 25
            assert pro_status.remaining_slots == 22
            with pytest.raises(QuotaExceededError, match="at most 25 connected accounts"):
                await quota_service.enforce_account_limit(
                    session, workspace_id=ws_a.id, additional=23
                )

            # Upgrade to agency (100 accounts): 97 slots remaining, +98 fails
            ws_a.plan_tier = "agency"
            await session.flush()
            agency_status = await quota_service.enforce_account_limit(
                session, workspace_id=ws_a.id, additional=97
            )
            assert agency_status.max_connected_accounts == 100
            assert agency_status.remaining_slots == 97
            with pytest.raises(QuotaExceededError, match="at most 100 connected accounts"):
                await quota_service.enforce_account_limit(
                    session, workspace_id=ws_a.id, additional=98
                )

            # --- Daily AI prepare limits + BYOK bypass + tenant isolation ---
            ws_a.plan_tier = "free"
            await session.flush()

            # Free tier: 20 prepares succeed, 21st fails
            for step in range(1, 21):
                decision = await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)
                assert decision.tier == "free"
                assert decision.limit == 20
                assert decision.used == step
                assert decision.remaining == 20 - step
                assert decision.bypassed_via_byok is False

            with pytest.raises(QuotaExceededError):
                await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)

            # Peer workspace B has its own isolated daily bucket
            peer_decision = await quota_service.consume_ai_prepare(session, workspace_id=ws_b.id)
            assert peer_decision.used == 1
            assert peer_decision.remaining == 19

            # Configuring BYOK on exhausted free workspace bypasses daily AI ceiling
            await byok_service.update_keys(
                session, workspace_id=ws_a.id, groq_api_key="gsk_free_bypass_key"
            )
            bypass = await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)
            assert bypass.bypassed_via_byok is True
            assert bypass.remaining is None

            # Purging BYOK re-engages the daily ceiling immediately
            await byok_service.delete_keys(session, workspace_id=ws_a.id)
            with pytest.raises(QuotaExceededError):
                await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)

            # Upgrading to pro raises daily ceiling from 20 to 500 (preserving today's 20 used)
            ws_a.plan_tier = "pro"
            await session.flush()
            pro_batch = await quota_service.consume_ai_prepare(
                session, workspace_id=ws_a.id, amount=480
            )
            assert pro_batch.used == 500
            assert pro_batch.remaining == 0
            with pytest.raises(QuotaExceededError):
                await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)

            # Upgrading to agency raises daily ceiling from 500 to 5000
            ws_a.plan_tier = "agency"
            await session.flush()
            agency_batch = await quota_service.consume_ai_prepare(
                session, workspace_id=ws_a.id, amount=4500
            )
            assert agency_batch.used == 5000
            assert agency_batch.remaining == 0
            with pytest.raises(QuotaExceededError):
                await quota_service.consume_ai_prepare(session, workspace_id=ws_a.id)

            # Also verify local in-memory QuotaGuard fallback works identically
            local_quota = PlanQuotaService(QuotaGuard(redis_client=None))
            ws_b.plan_tier = "free"
            await session.flush()
            local_ok = await local_quota.consume_ai_prepare(
                session, workspace_id=ws_b.id, amount=20
            )
            assert local_ok.used == 20
            with pytest.raises(QuotaExceededError):
                await local_quota.consume_ai_prepare(session, workspace_id=ws_b.id)
