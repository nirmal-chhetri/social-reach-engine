"""Direct-to-R2 presigned upload and verification routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import DualLLMClient, LLMUnavailableError
from sre.adapters.storage.local import LocalDiskStorageClient, LocalStorageError
from sre.adapters.storage.r2 import StorageClientProtocol, StorageNotConfiguredError
from sre.api.deps import (
    get_app_settings,
    get_current_workspace_id,
    get_db_session,
    get_llm_client,
    get_media_service,
    get_storage_client,
)
from sre.api.schemas import (
    CompleteMediaRequest,
    CompleteMediaResponse,
    PresignMediaRequest,
    PresignMediaResponse,
    TranscribeMediaRequest,
    TranscribeMediaResponse,
)
from sre.core.config import Settings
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
    payload: CompleteMediaRequest | None = None,
) -> CompleteMediaResponse:
    """Verify object existence in Cloudflare R2 and mark asset ready for publishing."""
    try:
        verified = await media_service.complete_upload(
            session,
            workspace_id=workspace_id,
            asset_id=asset_id,
            width=payload.width if payload else None,
            height=payload.height if payload else None,
            duration_sec=payload.duration_sec if payload else None,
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
        width=verified.width,
        height=verified.height,
        duration_sec=verified.duration_sec,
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


def _require_local_storage(storage: StorageClientProtocol) -> LocalDiskStorageClient:
    if not isinstance(storage, LocalDiskStorageClient):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Local storage endpoints are disabled",
        )
    return storage


@router.put("/local/{object_key:path}")
async def put_local_media_object(
    object_key: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
    exp: int = Query(...),
    sig: str = Query(...),
) -> dict[str, object]:
    """Receive signed direct PUT uploads when STORAGE_BACKEND=local in development."""
    local = _require_local_storage(storage)
    if not local.verify_signature(r2_key=object_key, method="PUT", exp=exp, sig=sig):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired local upload signature",
        )
    body = await request.body()
    if not body or len(body) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Uploaded file missing or exceeds byte size limit",
        )
    content_type = request.headers.get("Content-Type", "application/octet-stream").split(";")[0]
    try:
        local.write_uploaded_object(r2_key=object_key, content=body, content_type=content_type)
    except LocalStorageError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"stored": True, "byte_size": len(body)}


@router.get("/local/{object_key:path}")
async def get_local_media_object(
    object_key: str,
    storage: Annotated[StorageClientProtocol, Depends(get_storage_client)],
    exp: int = Query(...),
    sig: str = Query(...),
) -> Response:
    """Serve signed local dev media objects without exposing arbitrary paths."""
    local = _require_local_storage(storage)
    if not local.verify_signature(r2_key=object_key, method="GET", exp=exp, sig=sig):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired local read signature",
        )
    info = local.verify_uploaded_object(r2_key=object_key)
    raw = local.read_object_bytes(r2_key=object_key)
    if info is None or raw is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Local object not found")
    return Response(content=raw, media_type=info.content_type)
