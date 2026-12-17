"""Media upload orchestration service backed by Cloudflare R2."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.storage.r2 import ALLOWED_MEDIA_MIME_TYPES, StorageClientProtocol
from sre.db.models import MediaAsset


class MediaValidationError(ValueError):
    """Raised when upload request violates MIME or size limits."""


class MediaNotFoundError(LookupError):
    """Raised when media asset does not exist in the workspace or R2."""


@dataclass(frozen=True)
class PresignMediaResult:
    """Response returned when initiating a direct-to-R2 browser upload."""

    asset_id: uuid.UUID
    r2_key: str
    upload_url: str
    expires_in_sec: int


@dataclass(frozen=True)
class VerifiedMediaResult:
    """Response returned after verifying uploaded media in R2."""

    asset_id: uuid.UUID
    r2_key: str
    byte_size: int
    mime_type: str
    public_url: str
    upload_verified: bool
    width: int | None = None
    height: int | None = None
    duration_sec: float | None = None


class MediaService:
    """Validates media metadata, issues presigned URLs, and confirms uploads."""

    def __init__(self, storage: StorageClientProtocol, *, max_upload_bytes: int) -> None:
        self._storage = storage
        self._max_upload_bytes = max_upload_bytes

    async def initiate_presigned_upload(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignMediaResult:
        """Validate upload bounds, issue R2 signed PUT URL, and persist pending asset."""
        normalized_mime = mime_type.strip().lower()
        if normalized_mime not in ALLOWED_MEDIA_MIME_TYPES:
            raise MediaValidationError(f"Unsupported media MIME type: {normalized_mime}")
        if byte_size <= 0 or byte_size > self._max_upload_bytes:
            raise MediaValidationError(f"byte_size must be between 1 and {self._max_upload_bytes}")

        asset_id = uuid.uuid4()
        presigned = self._storage.create_presigned_upload(
            workspace_id=workspace_id,
            asset_id=asset_id,
            filename=filename,
            mime_type=normalized_mime,
            byte_size=byte_size,
        )
        asset = MediaAsset(
            id=asset_id,
            workspace_id=workspace_id,
            r2_key=presigned.r2_key,
            mime_type=normalized_mime,
            byte_size=byte_size,
            upload_verified=False,
        )
        session.add(asset)
        await session.flush()

        return PresignMediaResult(
            asset_id=asset.id,
            r2_key=presigned.r2_key,
            upload_url=presigned.upload_url,
            expires_in_sec=presigned.expires_in_sec,
        )

    async def complete_upload(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        width: int | None = None,
        height: int | None = None,
        duration_sec: float | None = None,
    ) -> VerifiedMediaResult:
        """Verify R2 object existence via HeadObject and mark MediaAsset verified."""
        stmt = select(MediaAsset).where(
            MediaAsset.id == asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
        asset = (await session.execute(stmt)).scalar_one_or_none()
        if asset is None:
            raise MediaNotFoundError("Media asset not found in workspace")

        stored = self._storage.verify_uploaded_object(r2_key=asset.r2_key)
        if stored is None or stored.byte_size <= 0:
            raise MediaNotFoundError("Uploaded object missing or empty in object storage")

        asset.byte_size = stored.byte_size
        asset.upload_verified = True
        if width is not None:
            asset.width = width
        if height is not None:
            asset.height = height
        if duration_sec is not None:
            asset.duration_sec = duration_sec
        await session.flush()

        return VerifiedMediaResult(
            asset_id=asset.id,
            r2_key=asset.r2_key,
            byte_size=asset.byte_size,
            mime_type=asset.mime_type,
            public_url=stored.public_url,
            upload_verified=True,
            width=asset.width,
            height=asset.height,
            duration_sec=asset.duration_sec,
        )

    async def transcribe_asset(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        llm_client: object,
        language: str | None = None,
    ) -> tuple[MediaAsset, str]:
        """Run Groq Whisper on verified audio/video media and store .srt subtitles in R2."""
        from sre.adapters.llm.client import DualLLMClient

        if not isinstance(llm_client, DualLLMClient):
            raise TypeError("Expected DualLLMClient instance")

        stmt = select(MediaAsset).where(
            MediaAsset.id == asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
        asset = (await session.execute(stmt)).scalar_one_or_none()
        if asset is None or not asset.upload_verified:
            raise MediaNotFoundError("Verified media asset not found in workspace")
        if not (asset.mime_type.startswith("video/") or asset.mime_type.startswith("audio/")):
            raise MediaValidationError("Only audio or video assets can be transcribed")

        media_bytes = self._storage.read_object_bytes(r2_key=asset.r2_key)
        if not media_bytes:
            raise MediaNotFoundError("Media bytes unavailable in object storage")

        filename = asset.r2_key.rsplit("/", 1)[-1]
        transcript = await llm_client.transcribe_media(
            media_bytes=media_bytes,
            filename=filename,
            mime_type=asset.mime_type,
            language=language,
        )
        srt_key = f"workspaces/{workspace_id}/assets/{asset.id}/captions.srt"
        self._storage.put_text_object(
            r2_key=srt_key, content=transcript.srt_content, content_type="application/x-subrip"
        )
        asset.transcript_text = transcript.text
        asset.subtitle_r2_key = srt_key
        if transcript.duration_sec is not None and asset.duration_sec is None:
            asset.duration_sec = transcript.duration_sec
        await session.flush()
        return asset, transcript.srt_content
