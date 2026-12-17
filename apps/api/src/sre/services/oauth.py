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
from urllib.parse import urlencode, urlparse

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.social.meta import META_GRAPH_API_VERSION
from sre.core.config import Settings
from sre.core.security import TokenVault, VaultError
from sre.db.models import PlatformKind, SocialAccount
from sre.services.vault import SocialAccountVaultService

_STATE_TTL_SECONDS = 600
_PENDING_SELECTION_TTL_SECONDS = 600
_MAX_META_DISCOVERY_PAGES = 20


class OAuthFlowError(ValueError):
    """Raised when OAuth state validation, code exchange, or profile lookup fails."""


class OAuthSelectionNotFoundError(OAuthFlowError):
    """Raised when a Meta pending selection token is missing, expired, consumed, or cross-tenant."""


@dataclass(frozen=True)
class OAuthStateRecord:
    """Short-lived state payload binding an OAuth callback to its workspace and PKCE verifier."""

    workspace_id: uuid.UUID
    platform: PlatformKind
    code_verifier: str
    redirect_uri: str


@dataclass(frozen=True)
class MetaCandidateInfo:
    """Public, token-free metadata describing a discoverable Meta Page or IG Business account."""

    external_account_id: str
    display_name: str
    account_handle: str | None
    platform: PlatformKind


@dataclass(frozen=True)
class MetaCandidateCredential:
    """Server-side discovered Meta candidate holding OAuth tokens (never exposed to clients)."""

    external_account_id: str
    display_name: str
    account_handle: str | None
    platform: PlatformKind
    access_token: str
    refresh_token: str | None
    token_expires_at: datetime | None


@dataclass(frozen=True)
class MetaDiscoveryResult:
    """Public discovery payload containing an opaque 10-minute selection token and safe candidates."""

    selection_token: str
    platform: PlatformKind
    expires_in_seconds: int
    candidates: list[MetaCandidateInfo]


@dataclass(frozen=True)
class PendingSelectionRecord:
    """Encrypted server-side pending Meta selection bound to a workspace and platform."""

    workspace_id: uuid.UUID
    platform: PlatformKind
    encrypted_payload: bytes


class OAuthStateStore:
    """Stores one-time PKCE state and encrypted pending selection entries in Redis or memory."""

    def __init__(self, redis_client: Any | None = None) -> None:
        self._redis = redis_client
        self._local: dict[str, tuple[float, OAuthStateRecord]] = {}
        self._pending: dict[str, tuple[float, PendingSelectionRecord]] = {}

    def _prune_expired_local(self) -> None:
        now = time.monotonic()
        for key in [k for k, (exp, _) in self._local.items() if now > exp]:
            self._local.pop(key, None)
        for key in [k for k, (exp, _) in self._pending.items() if now > exp]:
            self._pending.pop(key, None)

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
        self._prune_expired_local()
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

    async def save_pending_selection(
        self,
        selection_token: str,
        record: PendingSelectionRecord,
        *,
        ttl_seconds: int = _PENDING_SELECTION_TTL_SECONDS,
    ) -> None:
        """Persist an encrypted pending Meta selection for up to 10 minutes."""
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        payload = json.dumps(
            {
                "workspace_id": str(record.workspace_id),
                "platform": record.platform.value,
                "encrypted_payload": base64.urlsafe_b64encode(record.encrypted_payload).decode(
                    "ascii"
                ),
            }
        )
        if self._redis is not None:
            await self._redis.set(
                f"oauth_meta_pending:{selection_token}",
                payload,
                ex=ttl_seconds,
            )
            return
        self._prune_expired_local()
        self._pending[selection_token] = (time.monotonic() + ttl_seconds, record)

    @staticmethod
    def _decode_pending_redis_payload(raw: Any) -> PendingSelectionRecord | None:
        if raw is None:
            return None
        try:
            data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
            if not isinstance(data, dict):
                return None
            return PendingSelectionRecord(
                workspace_id=uuid.UUID(str(data["workspace_id"])),
                platform=PlatformKind(str(data["platform"])),
                encrypted_payload=base64.urlsafe_b64decode(
                    str(data["encrypted_payload"]).encode("ascii")
                ),
            )
        except (ValueError, KeyError, TypeError):
            return None

    async def get_pending_selection(
        self, selection_token: str, *, workspace_id: uuid.UUID
    ) -> PendingSelectionRecord | None:
        """Read a pending Meta selection without consuming it, strictly scoped to workspace_id."""
        if self._redis is not None:
            raw = await self._redis.get(f"oauth_meta_pending:{selection_token}")
            record = self._decode_pending_redis_payload(raw)
            if record is None or record.workspace_id != workspace_id:
                return None
            return record

        entry = self._pending.get(selection_token)
        if entry is None:
            return None
        expires_at, record = entry
        if time.monotonic() > expires_at:
            self._pending.pop(selection_token, None)
            return None
        if record.workspace_id != workspace_id:
            return None
        return record

    async def consume_pending_selection(
        self, selection_token: str, *, workspace_id: uuid.UUID
    ) -> PendingSelectionRecord | None:
        """Atomically consume a one-time pending Meta selection only when workspace_id matches."""
        if self._redis is not None:
            key = f"oauth_meta_pending:{selection_token}"
            raw = await self._redis.get(key)
            record = self._decode_pending_redis_payload(raw)
            if record is None or record.workspace_id != workspace_id:
                return None
            deleted = await self._redis.delete(key)
            if deleted == 0:
                return None
            return record

        entry = self._pending.get(selection_token)
        if entry is None:
            return None
        expires_at, record = entry
        if time.monotonic() > expires_at:
            self._pending.pop(selection_token, None)
            return None
        if record.workspace_id != workspace_id:
            return None
        self._pending.pop(selection_token, None)
        return record


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _parse_json_object(response: httpx.Response, context: str) -> dict[str, Any]:
    try:
        parsed = response.json()
    except ValueError as exc:
        raise OAuthFlowError(f"{context} returned invalid JSON") from exc
    if not isinstance(parsed, dict):
        raise OAuthFlowError(f"{context} returned non-object JSON payload")
    return parsed


