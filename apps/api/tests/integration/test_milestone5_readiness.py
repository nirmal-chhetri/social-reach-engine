"""Milestone 5 production-readiness tests: Meta Pages/IG OAuth, crons, JWT auth, and queue."""

from __future__ import annotations

import base64
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from sre.adapters.storage.r2 import R2StorageClient
from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import PlatformKind, PostVariant, PublishStatus
from sre.main import create_app
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage


def _make_settings(
    db_path: Path,
    *,
    auth_require_login: bool = False,
    auth_passcode: str = "",
    cron_secret: str | None = None,
    app_env: str = "test",
) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    resolved_cron = cron_secret if cron_secret is not None else "cron-secret-test"
    return Settings(
        app_env=app_env,  # type: ignore[arg-type]
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        frontend_url="http://localhost:3000",
        meta_app_id="meta-app-123",
        meta_app_secret="meta-secret-xyz",
        linkedin_client_id="li-cid-123",
        linkedin_client_secret="li-csec-xyz",
        google_client_id="yt-cid-123",
        google_client_secret="yt-csec-xyz",
        cron_secret=resolved_cron,
        auth_secret_key="jwt-hmac-secret-test-key" if auth_require_login else "",
        auth_require_login=auth_require_login,
        auth_passcode=auth_passcode,
    )


