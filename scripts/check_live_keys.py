#!/usr/bin/env python3
"""Diagnostic script verifying live API credentials and local/S3 storage without printing secrets."""

from __future__ import annotations

import asyncio
import io
import struct
import sys
import wave
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api" / "src"))

from sre.adapters.llm.client import DualLLMClient  # noqa: E402
from sre.adapters.storage.local import LocalDiskStorageClient  # noqa: E402
from sre.adapters.storage.r2 import R2StorageClient  # noqa: E402
from sre.core.config import Settings  # noqa: E402
from sre.core.security import resolve_auth_secret  # noqa: E402
from sre.services.optimizer import OptimizedVariantSchema  # noqa: E402


def _make_tiny_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack("<" + "h" * 8000, *([0] * 8000)))
    return buf.getvalue()


async def main() -> int:
    settings = Settings()
    print(f"Environment: {settings.app_env} | Frontend: {settings.frontend_url}")

    # 1. Storage check
    if settings.storage_backend == "local":
        sec = resolve_auth_secret(
            settings.auth_secret_key.get_secret_value(),
            fallback_seed=settings.token_encryption_key.get_secret_value(),
            require_explicit=False,
        )
        local = LocalDiskStorageClient(
            base_dir=REPO_ROOT / settings.local_storage_dir,
            api_public_base_url=settings.api_public_base_url,
            signing_secret=sec,
        )
        print(f"[OK]   Storage: local disk ({local.check_bucket_accessible()})")
    else:
        s3 = R2StorageClient(
            account_id=settings.r2_account_id,
            access_key_id=settings.r2_access_key_id,
            secret_access_key=settings.r2_secret_access_key.get_secret_value(),
            bucket_name=settings.r2_bucket_name,
            public_base_url=settings.r2_public_base_url,
            allowed_media_hosts=settings.allowed_media_hosts,
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
        )
        ok = s3.check_bucket_accessible()
        print(f"[{'OK' if ok else 'FAIL'}] Storage: S3 bucket accessible={ok}")

    async with httpx.AsyncClient(timeout=15.0) as http:
        gem_key = settings.gemini_api_key.get_secret_value().strip()
        groq_key = settings.groq_api_key.get_secret_value().strip()
        yt_key = settings.youtube_api_key.get_secret_value().strip()

        # 2. Gemini Chat + Embeddings
        if gem_key:
            client = DualLLMClient(
                http,
                gemini_api_key=gem_key,
                gemini_chat_model=settings.gemini_chat_model,
                gemini_embed_model=settings.gemini_embed_model,
            )
            try:
                out = await client.generate_structured(
                    system_prompt="Return a concise 1-sentence LinkedIn draft.",
                    user_prompt="Social media scheduling engine test.",
                    schema_cls=OptimizedVariantSchema,
                )
                vec = await client.embed_768("test embedding")
                print(
                    f"[OK]   GEMINI_API_KEY: chat={settings.gemini_chat_model} "
                    f"({len(out.adapted_text)} chars), embed={len(vec)}-dim"
                )
            except Exception as exc:
                print(f"[FAIL] GEMINI_API_KEY: {exc}")
        else:
            print("[MISS] GEMINI_API_KEY: not set (AI rewrites fall back offline)")

        # 3. Groq Chat + Whisper
        if groq_key:
            g_client = DualLLMClient(
                http,
                groq_api_key=groq_key,
                groq_chat_model=settings.groq_chat_model,
                groq_whisper_model=settings.groq_whisper_model,
            )
            try:
                out_g = await g_client.generate_structured(
                    system_prompt="Return a concise 1-sentence post.",
                    user_prompt="Hello test",
                    schema_cls=OptimizedVariantSchema,
                )
                tr = await g_client.transcribe_media(
                    media_bytes=_make_tiny_wav(),
                    filename="silence.wav",
                    mime_type="audio/wav",
                )
                print(
                    f"[OK]   GROQ_API_KEY: chat={settings.groq_chat_model} ({len(out_g.adapted_text)} chars), "
                    f"whisper={settings.groq_whisper_model} (srt_len={len(tr.srt_content)})"
                )
            except Exception as exc:
                print(f"[FAIL] GROQ_API_KEY: {exc}")
        else:
            print("[MISS] GROQ_API_KEY: not set")

        # 4. YouTube Public Data API
        if yt_key:
            r = await http.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet",
                    "chart": "mostPopular",
                    "regionCode": "US",
                    "videoCategoryId": "28",
                    "maxResults": "2",
                    "key": yt_key,
                },
            )
            if r.status_code == 200:
                cnt = len(r.json().get("items", []))
                print(f"[OK]   YOUTUBE_API_KEY: fetched {cnt} trending videos")
            else:
                print(f"[FAIL] YOUTUBE_API_KEY: HTTP {r.status_code} {r.text[:160]}")
        else:
            print("[MISS] YOUTUBE_API_KEY: not set")

    # 5. OAuth credentials status
    oauth_pairs = [
        (
            "YouTube OAuth",
            settings.google_client_id,
            settings.google_client_secret.get_secret_value(),
        ),
        (
            "LinkedIn OAuth",
            settings.linkedin_client_id,
            settings.linkedin_client_secret.get_secret_value(),
        ),
        ("Meta (IG/FB) OAuth", settings.meta_app_id, settings.meta_app_secret.get_secret_value()),
    ]
    for label, cid, csec in oauth_pairs:
        status_tag = "OK" if (cid.strip() and csec.strip()) else "TODO"
        msg = (
            "credentials present"
            if status_tag == "OK"
            else "empty in apps/api/.env (needed for user login)"
        )
        print(f"[{status_tag}] {label}: {msg}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
