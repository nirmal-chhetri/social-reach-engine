"""Workspace bootstrap and connected social channel listing routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_current_workspace_id, get_db_session
from sre.api.schemas import (
    BootstrapWorkspaceRequest,
    SocialAccountResponse,
    WorkspaceSummaryResponse,
)
from sre.db.models import SocialAccount, User, Workspace

router = APIRouter(prefix="/v1/workspaces", tags=["workspaces"])


def _to_account_summary(account: SocialAccount) -> SocialAccountResponse:
    return SocialAccountResponse(
        account_id=account.id,
        platform=account.platform,
        external_account_id=account.external_account_id,
        display_name=account.display_name,
        account_handle=account.account_handle,
        status=account.status,
        token_expires_at=account.token_expires_at,
    )


@router.post("/bootstrap", response_model=WorkspaceSummaryResponse)
async def bootstrap_workspace(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payload: BootstrapWorkspaceRequest | None = None,
) -> WorkspaceSummaryResponse:
    """Idempotently fetch or create the Phase 1 creator workspace and list channel status."""
    req = payload or BootstrapWorkspaceRequest()
    user = (await session.execute(select(User).where(User.email == req.email))).scalar_one_or_none()
    if user is None:
        user = User(email=req.email, display_name=req.display_name)
        session.add(user)
        await session.flush()

    workspace = (
        await session.execute(select(Workspace).where(Workspace.owner_user_id == user.id).limit(1))
    ).scalar_one_or_none()
    if workspace is None:
        workspace = Workspace(name=req.workspace_name, owner_user_id=user.id)
        session.add(workspace)
        await session.flush()

    accounts = list(
        (
            await session.execute(
                select(SocialAccount).where(SocialAccount.workspace_id == workspace.id)
            )
        ).scalars()
    )
    return WorkspaceSummaryResponse(
        workspace_id=workspace.id,
        name=workspace.name,
        accounts=[_to_account_summary(a) for a in accounts],
    )


@router.get("/accounts", response_model=list[SocialAccountResponse])
async def list_workspace_accounts(
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[SocialAccountResponse]:
    """List connected social accounts for the active workspace."""
    accounts = list(
        (
            await session.execute(
                select(SocialAccount).where(SocialAccount.workspace_id == workspace_id)
            )
        ).scalars()
    )
    return [_to_account_summary(a) for a in accounts]
