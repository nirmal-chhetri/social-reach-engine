"""Integration tests for Meta multi-page / multi-IG OAuth discovery and secure selection."""

from __future__ import annotations

import base64
import os
import time
import uuid
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import PlatformKind
from sre.main import create_app
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage


class _FakeAsyncRedis:
    """Minimal async Redis double for testing encrypted pending OAuth selection storage."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.ttls: dict[str, int] = {}

    async def set(self, key: str, value: str | bytes, *, ex: int | None = None) -> bool:
        self.store[key] = value.encode("utf-8") if isinstance(value, str) else value
        if ex is not None:
            self.ttls[key] = ex
        return True

    async def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def aclose(self) -> None:
        return None


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        frontend_url="http://localhost:3000",
        meta_app_id="meta-app-multi",
        meta_app_secret="meta-secret-multi",
        linkedin_client_id="li-cid-multi",
        linkedin_client_secret="li-csec-multi",
    )


def _assert_no_secret_leakage(body_text: str, secrets_list: list[str]) -> None:
    for secret in secrets_list:
        assert secret not in body_text
    assert "access_token" not in body_text
    assert "refresh_token" not in body_text


@pytest.mark.asyncio
async def test_meta_multipage_facebook_discovery_pagination_selection_and_replay(
    tmp_path: Path,
) -> None:
    secret_tokens = [
        "short-meta-user-tok",
        "long-meta-user-tok-60d",
        "fb-page-secret-tok-1",
        "fb-page-secret-tok-2",
        "fb-page-secret-tok-3",
    ]
    ssrf_attempted = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ssrf_attempted
        if request.url.host != "graph.facebook.com":
            ssrf_attempted = True
            return httpx.Response(500)
        if request.url.path == "/v25.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "long-meta-user-tok-60d", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "short-meta-user-tok"})
        if request.url.path == "/v25.0/me/accounts":
            after = request.url.params.get("after")
            if after is None:
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "fb-page-101",
                                "name": "Alpha Studio Page",
                                "access_token": "fb-page-secret-tok-1",
                            },
                            {
                                "id": "fb-page-102",
                                "name": "Beta Brand Page",
                                "access_token": "fb-page-secret-tok-2",
                            },
                        ],
                        "paging": {
                            "cursors": {"before": "cur-0", "after": "cur-page-2"},
                            "next": "https://graph.facebook.com/v25.0/me/accounts?after=cur-page-2",
                        },
                    },
                )
            if after == "cur-page-2":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "fb-page-103",
                                "name": "Gamma Labs Page",
                                "access_token": "fb-page-secret-tok-3",
                            }
                        ],
                        # Untrusted paging.next without cursor must NOT be followed
                        "paging": {
                            "next": "https://evil.example/v25.0/me/accounts?leak=1",
                        },
                    },
                )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _make_settings(tmp_path / "fb_multipage.db")
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            headers = {"X-Workspace-Id": ws_id}

            start_res = await client.get("/v1/oauth/facebook/start", headers=headers)
            assert start_res.status_code == 200
            state = start_res.json()["state"]

            disc_res = await client.get(
                f"/v1/oauth/facebook/callback?code=fb-code-1&state={state}&multi_select=true",
                headers=headers,
            )
            assert disc_res.status_code == 200
            assert ssrf_attempted is False
            _assert_no_secret_leakage(disc_res.text, secret_tokens)

            disc_data = disc_res.json()
            assert disc_data["status"] == "selection_required"
            assert disc_data["platform"] == "facebook"
            assert disc_data["expires_in_seconds"] == 600
            selection_token = disc_data["selection_token"]
            assert len(selection_token) >= 32
            assert [c["external_account_id"] for c in disc_data["candidates"]] == [
                "fb-page-101",
                "fb-page-102",
                "fb-page-103",
            ]

            # Server-side pending store must hold AES-256-GCM ciphertext, never plaintext tokens
            pending_entry = app.state.oauth_state_store._pending[selection_token][1]
            for secret in secret_tokens:
                assert secret.encode("utf-8") not in pending_entry.encrypted_payload

            # GET candidates returns only safe public metadata and is non-destructive
            cand_res = await client.get(
                f"/v1/oauth/meta/candidates/{selection_token}",
                headers=headers,
            )
            assert cand_res.status_code == 200
            _assert_no_secret_leakage(cand_res.text, secret_tokens)
            cand_list = cand_res.json()
            assert len(cand_list) == 3
            assert set(cand_list[0].keys()) == {
                "external_account_id",
                "display_name",
                "account_handle",
                "platform",
            }

            # Unknown ID rejected 400 WITHOUT consuming the valid pending selection
            bad_id_res = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={
                    "selection_token": selection_token,
                    "external_account_ids": ["fb-page-does-not-exist"],
                },
            )
            assert bad_id_res.status_code == 400

            # Empty list rejected 422
            empty_res = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={"selection_token": selection_token, "external_account_ids": []},
            )
            assert empty_res.status_code == 422

            # Select 2 Facebook Pages (with duplicate deduplication) into the same workspace
            sel_res = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={
                    "selection_token": selection_token,
                    "external_account_ids": ["fb-page-101", "fb-page-103", "fb-page-101"],
                },
            )
            assert sel_res.status_code == 200
            _assert_no_secret_leakage(sel_res.text, secret_tokens)
            connected = sel_res.json()
            assert len(connected) == 2
            assert [a["external_account_id"] for a in connected] == ["fb-page-101", "fb-page-103"]
            assert [a["display_name"] for a in connected] == [
                "Alpha Studio Page",
                "Gamma Labs Page",
            ]
            assert all(a["platform"] == "facebook" for a in connected)
            assert all(a["token_expires_at"] is None for a in connected)

            # Token replay must fail (400 on select, 404 on candidates lookup)
            replay_select = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={
                    "selection_token": selection_token,
                    "external_account_ids": ["fb-page-102"],
                },
            )
            assert replay_select.status_code == 400
            replay_get = await client.get(
                f"/v1/oauth/meta/candidates/{selection_token}",
                headers=headers,
            )
            assert replay_get.status_code == 404

            # Verify both accounts exist in workspace and have distinct encrypted page tokens
            listed = (await client.get("/v1/workspaces/accounts", headers=headers)).json()
            assert sorted(a["external_account_id"] for a in listed) == [
                "fb-page-101",
                "fb-page-103",
            ]

            vault = SocialAccountVaultService(
                TokenVault(
                    active_key_id=settings.token_encryption_key_id,
                    active_key_b64=settings.token_encryption_key.get_secret_value(),
                )
            )
            async with app.state.session_factory() as session:
                creds_1 = await vault.get_decrypted_credentials(
                    session,
                    workspace_id=uuid.UUID(ws_id),
                    account_id=uuid.UUID(connected[0]["account_id"]),
                )
                creds_3 = await vault.get_decrypted_credentials(
                    session,
                    workspace_id=uuid.UUID(ws_id),
                    account_id=uuid.UUID(connected[1]["account_id"]),
                )
                assert creds_1 is not None
                assert creds_3 is not None
                assert creds_1.access_token == "fb-page-secret-tok-1"
                assert creds_1.refresh_token == "long-meta-user-tok-60d"
                assert creds_3.access_token == "fb-page-secret-tok-3"
                assert creds_3.refresh_token == "long-meta-user-tok-60d"


@pytest.mark.asyncio
async def test_meta_multi_instagram_discovery_and_select_two_accounts_same_workspace(
    tmp_path: Path,
) -> None:
    secret_tokens = ["ig-short-tok", "ig-long-user-tok-60d", "page-tok-a", "page-tok-b"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "ig-long-user-tok-60d", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "ig-short-tok"})
        if request.url.path == "/v25.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "fb-p-1",
                            "name": "Page With IG 1",
                            "access_token": "page-tok-a",
                            "instagram_business_account": {
                                "id": "ig-biz-1",
                                "username": "studio_main",
                                "name": "Studio Main IG",
                            },
                        },
                        {
                            "id": "fb-p-2",
                            "name": "Page Without IG",
                            "access_token": "page-tok-unlinked",
                        },
                        {
                            "id": "fb-p-3",
                            "name": "Page With IG 2",
                            "access_token": "page-tok-b",
                            "instagram_business_account": {
                                "id": "ig-biz-2",
                                "username": "studio_labs",
                                "name": "Studio Labs IG",
                            },
                        },
                    ]
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = _make_settings(tmp_path / "ig_multi.db")
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            headers = {"X-Workspace-Id": ws_id}

            # Non-Meta platform rejected on /v1/oauth/meta/discover
            bad_plat = await client.get(
                "/v1/oauth/meta/discover?platform=linkedin&code=c&state=s",
                headers=headers,
            )
            assert bad_plat.status_code == 400

            start_res = await client.get("/v1/oauth/instagram/start", headers=headers)
            assert start_res.status_code == 200
            state = start_res.json()["state"]

            disc_res = await client.get(
                f"/v1/oauth/meta/discover?platform=instagram&code=ig-c1&state={state}",
                headers=headers,
            )
            assert disc_res.status_code == 200
            _assert_no_secret_leakage(disc_res.text, secret_tokens)
            disc = disc_res.json()
            assert disc["platform"] == "instagram"
            assert [c["external_account_id"] for c in disc["candidates"]] == [
                "ig-biz-1",
                "ig-biz-2",
            ]
            assert [c["account_handle"] for c in disc["candidates"]] == [
                "studio_main",
                "studio_labs",
            ]

            sel_res = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={
                    "selection_token": disc["selection_token"],
                    "external_account_ids": ["ig-biz-1", "ig-biz-2"],
                },
            )
            assert sel_res.status_code == 200
            _assert_no_secret_leakage(sel_res.text, secret_tokens)
            connected = sel_res.json()
            assert len(connected) == 2
            assert all(a["platform"] == "instagram" for a in connected)
            assert all(a["token_expires_at"] is not None for a in connected)
            assert [a["account_handle"] for a in connected] == ["studio_main", "studio_labs"]

            listed = (await client.get("/v1/workspaces/accounts", headers=headers)).json()
            assert len(listed) == 2
            assert {a["external_account_id"] for a in listed} == {"ig-biz-1", "ig-biz-2"}


@pytest.mark.asyncio
async def test_meta_selection_token_cross_workspace_isolation_and_redis_encryption(
    tmp_path: Path,
) -> None:
    fake_redis = _FakeAsyncRedis()
    secret_tokens = ["short-tok-iso", "long-tok-iso", "page-tok-iso-1", "page-tok-iso-2"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "long-tok-iso", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "short-tok-iso"})
        if request.url.path == "/v25.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "fb-iso-1",
                            "name": "Tenant One Page A",
                            "access_token": "page-tok-iso-1",
                        },
                        {
                            "id": "fb-iso-2",
                            "name": "Tenant One Page B",
                            "access_token": "page-tok-iso-2",
                        },
                    ]
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        settings=_make_settings(tmp_path / "iso.db"),
        storage_override=InMemoryR2Storage(),
        redis_override=fake_redis,
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws1 = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            ws2 = (
                await client.post("/v1/workspaces/bootstrap", json={"email": "ws2@agency.dev"})
            ).json()["workspace_id"]
            h1 = {"X-Workspace-Id": ws1}
            h2 = {"X-Workspace-Id": ws2}

            state = (await client.get("/v1/oauth/facebook/start", headers=h1)).json()["state"]
            disc = (
                await client.get(
                    f"/v1/oauth/facebook/callback?code=c-iso&state={state}&multi_select=true",
                    headers=h1,
                )
            ).json()
            token = disc["selection_token"]

            # Verify Redis stores encrypted blob with 600s TTL and ZERO plaintext tokens
            redis_key = f"oauth_meta_pending:{token}"
            assert redis_key in fake_redis.store
            assert fake_redis.ttls[redis_key] == 600
            raw_redis_val = fake_redis.store[redis_key].decode("utf-8")
            for secret in secret_tokens:
                assert secret not in raw_redis_val

            # Workspace 2 cannot read candidates or steal/consume Workspace 1's token
            ws2_get = await client.get(f"/v1/oauth/meta/candidates/{token}", headers=h2)
            assert ws2_get.status_code == 404
            _assert_no_secret_leakage(ws2_get.text, secret_tokens)

            ws2_select = await client.post(
                "/v1/oauth/meta/select",
                headers=h2,
                json={"selection_token": token, "external_account_ids": ["fb-iso-1"]},
            )
            assert ws2_select.status_code == 400
            _assert_no_secret_leakage(ws2_select.text, secret_tokens)

            # Workspace 1's token must remain intact after Workspace 2's rejected probes
            ws1_get = await client.get(f"/v1/oauth/meta/candidates/{token}", headers=h1)
            assert ws1_get.status_code == 200
            assert len(ws1_get.json()) == 2

            ws1_select = await client.post(
                "/v1/oauth/meta/select",
                headers=h1,
                json={"selection_token": token, "external_account_ids": ["fb-iso-1", "fb-iso-2"]},
            )
            assert ws1_select.status_code == 200
            assert len(ws1_select.json()) == 2
            assert redis_key not in fake_redis.store

            # Workspace 2 still has zero connected accounts
            ws2_accounts = (await client.get("/v1/workspaces/accounts", headers=h2)).json()
            assert ws2_accounts == []

            # Replay against Redis fails cleanly
            ws1_replay = await client.post(
                "/v1/oauth/meta/select",
                headers=h1,
                json={"selection_token": token, "external_account_ids": ["fb-iso-1"]},
            )
            assert ws1_replay.status_code == 400


@pytest.mark.asyncio
async def test_meta_selection_token_expiry_and_default_single_page_backward_compat(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "long-compat-tok", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "short-compat-tok"})
        if request.url.path == "/v25.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "fb-compat-1",
                            "name": "Primary Page",
                            "access_token": "page-compat-tok",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        settings=_make_settings(tmp_path / "expiry.db"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            headers = {"X-Workspace-Id": ws_id}

            # 1) Default callback (multi_select omitted -> False) immediately upserts SocialAccount
            st_single = (await client.get("/v1/oauth/facebook/start", headers=headers)).json()[
                "state"
            ]
            cb_single = await client.get(
                f"/v1/oauth/facebook/callback?code=c-single&state={st_single}",
                headers=headers,
            )
            assert cb_single.status_code == 200
            single_body = cb_single.json()
            assert single_body["platform"] == PlatformKind.FACEBOOK.value
            assert single_body["external_account_id"] == "fb-compat-1"
            assert "account_id" in single_body
            assert "selection_token" not in single_body

            # 2) Expired pending selection token is rejected cleanly on GET and POST
            st_exp = (await client.get("/v1/oauth/facebook/start", headers=headers)).json()["state"]
            disc = (
                await client.get(
                    f"/v1/oauth/facebook/callback?code=c-exp&state={st_exp}&multi_select=true",
                    headers=headers,
                )
            ).json()
            token = disc["selection_token"]

            # Simulate TTL expiration (> 10 min)
            _, rec = app.state.oauth_state_store._pending[token]
            app.state.oauth_state_store._pending[token] = (time.monotonic() - 1.0, rec)

            exp_get = await client.get(f"/v1/oauth/meta/candidates/{token}", headers=headers)
            assert exp_get.status_code == 404

            exp_post = await client.post(
                "/v1/oauth/meta/select",
                headers=headers,
                json={"selection_token": token, "external_account_ids": ["fb-compat-1"]},
            )
            assert exp_post.status_code == 400
