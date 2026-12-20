"""Integration test fixtures: in-memory SQLite async DB, fake R2 storage, fake Redis."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sre.adapters.storage.r2 import PresignedUpload, StoredObjectInfo
from sre.core.security import validate_media_url


@dataclass
class InMemoryR2Storage:
    """Deterministic test double implementing StorageClientProtocol."""

    bucket_accessible: bool = True
    public_base_url: str = "https://media.example.invalid"
    allowed_hosts: list[str] = field(default_factory=lambda: ["media.example.invalid"])
    uploaded_objects: dict[str, tuple[int, str]] = field(default_factory=dict)
    raw_bytes_by_key: dict[str, bytes] = field(default_factory=dict)

    def create_presigned_upload(
        self,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignedUpload:
        r2_key = f"workspaces/{workspace_id}/assets/{asset_id}/{filename}"
        self.uploaded_objects[r2_key] = (byte_size, mime_type)
        self.raw_bytes_by_key.setdefault(r2_key, b"fake-media-bytes")
        return PresignedUpload(
            r2_key=r2_key,
            upload_url=f"https://r2-upload.example.invalid/{r2_key}?X-Amz-Signature=test",
            expires_in_sec=600,
        )

    def verify_uploaded_object(self, *, r2_key: str) -> StoredObjectInfo | None:
        item = self.uploaded_objects.get(r2_key)
        if item is None:
            return None
        byte_size, content_type = item
        public_url = validate_media_url(f"{self.public_base_url}/{r2_key}", self.allowed_hosts)
        return StoredObjectInfo(
            r2_key=r2_key,
            byte_size=byte_size,
            content_type=content_type,
            public_url=public_url,
        )

    def read_object_bytes(self, *, r2_key: str) -> bytes | None:
        return self.raw_bytes_by_key.get(r2_key)

    def put_text_object(
        self, *, r2_key: str, content: str, content_type: str = "application/x-subrip"
    ) -> str:
        encoded = content.encode("utf-8")
        self.uploaded_objects[r2_key] = (len(encoded), content_type)
        self.raw_bytes_by_key[r2_key] = encoded
        return validate_media_url(f"{self.public_base_url}/{r2_key}", self.allowed_hosts)

    def delete_object(self, *, r2_key: str) -> None:
        self.uploaded_objects.pop(r2_key, None)
        self.raw_bytes_by_key.pop(r2_key, None)

    def check_bucket_accessible(self) -> bool:
        return self.bucket_accessible


class FakeRedis:
    """Minimal async Redis ping double."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy

    async def ping(self) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unreachable")
        return True
