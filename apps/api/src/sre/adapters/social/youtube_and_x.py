"""YouTube Data API v3 resumable private-draft adapter and X Assisted Web Intent adapter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

import httpx

from sre.adapters.social.base import (
    MediaAssetPayload,
    OAuthTokenBundle,
    PublishStepResult,
    RawPlatformMetrics,
    SocialPlatformAdapter,
    VariantPayload,
)
from sre.core.security import validate_media_url
from sre.db.models import PlatformKind, PublishStatus

_YT_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=id,snippet,status&notifySubscribers=true"
)
_YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_GOOGLE_OAUTH_ENDPOINT = "https://oauth2.googleapis.com/token"


class YouTubeAdapter(SocialPlatformAdapter):
    """YouTube Data API v3 adapter configured safely for Phase 1 private-draft uploads."""

    platform = PlatformKind.YOUTUBE

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        allowed_media_hosts: list[str],
        client_id: str = "",
        client_secret: str = "",
        force_private_draft: bool = True,
    ) -> None:
        self._http = http_client
        self._allowed_media_hosts = allowed_media_hosts
        self._client_id = client_id
        self._client_secret = client_secret
        self._force_private_draft = force_private_draft

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        if len(media) != 1 or not media[0].mime_type.startswith("video/"):
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="YT_VIDEO_REQUIRED",
                error_message="YouTube requires exactly one video asset.",
            )

        video = media[0]
        public_url = validate_media_url(video.public_url, self._allowed_media_hosts)
        privacy = "private" if self._force_private_draft else "public"
        body: dict[str, Any] = {
            "snippet": {
                "title": (variant.title or "Untitled Video")[:100],
                "description": variant.adapted_text[:5000],
                **({"tags": variant.seo_keywords[:15]} if variant.seo_keywords else {}),
            },
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": False,
                **({"containsSyntheticMedia": True} if variant.made_with_ai else {}),
            },
        }
        resp = await self._http.post(
            _YT_UPLOAD_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": video.mime_type,
                "X-Upload-Content-Length": str(video.byte_size),
            },
            json=body,
        )
        if resp.status_code == 401:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="AUTH_REVOKED",
                error_message="YouTube OAuth token rejected (check 7-day Testing Mode expiry).",
            )
        if resp.status_code >= 400:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"YT_INIT_{resp.status_code}",
                error_message=resp.text[:300],
            )
        upload_uri = resp.headers.get("location")
        if not upload_uri:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="YT_MISSING_UPLOAD_URI",
                error_message="YouTube did not return a resumable upload Location header.",
            )
        return PublishStepResult(
            state=PublishStatus.READY_TO_PUBLISH,
            pending_data={
                "upload_uri": upload_uri,
                "video_url": public_url,
                "mime_type": video.mime_type,
                "byte_size": video.byte_size,
            },
        )

    async def check_status(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        upload_uri = str(pending_data["upload_uri"])
        byte_size = int(pending_data["byte_size"])
        probe = await self._http.put(
            upload_uri,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Length": "0",
                "Content-Range": f"bytes */{byte_size}",
            },
        )
        if probe.status_code in (200, 201):
            vid = str(probe.json().get("id", ""))
            return PublishStepResult(
                state=PublishStatus.PUBLISHED,
                external_post_id=vid,
                release_url=f"https://www.youtube.com/watch?v={vid}",
            )
        if probe.status_code == 308:
            return PublishStepResult(
                state=PublishStatus.READY_TO_PUBLISH, pending_data=pending_data
            )
        return PublishStepResult(
            state=PublishStatus.FAILED,
            error_code=f"YT_PROBE_{probe.status_code}",
            error_message=probe.text[:300],
        )

    async def finalize_publish(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        video_url = validate_media_url(str(pending_data["video_url"]), self._allowed_media_hosts)
        media_resp = await self._http.get(video_url)
        media_resp.raise_for_status()

        upload_resp = await self._http.put(
            str(pending_data["upload_uri"]),
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": str(pending_data["mime_type"]),
            },
            content=media_resp.content,
        )
        if upload_resp.status_code >= 400:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"YT_UPLOAD_{upload_resp.status_code}",
                error_message=upload_resp.text[:300],
            )
        video_id = str(upload_resp.json().get("id", ""))
        return PublishStepResult(
            state=PublishStatus.PUBLISHED,
            external_post_id=video_id,
            release_url=f"https://www.youtube.com/watch?v={video_id}",
        )

    async def fetch_metrics(
        self, external_post_id: str, access_token: str
    ) -> RawPlatformMetrics | None:
        resp = await self._http.get(
            _YT_VIDEOS_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            params={"part": "statistics", "id": external_post_id},
        )
        if resp.status_code >= 400:
            return None
        items = resp.json().get("items", [])
        if not items:
            return None
        stats = items[0].get("statistics", {})
        return RawPlatformMetrics(
            views=int(stats.get("viewCount", 0)),
            likes=int(stats.get("likeCount", 0)),
            comments=int(stats.get("commentCount", 0)),
        )

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        resp = await self._http.post(
            _GOOGLE_OAUTH_ENDPOINT,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        expires_in = int(data.get("expires_in", 3599))
        return OAuthTokenBundle(
            access_token=str(data["access_token"]),
            refresh_token=refresh_token,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
        )


class XAssistedIntentAdapter(SocialPlatformAdapter):
    """Phase 1 zero-cost X adapter emitting a 1-click Web Intent URL."""

    platform = PlatformKind.X
    requires_oauth_token = False

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        encoded_text = quote_plus(variant.adapted_text[:280])
        intent_url = f"https://twitter.com/intent/tweet?text={encoded_text}"
        return PublishStepResult(
            state=PublishStatus.ASSISTED_READY,
            release_url=intent_url,
            pending_data={"intent_url": intent_url},
        )

    async def check_status(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        return PublishStepResult(
            state=PublishStatus.ASSISTED_READY,
            release_url=str(pending_data.get("intent_url", "")),
            pending_data=pending_data,
        )

    async def finalize_publish(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        return PublishStepResult(
            state=PublishStatus.ASSISTED_READY,
            release_url=str(pending_data.get("intent_url", "")),
            pending_data=pending_data,
        )

    async def fetch_metrics(
        self, external_post_id: str, access_token: str
    ) -> RawPlatformMetrics | None:
        return None

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        return OAuthTokenBundle(access_token="")