@pytest.mark.asyncio
async def test_meta_oauth_resolves_page_and_ig_business_ids_and_disconnect(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/oauth/access_token":
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "long-user-tok", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "short-user-tok"})
        if request.url.path == "/v25.0/me/accounts":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "fb-page-999",
                            "name": "Engineering Brand Page",
                            "access_token": "page-access-tok-abc",
                            "instagram_business_account": {
                                "id": "ig-biz-777",
                                "username": "eng_brand",
                                "name": "Eng Brand IG",
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        settings=_make_settings(tmp_path / "meta.db"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Verify adapter registry wired real OAuth credentials from settings
        registry = app.state.social_registry
        assert registry.get(PlatformKind.INSTAGRAM)._app_id == "meta-app-123"
        assert registry.get(PlatformKind.LINKEDIN)._client_id == "li-cid-123"
        assert registry.get(PlatformKind.YOUTUBE)._client_id == "yt-cid-123"

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws1 = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            ws2 = (
                await client.post("/v1/workspaces/bootstrap", json={"email": "other@local.dev"})
            ).json()["workspace_id"]
            h1 = {"X-Workspace-Id": ws1}

            fb_start = (await client.get("/v1/oauth/facebook/start", headers=h1)).json()
            fb_cb = await client.get(
                f"/v1/oauth/facebook/callback?code=c1&state={fb_start['state']}", headers=h1
            )
            assert fb_cb.status_code == 200
            assert fb_cb.json()["external_account_id"] == "fb-page-999"
            assert fb_cb.json()["display_name"] == "Engineering Brand Page"
            assert fb_cb.json()["token_expires_at"] is None

            ig_start = (await client.get("/v1/oauth/instagram/start", headers=h1)).json()
            ig_cb = await client.get(
                f"/v1/oauth/instagram/callback?code=c2&state={ig_start['state']}", headers=h1
            )
            assert ig_cb.status_code == 200
            assert ig_cb.json()["external_account_id"] == "ig-biz-777"
            assert ig_cb.json()["account_handle"] == "eng_brand"

            ig_account_id = ig_cb.json()["account_id"]
            # Cross-tenant disconnect must fail 404
            forbidden_del = await client.delete(
                f"/v1/workspaces/accounts/{ig_account_id}",
                headers={"X-Workspace-Id": ws2},
            )
            assert forbidden_del.status_code == 404

            ok_del = await client.delete(
                f"/v1/workspaces/accounts/{ig_account_id}",
                headers=h1,
            )
            assert ok_del.status_code == 204
            remaining = (await client.get("/v1/workspaces/accounts", headers=h1)).json()
            assert [r["platform"] for r in remaining] == ["facebook"]


@pytest.mark.asyncio
async def test_scheduled_dispatch_cron_and_metrics_sync_job(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/fb-page-1/feed":
            return httpx.Response(200, json={"id": "fb-post-555"})
        if request.url.path == "/v25.0/fb-post-555/insights":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "post_impressions_unique", "values": [{"value": 1200}]},
                        {
                            "name": "post_reactions_by_type_total",
                            "values": [{"value": {"like": 42, "love": 8}}],
                        },
                    ]
                },
            )
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        settings=_make_settings(tmp_path / "workers.db", cron_secret="ops-cron-42"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        settings: Settings = app.state.settings
        vault = TokenVault(
            active_key_id=settings.token_encryption_key_id,
            active_key_b64=settings.token_encryption_key.get_secret_value(),
        )
        vault_svc = SocialAccountVaultService(vault)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            h = {"X-Workspace-Id": ws_id}

            async with app.state.session_factory() as session:
                await vault_svc.upsert_account(
                    session,
                    workspace_id=uuid.UUID(ws_id),
                    platform=PlatformKind.FACEBOOK,
                    external_account_id="fb-page-1",
                    display_name="Ops Page",
                    account_handle=None,
                    access_token="page-tok",
                )
                await session.commit()

            # Create past-due scheduled post & future-scheduled post
            due_post = (
                await client.post(
                    "/v1/posts/prepare",
                    headers=h,
                    json={
                        "mode": "EXACT",
                        "raw_text": "Due scheduled post",
                        "target_platforms": ["facebook"],
                    },
                )
            ).json()
            future_post = (
                await client.post(
                    "/v1/posts/prepare",
                    headers=h,
                    json={
                        "mode": "EXACT",
                        "raw_text": "Future scheduled post",
                        "target_platforms": ["facebook"],
                    },
                )
            ).json()

            past_iso = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
            future_iso = (datetime.now(UTC) + timedelta(hours=4)).isoformat()
            await client.post(
                f"/v1/posts/{due_post['id']}/publish",
                headers=h,
                json={"scheduled_for": past_iso, "execute_now": False},
            )
            await client.post(
                f"/v1/posts/{future_post['id']}/publish",
                headers=h,
                json={"scheduled_for": future_iso, "execute_now": False},
            )

            # Wrong cron secret blocked 401
            bad_cron = await client.post(
                "/v1/internal/cron/dispatch-scheduled",
                headers={"X-Cron-Secret": "wrong"},
            )
            assert bad_cron.status_code == 401

            # Dispatch executes only due post
            dispatch_res = await client.post(
                "/v1/internal/cron/dispatch-scheduled",
                headers={"X-Cron-Secret": "ops-cron-42"},
            )
            assert dispatch_res.status_code == 200
            assert dispatch_res.json()["published"] == 1
            assert dispatch_res.json()["scanned"] == 1

            # Backdate published_at past T+24h to verify closed-loop sync cron
            due_variant_id = due_post["variants"][0]["id"]
            async with app.state.session_factory() as session:
                await session.execute(
                    update(PostVariant)
                    .where(PostVariant.id == uuid.UUID(due_variant_id))
                    .values(published_at=datetime.now(UTC) - timedelta(hours=25))
                )
                await session.commit()

            sync_res = await client.post(
                "/v1/internal/cron/sync-metrics",
                headers={"X-Cron-Secret": "ops-cron-42"},
            )
            assert sync_res.status_code == 200
            assert sync_res.json()["synced"] == 1

            # Running sync again skips duplicate T+24h fetch
            sync_again = await client.post("/v1/analytics/sync", headers=h)
            assert sync_again.status_code == 200
            assert sync_again.json()["synced"] == 0

            # Verify metric recorded and listed in GET /v1/posts
            queue_list = (await client.get("/v1/posts", headers=h)).json()
            assert len(queue_list) == 2
            statuses = {item["id"]: item["variants"][0]["publish_status"] for item in queue_list}
            assert statuses[due_post["id"]] == "PUBLISHED"
            assert statuses[future_post["id"]] == "SCHEDULED"


@pytest.mark.asyncio
async def test_strict_jwt_auth_and_retry_safety_guards(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(
            tmp_path / "strict_auth.db",
            auth_require_login=True,
            auth_passcode="studio-pass-99",
        ),
        storage_override=InMemoryR2Storage(),
    )

    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Unauthenticated bootstrap fails closed 401
            unauth = await client.post("/v1/workspaces/bootstrap")
            assert unauth.status_code == 401

            # Wrong passcode rejected
            bad_login = await client.post(
                "/v1/workspaces/session",
                json={"email": "a@example.com", "passcode": "bad"},
            )
            assert bad_login.status_code == 401

            # Two users authenticate independently
            s1 = (
                await client.post(
                    "/v1/workspaces/session",
                    json={"email": "alice@example.com", "passcode": "studio-pass-99"},
                )
            ).json()
            s2 = (
                await client.post(
                    "/v1/workspaces/session",
                    json={"email": "bob@example.com", "passcode": "studio-pass-99"},
                )
            ).json()

            tok1 = s1["access_token"]
            ws2_id = s2["workspace_id"]
            assert tok1 and s1["auth_required"] is True

            # Alice cannot access Bob's workspace even with explicit X-Workspace-Id header
            forged = await client.get(
                "/v1/posts",
                headers={"Authorization": f"Bearer {tok1}", "X-Workspace-Id": ws2_id},
            )
            assert forged.status_code == 403

            # Prepare post cleanly using Bearer token only (no X-Workspace-Id needed)
            prep = await client.post(
                "/v1/posts/prepare",
                headers={"Authorization": f"Bearer {tok1}"},
                json={
                    "mode": "EXACT",
                    "raw_text": "Retry test",
                    "target_platforms": ["linkedin", "x"],
                },
            )
            assert prep.status_code == 201
            variants = {v["platform"]: v for v in prep.json()["variants"]}

            # Simulate LinkedIn UNKNOWN_OUTCOME and failed state in DB
            async with app.state.session_factory() as session:
                await session.execute(
                    update(PostVariant)
                    .where(PostVariant.id == uuid.UUID(variants["linkedin"]["id"]))
                    .values(publish_status=PublishStatus.UNKNOWN_OUTCOME)
                )
                await session.execute(
                    update(PostVariant)
                    .where(PostVariant.id == uuid.UUID(variants["x"]["id"]))
                    .values(publish_status=PublishStatus.FAILED, error_code="TEMP_FAIL")
                )
                await session.commit()

            # UNKNOWN_OUTCOME blocks automatic retry with 409 Conflict
            blocked_retry = await client.post(
                f"/v1/posts/variants/{variants['linkedin']['id']}/retry",
                headers={"Authorization": f"Bearer {tok1}"},
            )
            assert blocked_retry.status_code == 409

            # Failed X variant retries cleanly to ASSISTED_READY
            ok_retry = await client.post(
                f"/v1/posts/variants/{variants['x']['id']}/retry",
                headers={"Authorization": f"Bearer {tok1}"},
            )
            assert ok_retry.status_code == 200
            assert ok_retry.json()["publish_status"] == "ASSISTED_READY"


@pytest.mark.asyncio
async def test_local_storage_roundtrip_and_production_safety_guard(tmp_path: Path) -> None:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    prod_app = create_app(
        settings=Settings(
            _env_file=None,
            app_env="production",
            database_url=f"sqlite+aiosqlite:///{(tmp_path / 'prod.db').as_posix()}",
            token_encryption_key=key_b64,
            storage_backend="local",
            local_storage_dir=str(tmp_path / "prod_media"),
        )
    )
    with pytest.raises(RuntimeError, match="forbidden in production"):
        async with prod_app.router.lifespan_context(prod_app):
            pass

    dev_app = create_app(
        settings=Settings(
            _env_file=None,
            app_env="development",
            database_url=f"sqlite+aiosqlite:///{(tmp_path / 'dev_local.db').as_posix()}",
            token_encryption_key=key_b64,
            storage_backend="local",
            local_storage_dir=str(tmp_path / "dev_media"),
            api_public_base_url="http://127.0.0.1:8000",
        )
    )
    async with dev_app.router.lifespan_context(dev_app):
        async with AsyncClient(
            transport=ASGITransport(app=dev_app), base_url="http://127.0.0.1:8000"
        ) as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            headers = {"X-Workspace-Id": ws_id}

            presign = await client.post(
                "/v1/media/presign",
                headers=headers,
                json={"filename": "hero.png", "mime_type": "image/png", "byte_size": 9},
            )
            assert presign.status_code == 201
            upload_path = presign.json()["upload_url"].replace("http://127.0.0.1:8000", "")
            asset_id = presign.json()["asset_id"]

            # Forged signature must fail 403
            forged = await client.put(
                upload_path.rsplit("sig=", 1)[0] + "sig=deadbeef",
                content=b"png-bytes",
                headers={"Content-Type": "image/png"},
            )
            assert forged.status_code == 403

            put_ok = await client.put(
                upload_path,
                content=b"png-bytes",
                headers={"Content-Type": "image/png"},
            )
            assert put_ok.status_code == 200

            comp = await client.post(f"/v1/media/{asset_id}/complete", headers=headers)
            assert comp.status_code == 200
            public_path = comp.json()["public_url"].replace("http://127.0.0.1:8000", "")

            fetched = await client.get(public_path)
            assert fetched.status_code == 200
            assert fetched.content == b"png-bytes"

            prep = await client.post(
                "/v1/posts/prepare",
                headers=headers,
                json={
                    "mode": "EXACT",
                    "raw_text": "Local image upload works cleanly",
                    "media_asset_ids": [asset_id],
                    "target_platforms": ["instagram", "x"],
                },
            )
            assert prep.status_code == 201
            ig_variant = next(v for v in prep.json()["variants"] if v["platform"] == "instagram")
            assert ig_variant["compatibility"]["errors"] == []


def test_s3_endpoint_override_configures_backblaze_b2_client() -> None:
    client = R2StorageClient(
        account_id="",
        access_key_id="b2-key-id",
        secret_access_key="b2-secret",
        bucket_name="b2-bucket",
        public_base_url="https://f004.backblazeb2.com/file/b2-bucket",
        allowed_media_hosts=["f004.backblazeb2.com"],
        endpoint_url="https://s3.us-west-004.backblazeb2.com",
        region_name="us-west-004",
    )
    assert client._s3 is not None
    assert client._s3.meta.endpoint_url == "https://s3.us-west-004.backblazeb2.com"
    assert client.build_public_url("workspaces/1/assets/2/pic.png") == (
        "https://f004.backblazeb2.com/file/b2-bucket/workspaces/1/assets/2/pic.png"
    )


@pytest.mark.asyncio
async def test_oauth_start_rejects_unconfigured_client_id_cleanly(tmp_path: Path) -> None:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    app = create_app(
        settings=Settings(
            _env_file=None,
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{(tmp_path / 'no_oauth.db').as_posix()}",
            token_encryption_key=key_b64,
        ),
        storage_override=InMemoryR2Storage(),
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            headers = {"X-Workspace-Id": ws_id}
            for plat in ("youtube", "instagram", "facebook", "linkedin"):
                res = await client.get(f"/v1/oauth/{plat}/start", headers=headers)
                assert res.status_code == 422
                assert "not configured" in res.json()["detail"].lower()

            trends_res = await client.get("/v1/analytics/trends", headers=headers)
            assert trends_res.status_code == 200
            assert trends_res.json() == []


@pytest.mark.asyncio
async def test_multi_account_post_variants_and_supabase_jwt_auth(tmp_path: Path) -> None:
    import hashlib
    import hmac
    import json
    import time

    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    sb_secret = "supabase-hs256-test-secret-0123456789"
    app = create_app(
        settings=Settings(
            _env_file=None,
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{(tmp_path / 'multi_acct.db').as_posix()}",
            token_encryption_key=key_b64,
            auth_require_login=True,
            auth_secret_key="local-jwt-secret",
            supabase_jwt_secret=sb_secret,
        ),
        storage_override=InMemoryR2Storage(),
    )

    def _make_sb_jwt(sub: str, email: str) -> str:
        def _b64(d: dict[str, object]) -> str:
            return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode("ascii")

        h = _b64({"alg": "HS256", "typ": "JWT"})
        p = _b64(
            {"sub": sub, "email": email, "role": "authenticated", "exp": int(time.time()) + 3600}
        )
        sig = (
            base64.urlsafe_b64encode(
                hmac.new(
                    sb_secret.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256
                ).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        return f"{h}.{p}.{sig}"

    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        sb_tok = _make_sb_jwt("sb-user-1", "creator@agency.dev")
        auth_h = {"Authorization": f"Bearer {sb_tok}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # First request auto-provisions Supabase user & workspace
            accounts_empty = await client.get("/v1/workspaces/accounts", headers=auth_h)
            assert accounts_empty.status_code == 200

            # Seed TWO LinkedIn accounts inside the same workspace
            async with app.state.session_factory() as session:
                from sqlalchemy import select

                from sre.db.models import Workspace

                ws_id = (await session.execute(select(Workspace.id).limit(1))).scalar_one()
                vault = SocialAccountVaultService(
                    TokenVault(active_key_id="k1", active_key_b64=key_b64)
                )
                li_personal = await vault.upsert_account(
                    session,
                    workspace_id=ws_id,
                    platform=PlatformKind.LINKEDIN,
                    external_account_id="urn:li:person:111",
                    display_name="Founder Personal",
                    account_handle=None,
                    access_token="tok-1",
                )
                li_company = await vault.upsert_account(
                    session,
                    workspace_id=ws_id,
                    platform=PlatformKind.LINKEDIN,
                    external_account_id="urn:li:organization:222",
                    display_name="Company Brand",
                    account_handle=None,
                    access_token="tok-2",
                )
                await session.commit()

            # Prepare one post targeting BOTH LinkedIn accounts simultaneously + X Intent
            prep = await client.post(
                "/v1/posts/prepare",
                headers=auth_h,
                json={
                    "mode": "EXACT",
                    "raw_text": "Simultaneous multi-account launch!",
                    "target_account_ids": [str(li_personal.id), str(li_company.id)],
                    "target_platforms": ["x"],
                },
            )
            assert prep.status_code == 201
            variants = prep.json()["variants"]
            assert len(variants) == 3
            li_variants = [v for v in variants if v["platform"] == "linkedin"]
            assert len(li_variants) == 2

            # Edit only the Company Brand variant by variant_id
            patch_res = await client.patch(
                f"/v1/posts/{prep.json()['id']}/variants/id/{li_variants[1]['id']}",
                headers=auth_h,
                json={"is_enabled": False},
            )
            assert patch_res.status_code == 200
            assert patch_res.json()["is_enabled"] is False
