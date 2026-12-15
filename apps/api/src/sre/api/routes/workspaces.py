"""Workspace bootstrap, signed session login, and social account routes."""

from __future__ import annotations

import hmac
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.api.deps import get_app_settings, get_current_workspace_id, get_db_session
from sre.api.schemas import (
    BootstrapWorkspaceRequest,
    SocialAccountResponse,
    WorkspaceSummaryResponse,
)
from sre.core.config import Settings
from sre.core.security import (
    SessionTokenError,
    create_session_token,
    resolve_auth_secret,
    verify_session_token,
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


async def _upsert_user_workspace_summary(
    session: AsyncSession,
    *,
    settings: Settings,
    email: str,
    display_name: str,
    workspace_name: str,
    strict_auth: bool,
) -> WorkspaceSummaryResponse:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        user = User(email=email, display_name=display_name)
        session.add(user)
        await session.flush()

    workspace = (
        await session.execute(select(Workspace).where(Workspace.owner_user_id == user.id).limit(1))
    ).scalar_one_or_none()
    if workspace is None:
        workspace = Workspace(name=workspace_name, owner_user_id=user.id)
        session.add(workspace)
        await session.flush()

    accounts = list(
        (
            await session.execute(
                select(SocialAccount).where(SocialAccount.workspace_id == workspace.id)
            )
        ).scalars()
    )
    try:
        secret = resolve_auth_secret(
            settings.auth_secret_key.get_secret_value(),
            fallback_seed=settings.token_encryption_key.get_secret_value(),
            require_explicit=strict_auth,
        )
    except SessionTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    token = create_session_token(
        user_id=user.id,
        workspace_id=workspace.id,
        email=user.email,
        secret=secret,
        ttl_seconds=settings.auth_token_ttl_seconds,
    )
    return WorkspaceSummaryResponse(
        workspace_id=workspace.id,
        name=workspace.name,
        accounts=[_to_account_summary(a) for a in accounts],
        access_token=token,
        auth_required=strict_auth,
    )


@router.post("/session", response_model=WorkspaceSummaryResponse)
async def create_authenticated_session(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    payload: BootstrapWorkspaceRequest,
) -> WorkspaceSummaryResponse:
    """Authenticate an operator/creator and issue a signed workspace session JWT."""
    strict_auth = settings.auth_require_login or settings.app_env == "production"
    expected_passcode = settings.auth_passcode.get_secret_value()
    if strict_auth and not expected_passcode:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AUTH_PASSCODE must be configured when strict login is enabled",
        )
    if expected_passcode and not hmac.compare_digest(payload.passcode, expected_passcode):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid studio passcode",
        )

    return await _upsert_user_workspace_summary(
        session,
        settings=settings,
        email=payload.email,
        display_name=payload.display_name,
        workspace_name=payload.workspace_name,
        strict_auth=strict_auth,
    )


@router.post("/bootstrap", response_model=WorkspaceSummaryResponse)
async def bootstrap_workspace(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    payload: BootstrapWorkspaceRequest | None = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> WorkspaceSummaryResponse:
    """Fetch/create creator workspace (requires valid JWT when strict login is enabled)."""
    strict_auth = settings.auth_require_login or settings.app_env == "production"
    if strict_auth:
        if not authorization:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in required to access workspace",
            )
        scheme, _, raw_token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not raw_token.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Authorization header",
            )
        try:
            secret = resolve_auth_secret(
                settings.auth_secret_key.get_secret_value(),
                fallback_seed=settings.token_encryption_key.get_secret_value(),
                require_explicit=True,
            )
            claims = verify_session_token(raw_token, secret=secret)
        except SessionTokenError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        ws = (
            await session.execute(
                select(Workspace).where(
                    Workspace.id == claims.workspace_id,
                    Workspace.owner_user_id == claims.user_id,
                )
            )
        ).scalar_one_or_none()
        if ws is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
        accounts = list(
            (
                await session.execute(
                    select(SocialAccount).where(SocialAccount.workspace_id == ws.id)
                )
            ).scalars()
        )
        return WorkspaceSummaryResponse(
            workspace_id=ws.id,
            name=ws.name,
            accounts=[_to_account_summary(a) for a in accounts],
            access_token=raw_token.strip(),
            auth_required=True,
        )

    req = payload or BootstrapWorkspaceRequest()
    return await _upsert_user_workspace_summary(
        session,
        settings=settings,
        email=req.email,
        display_name=req.display_name,
        workspace_name=req.workspace_name,
        strict_auth=False,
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


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_workspace_account(
    account_id: uuid.UUID,
    workspace_id: Annotated[uuid.UUID, Depends(get_current_workspace_id)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    """Disconnect and purge an encrypted social account scoped strictly to workspace_id."""
    stmt = select(SocialAccount).where(
        SocialAccount.id == account_id,
        SocialAccount.workspace_id == workspace_id,
    )
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connected social account not found in workspace",
        )
    await session.delete(account)
    await session.flush()
