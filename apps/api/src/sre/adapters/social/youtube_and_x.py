"""YouTube Data API v3 resumable private-draft adapter and X Assisted Web Intent adapter."""

from __future__ import annotations

import json
import uuid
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
    publish_error_state,
)
from sre.core.security import MediaUrlRejectedError, validate_media_url
from sre.db.models import PlatformKind, PublishStatus

_YT_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=id,snippet,status"
)
_YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_YT_CAPTIONS_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/captions?uploadType=multipart&part=snippet"
)
_YT_THUMBNAIL_SET_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
_YT_MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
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
        notify_subscribers = "false" if self._force_private_draft else "true"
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
            f"{_YT_UPLOAD_URL}&notifySubscribers={notify_subscribers}",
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
        pending: dict[str, Any] = {
            "upload_uri": upload_uri,
            "video_url": public_url,
            "mime_type": video.mime_type,
            "byte_size": video.byte_size,
        }
        if video.subtitle_srt:
            pending["subtitle_srt"] = video.subtitle_srt
        if variant.cover_public_url:
            pending["cover_url"] = validate_media_url(
                variant.cover_public_url, self._allowed_media_hosts
            )
            pending["cover_mime_type"] = variant.cover_mime_type or "image/jpeg"
            if variant.cover_byte_size is not None:
                pending["cover_byte_size"] = variant.cover_byte_size
        return PublishStepResult(
            state=PublishStatus.READY_TO_PUBLISH,
            pending_data=pending,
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

    async def _attach_captions_best_effort(
        self,
        *,
        video_id: str,
        srt_content: str,
        access_token: str,
    ) -> str | None:
        boundary = f"sre_yt_cap_{uuid.uuid4().hex}"
        metadata_json = json.dumps(
            {
                "snippet": {
                    "videoId": video_id,
                    "language": "en",
                    "name": "English",
                    "isDraft": False,
                }
            }
        )
        body_bytes = (
            f"--{boundary}\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{metadata_json}\r\n"
            f"--{boundary}\r\n"
            "Content-Type: application/octet-stream\r\n\r\n"
            f"{srt_content}\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        try:
            resp = await self._http.post(
                _YT_CAPTIONS_UPLOAD_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": f"multipart/related; boundary={boundary}",
                },
                content=body_bytes,
                timeout=15.0,
            )
        except httpx.HTTPError:
            return "YouTube .srt caption upload skipped due to a transient network error."
        if resp.status_code >= 400:
            if resp.status_code == 403:
                return (
                    "YouTube .srt caption upload skipped (HTTP 403 — reconnect YouTube "
                    "to grant youtube.force-ssl scope)."
                )
            return f"YouTube .srt caption upload skipped (HTTP {resp.status_code})."
        return None

    async def _attach_thumbnail_best_effort(
        self,
        *,
        video_id: str,
        cover_url: str,
        cover_mime_type: str,
        access_token: str,
    ) -> str | None:
        normalized_mime = cover_mime_type.strip().lower()
        if normalized_mime not in ("image/jpeg", "image/png"):
            return f"YouTube custom thumbnail skipped (unsupported MIME '{normalized_mime}')."
        try:
            safe_cover_url = validate_media_url(cover_url, self._allowed_media_hosts)
            img_resp = await self._http.get(safe_cover_url, timeout=15.0)
            img_resp.raise_for_status()
        except (MediaUrlRejectedError, httpx.HTTPError):
            return "YouTube custom thumbnail skipped (could not fetch verified cover image)."

        cover_bytes = img_resp.content
        if len(cover_bytes) > _YT_MAX_THUMBNAIL_BYTES:
            return "YouTube custom thumbnail skipped (image exceeds YouTube's 2 MB limit)."

        try:
            thumb_resp = await self._http.post(
                _YT_THUMBNAIL_SET_URL,
                params={"videoId": video_id},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": normalized_mime,
                },
                content=cover_bytes,
                timeout=15.0,
            )
        except httpx.HTTPError:
            return "YouTube custom thumbnail skipped due to a transient network error."
        if thumb_resp.status_code >= 400:
            if thumb_resp.status_code == 403:
                return (
                    "YouTube custom thumbnail skipped (HTTP 403 — verify channel phone "
                    "number in YouTube Studio or reconnect YouTube)."
                )
            return f"YouTube custom thumbnail skipped (HTTP {thumb_resp.status_code})."
        return None

    async def finalize_publish(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        video_url = validate_media_url(str(pending_data["video_url"]), self._allowed_media_hosts)
        media_resp = await self._http.get(video_url, timeout=15.0)
        media_resp.raise_for_status()

        upload_resp = await self._http.put(
            str(pending_data["upload_uri"]),
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": str(pending_data["mime_type"]),
            },
            content=media_resp.content,
            timeout=15.0,
        )
        if upload_resp.status_code >= 400:
            return PublishStepResult(
                state=publish_error_state(upload_resp.status_code),
                error_code=f"YT_UPLOAD_{upload_resp.status_code}",
                error_message=upload_resp.text[:300],
            )
        video_id = str(upload_resp.json().get("id", ""))
        packaging_warnings: list[str] = []

        subtitle_srt = pending_data.get("subtitle_srt")
        if isinstance(subtitle_srt, str) and subtitle_srt.strip():
            cap_warn = await self._attach_captions_best_effort(
                video_id=video_id,
                srt_content=subtitle_srt,
                access_token=access_token,
            )
            if cap_warn:
                packaging_warnings.append(cap_warn)

        cover_url = pending_data.get("cover_url")
        if isinstance(cover_url, str) and cover_url.strip():
            cover_mime = str(pending_data.get("cover_mime_type") or "image/jpeg")
            thumb_warn = await self._attach_thumbnail_best_effort(
                video_id=video_id,
                cover_url=cover_url,
                cover_mime_type=cover_mime,
                access_token=access_token,
            )
            if thumb_warn:
                packaging_warnings.append(thumb_warn)

        updated_pending: dict[str, Any] | None = (
            {**pending_data, "packaging_warnings": packaging_warnings}
            if packaging_warnings
            else None
        )
        return PublishStepResult(
            state=PublishStatus.PUBLISHED,
            pending_data=updated_pending,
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
