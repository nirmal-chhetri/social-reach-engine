"""OAuth 2.0 PKCE start and callback routes for connecting social accounts."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_current_workspace_id, get_db_session, get_oauth_service
from sre.api.schemas import OAuthStartResponse, SocialAccountResponse
from sre.db.models import PlatformKind
from sre.services.oauth import OAuthFlowError, OAuthService

router = APIRouter(prefix="/v1/oauth", tags=["oauth"])


@router.get("/{platform}/start", response_model=OAuthStartResponse)
async def oauth_start(
    platform: PlatformKind,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
) -> OAuthStartResponse:
    """Initiate an OAuth 2.0 PKCE flow and return the authorization URL."""
    try:
        url, state = await oauth_service.start_oauth(workspace_id=workspace_id, platform=platform)
    except OAuthFlowError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return OAuthStartResponse(platform=platform, authorize_url=url, state=state)


@router.get("/{platform}/callback", response_model=SocialAccountResponse)
async def oauth_callback(
    platform: PlatformKind,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
    code: str = Query(min_length=1),
    state: str = Query(min_length=1),
) -> SocialAccountResponse:
    """Validate CSRF state, exchange code, and store encrypted OAuth credentials."""
    try:
        account = await oauth_service.handle_callback(
            session,
            workspace_id=workspace_id,
            platform=platform,
            code=code,
            state=state,
        )
    except OAuthFlowError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return SocialAccountResponse(
        account_id=account.id,
        platform=account.platform,
        external_account_id=account.external_account_id,
        display_name=account.display_name,
        account_handle=account.account_handle,
        status=account.status,
        token_expires_at=account.token_expires_at,
    )
