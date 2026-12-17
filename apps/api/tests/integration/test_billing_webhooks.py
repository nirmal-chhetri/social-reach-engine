"""Integration tests for HMAC-SHA256 verified LemonSqueezy and Razorpay billing webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from sre.api.routes import billing
from sre.db.base import Base
from sre.db.models import User, Workspace
from sre.db.session import create_engine_and_sessionmaker


def _sign(secret: str, raw_body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


@asynccontextmanager
async def _billing_test_env(
    db_path: Path,
    *,
    lemonsqueezy_secret: str | None = None,
    razorpay_secret: str | None = None,
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession], uuid.UUID]]:
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    engine, session_factory = create_engine_and_sessionmaker(
        f"sqlite+aiosqlite:///{db_path.as_posix()}"
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        user = User(email="billing-owner@example.com", display_name="Billing Owner")
        session.add(user)
        await session.flush()
        workspace = Workspace(name="Billing Studio", owner_user_id=user.id, plan_tier="free")
        session.add(workspace)
        await session.commit()
        workspace_id = workspace.id

    app = FastAPI(title="Billing Webhook Test App")
    app.state.session_factory = session_factory
    if lemonsqueezy_secret is not None:
        app.state.lemonsqueezy_webhook_secret = lemonsqueezy_secret
    if razorpay_secret is not None:
        app.state.razorpay_webhook_secret = razorpay_secret
    app.include_router(billing.router)

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, session_factory, workspace_id
    finally:
        await engine.dispose()


async def _fetch_plan_tier(
    session_factory: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID
) -> str:
    async with session_factory() as session:
        tier = (
            await session.execute(select(Workspace.plan_tier).where(Workspace.id == workspace_id))
        ).scalar_one()
        return str(tier)


def _ls_payload(
    *,
    event_name: str,
    workspace_id: str,
    plan_tier: str | None = None,
    sub_status: str = "active",
    variant_name: str | None = None,
) -> bytes:
    custom_data: dict[str, Any] = {"workspace_id": workspace_id}
    if plan_tier is not None:
        custom_data["plan_tier"] = plan_tier
    attributes: dict[str, Any] = {"status": sub_status}
    if variant_name is not None:
        attributes["variant_name"] = variant_name
    body = {
        "meta": {"event_name": event_name, "custom_data": custom_data},
        "data": {"id": "sub_ls_001", "attributes": attributes},
    }
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _rzp_payload(
    *,
    event_name: str,
    workspace_id: str,
    plan_tier: str | None = None,
    sub_status: str = "active",
    plan_id: str = "plan_default",
) -> bytes:
    notes: dict[str, Any] = {"workspace_id": workspace_id}
    if plan_tier is not None:
        notes["plan_tier"] = plan_tier
    body = {
        "event": event_name,
        "payload": {
            "subscription": {
                "entity": {
                    "id": "sub_rzp_001",
                    "plan_id": plan_id,
                    "status": sub_status,
                    "notes": notes,
                }
            }
        },
    }
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


@pytest.mark.asyncio
async def test_lemonsqueezy_upgrade_idempotent_replay_and_downgrade(tmp_path: Path) -> None:
    secret = "ls-secret-prod-sim"
    async with _billing_test_env(tmp_path / "ls_lifecycle.db", lemonsqueezy_secret=secret) as (
        client,
        session_factory,
        workspace_id,
    ):
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

        # 1. Valid upgrade: free -> pro
        upgrade_body = _ls_payload(
            event_name="subscription_created",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=upgrade_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, upgrade_body),
            },
        )
        assert res.status_code == 200
        assert res.json() == {
            "provider": "lemonsqueezy",
            "event": "subscription_created",
            "status": "updated",
            "workspace_id": str(workspace_id),
            "previous_tier": "free",
            "plan_tier": "pro",
            "changed": True,
        }
        assert await _fetch_plan_tier(session_factory, workspace_id) == "pro"

        # 2. Idempotent duplicate replay leaves state unchanged
        replay = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=upgrade_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, upgrade_body),
            },
        )
        assert replay.status_code == 200
        assert replay.json()["status"] == "unchanged"
        assert replay.json()["changed"] is False
        assert replay.json()["plan_tier"] == "pro"

        # 3. Upgrade via variant_name inference: pro -> agency
        agency_body = _ls_payload(
            event_name="subscription_updated",
            workspace_id=str(workspace_id),
            variant_name="Agency Unlimited Monthly",
        )
        res_agency = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=agency_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, agency_body),
            },
        )
        assert res_agency.status_code == 200
        assert res_agency.json()["previous_tier"] == "pro"
        assert res_agency.json()["plan_tier"] == "agency"
        assert await _fetch_plan_tier(session_factory, workspace_id) == "agency"

        # 4. Valid downgrade via subscription_cancelled: agency -> free
        cancel_body = _ls_payload(
            event_name="subscription_cancelled",
            workspace_id=str(workspace_id),
            sub_status="cancelled",
        )
        res_cancel = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=cancel_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, cancel_body),
            },
        )
        assert res_cancel.status_code == 200
        assert res_cancel.json()["status"] == "updated"
        assert res_cancel.json()["previous_tier"] == "agency"
        assert res_cancel.json()["plan_tier"] == "free"
        assert res_cancel.json()["changed"] is True
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

        # 5. Re-upgrade to pro, then status-driven downgrade via subscription_updated(expired)
        res_reup = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=upgrade_body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, upgrade_body).upper(),
            },
        )
        assert res_reup.status_code == 200
        assert await _fetch_plan_tier(session_factory, workspace_id) == "pro"

        expired_update = _ls_payload(
            event_name="subscription_updated",
            workspace_id=str(workspace_id),
            plan_tier="pro",
            sub_status="expired",
        )
        res_expired = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=expired_update,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(secret, expired_update),
            },
        )
        assert res_expired.status_code == 200
        assert res_expired.json()["plan_tier"] == "free"
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"


@pytest.mark.asyncio
async def test_lemonsqueezy_rejects_forged_missing_and_unconfigured_secrets(
    tmp_path: Path,
) -> None:
    secret = "ls-strict-secret"
    async with _billing_test_env(tmp_path / "ls_reject.db", lemonsqueezy_secret=secret) as (
        client,
        session_factory,
        workspace_id,
    ):
        body = _ls_payload(
            event_name="subscription_created",
            workspace_id=str(workspace_id),
            plan_tier="agency",
        )

        # Forged signature -> 401
        forged = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=body,
            headers={"Content-Type": "application/json", "X-Signature": "deadbeef" * 8},
        )
        assert forged.status_code == 401

        # Tampered body after signing -> 401
        valid_sig = _sign(secret, body)
        tampered_body = body + b" "
        tampered = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=tampered_body,
            headers={"Content-Type": "application/json", "X-Signature": valid_sig},
        )
        assert tampered.status_code == 401

        # Missing signature -> 401
        missing = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert missing.status_code == 401
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

    # Unconfigured secret -> 503 fail-closed
    async with _billing_test_env(tmp_path / "ls_unconfigured.db", lemonsqueezy_secret="") as (
        client,
        session_factory,
        workspace_id,
    ):
        body = _ls_payload(
            event_name="subscription_created",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=body,
            headers={"Content-Type": "application/json", "X-Signature": _sign("any", body)},
        )
        assert res.status_code == 503
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"


@pytest.mark.asyncio
async def test_razorpay_upgrade_idempotent_replay_and_downgrade(tmp_path: Path) -> None:
    secret = "rzp-secret-prod-sim"
    async with _billing_test_env(tmp_path / "rzp_lifecycle.db", razorpay_secret=secret) as (
        client,
        session_factory,
        workspace_id,
    ):
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

        # 1. Valid upgrade: free -> pro
        charged_body = _rzp_payload(
            event_name="subscription.charged",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=charged_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, charged_body),
            },
        )
        assert res.status_code == 200
        assert res.json() == {
            "provider": "razorpay",
            "event": "subscription.charged",
            "status": "updated",
            "workspace_id": str(workspace_id),
            "previous_tier": "free",
            "plan_tier": "pro",
            "changed": True,
        }
        assert await _fetch_plan_tier(session_factory, workspace_id) == "pro"

        # 2. Idempotent duplicate delivery
        replay = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=charged_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, charged_body),
            },
        )
        assert replay.status_code == 200
        assert replay.json()["status"] == "unchanged"
        assert replay.json()["changed"] is False

        # 3. Upgrade via plan_id inference: pro -> agency
        agency_body = _rzp_payload(
            event_name="subscription.updated",
            workspace_id=str(workspace_id),
            plan_id="plan_sre_agency_inr",
        )
        res_agency = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=agency_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, agency_body),
            },
        )
        assert res_agency.status_code == 200
        assert res_agency.json()["plan_tier"] == "agency"
        assert await _fetch_plan_tier(session_factory, workspace_id) == "agency"

        # 4. Downgrade via subscription.halted: agency -> free
        halted_body = _rzp_payload(
            event_name="subscription.halted",
            workspace_id=str(workspace_id),
            sub_status="halted",
        )
        res_halted = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=halted_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, halted_body),
            },
        )
        assert res_halted.status_code == 200
        assert res_halted.json()["previous_tier"] == "agency"
        assert res_halted.json()["plan_tier"] == "free"
        assert res_halted.json()["changed"] is True
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

        # 5. Cancelled event when already free is an idempotent no-op
        cancelled_body = _rzp_payload(
            event_name="subscription.cancelled",
            workspace_id=str(workspace_id),
            sub_status="cancelled",
        )
        res_cancelled = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=cancelled_body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, cancelled_body),
            },
        )
        assert res_cancelled.status_code == 200
        assert res_cancelled.json()["status"] == "unchanged"
        assert res_cancelled.json()["changed"] is False
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"


@pytest.mark.asyncio
async def test_razorpay_rejects_forged_missing_and_unconfigured_secrets(
    tmp_path: Path,
) -> None:
    secret = "rzp-strict-secret"
    async with _billing_test_env(tmp_path / "rzp_reject.db", razorpay_secret=secret) as (
        client,
        session_factory,
        workspace_id,
    ):
        body = _rzp_payload(
            event_name="subscription.activated",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )

        forged = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": "0" * 64,
            },
        )
        assert forged.status_code == 401

        missing = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert missing.status_code == 401
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"

    async with _billing_test_env(tmp_path / "rzp_unconfigured.db", razorpay_secret="") as (
        client,
        session_factory,
        workspace_id,
    ):
        body = _rzp_payload(
            event_name="subscription.activated",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign("any", body),
            },
        )
        assert res.status_code == 503
        assert await _fetch_plan_tier(session_factory, workspace_id) == "free"


@pytest.mark.asyncio
async def test_billing_webhooks_handle_ignored_events_validation_and_env_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ls_env_secret = "ls-env-secret-123"
    rzp_env_secret = "rzp-env-secret-456"
    monkeypatch.setenv("LEMONSQUEEZY_WEBHOOK_SECRET", ls_env_secret)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", rzp_env_secret)

    # Omit app.state overrides to verify environment variable resolution
    async with _billing_test_env(
        tmp_path / "env_and_edge.db",
        lemonsqueezy_secret=None,
        razorpay_secret=None,
    ) as (client, session_factory, workspace_id):
        # Ignored LemonSqueezy event -> 200 ignored
        ignored_ls = _ls_payload(
            event_name="license_key_created",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res_ignored = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=ignored_ls,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(ls_env_secret, ignored_ls),
            },
        )
        assert res_ignored.status_code == 200
        assert res_ignored.json()["status"] == "ignored"
        assert res_ignored.json()["changed"] is False

        # Disallowed plan_tier -> 400
        bad_tier = _ls_payload(
            event_name="subscription_created",
            workspace_id=str(workspace_id),
            plan_tier="unlimited_hack",
        )
        res_bad_tier = await client.post(
            "/v1/billing/webhooks/lemonsqueezy",
            content=bad_tier,
            headers={
                "Content-Type": "application/json",
                "X-Signature": _sign(ls_env_secret, bad_tier),
            },
        )
        assert res_bad_tier.status_code == 400

        # Non-existent workspace -> 404
        missing_ws = _rzp_payload(
            event_name="subscription.charged",
            workspace_id=str(uuid.uuid4()),
            plan_tier="pro",
        )
        res_missing_ws = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=missing_ws,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(rzp_env_secret, missing_ws),
            },
        )
        assert res_missing_ws.status_code == 404

        # Malformed workspace_id UUID -> 400
        bad_uuid = _rzp_payload(
            event_name="subscription.charged",
            workspace_id="not-a-uuid",
            plan_tier="pro",
        )
        res_bad_uuid = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=bad_uuid,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(rzp_env_secret, bad_uuid),
            },
        )
        assert res_bad_uuid.status_code == 400

        # Valid env-verified upgrade succeeds cleanly
        valid_rzp = _rzp_payload(
            event_name="subscription.activated",
            workspace_id=str(workspace_id),
            plan_tier="pro",
        )
        res_ok = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=valid_rzp,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(rzp_env_secret, valid_rzp),
            },
        )
        assert res_ok.status_code == 200
        assert await _fetch_plan_tier(session_factory, workspace_id) == "pro"


@pytest.mark.asyncio
async def test_razorpay_payment_link_paid_upgrades_and_is_idempotent(
    tmp_path: Path,
) -> None:
    secret = "rzp-paylink-secret"
    async with _billing_test_env(tmp_path / "rzp_paylink.db", razorpay_secret=secret) as (
        client,
        session_factory,
        workspace_id,
    ):
        body = json.dumps(
            {
                "event": "payment_link.paid",
                "payload": {
                    "payment_link": {
                        "entity": {
                            "id": "plink_test_001",
                            "status": "paid",
                            "description": "Social Reach Engine Pro",
                            "notes": {
                                "workspace_id": str(workspace_id),
                                "plan_tier": "pro",
                            },
                        }
                    }
                },
            }
        ).encode("utf-8")

        res_first = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, body),
            },
        )
        assert res_first.status_code == 200
        first_data = res_first.json()
        assert first_data["provider"] == "razorpay"
        assert first_data["event"] == "payment_link.paid"
        assert first_data["status"] == "updated"
        assert first_data["plan_tier"] == "pro"
        assert first_data["changed"] is True
        assert await _fetch_plan_tier(session_factory, workspace_id) == "pro"

        # Replay of identical webhook is idempotent
        res_replay = await client.post(
            "/v1/billing/webhooks/razorpay",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Razorpay-Signature": _sign(secret, body),
            },
        )
        assert res_replay.status_code == 200
        replay_data = res_replay.json()
        assert replay_data["status"] == "unchanged"
        assert replay_data["plan_tier"] == "pro"
        assert replay_data["changed"] is False
