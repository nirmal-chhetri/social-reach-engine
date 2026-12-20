"""Cloudflare R2 S3-compatible presigned upload & verification adapter."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from sre.core.security import validate_media_url

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_FILENAME_CLEAN_RE = re.compile(r"[^a-zA-Z0-9._-]+")

ALLOWED_MEDIA_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "audio/mpeg",
        "audio/mp4",
        "audio/wav",
        "audio/webm",
        "text/plain",
        "application/x-subrip",
    }
)


@dataclass(frozen=True)
class PresignedUpload:
    """Short-lived direct-to-R2 PUT presigned URL payload."""

    r2_key: str
    upload_url: str
    expires_in_sec: int


@dataclass(frozen=True)
class StoredObjectInfo:
    """Metadata confirmed via R2 HeadObject."""

    r2_key: str
    byte_size: int
    content_type: str
    public_url: str


class StorageClientProtocol(Protocol):
    """Typed storage contract allowing deterministic fakes in tests."""

    def create_presigned_upload(
        self,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignedUpload: ...

    def verify_uploaded_object(self, *, r2_key: str) -> StoredObjectInfo | None: ...

    def read_object_bytes(self, *, r2_key: str) -> bytes | None: ...

    def put_text_object(
        self, *, r2_key: str, content: str, content_type: str = "application/x-subrip"
    ) -> str: ...

    def delete_object(self, *, r2_key: str) -> None: ...

    def check_bucket_accessible(self) -> bool: ...


def sanitize_filename(filename: str) -> str:
    """Normalize a user filename for safe S3/R2 object key construction."""
    basename = filename.replace("\\", "/").split("/")[-1].strip()
    cleaned = _FILENAME_CLEAN_RE.sub("-", basename).strip("-")
    return cleaned[:96] or "media-bin"


class StorageNotConfiguredError(RuntimeError):
    """Raised when object storage operations run without Cloudflare R2 credentials."""


class R2StorageClient:
    """S3v4 storage client for Cloudflare R2, Backblaze B2, and compatible buckets."""

    def __init__(
        self,
        *,
        account_id: str,
        access_key_id: str,
        secret_access_key: str,
        bucket_name: str,
        public_base_url: str,
        allowed_media_hosts: list[str],
        presign_expiry_seconds: int = 600,
        endpoint_url: str = "",
        region_name: str = "auto",
        s3_client: S3Client | None = None,
    ) -> None:
        self._bucket_name = bucket_name
        self._public_base_url = public_base_url.rstrip("/")
        self._allowed_media_hosts = allowed_media_hosts
        self._presign_expiry_seconds = presign_expiry_seconds

        if s3_client is not None:
            self._s3: S3Client | None = s3_client
        elif endpoint_url.strip() or account_id.strip():
            resolved_endpoint = (
                endpoint_url.strip().rstrip("/")
                if endpoint_url.strip()
                else f"https://{account_id.strip()}.r2.cloudflarestorage.com"
            )
            self._s3 = boto3.client(
                "s3",
                endpoint_url=resolved_endpoint,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                region_name=region_name.strip() or "auto",
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        else:
            self._s3 = None

    def _require_s3(self) -> S3Client:
        if self._s3 is None:
            raise StorageNotConfiguredError(
                "Cloudflare R2 credentials (R2_ACCOUNT_ID / keys) are not configured"
            )
        return self._s3

    def build_object_key(
        self, *, workspace_id: uuid.UUID, asset_id: uuid.UUID, filename: str
    ) -> str:
        """Build a tenant-scoped R2 object key."""
        safe_name = sanitize_filename(filename)
        return f"workspaces/{workspace_id}/assets/{asset_id}/{safe_name}"

    def build_public_url(self, r2_key: str) -> str:
        """Build and SSRF-validate the public CDN URL for platform ingestion."""
        candidate = f"{self._public_base_url}/{r2_key.lstrip('/')}"
        return validate_media_url(candidate, self._allowed_media_hosts)

    def create_presigned_upload(
        self,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignedUpload:
        """Generate a short-lived presigned PUT URL bounded by size and MIME type."""
        s3 = self._require_s3()
        r2_key = self.build_object_key(
            workspace_id=workspace_id, asset_id=asset_id, filename=filename
        )
        upload_url = s3.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self._bucket_name,
                "Key": r2_key,
                "ContentType": mime_type,
                "ContentLength": byte_size,
            },
            ExpiresIn=self._presign_expiry_seconds,
        )
        return PresignedUpload(
            r2_key=r2_key,
            upload_url=upload_url,
            expires_in_sec=self._presign_expiry_seconds,
        )

    def verify_uploaded_object(self, *, r2_key: str) -> StoredObjectInfo | None:
        """Confirm uploaded object existence and metadata via R2 HeadObject."""
        s3 = self._require_s3()
        try:
            head = s3.head_object(Bucket=self._bucket_name, Key=r2_key)
        except ClientError:
            return None
        return StoredObjectInfo(
            r2_key=r2_key,
            byte_size=int(head.get("ContentLength", 0)),
            content_type=str(head.get("ContentType", "application/octet-stream")),
            public_url=self.build_public_url(r2_key),
        )

    def read_object_bytes(self, *, r2_key: str) -> bytes | None:
        """Download raw object bytes directly from private R2 bucket."""
        s3 = self._require_s3()
        try:
            obj = s3.get_object(Bucket=self._bucket_name, Key=r2_key)
        except ClientError:
            return None
        body = obj["Body"].read()
        return bytes(body)

    def put_text_object(
        self, *, r2_key: str, content: str, content_type: str = "application/x-subrip"
    ) -> str:
        """Upload generated text artifacts (such as .srt captions) into R2."""
        s3 = self._require_s3()
        s3.put_object(
            Bucket=self._bucket_name,
            Key=r2_key,
            Body=content.encode("utf-8"),
            ContentType=content_type,
        )
        return self.build_public_url(r2_key)

    def delete_object(self, *, r2_key: str) -> None:
        self._require_s3().delete_object(Bucket=self._bucket_name, Key=r2_key)

    def check_bucket_accessible(self) -> bool:
        """Verify R2 bucket credentials and reachability."""
        if self._s3 is None:
            return False
        try:
            self._s3.head_bucket(Bucket=self._bucket_name)
        except (ClientError, BotoCoreError):
            return False
        return True
