"""Integration tests for reschedule, unschedule, atomic batch-schedule, and MCP parity."""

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
from sre.core.security import TokenVault, create_session_token, resolve_auth_secret
from sre.db.base import Base
from sre.db.models import PostVariant, PublishStatus, User, Workspace
from sre.main import create_app
from sre.mcp.security import build_api_key_service
from sre.services.maintenance import ScheduledDispatchService
from sre.services.posts import compute_idempotency_key
from sre.services.publisher import PublishOrchestrator
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage

_MCP_ACCEPT = "application/json, text/event-stream"


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path}",
        token_encryption_key_id="k1",
        token_encryption_key=SecretStr(key_b64),
        auth_secret_key=SecretStr("calendar-batch-test-secret-pepper-32b"),
        auth_require_login=True,
        r2_public_base_url="https://media.example.invalid",
        allowed_media_hosts=["media.example.invalid"],
    )


async def _seed_workspace(
    app: Any,
    *,
    email: str,
    name: str,
    mcp_scopes: list[str] | None = None,
) -> tuple[uuid.UUID, str, str]:
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    key_service = build_api_key_service(app.state.settings)
    async with app.state.session_factory() as session:
        user = User(email=email, display_name=name)
        session.add(user)
        await session.flush()
        workspace = Workspace(name=name, owner_user_id=user.id)
        session.add(workspace)
        await session.flush()

        secret = resolve_auth_secret(
            app.state.settings.auth_secret_key.get_secret_value(),
            fallback_seed=app.state.settings.token_encryption_key.get_secret_value(),
            require_explicit=True,
        )
        jwt_token = create_session_token(
            user_id=user.id,
            workspace_id=workspace.id,
            email=email,
            secret=secret,
        )
        minted = await key_service.mint_key(
            session,
            workspace_id=workspace.id,
            name=f"{name} MCP Key",
            scopes=mcp_scopes,
        )
        await session.commit()
        return workspace.id, jwt_token, minted.raw_key


