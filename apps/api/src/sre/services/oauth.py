"""OAuth 2.0 PKCE state store, authorization URL builders, and encrypted account linking."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.meta import META_GRAPH_API_VERSION
from sre.core.config import Settings
from sre.db.models import PlatformKind, SocialAccount
from sre.services.vault import SocialAccountVaultService

_STATE_TTL_SECONDS = 600


class OAuthFlowError(ValueError):
    """Raised when OAuth state validation, code exchange, or profile lookup fails."""


@dataclass(frozen=True)
class OAuthStateRecord:
    """Short-lived state payload binding an OAuth callback to its workspace and PKCE verifier."""

    workspace_id: uuid.UUID
    platform: PlatformKind
    code_verifier: str
    redirect_uri: str


class OAuthStateStore:
    """Stores one-time PKCE state entries in Redis (with in-memory TTL fallback)."""

    def __init__(self, redis_client: Any | None = None) -> None:
        self._redis = redis_client
        self._local: dict[str, tuple[float, OAuthStateRecord]] = {}

    async def save(self, state: str, record: OAuthStateRecord) -> None:
        payload = json.dumps(
            {
                "workspace_id": str(record.workspace_id),
                "platform": record.platform.value,
                "code_verifier": record.code_verifier,
                "redirect_uri": record.redirect_uri,
            }
        )
        if self._redis is not None:
            await self._redis.set(f"oauth_state:{state}", payload, ex=_STATE_TTL_SECONDS)
            return
        self._local[state] = (time.monotonic() + _STATE_TTL_SECONDS, record)

    async def consume(self, state: str) -> OAuthStateRecord | None:
        if self._redis is not None:
            key = f"oauth_state:{state}"
            raw = await self._redis.get(key)
            if raw is not None:
                await self._redis.delete(key)
            if raw is None:
                return None
            data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
            return OAuthStateRecord(
                workspace_id=uuid.UUID(str(data["workspace_id"])),
                platform=PlatformKind(str(data["platform"])),
                code_verifier=str(data["code_verifier"]),
                redirect_uri=str(data["redirect_uri"]),
            )

        entry = self._local.pop(state, None)
        if entry is None:
            return None
        expires_at, record = entry
        if time.monotonic() > expires_at:
            return None
        return record


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class OAuthService:
    """PKCE-hardened OAuth 2.0 handshake and encrypted Vault persistence."""

    def __init__(
        self,
        *,
        settings: Settings,
        http_client: httpx.AsyncClient,
        vault_service: SocialAccountVaultService,
        state_store: OAuthStateStore,
    ) -> None:
        self._settings = settings
        self._http = http_client
        self._vault_service = vault_service
        self._states = state_store

    def _redirect_uri(self, platform: PlatformKind) -> str:
        base = self._settings.frontend_url.rstrip("/")
        return f"{base}/integrations/social/{platform.value}"

    async def start_oauth(
        self, *, workspace_id: uuid.UUID, platform: PlatformKind
    ) -> tuple[str, str]:
        """Generate authorization URL, PKCE challenge, and ephemeral state token."""
        if platform == PlatformKind.X:
            raise OAuthFlowError("X uses Phase 1 Assisted Web Intent and needs no OAuth connection")

        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = _pkce_challenge(verifier)
        redirect_uri = self._redirect_uri(platform)

        if platform == PlatformKind.LINKEDIN:
            if not self._settings.linkedin_client_id.strip():
                raise OAuthFlowError(
                    "LinkedIn OAuth is not configured: set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in apps/api/.env and restart the backend."
                )
            params = {
                "response_type": "code",
                "client_id": self._settings.linkedin_client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": "openid profile w_member_social",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            url = f"https://www.linkedin.com/oauth/v2/authorization?{urlencode(params)}"
        elif platform in (PlatformKind.INSTAGRAM, PlatformKind.FACEBOOK):
            if not self._settings.meta_app_id.strip():
                raise OAuthFlowError(
                    "Meta OAuth is not configured: set META_APP_ID and META_APP_SECRET in apps/api/.env and restart the backend."
                )
            scopes = (
                "instagram_basic,pages_show_list,pages_read_engagement,"
                "instagram_content_publish,instagram_manage_insights"
                if platform == PlatformKind.INSTAGRAM
                else "pages_show_list,pages_manage_posts,pages_read_engagement,read_insights"
            )
            params = {
                "client_id": self._settings.meta_app_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": scopes,
                "auth_type": "rerequest",
            }
            url = f"https://www.facebook.com/{META_GRAPH_API_VERSION}/dialog/oauth?{urlencode(params)}"
        elif platform == PlatformKind.YOUTUBE:
            if not self._settings.google_client_id.strip():
                raise OAuthFlowError(
                    "YouTube OAuth is not configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in apps/api/.env and restart the backend."
                )
            params = {
                "client_id": self._settings.google_client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
                "scope": (
                    "https://www.googleapis.com/auth/youtube.upload "
                    "https://www.googleapis.com/auth/youtube.readonly "
                    "https://www.googleapis.com/auth/userinfo.profile"
                ),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
        else:
            raise OAuthFlowError(f"OAuth flow not implemented for {platform.value}")

        await self._states.save(
            state,
            OAuthStateRecord(
                workspace_id=workspace_id,
                platform=platform,
                code_verifier=verifier,
                redirect_uri=redirect_uri,
            ),
        )
        return url, state

    async def handle_callback(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        code: str,
        state: str,
    ) -> SocialAccount:
        """Consume CSRF state, exchange code for tokens, fetch profile, and store encrypted."""
        record = await self._states.consume(state)
        if record is None or record.workspace_id != workspace_id or record.platform != platform:
            raise OAuthFlowError("Invalid, expired, or workspace-mismatched OAuth state")

        if platform == PlatformKind.LINKEDIN:
            return await self._finish_linkedin(session, record=record, code=code)
        if platform in (PlatformKind.INSTAGRAM, PlatformKind.FACEBOOK):
            return await self._finish_meta(session, record=record, code=code)
        if platform == PlatformKind.YOUTUBE:
            return await self._finish_youtube(session, record=record, code=code)
        raise OAuthFlowError(f"OAuth callback not supported for {platform.value}")

    async def _finish_linkedin(
        self, session: AsyncSession, *, record: OAuthStateRecord, code: str
    ) -> SocialAccount:
        token_resp = await self._http.post(
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": record.redirect_uri,
                "client_id": self._settings.linkedin_client_id,
                "client_secret": self._settings.linkedin_client_secret.get_secret_value(),
                "code_verifier": record.code_verifier,
            },
        )
        if token_resp.status_code >= 400:
            raise OAuthFlowError(f"LinkedIn token exchange failed: {token_resp.status_code}")
        tok = token_resp.json()
        if "access_token" not in tok:
            raise OAuthFlowError(
                str(tok.get("error_description") or "LinkedIn missing access_token")
            )
        access_token = str(tok["access_token"])
        refresh_token = str(tok["refresh_token"]) if tok.get("refresh_token") else None
        expires_at = datetime.now(UTC) + timedelta(seconds=int(tok.get("expires_in", 5184000)))

        profile_resp = await self._http.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if profile_resp.status_code >= 400:
            raise OAuthFlowError("LinkedIn userinfo fetch failed")
        prof = profile_resp.json()
        if "sub" not in prof:
            raise OAuthFlowError("LinkedIn userinfo missing sub")
        return await self._vault_service.upsert_account(
            session,
            workspace_id=record.workspace_id,
            platform=PlatformKind.LINKEDIN,
            external_account_id=str(prof["sub"]),
            display_name=str(prof.get("name", "LinkedIn Member")),
            account_handle=None,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=expires_at,
            scopes=str(tok.get("scope", "")).split(),
        )

    async def _finish_meta(
        self, session: AsyncSession, *, record: OAuthStateRecord, code: str
    ) -> SocialAccount:
        short_resp = await self._http.get(
            f"https://graph.facebook.com/{META_GRAPH_API_VERSION}/oauth/access_token",
            params={
                "client_id": self._settings.meta_app_id,
                "client_secret": self._settings.meta_app_secret.get_secret_value(),
                "redirect_uri": record.redirect_uri,
                "code": code,
            },
        )
        if short_resp.status_code >= 400:
            raise OAuthFlowError(f"Meta token exchange failed: {short_resp.status_code}")
        short_data = short_resp.json()
        if "access_token" not in short_data:
            raise OAuthFlowError(
                str(short_data.get("error", "Meta token response missing access_token"))
            )
        short_tok = str(short_data["access_token"])

        long_resp = await self._http.get(
            f"https://graph.facebook.com/{META_GRAPH_API_VERSION}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": self._settings.meta_app_id,
                "client_secret": self._settings.meta_app_secret.get_secret_value(),
                "fb_exchange_token": short_tok,
            },
        )
        if long_resp.status_code >= 400:
            raise OAuthFlowError("Meta 60-day token exchange failed")
        long_data = long_resp.json()
        if "access_token" not in long_data:
            raise OAuthFlowError("Meta 60-day exchange response missing access_token")
        long_tok = str(long_data["access_token"])
        expires_at = datetime.now(UTC) + timedelta(days=59)

        accounts_resp = await self._http.get(
            f"https://graph.facebook.com/{META_GRAPH_API_VERSION}/me/accounts",
            params={
                "fields": "id,name,access_token,instagram_business_account{id,username,name}",
                "access_token": long_tok,
            },
        )
        if accounts_resp.status_code >= 400:
            raise OAuthFlowError(f"Meta managed pages lookup failed: {accounts_resp.status_code}")
        pages: list[dict[str, Any]] = list(accounts_resp.json().get("data", []))

        if record.platform == PlatformKind.INSTAGRAM:
            for page in pages:
                ig = page.get("instagram_business_account")
                if isinstance(ig, dict) and ig.get("id"):
                    ig_id = str(ig["id"])
                    handle = str(ig["username"]) if ig.get("username") else None
                    display = str(ig.get("name") or handle or page.get("name") or "Instagram")
                    return await self._vault_service.upsert_account(
                        session,
                        workspace_id=record.workspace_id,
                        platform=PlatformKind.INSTAGRAM,
                        external_account_id=ig_id,
                        display_name=display,
                        account_handle=handle,
                        access_token=long_tok,
                        refresh_token=long_tok,
                        token_expires_at=expires_at,
                    )
            raise OAuthFlowError(
                "No Instagram Business or Creator account found linked to a Facebook Page."
            )

        for page in pages:
            if page.get("id") and page.get("access_token"):
                return await self._vault_service.upsert_account(
                    session,
                    workspace_id=record.workspace_id,
                    platform=PlatformKind.FACEBOOK,
                    external_account_id=str(page["id"]),
                    display_name=str(page.get("name", "Facebook Page")),
                    account_handle=None,
                    access_token=str(page["access_token"]),
                    refresh_token=long_tok,
                    token_expires_at=None,
                )
        raise OAuthFlowError(
            "No managed Facebook Page found. Grant Page permissions when connecting Meta."
        )

    async def _finish_youtube(
        self, session: AsyncSession, *, record: OAuthStateRecord, code: str
    ) -> SocialAccount:
        tok_resp = await self._http.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": record.redirect_uri,
                "client_id": self._settings.google_client_id,
                "client_secret": self._settings.google_client_secret.get_secret_value(),
                "code_verifier": record.code_verifier,
            },
        )
        if tok_resp.status_code >= 400:
            raise OAuthFlowError(f"YouTube token exchange failed: {tok_resp.status_code}")
        tok = tok_resp.json()
        if "access_token" not in tok:
            raise OAuthFlowError(
                str(tok.get("error_description") or "YouTube token missing access_token")
            )
        access_token = str(tok["access_token"])
        refresh_token = str(tok["refresh_token"]) if tok.get("refresh_token") else None
        expires_at = datetime.now(UTC) + timedelta(seconds=int(tok.get("expires_in", 3599)))

        ch_resp = await self._http.get(
            "https://www.googleapis.com/youtube/v3/channels",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"part": "snippet", "mine": "true"},
        )
        if ch_resp.status_code >= 400:
            raise OAuthFlowError("YouTube channel lookup failed")
        items = ch_resp.json().get("items", [])
        if not items:
            raise OAuthFlowError("Google account has no YouTube channel")
        channel = items[0]
        snippet = channel.get("snippet", {})
        return await self._vault_service.upsert_account(
            session,
            workspace_id=record.workspace_id,
            platform=PlatformKind.YOUTUBE,
            external_account_id=str(channel["id"]),
            display_name=str(snippet.get("title", "YouTube Channel")),
            account_handle=str(snippet.get("customUrl")) if snippet.get("customUrl") else None,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=expires_at,
        )
