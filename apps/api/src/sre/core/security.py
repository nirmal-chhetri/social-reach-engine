"""Cryptographic Token Vault (AES-256-GCM + AAD) and SSRF URL validator."""

import base64
import ipaddress
import os
from collections.abc import Iterable
from urllib.parse import urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_BYTES = 12
_KEY_BYTES = 32
_ENVELOPE_VERSION = "v1"


class VaultError(Exception):
    """Raised when token encryption, decryption, or key loading fails."""


class MediaUrlRejectedError(ValueError):
    """Raised when a media URL violates SSRF allowlist rules."""


def _decode_aes256_key(encoded_key: str) -> bytes:
    """Decode a base64-encoded 256-bit key."""
    try:
        raw = base64.urlsafe_b64decode(encoded_key.encode("ascii"))
    except Exception as exc:
        raise VaultError("Invalid base64 key encoding") from exc
    if len(raw) != _KEY_BYTES:
        raise VaultError(f"Expected 32-byte AES-256 key, got {len(raw)} bytes")
    return raw


def _build_aad(workspace_id: str, platform: str) -> bytes:
    """Bind ciphertext integrity to tenant workspace and social platform."""
    return f"{workspace_id}:{platform}".encode()


class TokenVault:
    """Versioned AES-256-GCM token vault supporting key rotation and AAD binding."""

    def __init__(
        self,
        active_key_id: str,
        active_key_b64: str,
        legacy_keys_b64: dict[str, str] | None = None,
    ) -> None:
        if not active_key_id or ":" in active_key_id:
            raise VaultError("active_key_id must be non-empty and cannot contain ':'")
        self._active_key_id = active_key_id
        self._ciphers: dict[str, AESGCM] = {
            active_key_id: AESGCM(_decode_aes256_key(active_key_b64))
        }
        if legacy_keys_b64:
            for key_id, key_b64 in legacy_keys_b64.items():
                self._ciphers[key_id] = AESGCM(_decode_aes256_key(key_b64))

    def encrypt(self, plaintext: str, *, workspace_id: str, platform: str) -> bytes:
        """Encrypt an OAuth token with a fresh 96-bit nonce and tenant AAD."""
        if not plaintext:
            raise VaultError("Cannot encrypt an empty token")
        nonce = os.urandom(_NONCE_BYTES)
        aad = _build_aad(workspace_id, platform)
        ciphertext = self._ciphers[self._active_key_id].encrypt(
            nonce, plaintext.encode("utf-8"), aad
        )
        header = f"{_ENVELOPE_VERSION}:{self._active_key_id}:".encode("ascii")
        return header + nonce + ciphertext

    def decrypt(self, token_blob: bytes, *, workspace_id: str, platform: str) -> str:
        """Decrypt and verify AAD authenticity of a stored token blob."""
        try:
            prefix_end_1 = token_blob.index(b":")
            prefix_end_2 = token_blob.index(b":", prefix_end_1 + 1)
            version = token_blob[:prefix_end_1].decode("ascii")
            key_id = token_blob[prefix_end_1 + 1 : prefix_end_2].decode("ascii")
            payload = token_blob[prefix_end_2 + 1 :]
        except (ValueError, UnicodeDecodeError) as exc:
            raise VaultError("Malformed encrypted token envelope") from exc

        if version != _ENVELOPE_VERSION:
            raise VaultError(f"Unsupported vault envelope version: {version}")
        cipher = self._ciphers.get(key_id)
        if cipher is None:
            raise VaultError(f"Unknown vault key id: {key_id}")
        if len(payload) <= _NONCE_BYTES:
            raise VaultError("Encrypted payload too short")

        nonce = payload[:_NONCE_BYTES]
        ciphertext = payload[_NONCE_BYTES:]
        aad = _build_aad(workspace_id, platform)
        try:
            plaintext_bytes = cipher.decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise VaultError("Token authentication tag mismatch (wrong key or AAD)") from exc
        return plaintext_bytes.decode("utf-8")


def validate_media_url(url: str, allowed_hosts: Iterable[str]) -> str:
    """Validate that a media URL uses HTTPS on an allowlisted R2 host (SSRF guard)."""
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise MediaUrlRejectedError("Media URL must use HTTPS")
    if parsed.username or parsed.password:
        raise MediaUrlRejectedError("Media URL must not embed credentials")

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise MediaUrlRejectedError("Media URL missing hostname")

    # Reject raw IP addresses (loopback, link-local, RFC1918, etc.)
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise MediaUrlRejectedError("Media URL hostname must not be an IP literal")

    normalized_allowlist = {h.strip().lower() for h in allowed_hosts if h.strip()}
    if hostname not in normalized_allowlist:
        raise MediaUrlRejectedError(f"Media host '{hostname}' is not in allowlist")
    return url
