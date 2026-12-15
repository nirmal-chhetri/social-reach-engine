"""Workspace BYOK AI key management routes (AES-256-GCM + tenant AAD)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_byok_service, get_current_workspace_id, get_db_session
from sre.core.security import VaultError
from sre.services.byok import (
    ByokValidationError,
    WorkspaceByokService,
    WorkspaceByokStatus,
    WorkspaceNotFoundError,
)

router = APIRouter(prefix="/v1/workspaces/byok", tags=["byok"])


class WorkspaceByokStatusResponse(BaseModel):
    """Non-secret workspace plan tier and BYOK key configuration flags."""

    plan_tier: str
    has_gemini_key: bool
    has_groq_key: bool


class UpdateWorkspaceByokRequest(BaseModel):
    """Optional BYOK key update request (blank clears key; omitted/None leaves unchanged)."""

    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None


def _to_status_response(status_obj: WorkspaceByokStatus) -> WorkspaceByokStatusResponse:
    return WorkspaceByokStatusResponse(
        plan_tier=status_obj.plan_tier,
        has_gemini_key=status_obj.has_gemini_key,
        has_groq_key=status_obj.has_groq_key,
    )


@router.get("", response_model=WorkspaceByokStatusResponse)
async def get_workspace_byok_status(
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    byok_service: Annotated[WorkspaceByokService, Depends(get_byok_service)],
) -> WorkspaceByokStatusResponse:
    """Return plan tier and boolean indicators of whether BYOK keys are configured."""
    response.headers["Cache-Control"] = "no-store"
    try:
        status_obj = await byok_service.get_status(session, workspace_id=workspace_id)
    except WorkspaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    return _to_status_response(status_obj)


@router.put("", response_model=WorkspaceByokStatusResponse)
async def update_workspace_byok_keys(
    payload: UpdateWorkspaceByokRequest,
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    byok_service: Annotated[WorkspaceByokService, Depends(get_byok_service)],
) -> WorkspaceByokStatusResponse:
    """Save, update, or selectively clear encrypted workspace BYOK API keys."""
    response.headers["Cache-Control"] = "no-store"
    try:
        status_obj = await byok_service.update_keys(
            session,
            workspace_id=workspace_id,
            gemini_api_key=(
                payload.gemini_api_key.get_secret_value()
                if payload.gemini_api_key is not None
                else None
            ),
            groq_api_key=(
                payload.groq_api_key.get_secret_value()
                if payload.groq_api_key is not None
                else None
            ),
        )
    except WorkspaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    except ByokValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except VaultError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to encrypt workspace BYOK credentials",
        ) from exc
    return _to_status_response(status_obj)


@router.delete("", response_model=WorkspaceByokStatusResponse)
async def delete_workspace_byok_keys(
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    byok_service: Annotated[WorkspaceByokService, Depends(get_byok_service)],
) -> WorkspaceByokStatusResponse:
    """Purge both encrypted BYOK keys for the active workspace."""
    response.headers["Cache-Control"] = "no-store"
    try:
        status_obj = await byok_service.delete_keys(session, workspace_id=workspace_id)
    except WorkspaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    return _to_status_response(status_obj)
