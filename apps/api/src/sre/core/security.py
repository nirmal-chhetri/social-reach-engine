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
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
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


def _validate_supabase_claims(
    data: dict[str, Any], *, expected_issuer: str | None = None
) -> tuple[str, str]:
    if int(data.get("exp", 0)) < int(time.time()):
        raise SessionTokenError("Supabase session expired")
    if data.get("role") != "authenticated" or not data.get("sub"):
        raise SessionTokenError("Supabase token missing authenticated subject")
    if expected_issuer:
        token_iss = str(data.get("iss") or "").rstrip("/")
        if token_iss != expected_issuer.rstrip("/"):
            raise SessionTokenError("Supabase token issuer mismatch")
    return str(data["sub"]), str(data.get("email", ""))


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
        if not isinstance(data, dict):
            raise SessionTokenError("Invalid Supabase claims")
        return _validate_supabase_claims(data)
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Invalid Supabase claims") from exc


def _verify_jwk_signature(
    *, alg: str, jwk: dict[str, Any], signing_input: bytes, signature: bytes
) -> bool:
    try:
        if alg == "ES256" and jwk.get("kty") == "EC" and jwk.get("crv") == "P-256":
            if len(signature) != 64:
                return False
            x_int = int.from_bytes(_b64url_decode(str(jwk["x"])), "big")
            y_int = int.from_bytes(_b64url_decode(str(jwk["y"])), "big")
            pub_ec = ec.EllipticCurvePublicNumbers(x_int, y_int, ec.SECP256R1()).public_key()
            r_int = int.from_bytes(signature[:32], "big")
            s_int = int.from_bytes(signature[32:], "big")
            pub_ec.verify(
                encode_dss_signature(r_int, s_int),
                signing_input,
                ec.ECDSA(hashes.SHA256()),
            )
            return True

        if alg == "RS256" and jwk.get("kty") == "RSA":
            n_int = int.from_bytes(_b64url_decode(str(jwk["n"])), "big")
            e_int = int.from_bytes(_b64url_decode(str(jwk["e"])), "big")
            pub_rsa = rsa.RSAPublicNumbers(e_int, n_int).public_key()
            pub_rsa.verify(
                signature,
                signing_input,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            return True
    except (InvalidSignature, KeyError, ValueError, TypeError):
        return False
    return False


def verify_supabase_jwt_with_jwks(
    token: str,
    *,
    jwks: list[dict[str, Any]],
    expected_issuer: str | None = None,
) -> tuple[str, str]:
    """Verify an asymmetric Supabase Auth JWT (ES256 or RS256) against project JWKS."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise SessionTokenError("Malformed Supabase token")
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if not isinstance(header, dict):
            raise SessionTokenError("Malformed Supabase JWT header")
        alg = str(header.get("alg") or "")
        kid = header.get("kid")
        signature = _b64url_decode(sig_b64)
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Malformed Supabase token encoding") from exc

    if alg not in ("ES256", "RS256"):
        raise SessionTokenError(f"Unsupported Supabase JWT algorithm: {alg or 'unknown'}")

    candidates = [k for k in jwks if kid is None or k.get("kid") == kid]
    if not candidates:
        raise SessionTokenError("Supabase signing key not found in JWKS")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    if not any(
        _verify_jwk_signature(
            alg=alg,
            jwk=candidate,
            signing_input=signing_input,
            signature=signature,
        )
        for candidate in candidates
    ):
        raise SessionTokenError("Invalid Supabase token signature")

    try:
        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(data, dict):
            raise SessionTokenError("Invalid Supabase claims")
        return _validate_supabase_claims(data, expected_issuer=expected_issuer)
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Invalid Supabase claims") from exc


class SupabaseJwksCache:
    """In-memory TTL cache for a Supabase project's public JWKS keys."""

    def __init__(self, *, ttl_seconds: float = 600.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    async def get_keys(
        self,
        *,
        supabase_url: str,
        http_client: httpx.AsyncClient,
        force_refresh: bool = False,
    ) -> list[dict[str, Any]]:
        base = supabase_url.strip().rstrip("/")
        if not base:
            return []
        now = time.monotonic()
        cached = self._cache.get(base)
        if not force_refresh and cached is not None and now < cached[0]:
            return cached[1]
        jwks_url = f"{base}/auth/v1/.well-known/jwks.json"
        try:
            res = await http_client.get(jwks_url, timeout=5.0)
            res.raise_for_status()
            payload = res.json()
        except Exception as exc:
            raise SessionTokenError("Failed to fetch Supabase JWKS keys") from exc
        raw_keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(raw_keys, list):
            raise SessionTokenError("Malformed Supabase JWKS response")
        keys = [k for k in raw_keys if isinstance(k, dict)]
        self._cache[base] = (now + self._ttl_seconds, keys)
        return keys


async def verify_supabase_token_async(
    token: str,
    *,
    supabase_url: str,
    jwt_secret: str,
    http_client: httpx.AsyncClient,
    jwks_cache: SupabaseJwksCache,
) -> tuple[str, str]:
    """Verify Supabase Auth JWT supporting both modern ES256/RS256 JWKS and legacy HS256."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise SessionTokenError("Malformed Supabase token")
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        if not isinstance(header, dict):
            raise SessionTokenError("Malformed Supabase JWT header")
    except SessionTokenError:
        raise
    except Exception as exc:
        raise SessionTokenError("Malformed Supabase JWT header") from exc

    alg = str(header.get("alg") or "")
    if alg == "HS256":
        cleaned_secret = jwt_secret.strip()
        if not cleaned_secret:
            raise SessionTokenError("SUPABASE_JWT_SECRET is not configured for HS256 tokens")
        return verify_supabase_jwt(token, jwt_secret=cleaned_secret)

    if alg in ("ES256", "RS256"):
        cleaned_url = supabase_url.strip().rstrip("/")
        if not cleaned_url:
            raise SessionTokenError(
                "SUPABASE_URL is not configured for asymmetric JWT verification"
            )
        expected_issuer = f"{cleaned_url}/auth/v1"
        keys = await jwks_cache.get_keys(supabase_url=cleaned_url, http_client=http_client)
        kid = header.get("kid")
        if kid is not None and not any(k.get("kid") == kid for k in keys):
            keys = await jwks_cache.get_keys(
                supabase_url=cleaned_url,
                http_client=http_client,
                force_refresh=True,
            )
        return verify_supabase_jwt_with_jwks(token, jwks=keys, expected_issuer=expected_issuer)

    raise SessionTokenError(f"Unsupported Supabase JWT algorithm: {alg or 'unknown'}")
