"""Unit tests for AES-256-GCM TokenVault and SSRF media URL validator."""

import base64
import os
from pathlib import Path

import pytest

from sre.core.config import Settings
from sre.core.security import MediaUrlRejectedError, TokenVault, VaultError, validate_media_url


def _gen_key_b64() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def test_token_vault_roundtrip_and_nonce_uniqueness() -> None:
    vault = TokenVault(active_key_id="k1", active_key_b64=_gen_key_b64())
    blob_a = vault.encrypt("secret-oauth-token", workspace_id="ws-1", platform="linkedin")
    blob_b = vault.encrypt("secret-oauth-token", workspace_id="ws-1", platform="linkedin")

    assert blob_a != blob_b
    assert b"secret-oauth-token" not in blob_a
    assert vault.decrypt(blob_a, workspace_id="ws-1", platform="linkedin") == "secret-oauth-token"


def test_token_vault_rejects_aad_swap_and_tamper() -> None:
    vault = TokenVault(active_key_id="k1", active_key_b64=_gen_key_b64())
    blob = vault.encrypt("ig-access-token", workspace_id="ws-1", platform="instagram")

    with pytest.raises(VaultError, match="authentication tag mismatch"):
        vault.decrypt(blob, workspace_id="ws-2", platform="instagram")

    with pytest.raises(VaultError, match="authentication tag mismatch"):
        vault.decrypt(blob, workspace_id="ws-1", platform="linkedin")


def test_token_vault_key_rotation_decrypts_legacy_tokens() -> None:
    old_key = _gen_key_b64()
    new_key = _gen_key_b64()

    old_vault = TokenVault(active_key_id="k1", active_key_b64=old_key)
    old_blob = old_vault.encrypt("legacy-refresh-token", workspace_id="ws-1", platform="youtube")

    rotated_vault = TokenVault(
        active_key_id="k2",
        active_key_b64=new_key,
        legacy_keys_b64={"k1": old_key},
    )
    assert (
        rotated_vault.decrypt(old_blob, workspace_id="ws-1", platform="youtube")
        == "legacy-refresh-token"
    )
    fresh_blob = rotated_vault.encrypt("new-token", workspace_id="ws-1", platform="youtube")
    assert fresh_blob.startswith(b"v1:k2:")


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://media.example.com/file.mp4",
        "https://127.0.0.1/file.mp4",
        "https://169.254.169.254/latest/meta-data",
        "https://user:pass@media.example.com/file.mp4",
        "https://evil.example.org/file.mp4",
    ],
)
def test_ssrf_media_url_validator_rejects_unsafe_targets(bad_url: str) -> None:
    with pytest.raises(MediaUrlRejectedError):
        validate_media_url(bad_url, ["media.example.com"])


def test_ssrf_media_url_validator_accepts_allowlisted_https() -> None:
    url = "https://media.example.com/workspaces/ws-1/assets/1/clip.mp4"
    assert validate_media_url(url, ["MEDIA.EXAMPLE.COM"]) == url


def test_settings_parses_comma_and_json_allowed_media_hosts_from_dotenv(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("ALLOWED_MEDIA_HOSTS=media.one.test,cdn.two.test\n", encoding="utf-8")
    loaded = Settings(_env_file=env_file)
    assert loaded.allowed_media_hosts == ["media.one.test", "cdn.two.test"]

    env_file.write_text('ALLOWED_MEDIA_HOSTS=["Media.Json.Test"]\n', encoding="utf-8")
    loaded_json = Settings(_env_file=env_file)
    assert loaded_json.allowed_media_hosts == ["media.json.test"]