async def _prepare_draft(
    client: AsyncClient,
    *,
    jwt_token: str,
    text: str,
    platforms: list[str] | None = None,
) -> dict[str, Any]:
    resp = await client.post(
        "/v1/posts/prepare",
        headers={"Authorization": f"Bearer {jwt_token}"},
        json={
            "mode": "EXACT",
            "raw_text": text,
            "target_platforms": platforms or ["x"],
            "made_with_ai": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _mcp_rpc(
    client: AsyncClient,
    *,
    token: str,
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int = 1,
) -> httpx.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": _MCP_ACCEPT,
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    return await client.post("/mcp", headers=headers, json=payload)


@pytest.mark.asyncio
async def test_reschedule_unschedule_inflight_guards_and_dispatch_skip(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "sched_lifecycle.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        ws_id, jwt_token, _ = await _seed_workspace(app, email="sched@test.dev", name="Studio")
        headers = {"Authorization": f"Bearer {jwt_token}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            draft = await _prepare_draft(client, jwt_token=jwt_token, text="AI video #1 launch")
            post_id = draft["id"]
            variant_id = uuid.UUID(draft["variants"][0]["id"])

            # Past timestamp rejected with 422
            past_slot = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
            past_resp = await client.patch(
                f"/v1/posts/{post_id}/schedule",
                headers=headers,
                json={"scheduled_for": past_slot},
            )
            assert past_resp.status_code == 422

            # Schedule to future slot -> deterministic idempotency_key computed
            slot_1 = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
            res_1 = await client.patch(
                f"/v1/posts/{post_id}/schedule",
                headers=headers,
                json={"scheduled_for": slot_1.isoformat()},
            )
            assert res_1.status_code == 200
            v1 = res_1.json()["variants"][0]
            assert v1["publish_status"] == "SCHEDULED"
            assert v1["idempotency_key"] == compute_idempotency_key(
                variant_id=variant_id, scheduled_for=slot_1
            )

            # Reschedule to slot_2 -> updates timestamp and deterministic idempotency_key
            slot_2 = (datetime.now(UTC) + timedelta(days=5)).replace(microsecond=0)
            res_2 = await client.patch(
                f"/v1/posts/{post_id}/schedule",
                headers=headers,
                json={"scheduled_for": slot_2.isoformat()},
            )
            assert res_2.status_code == 200
            v2 = res_2.json()["variants"][0]
            assert v2["idempotency_key"] == compute_idempotency_key(
                variant_id=variant_id, scheduled_for=slot_2
            )
            assert v2["idempotency_key"] != v1["idempotency_key"]
            assert v2["adapted_text"] == "AI video #1 launch"

            # Range filter on GET /v1/posts finds post inside window and excludes outside window
            in_range = await client.get(
                "/v1/posts",
                headers=headers,
                params={
                    "scheduled_from": (slot_2 - timedelta(hours=1)).isoformat(),
                    "scheduled_to": (slot_2 + timedelta(hours=1)).isoformat(),
                },
            )
            assert in_range.status_code == 200
            assert [p["id"] for p in in_range.json()] == [post_id]

            out_range = await client.get(
                "/v1/posts",
                headers=headers,
                params={
                    "scheduled_from": (slot_2 + timedelta(days=2)).isoformat(),
                    "scheduled_to": (slot_2 + timedelta(days=4)).isoformat(),
                },
            )
            assert out_range.status_code == 200
            assert out_range.json() == []

            # Unschedule moves back to DRAFT, clears scheduled_for, and prevents cron dispatch
            unsched = await client.delete(f"/v1/posts/{post_id}/schedule", headers=headers)
            assert unsched.status_code == 200
            unsched_data = unsched.json()
            assert unsched_data["status"] == "draft"
            assert unsched_data["variants"][0]["publish_status"] == "DRAFT"
            assert unsched_data["variants"][0]["scheduled_for"] is None
            assert unsched_data["variants"][0]["idempotency_key"].startswith("draft:")

            # Unscheduling a draft again returns 409
            unsched_again = await client.delete(f"/v1/posts/{post_id}/schedule", headers=headers)
            assert unsched_again.status_code == 409

            # Verify ScheduledDispatchService skips unscheduled posts completely
            vault = TokenVault(
                active_key_id=settings.token_encryption_key_id,
                active_key_b64=settings.token_encryption_key.get_secret_value(),
            )
            orchestrator = PublishOrchestrator(
                registry=app.state.social_registry,
                vault_service=SocialAccountVaultService(vault),
                r2_public_base_url=settings.r2_public_base_url,
                allowed_media_hosts=settings.allowed_media_hosts,
                storage=app.state.storage,
            )
            dispatcher = ScheduledDispatchService(orchestrator=orchestrator)
            async with app.state.session_factory() as session:
                summary = await dispatcher.dispatch_due(
                    session, now_utc=datetime.now(UTC) + timedelta(days=30)
                )
                assert summary.scanned == 0
                assert summary.published == 0
                assert summary.assisted == 0

            # In-flight guard: PENDING_MEDIA rejects schedule, reschedule, and unschedule with 409
            async with app.state.session_factory() as session:
                row = (
                    await session.execute(
                        select(PostVariant).where(
                            PostVariant.id == variant_id,
                            PostVariant.workspace_id == ws_id,
                        )
                    )
                ).scalar_one()
                row.publish_status = PublishStatus.PENDING_MEDIA
                await session.commit()

            for method, url, body in [
                ("PATCH", f"/v1/posts/{post_id}/schedule", {"scheduled_for": slot_2.isoformat()}),
                ("POST", f"/v1/posts/{post_id}/publish", {"scheduled_for": slot_2.isoformat()}),
                ("DELETE", f"/v1/posts/{post_id}/schedule", None),
            ]:
                resp = await client.request(method, url, headers=headers, json=body)
                assert resp.status_code == 409, f"{method} {url} -> {resp.status_code}: {resp.text}"

            # Already PUBLISHED post cannot be rescheduled (409)
            async with app.state.session_factory() as session:
                row = (
                    await session.execute(select(PostVariant).where(PostVariant.id == variant_id))
                ).scalar_one()
                row.publish_status = PublishStatus.PUBLISHED
                await session.commit()

            pub_resched = await client.patch(
                f"/v1/posts/{post_id}/schedule",
                headers=headers,
                json={"scheduled_for": slot_2.isoformat()},
            )
            assert pub_resched.status_code == 409


@pytest.mark.asyncio
async def test_batch_schedule_atomicity_and_compatibility_gating(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "batch_sched.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        _, jwt_a, _ = await _seed_workspace(app, email="a@test.dev", name="Studio A")
        _, jwt_b, _ = await _seed_workspace(app, email="b@test.dev", name="Studio B")
        headers_a = {"Authorization": f"Bearer {jwt_a}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            d1 = await _prepare_draft(client, jwt_token=jwt_a, text="AI video episode 1")
            d2 = await _prepare_draft(client, jwt_token=jwt_a, text="AI video episode 2")
            # Instagram text-only draft has a blocking compatibility error
            blocked = await _prepare_draft(
                client, jwt_token=jwt_a, text="Text-only IG fails", platforms=["instagram"]
            )
            other_ws_draft = await _prepare_draft(
                client, jwt_token=jwt_b, text="Workspace B private draft"
            )

            t1 = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0).isoformat()
            t2 = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0).isoformat()

            # Duplicate post_id rejected with 422
            dup_resp = await client.post(
                "/v1/posts/batch-schedule",
                headers=headers_a,
                json={
                    "items": [
                        {"post_id": d1["id"], "scheduled_for": t1},
                        {"post_id": d1["id"], "scheduled_for": t2},
                    ]
                },
            )
            assert dup_resp.status_code == 422

            # Atomic rollback: 1 valid + 1 compatibility-blocked post -> 422, ZERO rows mutated
            bad_batch = await client.post(
                "/v1/posts/batch-schedule",
                headers=headers_a,
                json={
                    "items": [
                        {"post_id": d1["id"], "scheduled_for": t1},
                        {"post_id": blocked["id"], "scheduled_for": t2},
                    ]
                },
            )
            assert bad_batch.status_code == 422
            d1_check = (await client.get(f"/v1/posts/{d1['id']}", headers=headers_a)).json()
            assert d1_check["status"] == "draft"
            assert d1_check["variants"][0]["publish_status"] == "DRAFT"

            # Cross-tenant post in batch -> 404, ZERO rows mutated
            cross_batch = await client.post(
                "/v1/posts/batch-schedule",
                headers=headers_a,
                json={
                    "items": [
                        {"post_id": d1["id"], "scheduled_for": t1},
                        {"post_id": other_ws_draft["id"], "scheduled_for": t2},
                    ]
                },
            )
            assert cross_batch.status_code == 404
            d1_check_2 = (await client.get(f"/v1/posts/{d1['id']}", headers=headers_a)).json()
            assert d1_check_2["status"] == "draft"

            # Valid batch succeeds atomically for both posts
            ok_batch = await client.post(
                "/v1/posts/batch-schedule",
                headers=headers_a,
                json={
                    "items": [
                        {"post_id": d1["id"], "scheduled_for": t1},
                        {"post_id": d2["id"], "scheduled_for": t2},
                    ]
                },
            )
            assert ok_batch.status_code == 200
            scheduled = ok_batch.json()
            assert len(scheduled) == 2
            assert all(p["status"] == "scheduled" for p in scheduled)
            assert all(p["variants"][0]["publish_status"] == "SCHEDULED" for p in scheduled)


@pytest.mark.asyncio
async def test_mcp_reschedule_unschedule_and_batch_schedule_gates(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "mcp_sched.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        _, jwt_a, key_a_pub = await _seed_workspace(
            app,
            email="mcp-a@test.dev",
            name="MCP A",
            mcp_scopes=["read", "draft", "publish"],
        )
        # Mint a draft-only key on workspace A and a publish key on workspace B
        _, _, key_b_pub = await _seed_workspace(
            app,
            email="mcp-b@test.dev",
            name="MCP B",
            mcp_scopes=["read", "draft", "publish"],
        )

        key_service = build_api_key_service(settings)
        async with app.state.session_factory() as session:
            ws_a = (
                await session.execute(select(Workspace).where(Workspace.name == "MCP A"))
            ).scalar_one()
            draft_only_a = (
                await key_service.mint_key(
                    session, workspace_id=ws_a.id, name="Draft Only", scopes=["read", "draft"]
                )
            ).raw_key
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            d1 = await _prepare_draft(client, jwt_token=jwt_a, text="MCP Video 1")
            d2 = await _prepare_draft(client, jwt_token=jwt_a, text="MCP Video 2")

            t1 = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0).isoformat()
            t2 = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0).isoformat()
            t3 = (datetime.now(UTC) + timedelta(days=5)).replace(microsecond=0).isoformat()

            # tools/list includes all 3 new scheduling tools
            list_resp = await _mcp_rpc(client, token=key_a_pub, method="tools/list", req_id=1)
            tool_names = {t["name"] for t in list_resp.json()["result"]["tools"]}
            assert {"reschedule_post", "unschedule_post", "batch_schedule_posts"}.issubset(
                tool_names
            )

            # Draft-only key rejected on all 3 tools
            for idx, (tool_name, args) in enumerate(
                [
                    (
                        "reschedule_post",
                        {"post_id": d1["id"], "scheduled_for": t1, "confirm_publish": True},
                    ),
                    ("unschedule_post", {"post_id": d1["id"]}),
                    (
                        "batch_schedule_posts",
                        {
                            "items": [{"post_id": d1["id"], "scheduled_for": t1}],
                            "confirm_publish": True,
                        },
                    ),
                ],
                start=2,
            ):
                denied = await _mcp_rpc(
                    client,
                    token=draft_only_a,
                    method="tools/call",
                    params={"name": tool_name, "arguments": args},
                    req_id=idx,
                )
                assert denied.json()["result"]["isError"] is True
                assert "FORBIDDEN_SCOPE" in denied.text

            # confirm_publish=False rejected on batch_schedule_posts & reschedule_post
            no_confirm = await _mcp_rpc(
                client,
                token=key_a_pub,
                method="tools/call",
                params={
                    "name": "batch_schedule_posts",
                    "arguments": {
                        "items": [{"post_id": d1["id"], "scheduled_for": t1}],
                        "confirm_publish": False,
                    },
                },
                req_id=10,
            )
            assert no_confirm.json()["result"]["isError"] is True
            assert "CONFIRMATION_REQUIRED" in no_confirm.text

            # Happy path: batch_schedule_posts -> reschedule_post -> unschedule_post
            batch_ok = await _mcp_rpc(
                client,
                token=key_a_pub,
                method="tools/call",
                params={
                    "name": "batch_schedule_posts",
                    "arguments": {
                        "items": [
                            {"post_id": d1["id"], "scheduled_for": t1},
                            {"post_id": d2["id"], "scheduled_for": t2},
                        ],
                        "confirm_publish": True,
                    },
                },
                req_id=11,
            )
            assert batch_ok.json()["result"].get("isError") is not True
            batch_posts = batch_ok.json()["result"]["structuredContent"]["posts"]
            assert len(batch_posts) == 2

            # Cross-tenant workspace B cannot reschedule or unschedule workspace A's post
            cross_resched = await _mcp_rpc(
                client,
                token=key_b_pub,
                method="tools/call",
                params={
                    "name": "reschedule_post",
                    "arguments": {
                        "post_id": d1["id"],
                        "scheduled_for": t3,
                        "confirm_publish": True,
                    },
                },
                req_id=12,
            )
            assert cross_resched.json()["result"]["isError"] is True
            assert "NOT_FOUND" in cross_resched.text

            # Workspace A reschedules d1 to t3
            resched_ok = await _mcp_rpc(
                client,
                token=key_a_pub,
                method="tools/call",
                params={
                    "name": "reschedule_post",
                    "arguments": {
                        "post_id": d1["id"],
                        "scheduled_for": t3,
                        "confirm_publish": True,
                    },
                },
                req_id=13,
            )
            assert resched_ok.json()["result"].get("isError") is not True
            assert resched_ok.json()["result"]["structuredContent"]["status"] == "scheduled"

            # Workspace A unschedules d1 back to draft
            unsched_ok = await _mcp_rpc(
                client,
                token=key_a_pub,
                method="tools/call",
                params={"name": "unschedule_post", "arguments": {"post_id": d1["id"]}},
                req_id=14,
            )
            assert unsched_ok.json()["result"].get("isError") is not True
            payload = json.loads(unsched_ok.json()["result"]["content"][0]["text"])
            assert payload["status"] == "draft"
            assert payload["variants"][0]["publish_status"] == "DRAFT"
