"""Workspace-scoped MCP API key management routes (HMAC-SHA256 hashed at rest)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_api_key_service, get_current_workspace_id, get_db_session
from sre.services.api_keys import (
    DEFAULT_API_KEY_SCOPES,
    ApiKeyNotFoundError,
    ApiKeySummary,
    ApiKeyValidationError,
    WorkspaceApiKeyService,
)

router = APIRouter(prefix="/v1/workspaces/api-keys", tags=["api-keys"])


class CreateApiKeyRequest(BaseModel):
    """Request payload for minting a scoped workspace API key."""

    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(default_factory=lambda: list(DEFAULT_API_KEY_SCOPES))
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class ApiKeyResponse(BaseModel):
    """Non-secret API key metadata (never exposes key_hash or raw token)."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class CreateApiKeyResponse(ApiKeyResponse):
    """One-time response including the plaintext `api_key` upon minting."""

    api_key: str


def _to_response(summary: ApiKeySummary) -> ApiKeyResponse:
    return ApiKeyResponse(
        id=summary.id,
        workspace_id=summary.workspace_id,
        name=summary.name,
        key_prefix=summary.key_prefix,
        scopes=summary.scopes,
        last_used_at=summary.last_used_at,
        expires_at=summary.expires_at,
        revoked_at=summary.revoked_at,
        created_at=summary.created_at,
    )


@router.get("", response_model=list[ApiKeyResponse])
async def list_workspace_api_keys(
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    api_key_service: Annotated[WorkspaceApiKeyService, Depends(get_api_key_service)],
) -> list[ApiKeyResponse]:
    """List scoped MCP/agent API keys for the authenticated workspace."""
    response.headers["Cache-Control"] = "no-store"
    try:
        summaries = await api_key_service.list_keys(session, workspace_id=workspace_id)
    except ApiKeyNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    return [_to_response(item) for item in summaries]


@router.post("", response_model=CreateApiKeyResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace_api_key(
    payload: CreateApiKeyRequest,
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    api_key_service: Annotated[WorkspaceApiKeyService, Depends(get_api_key_service)],
) -> CreateApiKeyResponse:
    """Mint a new scoped API key (defaults to read+draft). Raw key is returned once."""
    response.headers["Cache-Control"] = "no-store"
    try:
        minted = await api_key_service.mint_key(
            session,
            workspace_id=workspace_id,
            name=payload.name,
            scopes=payload.scopes,
            expires_in_days=payload.expires_in_days,
        )
    except ApiKeyNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found"
        ) from exc
    except ApiKeyValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    base = _to_response(minted.summary)
    return CreateApiKeyResponse(**base.model_dump(), api_key=minted.raw_key)


@router.delete("/{key_id}", response_model=ApiKeyResponse)
async def revoke_workspace_api_key(
    key_id: uuid.UUID,
    response: Response,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    api_key_service: Annotated[WorkspaceApiKeyService, Depends(get_api_key_service)],
) -> ApiKeyResponse:
    """Immediately revoke a workspace API key."""
    response.headers["Cache-Control"] = "no-store"
    try:
        summary = await api_key_service.revoke_key(
            session, workspace_id=workspace_id, key_id=key_id
        )
    except ApiKeyNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="API key not found"
        ) from exc
    return _to_response(summary)
