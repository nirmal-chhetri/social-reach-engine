"""Direct-to-R2 presigned upload and verification routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_current_workspace_id, get_db_session, get_media_service
from sre.api.schemas import (
    CompleteMediaResponse,
    PresignMediaRequest,
    PresignMediaResponse,
)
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
    except MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return CompleteMediaResponse(
        asset_id=verified.asset_id,
        r2_key=verified.r2_key,
        byte_size=verified.byte_size,
        mime_type=verified.mime_type,
        public_url=verified.public_url,
        upload_verified=verified.upload_verified,
    )
