"""Post preparation, variant editing, publishing, and execution routes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import (
    get_current_workspace_id,
    get_db_session,
    get_plan_quota_service,
    get_post_service,
    get_publish_orchestrator,
)
from sre.api.schemas import (
    BatchScheduleRequest,
    PostReviewResponse,
    PreparePostRequest,
    PublishPostRequest,
    ReschedulePostRequest,
    RetryVariantRequest,
    UpdateVariantRequest,
    VariantResponse,
)
from sre.db.models import PlatformKind, Post, PostVariant, UserMode
from sre.services.byok import PlanQuotaService, WorkspaceNotFoundError
from sre.services.maintenance import QuotaExceededError
from sre.services.posts import (
    BatchScheduleEntry,
    PostConflictError,
    PostNotFoundError,
    PostService,
    PostValidationError,
)
from sre.services.publisher import PublishOrchestrator

router = APIRouter(prefix="/v1/posts", tags=["posts"])


def _to_variant_response(variant: PostVariant) -> VariantResponse:
    pending = variant.pending_data or {}
    raw_warnings = pending.get("packaging_warnings")
    packaging_warnings = [str(w) for w in raw_warnings] if isinstance(raw_warnings, list) else []
    raw_note = pending.get("delivery_note")
    delivery_note = str(raw_note) if isinstance(raw_note, str) and raw_note.strip() else None
    return VariantResponse(
        id=variant.id,
        platform=variant.platform,
        social_account_id=variant.social_account_id,
        is_enabled=variant.is_enabled,
        adapted_text=variant.adapted_text,
        title=variant.title,
        seo_keywords=list(variant.seo_keywords),
        alt_text=variant.alt_text,
        cover_asset_id=variant.cover_asset_id,
        thumb_offset_ms=variant.thumb_offset_ms,
        structure_tags=dict(variant.structure_tags),
        compatibility=dict(variant.compatibility),
        publish_status=variant.publish_status,
        idempotency_key=variant.idempotency_key,
        scheduled_for=variant.scheduled_for,
        external_post_id=variant.external_post_id,
        release_url=variant.release_url,
        error_code=variant.error_code,
        error_message=variant.error_message,
        packaging_warnings=packaging_warnings,
        delivery_note=delivery_note,
    )


def _to_post_response(post: Post) -> PostReviewResponse:
    return PostReviewResponse(
        id=post.id,
        workspace_id=post.workspace_id,
        mode=post.mode,
        raw_text=post.raw_text,
        source_url=post.source_url,
        made_with_ai=post.made_with_ai,
        status=post.status,
        created_at=post.created_at,
        variants=[_to_variant_response(v) for v in post.variants],
    )


@router.get("", response_model=list[PostReviewResponse])
async def list_posts(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    scheduled_from: Annotated[datetime | None, Query()] = None,
    scheduled_to: Annotated[datetime | None, Query()] = None,
) -> list[PostReviewResponse]:
    """List workspace posts and per-platform states ordered newest-first."""
    posts = await post_service.list_posts(
        session,
        workspace_id=workspace_id,
        limit=limit,
        scheduled_from=scheduled_from,
        scheduled_to=scheduled_to,
    )
    return [_to_post_response(p) for p in posts]


@router.post("/batch-schedule", response_model=list[PostReviewResponse])
async def batch_schedule_posts(
    payload: BatchScheduleRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> list[PostReviewResponse]:
    """Atomically validate and schedule 1..50 posts (all-or-nothing)."""
    entries = [
        BatchScheduleEntry(post_id=item.post_id, scheduled_for=item.scheduled_for)
        for item in payload.items
    ]
    try:
        posts = await post_service.batch_schedule_posts(
            session,
            workspace_id=workspace_id,
            entries=entries,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return [_to_post_response(p) for p in posts]


@router.post("/prepare", response_model=PostReviewResponse, status_code=status.HTTP_201_CREATED)
async def prepare_post(
    payload: PreparePostRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
    plan_quota: Annotated[PlanQuotaService, Depends(get_plan_quota_service)],
) -> PostReviewResponse:
    """Create a post and run compatibility/mode preparation across target platforms."""
    if payload.mode != UserMode.EXACT:
        try:
            await plan_quota.consume_ai_prepare(session, workspace_id=workspace_id, amount=1)
        except WorkspaceNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc

    try:
        post = await post_service.prepare_post(
            session,
            workspace_id=workspace_id,
            mode=payload.mode,
            raw_text=payload.raw_text,
            source_url=payload.source_url,
            media_asset_ids=payload.media_asset_ids,
            target_platforms=payload.target_platforms,
            target_account_ids=payload.target_account_ids,
            made_with_ai=payload.made_with_ai,
            platform_titles=payload.platform_titles,
        )
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return _to_post_response(post)


@router.get("/{post_id}", response_model=PostReviewResponse)
async def get_post(
    post_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> PostReviewResponse:
    """Fetch a post and its per-platform variants."""
    try:
        post = await post_service.get_post(session, workspace_id=workspace_id, post_id=post_id)
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_post_response(post)


@router.patch("/{post_id}/variants/{platform}", response_model=VariantResponse)
async def update_variant(
    post_id: uuid.UUID,
    platform: PlatformKind,
    payload: UpdateVariantRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> VariantResponse:
    """Edit a single platform variant and re-validate compatibility rules."""
    try:
        variant = await post_service.update_variant(
            session,
            workspace_id=workspace_id,
            post_id=post_id,
            platform=platform,
            is_enabled=payload.is_enabled,
            adapted_text=payload.adapted_text,
            title=payload.title,
            seo_keywords=payload.seo_keywords,
            alt_text=payload.alt_text,
            cover_asset_id=payload.cover_asset_id,
            clear_cover=payload.clear_cover,
            thumb_offset_ms=payload.thumb_offset_ms,
            clear_thumb_offset=payload.clear_thumb_offset,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return _to_variant_response(variant)


@router.patch("/{post_id}/variants/id/{variant_id}", response_model=VariantResponse)
async def update_variant_by_id(
    post_id: uuid.UUID,
    variant_id: uuid.UUID,
    payload: UpdateVariantRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> VariantResponse:
    """Edit a specific account variant by ID and re-validate compatibility rules."""
    try:
        variant = await post_service.update_variant(
            session,
            workspace_id=workspace_id,
            post_id=post_id,
            variant_id=variant_id,
            is_enabled=payload.is_enabled,
            adapted_text=payload.adapted_text,
            title=payload.title,
            seo_keywords=payload.seo_keywords,
            alt_text=payload.alt_text,
            cover_asset_id=payload.cover_asset_id,
            clear_cover=payload.clear_cover,
            thumb_offset_ms=payload.thumb_offset_ms,
            clear_thumb_offset=payload.clear_thumb_offset,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return _to_variant_response(variant)


@router.post("/{post_id}/publish", response_model=PostReviewResponse)
async def publish_post(
    post_id: uuid.UUID,
    payload: PublishPostRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
    orchestrator: Annotated[PublishOrchestrator, Depends(get_publish_orchestrator)],
) -> PostReviewResponse:
    """Schedule (or immediately run) enabled variants cleanly with idempotency keys."""
    try:
        post = await post_service.schedule_post(
            session,
            workspace_id=workspace_id,
            post_id=post_id,
            scheduled_for=payload.scheduled_for,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    await session.commit()

    if payload.execute_now:
        for variant in post.variants:
            if variant.is_enabled:
                await orchestrator.execute_variant(
                    session, workspace_id=workspace_id, variant_id=variant.id
                )
        post = await post_service.get_post(session, workspace_id=workspace_id, post_id=post.id)

    return _to_post_response(post)


@router.patch("/{post_id}/schedule", response_model=PostReviewResponse)
async def reschedule_post(
    post_id: uuid.UUID,
    payload: ReschedulePostRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> PostReviewResponse:
    """Reschedule a draft, scheduled, or failed post to a future UTC timestamp."""
    try:
        post = await post_service.reschedule_post(
            session,
            workspace_id=workspace_id,
            post_id=post_id,
            scheduled_for=payload.scheduled_for,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PostValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return _to_post_response(post)


@router.delete("/{post_id}/schedule", response_model=PostReviewResponse)
async def unschedule_post(
    post_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
) -> PostReviewResponse:
    """Move SCHEDULED variants cleanly back to DRAFT while protecting in-flight runs."""
    try:
        post = await post_service.unschedule_post(
            session,
            workspace_id=workspace_id,
            post_id=post_id,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_post_response(post)


@router.post("/variants/{variant_id}/step", response_model=VariantResponse)
async def step_variant_execution(
    variant_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    orchestrator: Annotated[PublishOrchestrator, Depends(get_publish_orchestrator)],
) -> VariantResponse:
    """Advance an async scheduled/pending variant (invoked by durable job worker)."""
    try:
        variant = await orchestrator.execute_variant(
            session, workspace_id=workspace_id, variant_id=variant_id
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_variant_response(variant)


@router.post("/variants/{variant_id}/retry", response_model=VariantResponse)
async def retry_variant_execution(
    variant_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    post_service: Annotated[PostService, Depends(get_post_service)],
    orchestrator: Annotated[PublishOrchestrator, Depends(get_publish_orchestrator)],
    payload: RetryVariantRequest | None = None,
) -> VariantResponse:
    """Safely retry a failed variant with UNKNOWN_OUTCOME double-post protection."""
    try:
        variant = await post_service.retry_variant(
            session,
            workspace_id=workspace_id,
            variant_id=variant_id,
            orchestrator=orchestrator,
            allow_unknown_override=payload.allow_unknown_override if payload else False,
        )
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PostConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_variant_response(variant)
