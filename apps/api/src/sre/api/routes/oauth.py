"""OAuth 2.0 PKCE start, callback, and Meta multi-page discovery/selection routes."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import (
    get_current_workspace_id,
    get_db_session,
    get_oauth_service,
    get_plan_quota_service,
)
from sre.api.schemas import OAuthStartResponse, SocialAccountResponse
from sre.db.models import PlatformKind, SocialAccount
from sre.services.byok import PlanQuotaService, WorkspaceNotFoundError
from sre.services.maintenance import QuotaExceededError
from sre.services.oauth import (
    MetaCandidateInfo,
    MetaDiscoveryResult,
    OAuthFlowError,
    OAuthSelectionNotFoundError,
    OAuthService,
)

router = APIRouter(prefix="/v1/oauth", tags=["oauth"])


class MetaCandidateResponse(BaseModel):
    """Safe public metadata for a discovered Meta Page or Instagram Business account."""

    external_account_id: str
    display_name: str
    account_handle: str | None
    platform: PlatformKind


class MetaDiscoveryResponse(BaseModel):
    """Multi-account Meta discovery payload containing an opaque 10-minute selection token."""

    status: Literal["selection_required"] = "selection_required"
    platform: PlatformKind
    selection_token: str
    expires_in_seconds: int
    candidates: list[MetaCandidateResponse]


class MetaSelectAccountsRequest(BaseModel):
    """Request body to connect chosen Meta Pages or Instagram Business accounts."""

    selection_token: str = Field(min_length=1, max_length=256)
    external_account_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1,
        max_length=100,
    )


def _to_account_response(account: SocialAccount) -> SocialAccountResponse:
    return SocialAccountResponse(
        account_id=account.id,
        platform=account.platform,
        external_account_id=account.external_account_id,
        display_name=account.display_name,
        account_handle=account.account_handle,
        status=account.status,
        token_expires_at=account.token_expires_at,
    )


def _to_candidate_response(candidate: MetaCandidateInfo) -> MetaCandidateResponse:
    return MetaCandidateResponse(
        external_account_id=candidate.external_account_id,
        display_name=candidate.display_name,
        account_handle=candidate.account_handle,
        platform=candidate.platform,
    )


def _to_discovery_response(discovery: MetaDiscoveryResult) -> MetaDiscoveryResponse:
    return MetaDiscoveryResponse(
        platform=discovery.platform,
        selection_token=discovery.selection_token,
        expires_in_seconds=discovery.expires_in_seconds,
        candidates=[_to_candidate_response(cand) for cand in discovery.candidates],
    )


@router.get("/meta/discover", response_model=MetaDiscoveryResponse)
async def discover_meta_oauth(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
    platform: Annotated[PlatformKind, Query()],
    code: Annotated[str, Query(min_length=1)],
    state: Annotated[str, Query(min_length=1)],
) -> MetaDiscoveryResponse:
    """Exchange Meta OAuth code and store encrypted pending Pages/IG accounts server-side."""
    try:
        discovery = await oauth_service.discover_meta_targets(
            workspace_id=workspace_id,
            platform=platform,
            code=code,
            state=state,
        )
    except OAuthFlowError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_discovery_response(discovery)


@router.get("/meta/candidates/{selection_token}", response_model=list[MetaCandidateResponse])
async def get_meta_candidates(
    selection_token: Annotated[str, Path(min_length=1, max_length=256)],
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
) -> list[MetaCandidateResponse]:
    """Return safe public metadata for pending Meta accounts strictly scoped to workspace_id."""
    try:
        candidates = await oauth_service.get_pending_meta_candidates(
            workspace_id=workspace_id,
            selection_token=selection_token,
        )
    except OAuthSelectionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except OAuthFlowError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return [_to_candidate_response(cand) for cand in candidates]


async def _load_active_account_keys(
    session: AsyncSession, *, workspace_id: uuid.UUID
) -> set[tuple[PlatformKind, str]]:
    stmt = select(SocialAccount.platform, SocialAccount.external_account_id).where(
        SocialAccount.workspace_id == workspace_id,
        SocialAccount.status == "active",
    )
    rows = (await session.execute(stmt)).all()
    return {(platform, ext_id) for platform, ext_id in rows}


@router.post("/meta/select", response_model=list[SocialAccountResponse])
async def select_meta_accounts(
    payload: MetaSelectAccountsRequest,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
    plan_quota: Annotated[PlanQuotaService, Depends(get_plan_quota_service)],
) -> list[SocialAccountResponse]:
    """Connect chosen Meta Pages or Instagram accounts and consume the one-time selection token."""
    try:
        pending_candidates = await oauth_service.get_pending_meta_candidates(
            workspace_id=workspace_id,
            selection_token=payload.selection_token,
        )
    except OAuthFlowError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    existing_active = await _load_active_account_keys(session, workspace_id=workspace_id)
    requested_ids = set(payload.external_account_ids)
    new_slots_needed = sum(
        1
        for cand in pending_candidates
        if cand.external_account_id in requested_ids
        and (cand.platform, cand.external_account_id) not in existing_active
    )
    if new_slots_needed > 0:
        try:
            await plan_quota.enforce_account_limit(
                session,
                workspace_id=workspace_id,
                additional=new_slots_needed,
            )
        except WorkspaceNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc

    try:
        accounts = await oauth_service.connect_selected_meta_targets(
            session,
            workspace_id=workspace_id,
            selection_token=payload.selection_token,
            external_account_ids=payload.external_account_ids,
        )
    except OAuthFlowError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return [_to_account_response(account) for account in accounts]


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


@router.get("/{platform}/callback", response_model=SocialAccountResponse | MetaDiscoveryResponse)
async def oauth_callback(
    platform: PlatformKind,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    oauth_service: Annotated[OAuthService, Depends(get_oauth_service)],
    plan_quota: Annotated[PlanQuotaService, Depends(get_plan_quota_service)],
    code: Annotated[str, Query(min_length=1)],
    state: Annotated[str, Query(min_length=1)],
    multi_select: Annotated[bool, Query()] = False,
) -> SocialAccountResponse | MetaDiscoveryResponse:
    """Validate CSRF state, exchange code, and store encrypted OAuth credentials or pending candidates."""
    if multi_select and platform in (PlatformKind.FACEBOOK, PlatformKind.INSTAGRAM):
        try:
            discovery = await oauth_service.discover_meta_targets(
                workspace_id=workspace_id,
                platform=platform,
                code=code,
                state=state,
            )
        except OAuthFlowError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return _to_discovery_response(discovery)

    existing_active = await _load_active_account_keys(session, workspace_id=workspace_id)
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

    if (account.platform, account.external_account_id) not in existing_active:
        try:
            await plan_quota.enforce_account_limit(
                session,
                workspace_id=workspace_id,
                additional=0,
            )
        except WorkspaceNotFoundError as exc:
            await session.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except QuotaExceededError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc

    return _to_account_response(account)
