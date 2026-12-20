"""LinkedIn personal profile REST adapter with arm-confirm duplicate prevention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from sre.adapters.social.base import (
    MediaAssetPayload,
    OAuthTokenBundle,
    PublishStepResult,
    RawPlatformMetrics,
    SocialPlatformAdapter,
    VariantPayload,
    publish_error_state,
)
from sre.core.security import validate_media_url
from sre.db.models import PlatformKind, PublishStatus

LINKEDIN_API_VERSION = "202611"
_API_BASE = "https://api.linkedin.com"
_LINKEDIN_OAUTH_ENDPOINT = "https://www.linkedin.com/oauth/v2/accessToken"


class LinkedInAdapter(SocialPlatformAdapter):
    """Direct LinkedIn REST API adapter (`w_member_social`)."""

    platform = PlatformKind.LINKEDIN

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        allowed_media_hosts: list[str],
        client_id: str = "",
        client_secret: str = "",
    ) -> None:
        self._http = http_client
        self._allowed_media_hosts = allowed_media_hosts
        self._client_id = client_id
        self._client_secret = client_secret

    def _headers(self, access_token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {access_token}",
            "LinkedIn-Version": LINKEDIN_API_VERSION,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        }

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        author_urn = (
            variant.external_account_id
            if variant.external_account_id.startswith("urn:li:")
            else f"urn:li:person:{variant.external_account_id}"
        )
        base_pending: dict[str, Any] = {
            "author_urn": author_urn,
            "message": variant.adapted_text,
            "media_urns": [],
            "poll": [],
            "attempting": False,
            "confirmed": False,
        }

        if not media:
            return PublishStepResult(
                state=PublishStatus.READY_TO_PUBLISH,
                pending_data=base_pending,
            )

        poll_items: list[dict[str, str]] = []
        media_urns: list[str] = []
        for item in media:
            validate_media_url(item.public_url, self._allowed_media_hosts)
            is_video = item.mime_type.startswith("video/")
            endpoint = "videos" if is_video else "images"
            init_payload: dict[str, Any] = {
                "initializeUploadRequest": {
                    "owner": author_urn,
                    **({"fileSizeBytes": item.byte_size} if is_video else {}),
                }
            }
            resp = await self._http.post(
                f"{_API_BASE}/rest/{endpoint}?action=initializeUpload",
                headers=self._headers(access_token),
                json=init_payload,
            )
            if resp.status_code == 401:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="AUTH_REVOKED",
                    error_message="LinkedIn token rejected during initializeUpload.",
                )
            if resp.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"LI_HTTP_{resp.status_code}",
                    error_message=resp.text[:300],
                )

            value = resp.json().get("value", {})
            upload_url = str(value.get("uploadUrl", ""))
            asset_urn = str(value.get("video" if is_video else "image", ""))
            if not upload_url or not asset_urn:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="LI_BAD_INIT_RESPONSE",
                    error_message="Missing uploadUrl or media URN from LinkedIn.",
                )

            # Fetch verified asset from allowlisted R2 CDN and PUT to LinkedIn uploadUrl
            src_resp = await self._http.get(item.public_url)
            src_resp.raise_for_status()
            put_resp = await self._http.put(
                upload_url,
                headers={"Authorization": f"Bearer {access_token}"},
                content=src_resp.content,
            )
            if put_resp.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"LI_MEDIA_UPLOAD_{put_resp.status_code}",
                    error_message="LinkedIn binary media PUT failed.",
                )

            media_urns.append(asset_urn)
            if is_video:
                poll_items.append({"urn": asset_urn, "endpoint": "videos"})

        pending = {**base_pending, "media_urns": media_urns, "poll": poll_items}
        if poll_items:
            return PublishStepResult(state=PublishStatus.PENDING_MEDIA, pending_data=pending)
        return PublishStepResult(state=PublishStatus.READY_TO_PUBLISH, pending_data=pending)

    async def check_status(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        # Critical guard: LinkedIn has no idempotency key on POST /rest/posts.
        # If a confirmed finalize attempt ended ambiguously, halt with UNKNOWN_OUTCOME.
        if pending_data.get("attempting") and pending_data.get("confirmed"):
            return PublishStepResult(
                state=PublishStatus.UNKNOWN_OUTCOME,
                pending_data=pending_data,
                error_code="LI_AMBIGUOUS_FINALIZE",
                error_message=(
                    "A previous publish request timed out after arming. "
                    "Verify on LinkedIn before retrying to prevent duplicate posts."
                ),
            )

        still_processing: list[dict[str, str]] = []
        for media_entry in pending_data.get("poll", []):
            urn = str(media_entry["urn"])
            endpoint = str(media_entry["endpoint"])
            resp = await self._http.get(
                f"{_API_BASE}/rest/{endpoint}/{urn}",
                headers=self._headers(access_token),
            )
            if resp.status_code == 401:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="AUTH_REVOKED",
                    error_message="LinkedIn token expired while polling media.",
                )
            if resp.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"LI_POLL_{resp.status_code}",
                    error_message=resp.text[:300],
                )
            status_val = str(resp.json().get("status", ""))
            if status_val == "PROCESSING_FAILED":
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="LI_MEDIA_FAILED",
                    error_message="LinkedIn video processing failed.",
                )
            if status_val != "AVAILABLE":
                still_processing.append(media_entry)

        if still_processing:
            return PublishStepResult(
                state=PublishStatus.PENDING_MEDIA,
                pending_data={**pending_data, "poll": still_processing},
            )

        if pending_data.get("attempting") and not pending_data.get("confirmed"):
            return PublishStepResult(
                state=PublishStatus.READY_TO_PUBLISH,
                pending_data={**pending_data, "poll": [], "confirmed": True},
            )

        return PublishStepResult(
            state=PublishStatus.READY_TO_PUBLISH,
            pending_data={**pending_data, "poll": []},
        )

    async def finalize_publish(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        # Step 1 of arm-confirm handshake: require DB persistence of ARMING_FINALIZE first.
        if not pending_data.get("attempting") or not pending_data.get("confirmed"):
            armed = {**pending_data, "attempting": True, "confirmed": True}
            return PublishStepResult(state=PublishStatus.ARMING_FINALIZE, pending_data=armed)

        media_urns: list[str] = [str(u) for u in pending_data.get("media_urns", [])]
        payload: dict[str, Any] = {
            "author": str(pending_data["author_urn"]),
            "commentary": str(pending_data["message"]),
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if len(media_urns) == 1:
            payload["content"] = {"media": {"id": media_urns[0]}}
        elif len(media_urns) > 1:
            payload["content"] = {"multiImage": {"images": [{"id": urn} for urn in media_urns]}}

        try:
            resp = await self._http.post(
                f"{_API_BASE}/rest/posts",
                headers=self._headers(access_token),
                json=payload,
            )
        except httpx.TimeoutException:
            return PublishStepResult(
                state=PublishStatus.UNKNOWN_OUTCOME,
                pending_data=pending_data,
                error_code="LI_TIMEOUT_UNKNOWN",
                error_message=("LinkedIn create request timed out; check account before retrying."),
            )

        if resp.status_code == 401:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="AUTH_REVOKED",
                error_message="LinkedIn token rejected during final publish.",
            )
        if resp.status_code >= 400:
            return PublishStepResult(
                state=publish_error_state(resp.status_code),
                error_code=f"LI_CREATE_{resp.status_code}",
                error_message=resp.text[:300],
            )

        post_id = resp.headers.get("x-restli-id") or str(resp.json().get("id", ""))
        return PublishStepResult(
            state=PublishStatus.PUBLISHED,
            external_post_id=post_id,
            release_url=f"https://www.linkedin.com/feed/update/{post_id}",
        )

    async def fetch_metrics(
        self,
        external_post_id: str,
        access_token: str,
    ) -> RawPlatformMetrics | None:
        resp = await self._http.get(
            f"{_API_BASE}/rest/socialMetadata/{external_post_id}",
            headers=self._headers(access_token),
        )
        if resp.status_code >= 400:
            return None
        data = resp.json()
        likes = sum(int(v.get("count", 0)) for v in data.get("reactionSummaries", {}).values())
        comments = int(data.get("commentSummary", {}).get("count", 0))
        return RawPlatformMetrics(likes=likes, comments=comments)

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        resp = await self._http.post(
            _LINKEDIN_OAUTH_ENDPOINT,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        expires_in = int(data.get("expires_in", 5184000))
        return OAuthTokenBundle(
            access_token=str(data["access_token"]),
            refresh_token=str(data.get("refresh_token") or refresh_token),
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
        )
