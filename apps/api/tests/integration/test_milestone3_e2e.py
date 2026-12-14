"""End-to-end Milestone 3 integration tests: OAuth PKCE, Whisper, StyleMemory RAG, Optimizer."""

from __future__ import annotations

import base64
import json
import os
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from sre.adapters.llm.client import EMBEDDING_DIMENSIONS
from sre.core.config import Settings
from sre.db.base import Base
from sre.db.models import User, Workspace
from sre.main import create_app
from tests.integration.conftest import InMemoryR2Storage


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        r2_account_id="test-acct",
        r2_bucket_name="sre-test",
        r2_public_base_url="https://media.example.invalid",
        allowed_media_hosts=["media.example.invalid"],
        gemini_api_key="test-gemini-key",
        groq_api_key="test-groq-key",
        youtube_api_key="test-yt-key",
        linkedin_client_id="li-client",
        linkedin_client_secret="li-secret",
    )


async def _seed_workspace(app: object) -> tuple[uuid.UUID, uuid.UUID]:
    engine = app.state.engine  # type: ignore[attr-defined]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = app.state.session_factory  # type: ignore[attr-defined]
    async with session_factory() as session:
        user = User(email="builder@example.com", display_name="Builder")
        session.add(user)
        await session.flush()

        ws1 = Workspace(name="Workspace One", owner_user_id=user.id)
        ws2 = Workspace(name="Workspace Two", owner_user_id=user.id)
        session.add_all([ws1, ws2])
        await session.commit()
        return ws1.id, ws2.id


