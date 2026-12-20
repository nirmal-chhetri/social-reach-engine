"""Local disk StorageClientProtocol adapter for card-free development testing."""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

from sre.adapters.storage.r2 import PresignedUpload, StoredObjectInfo, sanitize_filename


class LocalStorageError(ValueError):
    """Raised on invalid local object key, signature, or upload payload."""


class LocalDiskStorageClient:
    """Writes uploaded media to a bounded local workspace folder with HMAC-signed URLs."""

    def __init__(
        self,
        *,
        base_dir: str | Path,
        api_public_base_url: str,
        signing_secret: bytes,
        presign_expiry_seconds: int = 600,
    ) -> None:
        self._base_dir = Path(base_dir).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._api_base = api_public_base_url.rstrip("/")
        self._secret = signing_secret
        self._presign_expiry_seconds = presign_expiry_seconds

    def _safe_path(self, r2_key: str) -> Path:
        cleaned = r2_key.replace("\\", "/").lstrip("/")
        if not cleaned or ".." in Path(cleaned).parts:
            raise LocalStorageError("Invalid local storage key")
        target = (self._base_dir / cleaned).resolve()
        if not target.is_relative_to(self._base_dir):
            raise LocalStorageError("Path traversal outside local storage root rejected")
        return target

    def _meta_path(self, target: Path) -> Path:
        return target.with_name(f"{target.name}.meta.json")

    def sign_key(self, *, r2_key: str, method: str, exp: int) -> str:
        msg = f"{method.upper()}:{r2_key}:{exp}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def verify_signature(self, *, r2_key: str, method: str, exp: int, sig: str) -> bool:
        if exp < int(time.time()):
            return False
        expected = self.sign_key(r2_key=r2_key, method=method, exp=exp)
        return hmac.compare_digest(expected, sig)

    def build_public_url(self, r2_key: str) -> str:
        exp = int(time.time()) + 86_400
        sig = self.sign_key(r2_key=r2_key, method="GET", exp=exp)
        qs = urlencode({"exp": exp, "sig": sig})
        return f"{self._api_base}/v1/media/local/{r2_key.lstrip('/')}?{qs}"

    def create_presigned_upload(
        self,
        *,
        workspace_id: uuid.UUID,
        asset_id: uuid.UUID,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignedUpload:
        safe_name = sanitize_filename(filename)
        r2_key = f"workspaces/{workspace_id}/assets/{asset_id}/{safe_name}"
        exp = int(time.time()) + self._presign_expiry_seconds
        sig = self.sign_key(r2_key=r2_key, method="PUT", exp=exp)
        qs = urlencode({"exp": exp, "sig": sig, "mime": mime_type, "size": byte_size})
        upload_url = f"{self._api_base}/v1/media/local/{r2_key}?{qs}"
        return PresignedUpload(
            r2_key=r2_key,
            upload_url=upload_url,
            expires_in_sec=self._presign_expiry_seconds,
        )

    def write_uploaded_object(self, *, r2_key: str, content: bytes, content_type: str) -> None:
        target = self._safe_path(r2_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        self._meta_path(target).write_text(
            json.dumps({"content_type": content_type, "byte_size": len(content)}),
            encoding="utf-8",
        )

    def verify_uploaded_object(self, *, r2_key: str) -> StoredObjectInfo | None:
        try:
            target = self._safe_path(r2_key)
        except LocalStorageError:
            return None
        if not target.is_file():
            return None
        meta_file = self._meta_path(target)
        guessed, _ = mimetypes.guess_type(target.name)
        content_type = guessed or "application/octet-stream"
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                content_type = str(meta.get("content_type") or content_type)
            except (OSError, ValueError):
                content_type = guessed or "application/octet-stream"
        return StoredObjectInfo(
            r2_key=r2_key,
            byte_size=target.stat().st_size,
            content_type=content_type,
            public_url=self.build_public_url(r2_key),
        )

    def read_object_bytes(self, *, r2_key: str) -> bytes | None:
        try:
            target = self._safe_path(r2_key)
        except LocalStorageError:
            return None
        if not target.is_file():
            return None
        return target.read_bytes()

    def put_text_object(
        self, *, r2_key: str, content: str, content_type: str = "application/x-subrip"
    ) -> str:
        self.write_uploaded_object(
            r2_key=r2_key, content=content.encode("utf-8"), content_type=content_type
        )
        return self.build_public_url(r2_key)

    def delete_object(self, *, r2_key: str) -> None:
        target = self._safe_path(r2_key)
        target.unlink(missing_ok=True)
        self._meta_path(target).unlink(missing_ok=True)

    def check_bucket_accessible(self) -> bool:
        return self._base_dir.is_dir()
