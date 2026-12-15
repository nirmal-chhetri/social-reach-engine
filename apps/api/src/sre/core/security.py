"""Cryptographic Token Vault (AES-256-GCM + AAD), HS256 JWT sessions, and SSRF guard."""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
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


class SessionTokenError(ValueError):
    """Raised when a bearer session token is missing, expired, malformed, or forged."""


@dataclass(frozen=True)
class SessionClaims:
    """Verified user and workspace identity extracted from a signed session JWT."""

    user_id: uuid.UUID
    workspace_id: uuid.UUID
    email: str
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(f"{segment}{padding}".encode("ascii"))


def resolve_auth_secret(
    configured_secret: str,
    *,
    fallback_seed: str,
    require_explicit: bool,
) -> bytes:
    """Return HMAC signing bytes, requiring explicit secret when strict login is enabled."""
    cleaned = configured_secret.strip()
    if cleaned:
        return hashlib.sha256(cleaned.encode("utf-8")).digest()
    if require_explicit:
        raise SessionTokenError("AUTH_SECRET_KEY must be set when auth_require_login is enabled")
    return hashlib.sha256(f"dev-jwt:{fallback_seed}".encode()).digest()


def create_session_token(
    *,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    email: str,
    secret: bytes,
    ttl_seconds: int = 86400 * 7,
) -> str:
    """Sign a compact HS256 JWT binding user identity to primary workspace."""
    header = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": str(user_id),
                "ws": str(workspace_id),
                "email": email,
                "exp": int(time.time()) + ttl_seconds,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def verify_session_token(token: str, *, secret: bytes) -> SessionClaims:
    """Verify HS256 JWT signature and expiration cleanly."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise SessionTokenError("Malformed bearer token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise SessionTokenError("Invalid bearer token signature")

    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256":
            raise SessionTokenError("Unsupported JWT algorithm")
        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        exp = int(data["exp"])
        if exp < int(time.time()):
            raise SessionTokenError("Session token expired")
        return SessionClaims(
            user_id=uuid.UUID(str(data["sub"])),
            workspace_id=uuid.UUID(str(data["ws"])),
            email=str(data.get("email", "")),
            exp=exp,
        )
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Invalid token claims") from exc


def verify_supabase_jwt(token: str, *, jwt_secret: str) -> tuple[str, str]:
    """Verify a Supabase Auth HS256 JWT; returns (auth_subject, email). Never trusts user_metadata."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise SessionTokenError("Malformed Supabase token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64url_encode(
        hmac.new(jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise SessionTokenError("Invalid Supabase token signature")
    try:
        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            raise SessionTokenError("Supabase session expired")
        if data.get("role") != "authenticated" or not data.get("sub"):
            raise SessionTokenError("Supabase token missing authenticated subject")
        return str(data["sub"]), str(data.get("email", ""))
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Invalid Supabase claims") from exc