@pytest.mark.asyncio
async def test_oauth_pkce_whisper_style_rag_and_closed_loop_analytics(tmp_path: Path) -> None:
    llm_prompts: list[str] = []
    embed_vec = [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)

    def external_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if url_str == "https://www.linkedin.com/oauth/v2/accessToken":
            return httpx.Response(
                200,
                json={
                    "access_token": "secret-li-token",
                    "refresh_token": "secret-li-refresh",
                    "expires_in": 3600,
                    "scope": "openid profile w_member_social",
                },
            )
        if url_str == "https://api.linkedin.com/v2/userinfo":
            return httpx.Response(200, json={"sub": "li-user-99", "name": "Nirmal Builder"})
        if url_str == "https://api.groq.com/openai/v1/audio/transcriptions":
            return httpx.Response(
                200,
                json={
                    "text": "Stop guessing hooks. Measure shares per view.",
                    "language": "en",
                    "duration": 18.5,
                    "segments": [
                        {"start": 0.0, "end": 2.1, "text": "Stop guessing hooks."},
                        {"start": 2.1, "end": 5.2, "text": "Measure shares per view."},
                    ],
                },
            )
        if url_str.startswith("https://www.googleapis.com/youtube/v3/videos"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "snippet": {"title": "Why AI Pipelines Fail in Production?"},
                            "statistics": {"viewCount": "25000", "commentCount": "310"},
                        }
                    ]
                },
            )
        if url_str.endswith(":embedContent"):
            return httpx.Response(200, json={"embedding": {"values": embed_vec}})
        if url_str.endswith(":generateContent"):
            payload = json.loads(request.content.decode())
            prompt_txt = payload["contents"][0]["parts"][0]["text"]
            llm_prompts.append(prompt_txt)
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "adapted_text": (
                                                    "Stop guessing LinkedIn hooks. Track shares "
                                                    "and saves against your baseline reach."
                                                ),
                                                "title": None,
                                                "seo_keywords": ["linkedin reach", "analytics"],
                                                "alt_text": None,
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    ext_http = httpx.AsyncClient(transport=httpx.MockTransport(external_handler))
    storage = InMemoryR2Storage()
    app = create_app(
        settings=_make_settings(tmp_path / "m3.db"),
        storage_override=storage,
        external_http_client_override=ext_http,
    )

    async with ext_http, app.router.lifespan_context(app):
        ws1, ws2 = await _seed_workspace(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            h1 = {"X-Workspace-Id": str(ws1)}
            h2 = {"X-Workspace-Id": str(ws2)}

            # 1) OAuth PKCE start + replay/tenant checks + token confidentiality
            oauth_start = await client.get("/v1/oauth/linkedin/start", headers=h1)
            assert oauth_start.status_code == 200
            start_data = oauth_start.json()
            state = start_data["state"]
            parsed_q = parse_qs(urlparse(start_data["authorize_url"]).query)
            assert parsed_q["code_challenge_method"] == ["S256"]

            # Wrong workspace cannot consume state
            bad_cb = await client.get(
                f"/v1/oauth/linkedin/callback?code=auth-code&state={state}", headers=h2
            )
            assert bad_cb.status_code == 400

            # Start fresh state and complete callback cleanly
            start2 = (await client.get("/v1/oauth/linkedin/start", headers=h1)).json()
            good_cb = await client.get(
                f"/v1/oauth/linkedin/callback?code=auth-code&state={start2['state']}",
                headers=h1,
            )
            assert good_cb.status_code == 200
            acct_json = good_cb.json()
            assert acct_json["display_name"] == "Nirmal Builder"
            assert "access_token" not in acct_json
            assert "secret-li-token" not in good_cb.text

            # State is single-use: replaying fails with 400
            replay_cb = await client.get(
                f"/v1/oauth/linkedin/callback?code=auth-code&state={start2['state']}",
                headers=h1,
            )
            assert replay_cb.status_code == 400

            # 2) Presign, complete, and Groq Whisper transcription -> .srt stored in R2
            presign = (
                await client.post(
                    "/v1/media/presign",
                    headers=h1,
                    json={"filename": "clip.mp4", "mime_type": "video/mp4", "byte_size": 8192},
                )
            ).json()
            asset_id = presign["asset_id"]
            assert (
                await client.post(f"/v1/media/{asset_id}/complete", headers=h1)
            ).status_code == 200

            tr_res = await client.post(f"/v1/media/{asset_id}/transcribe", headers=h1)
            assert tr_res.status_code == 200
            tr_data = tr_res.json()
            assert "Measure shares per view." in tr_data["transcript_text"]
            assert "00:00:02,100 --> 00:00:05,200" in tr_data["srt_content"]
            assert tr_data["subtitle_r2_key"].endswith("/captions.srt")
            assert tr_data["subtitle_r2_key"] in storage.raw_bytes_by_key

            # 3) Ingest legal trends + record winning post metric to populate StyleMemory
            tr_ingest = await client.post(
                "/v1/analytics/trends/ingest", headers=h1, json={"topic_cluster": "engineering"}
            )
            assert tr_ingest.status_code == 200
            assert tr_ingest.json()[0]["title_or_hook"] == "Why AI Pipelines Fail in Production?"

            winner_prep = (
                await client.post(
                    "/v1/posts/prepare",
                    headers=h1,
                    json={
                        "mode": "EXACT",
                        "raw_text": "Stop chasing likes; optimize saves and sends instead.",
                        "target_platforms": ["linkedin"],
                    },
                )
            ).json()
            assert len(llm_prompts) == 0  # EXACT mode made zero LLM calls!

            winner_var_id = winner_prep["variants"][0]["id"]
            metric_res = await client.post(
                f"/v1/analytics/variants/{winner_var_id}/metrics",
                headers=h1,
                json={
                    "horizon_tag": "T+72h",
                    "impressions": 500,
                    "likes": 12,
                    "comments": 6,
                    "shares_sends": 15,
                    "saves": 10,
                },
            )
            assert metric_res.status_code == 200
            assert metric_res.json()["normalized_score"] >= 1.5  # Promoted to StyleMemory!

            # 4) OPTIMIZE mode retrieves promoted StyleMemory winner & spoken transcript
            opt_res = await client.post(
                "/v1/posts/prepare",
                headers=h1,
                json={
                    "mode": "OPTIMIZE",
                    "raw_text": "My raw notes about reach metrics.",
                    "media_asset_ids": [asset_id],
                    "target_platforms": ["linkedin"],
                },
            )
            assert opt_res.status_code == 201
            opt_var = opt_res.json()["variants"][0]
            assert "Track shares and saves" in opt_var["adapted_text"]
            assert opt_var["seo_keywords"] == ["linkedin reach", "analytics"]
            assert opt_var["structure_tags"]["format"] == "short_video"

            # Verify Gemini received BOTH the promoted winner exemplar AND the video transcript
            assert len(llm_prompts) == 1
            assert "Stop chasing likes; optimize saves and sends instead." in llm_prompts[0]
            assert "Stop guessing hooks. Measure shares per view." in llm_prompts[0]

            # 5) Analytics overview aggregates scores & hook_type leaderboard
            ov_res = await client.get("/v1/analytics/overview?window_days=30", headers=h1)
            assert ov_res.status_code == 200
            ov = ov_res.json()
            assert ov["platforms"][0]["platform"] == "linkedin"
            assert ov["platforms"][0]["total_shares_sends"] == 15
            assert ov["top_patterns"][0]["hook_type"] == "contrarian"
