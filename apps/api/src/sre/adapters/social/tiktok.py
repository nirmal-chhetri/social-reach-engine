"""TikTok Content Posting API v2 Draft Inbox adapter (chunked FILE_UPLOAD + token rotation)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx

from sre.adapters.social.base import (
    MediaAssetPayload,
    OAuthTokenBundle,
    PublishStepResult,
    RawPlatformMetrics,
    SocialPlatformAdapter,
    VariantPayload,
)
from sre.core.security import MediaUrlRejectedError, validate_media_url
from sre.db.models import PlatformKind, PublishStatus

_TIKTOK_INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
_TIKTOK_STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
_TIKTOK_OAUTH_ENDPOINT = "https://open.tiktokapis.com/v2/oauth/token/"
_TIKTOK_STUDIO_URL = "https://www.tiktok.com/tiktokstudio/content"

# 10 MB chunk target fits comfortably inside TikTok's [5 MB, 64 MB] band and Render Free's 512 MB RAM.
_TIKTOK_DEFAULT_CHUNK_BYTES = 10 * 1024 * 1024
_TIKTOK_ALLOWED_UPLOAD_SUFFIXES = (
    ".tiktokapis.com",
    ".tiktokcdn.com",
    ".tiktokcdn-us.com",
    ".tiktokcdn-eu.com",
)
_TIKTOK_DELIVERY_NOTE = (
    "Uploaded to TikTok Draft Inbox. Open the TikTok app to add audio, "
    "confirm the AI-generated label, and tap Post."
)


def compute_tiktok_chunk_plan(
    video_size: int,
    *,
    max_chunk_bytes: int = _TIKTOK_DEFAULT_CHUNK_BYTES,
) -> tuple[int, int]:
    """Compute TikTok v2 (chunk_size, total_chunk_count) using floor division.

    Per TikTok Content Posting API v2, when a video exceeds `max_chunk_bytes`,
    `total_chunk_count = video_size // chunk_size` so the final chunk carries
    the remainder (up to `< 2 * chunk_size`, strictly below TikTok's 128 MB max).
    """
    if video_size <= 0:
        raise ValueError("video_size must be a positive integer")
    if max_chunk_bytes <= 0:
        raise ValueError("max_chunk_bytes must be a positive integer")
    if video_size <= max_chunk_bytes:
        return video_size, 1
    total_chunk_count = video_size // max_chunk_bytes
    return max_chunk_bytes, total_chunk_count


def validate_tiktok_upload_url(upload_url: str) -> str:
    """Validate that TikTok's returned upload_url is HTTPS on an allowlisted TikTok host."""
    parsed = urlparse(upload_url.strip())
    if parsed.scheme.lower() != "https":
        raise MediaUrlRejectedError("TikTok upload_url must use HTTPS")
    if parsed.username or parsed.password:
        raise MediaUrlRejectedError("TikTok upload_url must not contain embedded credentials")
    host = (parsed.hostname or "").lower()
    if not host:
        raise MediaUrlRejectedError("TikTok upload_url missing hostname")
    if not any(host.endswith(suffix) for suffix in _TIKTOK_ALLOWED_UPLOAD_SUFFIXES):
        raise MediaUrlRejectedError(f"TikTok upload_url host '{host}' is not allowlisted")
    return upload_url.strip()


class TikTokAdapter(SocialPlatformAdapter):
    """TikTok Draft Inbox adapter using bounded chunked FILE_UPLOAD (zero domain verification)."""

    platform = PlatformKind.TIKTOK

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        allowed_media_hosts: list[str],
        client_key: str = "",
        client_secret: str = "",
        max_chunk_bytes: int = _TIKTOK_DEFAULT_CHUNK_BYTES,
    ) -> None:
        self._http = http_client
        self._allowed_media_hosts = allowed_media_hosts
        self._client_key = client_key
        self._client_secret = client_secret
        self._max_chunk_bytes = max_chunk_bytes

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        _ = variant
        if len(media) != 1 or not media[0].mime_type.startswith("video/"):
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_VIDEO_REQUIRED",
                error_message="TikTok Draft Inbox upload requires exactly one video asset.",
            )

        video = media[0]
        public_url = validate_media_url(video.public_url, self._allowed_media_hosts)
        chunk_size, total_chunk_count = compute_tiktok_chunk_plan(
            video.byte_size, max_chunk_bytes=self._max_chunk_bytes
        )

        resp = await self._http.post(
            _TIKTOK_INBOX_INIT_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": video.byte_size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": total_chunk_count,
                }
            },
            timeout=15.0,
        )
        if resp.status_code == 401:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="AUTH_REVOKED",
                error_message="TikTok access token expired or unauthorized.",
            )
        if resp.status_code >= 400:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"TIKTOK_INIT_{resp.status_code}",
                error_message=resp.text[:300],
            )

        payload = resp.json()
        err_obj = payload.get("error") or {}
        err_code = str(err_obj.get("code") or "ok").lower()
        if err_code != "ok":
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"TIKTOK_INIT_{err_code.upper()}",
                error_message=str(err_obj.get("message") or "TikTok inbox init rejected")[:300],
            )

        data = payload.get("data") or {}
        publish_id = str(data.get("publish_id") or "").strip()
        raw_upload_url = str(data.get("upload_url") or "").strip()
        if not publish_id or not raw_upload_url:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_MISSING_UPLOAD_URL",
                error_message="TikTok inbox init response missing publish_id or upload_url.",
            )

        try:
            safe_upload_url = validate_tiktok_upload_url(raw_upload_url)
        except MediaUrlRejectedError as exc:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_UNTRUSTED_UPLOAD_URL",
                error_message=str(exc),
            )

        return PublishStepResult(
            state=PublishStatus.READY_TO_PUBLISH,
            pending_data={
                "publish_id": publish_id,
                "upload_url": safe_upload_url,
                "video_url": public_url,
                "mime_type": video.mime_type,
                "byte_size": video.byte_size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunk_count,
            },
        )

    async def _put_chunk(
        self,
        *,
        upload_url: str,
        mime_type: str,
        chunk_bytes: bytes,
        start_offset: int,
        total_size: int,
    ) -> PublishStepResult | None:
        end_offset = start_offset + len(chunk_bytes) - 1
        put_resp = await self._http.put(
            upload_url,
            headers={
                "Content-Type": mime_type,
                "Content-Length": str(len(chunk_bytes)),
                "Content-Range": f"bytes {start_offset}-{end_offset}/{total_size}",
            },
            content=chunk_bytes,
            timeout=15.0,
        )
        if put_resp.status_code >= 400:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"TIKTOK_CHUNK_UPLOAD_{put_resp.status_code}",
                error_message=put_resp.text[:300],
            )
        return None

    async def finalize_publish(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        _ = access_token
        try:
            upload_url = validate_tiktok_upload_url(str(pending_data["upload_url"]))
            video_url = validate_media_url(
                str(pending_data["video_url"]), self._allowed_media_hosts
            )
        except MediaUrlRejectedError as exc:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_URL_REJECTED",
                error_message=str(exc),
            )

        mime_type = str(pending_data["mime_type"])
        total_size = int(pending_data["byte_size"])
        chunk_size = int(pending_data["chunk_size"])
        total_chunks = int(pending_data["total_chunk_count"])

        bytes_uploaded = 0
        chunk_idx = 0
        buf = bytearray()

        async with self._http.stream("GET", video_url, timeout=15.0) as src:
            if src.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"TIKTOK_MEDIA_FETCH_{src.status_code}",
                    error_message="Failed to fetch verified video bytes from object storage.",
                )
            async for piece in src.aiter_bytes(chunk_size=256 * 1024):
                if not piece:
                    continue
                buf.extend(piece)
                # Flush fixed-size chunks for all chunks prior to the final remainder chunk.
                while chunk_idx < total_chunks - 1 and len(buf) >= chunk_size:
                    to_send = bytes(buf[:chunk_size])
                    del buf[:chunk_size]
                    err = await self._put_chunk(
                        upload_url=upload_url,
                        mime_type=mime_type,
                        chunk_bytes=to_send,
                        start_offset=bytes_uploaded,
                        total_size=total_size,
                    )
                    if err is not None:
                        return err
                    bytes_uploaded += len(to_send)
                    chunk_idx += 1

        # Send final chunk (contains all remaining bytes up to total_size).
        if buf:
            err = await self._put_chunk(
                upload_url=upload_url,
                mime_type=mime_type,
                chunk_bytes=bytes(buf),
                start_offset=bytes_uploaded,
                total_size=total_size,
            )
            if err is not None:
                return err
            bytes_uploaded += len(buf)

        if bytes_uploaded != total_size:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_SIZE_MISMATCH",
                error_message=(
                    f"Streamed {bytes_uploaded} bytes to TikTok, expected {total_size} bytes."
                ),
            )

        return PublishStepResult(state=PublishStatus.PENDING_MEDIA, pending_data=pending_data)

    async def check_status(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        publish_id = str(pending_data.get("publish_id") or "").strip()
        if not publish_id:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_MISSING_PUBLISH_ID",
                error_message="Missing TikTok publish_id in pending state.",
            )

        resp = await self._http.post(
            _TIKTOK_STATUS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={"publish_id": publish_id},
            timeout=15.0,
        )
        if resp.status_code == 401:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="AUTH_REVOKED",
                error_message="TikTok access token rejected during status check.",
            )
        if resp.status_code >= 400:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code=f"TIKTOK_STATUS_{resp.status_code}",
                error_message=resp.text[:300],
            )

        payload = resp.json()
        data = payload.get("data") or {}
        status_str = str(data.get("status") or "PROCESSING_UPLOAD").upper()

        if status_str in ("PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD"):
            return PublishStepResult(state=PublishStatus.PENDING_MEDIA, pending_data=pending_data)
        if status_str in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            updated_pending = {**pending_data, "delivery_note": _TIKTOK_DELIVERY_NOTE}
            return PublishStepResult(
                state=PublishStatus.PUBLISHED,
                pending_data=updated_pending,
                external_post_id=publish_id,
                release_url=_TIKTOK_STUDIO_URL,
            )
        if status_str == "FAILED":
            fail_reason = str(data.get("fail_reason") or "TikTok rejected the draft video.")
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="TIKTOK_PUBLISH_FAILED",
                error_message=fail_reason[:300],
            )
        return PublishStepResult(state=PublishStatus.PENDING_MEDIA, pending_data=pending_data)

    async def fetch_metrics(
        self, external_post_id: str, access_token: str
    ) -> RawPlatformMetrics | None:
        _ = (external_post_id, access_token)
        # Draft Inbox uploads do not expose public video analytics until posted in the TikTok app.
        return None

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        resp = await self._http.post(
            _TIKTOK_OAUTH_ENDPOINT,
            data={
                "client_key": self._client_key,
                "client_secret": self._client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error") or "access_token" not in data:
            raise ValueError(
                str(data.get("error_description") or data.get("error") or "TikTok refresh failed")
            )
        expires_in = int(data.get("expires_in", 86400))
        rotated_refresh = str(data.get("refresh_token") or refresh_token)
        return OAuthTokenBundle(
            access_token=str(data["access_token"]),
            refresh_token=rotated_refresh,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
        )
