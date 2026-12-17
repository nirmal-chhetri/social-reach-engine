"""HMAC-SHA256 verified subscription billing webhooks (LemonSqueezy & Razorpay)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_db_session
from sre.db.models import Workspace

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/billing", tags=["billing"])

ALLOWED_PLAN_TIERS: frozenset[str] = frozenset({"free", "pro", "agency"})

_LS_UPGRADE_EVENTS: frozenset[str] = frozenset(
    {
        "subscription_created",
        "subscription_updated",
        "subscription_resumed",
        "subscription_unpaused",
        "subscription_plan_changed",
        "subscription_payment_success",
        "order_created",
    }
)
_LS_DOWNGRADE_EVENTS: frozenset[str] = frozenset(
    {
        "subscription_cancelled",
        "subscription_expired",
        "subscription_paused",
        "subscription_payment_failed",
    }
)
_LS_INACTIVE_STATUSES: frozenset[str] = frozenset(
    {"cancelled", "expired", "paused", "unpaid", "past_due"}
)

_RZP_UPGRADE_EVENTS: frozenset[str] = frozenset(
    {
        "subscription.activated",
        "subscription.charged",
        "subscription.updated",
        "subscription.resumed",
        "payment.captured",
        "payment_link.paid",
    }
)
_RZP_DOWNGRADE_EVENTS: frozenset[str] = frozenset(
    {
        "subscription.cancelled",
        "subscription.halted",
        "subscription.completed",
        "subscription.paused",
        "subscription.expired",
    }
)
_RZP_INACTIVE_STATUSES: frozenset[str] = frozenset(
    {"cancelled", "halted", "completed", "paused", "expired"}
)


class BillingWebhookResponse(BaseModel):
    """Deterministic acknowledgement payload returned to billing providers."""

    provider: Literal["lemonsqueezy", "razorpay"]
    event: str
    status: Literal["updated", "unchanged", "ignored"]
    workspace_id: uuid.UUID | None = None
    previous_tier: str | None = None
    plan_tier: str | None = None
    changed: bool = False


def compute_hmac_sha256_hex(secret: str, raw_body: bytes) -> str:
    """Compute lowercase hexadecimal HMAC-SHA256 signature over raw payload bytes."""
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def _extract_secret_str(value: object) -> str:
    if isinstance(value, SecretStr):
        return value.get_secret_value().strip()
    if isinstance(value, str):
        return value.strip()
    return ""


def _resolve_webhook_secret(request: Request, *, state_attr: str, env_var: str) -> str:
    """Resolve webhook signing secret from app.state, optional Settings field, or env."""
    state_val = getattr(request.app.state, state_attr, None)
    if state_val is not None:
        return _extract_secret_str(state_val)

    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        settings_val = getattr(settings, state_attr, None)
        if settings_val is not None:
            return _extract_secret_str(settings_val)

    return os.environ.get(env_var, "").strip()


def _verify_signed_json_payload(
    *,
    provider: str,
    secret: str,
    signature_header: str | None,
    raw_body: bytes,
) -> dict[str, Any]:
    """Fail-closed HMAC-SHA256 verification on raw request bytes before JSON decoding."""
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"{provider} webhook secret is not configured",
        )
    if not signature_header or not signature_header.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Missing {provider} webhook signature header",
        )

    expected = compute_hmac_sha256_hex(secret, raw_body)
    provided = signature_header.strip().lower()
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid {provider} webhook signature",
        )

    try:
        parsed: Any = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook body must be valid UTF-8 JSON",
        ) from exc

    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object",
        )
    return parsed


def _normalize_plan_tier(
    *,
    explicit_tier: object,
    fallback_hints: tuple[object, ...] = (),
) -> str:
    """Normalize explicit or inferred tier name into 'free' | 'pro' | 'agency'."""
    if isinstance(explicit_tier, str) and explicit_tier.strip():
        candidate = explicit_tier.strip().lower()
        if candidate in ALLOWED_PLAN_TIERS:
            return candidate
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported plan_tier '{candidate}'; expected one of free, pro, agency",
        )

    for hint in fallback_hints:
        if not isinstance(hint, str):
            continue
        lowered = hint.strip().lower()
        if "agency" in lowered:
            return "agency"
        if "pro" in lowered:
            return "pro"
        if "free" in lowered:
            return "free"

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unable to determine plan_tier from webhook payload",
    )


def _parse_workspace_uuid(raw_workspace_id: object) -> uuid.UUID:
    if not isinstance(raw_workspace_id, str) or not raw_workspace_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload missing workspace_id",
        )
    try:
        return uuid.UUID(raw_workspace_id.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid workspace_id UUID in webhook payload",
        ) from exc


async def _apply_workspace_plan_tier(
    session: AsyncSession,
    *,
    provider: Literal["lemonsqueezy", "razorpay"],
    event_name: str,
    raw_workspace_id: object,
    target_tier: str,
) -> BillingWebhookResponse:
    """Idempotently update Workspace.plan_tier and return structured acknowledgement."""
    workspace_uuid = _parse_workspace_uuid(raw_workspace_id)
    workspace = (
        await session.execute(select(Workspace).where(Workspace.id == workspace_uuid))
    ).scalar_one_or_none()
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found",
        )

    previous_tier = workspace.plan_tier
    if previous_tier == target_tier:
        logger.info(
            "Billing webhook idempotent no-op",
            extra={
                "provider": provider,
                "event": event_name,
                "workspace_id": str(workspace.id),
                "plan_tier": target_tier,
            },
        )
        return BillingWebhookResponse(
            provider=provider,
            event=event_name,
            status="unchanged",
            workspace_id=workspace.id,
            previous_tier=previous_tier,
            plan_tier=target_tier,
            changed=False,
        )

    workspace.plan_tier = target_tier
    await session.flush()
    logger.info(
        "Billing webhook updated workspace plan_tier",
        extra={
            "provider": provider,
            "event": event_name,
            "workspace_id": str(workspace.id),
            "previous_tier": previous_tier,
            "plan_tier": target_tier,
        },
    )
    return BillingWebhookResponse(
        provider=provider,
        event=event_name,
        status="updated",
        workspace_id=workspace.id,
        previous_tier=previous_tier,
        plan_tier=target_tier,
        changed=True,
    )


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


@router.post("/webhooks/lemonsqueezy", response_model=BillingWebhookResponse)
async def lemonsqueezy_webhook(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_signature: Annotated[str | None, Header(alias="X-Signature")] = None,
) -> BillingWebhookResponse:
    """Verify LemonSqueezy HMAC-SHA256 webhook and update Workspace.plan_tier idempotently."""
    raw_body = await request.body()
    secret = _resolve_webhook_secret(
        request,
        state_attr="lemonsqueezy_webhook_secret",
        env_var="LEMONSQUEEZY_WEBHOOK_SECRET",
    )
    payload = _verify_signed_json_payload(
        provider="LemonSqueezy",
        secret=secret,
        signature_header=x_signature,
        raw_body=raw_body,
    )

    meta = _as_dict(payload.get("meta"))
    event_name = str(meta.get("event_name") or "").strip().lower()
    if not event_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing meta.event_name in LemonSqueezy webhook",
        )

    if event_name not in _LS_UPGRADE_EVENTS and event_name not in _LS_DOWNGRADE_EVENTS:
        return BillingWebhookResponse(
            provider="lemonsqueezy",
            event=event_name,
            status="ignored",
            changed=False,
        )

    custom_data = _as_dict(meta.get("custom_data"))
    data = _as_dict(payload.get("data"))
    attributes = _as_dict(data.get("attributes"))
    sub_status = str(attributes.get("status") or "").strip().lower()

    if event_name in _LS_DOWNGRADE_EVENTS or sub_status in _LS_INACTIVE_STATUSES:
        target_tier = "free"
    else:
        target_tier = _normalize_plan_tier(
            explicit_tier=custom_data.get("plan_tier"),
            fallback_hints=(
                attributes.get("variant_name"),
                attributes.get("product_name"),
            ),
        )

    return await _apply_workspace_plan_tier(
        session,
        provider="lemonsqueezy",
        event_name=event_name,
        raw_workspace_id=custom_data.get("workspace_id"),
        target_tier=target_tier,
    )


@router.post("/webhooks/razorpay", response_model=BillingWebhookResponse)
async def razorpay_webhook(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_razorpay_signature: Annotated[str | None, Header(alias="X-Razorpay-Signature")] = None,
) -> BillingWebhookResponse:
    """Verify Razorpay HMAC-SHA256 webhook and update Workspace.plan_tier idempotently."""
    raw_body = await request.body()
    secret = _resolve_webhook_secret(
        request,
        state_attr="razorpay_webhook_secret",
        env_var="RAZORPAY_WEBHOOK_SECRET",
    )
    payload = _verify_signed_json_payload(
        provider="Razorpay",
        secret=secret,
        signature_header=x_razorpay_signature,
        raw_body=raw_body,
    )

    event_name = str(payload.get("event") or "").strip().lower()
    if not event_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing event in Razorpay webhook",
        )

    if event_name not in _RZP_UPGRADE_EVENTS and event_name not in _RZP_DOWNGRADE_EVENTS:
        return BillingWebhookResponse(
            provider="razorpay",
            event=event_name,
            status="ignored",
            changed=False,
        )

    event_payload = _as_dict(payload.get("payload"))
    sub_entity = _as_dict(_as_dict(event_payload.get("subscription")).get("entity"))
    pay_entity = _as_dict(_as_dict(event_payload.get("payment")).get("entity"))
    paylink_entity = _as_dict(_as_dict(event_payload.get("payment_link")).get("entity"))

    # Razorpay emits `notes: []` when unset; `_as_dict` safely coerces non-dict values to {}.
    sub_notes = _as_dict(sub_entity.get("notes"))
    pay_notes = _as_dict(pay_entity.get("notes"))
    paylink_notes = _as_dict(paylink_entity.get("notes"))

    raw_workspace_id = (
        sub_notes.get("workspace_id")
        or pay_notes.get("workspace_id")
        or paylink_notes.get("workspace_id")
    )
    sub_status = str(sub_entity.get("status") or "").strip().lower()

    if event_name in _RZP_DOWNGRADE_EVENTS or sub_status in _RZP_INACTIVE_STATUSES:
        target_tier = "free"
    else:
        target_tier = _normalize_plan_tier(
            explicit_tier=(
                sub_notes.get("plan_tier")
                or pay_notes.get("plan_tier")
                or paylink_notes.get("plan_tier")
            ),
            fallback_hints=(
                sub_entity.get("plan_id"),
                pay_notes.get("plan_name"),
                paylink_notes.get("plan_name"),
                paylink_entity.get("description"),
            ),
        )

    return await _apply_workspace_plan_tier(
        session,
        provider="razorpay",
        event_name=event_name,
        raw_workspace_id=raw_workspace_id,
        target_tier=target_tier,
    )