def _pending_aad_scope(platform: PlatformKind, selection_token: str) -> str:
    return f"meta_pending:{platform.value}:{selection_token}"


def _serialize_candidates(candidates: list[MetaCandidateCredential]) -> str:
    return json.dumps(
        [
            {
                "external_account_id": c.external_account_id,
                "display_name": c.display_name,
                "account_handle": c.account_handle,
                "platform": c.platform.value,
                "access_token": c.access_token,
                "refresh_token": c.refresh_token,
                "token_expires_at": (
                    c.token_expires_at.isoformat() if c.token_expires_at is not None else None
                ),
            }
            for c in candidates
        ]
    )


def _deserialize_candidates(raw_json: str) -> list[MetaCandidateCredential]:
    try:
        parsed = json.loads(raw_json)
    except ValueError as exc:
        raise OAuthFlowError("Corrupted pending Meta selection payload") from exc
    if not isinstance(parsed, list):
        raise OAuthFlowError("Corrupted pending Meta selection payload")

    result: list[MetaCandidateCredential] = []
    for item in parsed:
        if not isinstance(item, dict):
            raise OAuthFlowError("Corrupted pending Meta candidate entry")
        try:
            expires_raw = item.get("token_expires_at")
            expires_at = (
                datetime.fromisoformat(str(expires_raw)) if expires_raw is not None else None
            )
            result.append(
                MetaCandidateCredential(
                    external_account_id=str(item["external_account_id"]),
                    display_name=str(item["display_name"]),
                    account_handle=(
                        str(item["account_handle"])
                        if item.get("account_handle") is not None
                        else None
                    ),
                    platform=PlatformKind(str(item["platform"])),
                    access_token=str(item["access_token"]),
                    refresh_token=(
                        str(item["refresh_token"])
                        if item.get("refresh_token") is not None
                        else None
                    ),
                    token_expires_at=expires_at,
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise OAuthFlowError("Corrupted pending Meta candidate entry") from exc
    return result


def _extract_meta_candidates(
    *,
    platform: PlatformKind,
    pages: list[dict[str, Any]],
    long_tok: str,
    expires_at: datetime,
) -> list[MetaCandidateCredential]:
    candidates: list[MetaCandidateCredential] = []
    seen_ids: set[str] = set()

    if platform == PlatformKind.INSTAGRAM:
        for page in pages:
            ig = page.get("instagram_business_account")
            if isinstance(ig, dict) and ig.get("id"):
                ig_id = str(ig["id"])
                if ig_id in seen_ids:
                    continue
                seen_ids.add(ig_id)
                handle = str(ig["username"]) if ig.get("username") else None
                display = str(ig.get("name") or handle or page.get("name") or "Instagram")
                candidates.append(
                    MetaCandidateCredential(
                        external_account_id=ig_id,
                        display_name=display,
                        account_handle=handle,
                        platform=PlatformKind.INSTAGRAM,
                        access_token=long_tok,
                        refresh_token=long_tok,
                        token_expires_at=expires_at,
                    )
                )
        return candidates

    for page in pages:
        if page.get("id") and page.get("access_token"):
            page_id = str(page["id"])
            if page_id in seen_ids:
                continue
            seen_ids.add(page_id)
            candidates.append(
                MetaCandidateCredential(
                    external_account_id=page_id,
                    display_name=str(page.get("name") or "Facebook Page"),
                    account_handle=None,
                    platform=PlatformKind.FACEBOOK,
                    access_token=str(page["access_token"]),
                    refresh_token=long_tok,
                    token_expires_at=None,
                )
            )
    return candidates


class OAuthService:
    """PKCE-hardened OAuth 2.0 handshake and encrypted Vault persistence."""

    def __init__(
        self,
        *,
        settings: Settings,
        http_client: httpx.AsyncClient,
        vault_service: SocialAccountVaultService,
        state_store: OAuthStateStore,
        token_vault: TokenVault | None = None,
    ) -> None:
        self._settings = settings
        self._http = http_client
        self._vault_service = vault_service
        self._states = state_store
        self._token_vault = token_vault or TokenVault(
            active_key_id=settings.token_encryption_key_id,
            active_key_b64=settings.token_encryption_key.get_secret_value(),
            legacy_keys_b64=settings.token_encryption_legacy_keys or None,
        )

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
                    "https://www.googleapis.com/auth/youtube.force-ssl "
                    "https://www.googleapis.com/auth/youtube.readonly "
                    "https://www.googleapis.com/auth/userinfo.profile"
                ),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
        elif platform == PlatformKind.TIKTOK:
            if not self._settings.tiktok_client_key.strip():
                raise OAuthFlowError(
                    "TikTok OAuth is not configured: set TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET in apps/api/.env and restart the backend."
                )
            params = {
                "client_key": self._settings.tiktok_client_key,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "user.info.basic,video.upload",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            url = f"https://www.tiktok.com/v2/auth/authorize/?{urlencode(params)}"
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
        if platform == PlatformKind.TIKTOK:
            return await self._finish_tiktok(session, record=record, code=code)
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

    async def discover_meta_targets(
        self,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        code: str,
        state: str,
    ) -> MetaDiscoveryResult:
        """Consume CSRF state, discover all managed Meta targets, and encrypt pending credentials."""
        if platform not in (PlatformKind.FACEBOOK, PlatformKind.INSTAGRAM):
            raise OAuthFlowError(
                "Multi-account discovery is only supported for Meta (facebook and instagram)"
            )
        record = await self._states.consume(state)
        if record is None or record.workspace_id != workspace_id or record.platform != platform:
            raise OAuthFlowError("Invalid, expired, or workspace-mismatched OAuth state")

        candidates = await self._exchange_meta_candidates(record=record, code=code)
        selection_token = secrets.token_urlsafe(32)
        encrypted_payload = self._token_vault.encrypt(
            _serialize_candidates(candidates),
            workspace_id=str(workspace_id),
            platform=_pending_aad_scope(platform, selection_token),
        )
        await self._states.save_pending_selection(
            selection_token,
            PendingSelectionRecord(
                workspace_id=workspace_id,
                platform=platform,
                encrypted_payload=encrypted_payload,
            ),
        )
        return MetaDiscoveryResult(
            selection_token=selection_token,
            platform=platform,
            expires_in_seconds=_PENDING_SELECTION_TTL_SECONDS,
            candidates=[
                MetaCandidateInfo(
                    external_account_id=cand.external_account_id,
                    display_name=cand.display_name,
                    account_handle=cand.account_handle,
                    platform=cand.platform,
                )
                for cand in candidates
            ],
        )

    def _decrypt_pending_record(
        self,
        *,
        record: PendingSelectionRecord,
        workspace_id: uuid.UUID,
        selection_token: str,
    ) -> list[MetaCandidateCredential]:
        if record.workspace_id != workspace_id:
            raise OAuthSelectionNotFoundError(
                "Invalid, expired, or workspace-mismatched Meta selection token"
            )
        try:
            plaintext = self._token_vault.decrypt(
                record.encrypted_payload,
                workspace_id=str(workspace_id),
                platform=_pending_aad_scope(record.platform, selection_token),
            )
        except VaultError as exc:
            raise OAuthSelectionNotFoundError(
                "Invalid, expired, or workspace-mismatched Meta selection token"
            ) from exc
        return _deserialize_candidates(plaintext)

    async def get_pending_meta_candidates(
        self,
        *,
        workspace_id: uuid.UUID,
        selection_token: str,
    ) -> list[MetaCandidateInfo]:
        """Return safe public metadata for pending Meta targets scoped strictly to workspace_id."""
        record = await self._states.get_pending_selection(
            selection_token, workspace_id=workspace_id
        )
        if record is None:
            raise OAuthSelectionNotFoundError(
                "Invalid, expired, or workspace-mismatched Meta selection token"
            )
        candidates = self._decrypt_pending_record(
            record=record, workspace_id=workspace_id, selection_token=selection_token
        )
        return [
            MetaCandidateInfo(
                external_account_id=cand.external_account_id,
                display_name=cand.display_name,
                account_handle=cand.account_handle,
                platform=cand.platform,
            )
            for cand in candidates
        ]

    async def connect_selected_meta_targets(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        selection_token: str,
        external_account_ids: list[str],
    ) -> list[SocialAccount]:
        """Validate selected Meta account IDs, consume one-time token, and upsert into vault."""
        deduped_ids = list(
            dict.fromkeys(aid.strip() for aid in external_account_ids if aid.strip())
        )
        if not deduped_ids:
            raise OAuthFlowError("At least one external_account_id must be selected")

        peeked = await self._states.get_pending_selection(
            selection_token, workspace_id=workspace_id
        )
        if peeked is None:
            raise OAuthSelectionNotFoundError(
                "Invalid, expired, or workspace-mismatched Meta selection token"
            )
        candidates = self._decrypt_pending_record(
            record=peeked, workspace_id=workspace_id, selection_token=selection_token
        )
        by_id = {cand.external_account_id: cand for cand in candidates}
        unknown_ids = [aid for aid in deduped_ids if aid not in by_id]
        if unknown_ids:
            raise OAuthFlowError(
                f"Selection contains unrecognized Meta account ID(s): {', '.join(unknown_ids)}"
            )

        consumed = await self._states.consume_pending_selection(
            selection_token, workspace_id=workspace_id
        )
        if consumed is None:
            raise OAuthSelectionNotFoundError(
                "Invalid, expired, or workspace-mismatched Meta selection token"
            )
        consumed_candidates = self._decrypt_pending_record(
            record=consumed, workspace_id=workspace_id, selection_token=selection_token
        )
        consumed_by_id = {cand.external_account_id: cand for cand in consumed_candidates}

        connected: list[SocialAccount] = []
        for aid in deduped_ids:
            cand = consumed_by_id[aid]
            account = await self._vault_service.upsert_account(
                session,
                workspace_id=workspace_id,
                platform=cand.platform,
                external_account_id=cand.external_account_id,
                display_name=cand.display_name,
                account_handle=cand.account_handle,
                access_token=cand.access_token,
                refresh_token=cand.refresh_token,
                token_expires_at=cand.token_expires_at,
            )
            connected.append(account)
        return connected

    async def _fetch_all_meta_pages(self, *, long_tok: str) -> list[dict[str, Any]]:
        """Fetch all managed Meta Pages via cursor-paginated /me/accounts (SSRF-pinned)."""
        base_url = f"https://graph.facebook.com/{META_GRAPH_API_VERSION}/me/accounts"
        url: str | None = base_url
        params: dict[str, str] | None = {
            "fields": "id,name,access_token,instagram_business_account{id,username,name}",
            "limit": "100",
            "access_token": long_tok,
        }
        pages: list[dict[str, Any]] = []
        seen_cursors: set[str] = set()
        seen_next_urls: set[str] = set()

        for _ in range(_MAX_META_DISCOVERY_PAGES):
            if url is None:
                break
            accounts_resp = await self._http.get(url, params=params)
            if accounts_resp.status_code >= 400:
                raise OAuthFlowError(
                    f"Meta managed pages lookup failed: {accounts_resp.status_code}"
                )
            payload = _parse_json_object(accounts_resp, "Meta managed pages lookup")
            raw_data = payload.get("data", [])
            if not isinstance(raw_data, list):
                raise OAuthFlowError("Meta managed pages lookup returned malformed data list")
            for item in raw_data:
                if isinstance(item, dict):
                    pages.append(item)

            paging = payload.get("paging")
            if not isinstance(paging, dict) or not paging.get("next"):
                break

            cursors = paging.get("cursors")
            after_cursor = (
                str(cursors["after"])
                if isinstance(cursors, dict) and cursors.get("after")
                else None
            )
            if after_cursor is not None:
                if after_cursor in seen_cursors:
                    break
                seen_cursors.add(after_cursor)
                url = base_url
                params = {
                    "fields": "id,name,access_token,instagram_business_account{id,username,name}",
                    "limit": "100",
                    "access_token": long_tok,
                    "after": after_cursor,
                }
                continue

            next_url = str(paging["next"])
            parsed_next = urlparse(next_url)
            if (
                parsed_next.scheme != "https"
                or parsed_next.netloc.lower() != "graph.facebook.com"
                or not parsed_next.path.startswith(f"/{META_GRAPH_API_VERSION}/")
                or next_url in seen_next_urls
            ):
                break
            seen_next_urls.add(next_url)
            url = next_url
            params = None

        return pages

    async def _exchange_meta_candidates(
        self, *, record: OAuthStateRecord, code: str
    ) -> list[MetaCandidateCredential]:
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
        short_data = _parse_json_object(short_resp, "Meta token exchange")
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
        long_data = _parse_json_object(long_resp, "Meta 60-day exchange")
        if "access_token" not in long_data:
            raise OAuthFlowError("Meta 60-day exchange response missing access_token")
        long_tok = str(long_data["access_token"])
        expires_at = datetime.now(UTC) + timedelta(days=59)

        pages = await self._fetch_all_meta_pages(long_tok=long_tok)
        candidates = _extract_meta_candidates(
            platform=record.platform,
            pages=pages,
            long_tok=long_tok,
            expires_at=expires_at,
        )
        if not candidates:
            if record.platform == PlatformKind.INSTAGRAM:
                raise OAuthFlowError(
                    "No Instagram Business or Creator account found linked to a Facebook Page."
                )
            raise OAuthFlowError(
                "No managed Facebook Page found. Grant Page permissions when connecting Meta."
            )
        return candidates

    async def _finish_meta(
        self, session: AsyncSession, *, record: OAuthStateRecord, code: str
    ) -> SocialAccount:
        candidates = await self._exchange_meta_candidates(record=record, code=code)
        first = candidates[0]
        return await self._vault_service.upsert_account(
            session,
            workspace_id=record.workspace_id,
            platform=first.platform,
            external_account_id=first.external_account_id,
            display_name=first.display_name,
            account_handle=first.account_handle,
            access_token=first.access_token,
            refresh_token=first.refresh_token,
            token_expires_at=first.token_expires_at,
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

    async def _finish_tiktok(
        self, session: AsyncSession, *, record: OAuthStateRecord, code: str
    ) -> SocialAccount:
        tok_resp = await self._http.post(
            "https://open.tiktokapis.com/v2/oauth/token/",
            data={
                "client_key": self._settings.tiktok_client_key,
                "client_secret": self._settings.tiktok_client_secret.get_secret_value(),
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": record.redirect_uri,
                "code_verifier": record.code_verifier,
            },
            timeout=15.0,
        )
        if tok_resp.status_code >= 400:
            raise OAuthFlowError(f"TikTok token exchange failed: {tok_resp.status_code}")
        tok = tok_resp.json()
        if tok.get("error") or "access_token" not in tok:
            raise OAuthFlowError(
                str(
                    tok.get("error_description")
                    or tok.get("error")
                    or "TikTok missing access_token"
                )
            )
        access_token = str(tok["access_token"])
        refresh_token = str(tok["refresh_token"]) if tok.get("refresh_token") else None
        expires_at = datetime.now(UTC) + timedelta(seconds=int(tok.get("expires_in", 86400)))
        open_id = str(tok.get("open_id") or "").strip()
        raw_scope = str(tok.get("scope") or "user.info.basic,video.upload")
        scopes = [s.strip() for s in raw_scope.split(",") if s.strip()]

        display_name = "TikTok Creator"
        profile_resp = await self._http.get(
            "https://open.tiktokapis.com/v2/user/info/",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"fields": "open_id,display_name"},
            timeout=15.0,
        )
        if profile_resp.status_code < 400:
            profile_data = profile_resp.json().get("data", {}).get("user", {})
            if isinstance(profile_data, dict):
                if not open_id and profile_data.get("open_id"):
                    open_id = str(profile_data["open_id"]).strip()
                if profile_data.get("display_name"):
                    display_name = str(profile_data["display_name"]).strip()

        if not open_id:
            raise OAuthFlowError("TikTok OAuth response missing open_id")

        return await self._vault_service.upsert_account(
            session,
            workspace_id=record.workspace_id,
            platform=PlatformKind.TIKTOK,
            external_account_id=open_id,
            display_name=display_name,
            account_handle=None,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expires_at=expires_at,
            scopes=scopes,
        )
