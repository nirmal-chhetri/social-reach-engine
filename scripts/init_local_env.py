#!/usr/bin/env python3
"""Initialize local gitignored .env files with fresh cryptographic keys."""

from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_ENV_PATH = REPO_ROOT / "apps" / "api" / ".env"
WEB_ENV_PATH = REPO_ROOT / "apps" / "web" / ".env.local"


def _create_api_env() -> bool:
    if API_ENV_PATH.exists():
        return False

    token_enc_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    auth_secret = secrets.token_urlsafe(32)
    cron_secret = secrets.token_urlsafe(24)
    passcode = secrets.token_urlsafe(12)

    content = f"""# Local development configuration (auto-generated, gitignored)
APP_ENV=development
LOG_LEVEL=INFO

# Database & Redis (local SQLite by default; swap for Neon Postgres / Upstash Redis in prod)
DATABASE_URL=sqlite+aiosqlite:///./sre_dev.db
REDIS_URL=

# Generated cryptographic secrets
TOKEN_ENCRYPTION_KEY_ID=k1
TOKEN_ENCRYPTION_KEY={token_enc_key}
AUTH_SECRET_KEY={auth_secret}
AUTH_REQUIRE_LOGIN=false
AUTH_PASSCODE={passcode}
CRON_SECRET={cron_secret}

# Object Storage: 'local' works card-free on your PC; switch to 's3' + S3_ENDPOINT_URL for Backblaze B2 / R2
STORAGE_BACKEND=local
S3_ENDPOINT_URL=
S3_REGION=auto
API_PUBLIC_BASE_URL=http://127.0.0.1:8000
LOCAL_STORAGE_DIR=.sre_media
R2_ACCOUNT_ID=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET_NAME=sre-media-dev
R2_PUBLIC_BASE_URL=https://media.example.invalid
ALLOWED_MEDIA_HOSTS=media.example.invalid

# Optional Free-Tier AI, Whisper & Trends (falls back cleanly offline if blank)
GEMINI_API_KEY=
GROQ_API_KEY=
YOUTUBE_API_KEY=

# Optional Social OAuth Client Credentials
FRONTEND_URL=http://127.0.0.1:3000
LINKEDIN_CLIENT_ID=
LINKEDIN_CLIENT_SECRET=
META_APP_ID=
META_APP_SECRET=
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
YOUTUBE_FORCE_PRIVATE_DRAFT=true
"""
    API_ENV_PATH.write_text(content, encoding="utf-8", newline="\n")
    return True


def _create_web_env() -> bool:
    if WEB_ENV_PATH.exists():
        return False
    WEB_ENV_PATH.write_text(
        "NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000\n",
        encoding="utf-8",
        newline="\n",
    )
    return True


def main() -> int:
    created_api = _create_api_env()
    created_web = _create_web_env()
    print(f"apps/api/.env: {'created' if created_api else 'already exists (kept intact)'}")
    print(f"apps/web/.env.local: {'created' if created_web else 'already exists (kept intact)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
