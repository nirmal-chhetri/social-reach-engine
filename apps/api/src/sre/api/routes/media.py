"""Direct-to-R2 presigned upload and verification routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import DualLLMClient, LLMUnavailableError
from sre.adapters.storage.r2 import StorageNotConfiguredError
from sre.api.deps import (
    get_current_workspace_id,
    get_db_session,
    get_llm_client,
    get_media_service,
)
from sre.api.schemas import (
    CompleteMediaResponse,
    PresignMediaRequest,
    PresignMediaResponse,
    TranscribeMediaRequest,
    TranscribeMediaResponse,
)
from sre.services.maintenance import GROQ_DAILY_REQUEST_LIMIT, QuotaExceededError, QuotaGuard
from sre.services.media import MediaNotFoundError, MediaService, MediaValidationError

router = APIRouter(prefix="/v1/media", tags=["media"])


@router.post(
    "/presign",
    response_model=PresignMediaResponse,
    status_code=status.HTTP_201_CREATED,
)
async def presign_media_upload(
    payload: PresignMediaRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    media_service: Annotated[MediaService, Depends(get_media_service)],
) -> PresignMediaResponse:
    """Issue a short-lived R2 presigned PUT URL and record a pending media asset."""
    try:
        result = await media_service.initiate_presigned_upload(
            session,
            workspace_id=workspace_id,
            filename=payload.filename,
            mime_type=payload.mime_type,
            byte_size=payload.byte_size,
        )
    except MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except StorageNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return PresignMediaResponse(
        asset_id=result.asset_id,
        r2_key=result.r2_key,
        upload_url=result.upload_url,
        expires_in_sec=result.expires_in_sec,
    )


@router.post("/{asset_id}/complete", response_model=CompleteMediaResponse)
async def complete_media_upload(
    asset_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    media_service: Annotated[MediaService, Depends(get_media_service)],
) -> CompleteMediaResponse:
    """Verify object existence in Cloudflare R2 and mark asset ready for publishing."""
    try:
        verified = await media_service.complete_upload(
            session, workspace_id=workspace_id, asset_id=asset_id
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except StorageNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return CompleteMediaResponse(
        asset_id=verified.asset_id,
        r2_key=verified.r2_key,
        byte_size=verified.byte_size,
        mime_type=verified.mime_type,
        public_url=verified.public_url,
        upload_verified=verified.upload_verified,
    )


@router.post("/{asset_id}/transcribe", response_model=TranscribeMediaResponse)
async def transcribe_media_asset(
    request: Request,
    asset_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    media_service: Annotated[MediaService, Depends(get_media_service)],
    llm_client: Annotated[DualLLMClient, Depends(get_llm_client)],
    payload: TranscribeMediaRequest | None = None,
) -> TranscribeMediaResponse:
    """Run Groq whisper-large-v3-turbo to extract transcript and store .srt captions in R2."""
    quota_guard: QuotaGuard = request.app.state.quota_guard
    try:
        await quota_guard.consume(
            bucket="groq_whisper_req", amount=1, limit=GROQ_DAILY_REQUEST_LIMIT
        )
        asset, srt = await media_service.transcribe_asset(
            session,
            workspace_id=workspace_id,
            asset_id=asset_id,
            llm_client=llm_client,
            language=payload.language if payload else None,
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except (StorageNotConfiguredError, LLMUnavailableError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc

    return TranscribeMediaResponse(
        asset_id=asset.id,
        transcript_text=asset.transcript_text or "",
        subtitle_r2_key=asset.subtitle_r2_key or "",
        srt_content=srt,
        duration_sec=asset.duration_sec,
    )
