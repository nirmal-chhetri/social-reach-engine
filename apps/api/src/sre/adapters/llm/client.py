"""Dual-provider LLM client (Gemini Free Tier + Groq fallback), 768-dim embeddings & Whisper."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel

_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
_GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
EMBEDDING_DIMENSIONS = 768


class LLMUnavailableError(RuntimeError):
    """Raised when both primary (Gemini) and fallback (Groq) providers fail or are unconfigured."""


@dataclass(frozen=True)
class TranscriptResult:
    """Clean spoken transcript plus deterministic SubRip (.srt) captions."""

    text: str
    srt_content: str
    language: str | None = None
    duration_sec: float | None = None


def l2_normalize(vector: list[float]) -> list[float]:
    """Normalize truncated Matryoshka vectors to unit L2 norm for cosine similarity."""
    norm = math.sqrt(sum(x * x for x in vector))
    if norm <= 0.0:
        return list(vector)
    return [x / norm for x in vector]


def _format_srt_timestamp(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def segments_to_srt(segments: list[dict[str, Any]]) -> str:
    """Render Whisper verbose_json segments cleanly into standard SubRip (.srt) format."""
    blocks: list[str] = []
    for seg in segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        cue_index = len(blocks) + 1
        start_s = float(seg.get("start", 0.0))
        end_s = float(seg.get("end", start_s + 1.0))
        blocks.append(
            f"{cue_index}\n{_format_srt_timestamp(start_s)} --> {_format_srt_timestamp(end_s)}\n{text}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


class DualLLMClient:
    """Gemini primary + Groq fallback LLM client using strict JSON schemas and timeouts."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        gemini_api_key: str = "",
        groq_api_key: str = "",
        gemini_chat_model: str = "gemini-3.5-flash-lite",
        gemini_embed_model: str = "gemini-embedding-001",
        groq_chat_model: str = "openai/gpt-oss-120b",
        groq_whisper_model: str = "whisper-large-v3-turbo",
    ) -> None:
        self._http = http_client
        self._gemini_key = gemini_api_key.strip()
        self._groq_key = groq_api_key.strip()
        self._gemini_chat_model = gemini_chat_model
        self._gemini_embed_model = gemini_embed_model
        self._groq_chat_model = groq_chat_model
        self._groq_whisper_model = groq_whisper_model

    @property
    def has_llm_credentials(self) -> bool:
        return bool(self._gemini_key or self._groq_key)

    async def generate_structured[T: BaseModel](
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_cls: type[T],
    ) -> T:
        """Generate structured JSON validated by Pydantic v2 with Gemini -> Groq fallback."""
        errors: list[str] = []

        if self._gemini_key:
            try:
                raw_json = await self._call_gemini_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    json_schema=schema_cls.model_json_schema(),
                )
                return schema_cls.model_validate_json(raw_json)
            except Exception as exc:
                errors.append(f"gemini: {exc}")

        if self._groq_key:
            try:
                raw_json = await self._call_groq_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    json_schema=schema_cls.model_json_schema(),
                )
                return schema_cls.model_validate_json(raw_json)
            except Exception as exc:
                errors.append(f"groq: {exc}")

        raise LLMUnavailableError(
            "No LLM provider succeeded" + (f" ({'; '.join(errors)})" if errors else " (no API key)")
        )

    async def _call_gemini_json(
        self, *, system_prompt: str, user_prompt: str, json_schema: dict[str, Any]
    ) -> str:
        url = f"{_GEMINI_BASE}/{self._gemini_chat_model}:generateContent"
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
            },
        }
        resp = await self._http.post(
            url,
            headers={"x-goog-api-key": self._gemini_key, "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates", [])
        if not candidates:
            raise ValueError("Gemini returned zero candidates")
        parts = candidates[0].get("content", {}).get("parts", [])
        if not parts or "text" not in parts[0]:
            raise ValueError("Gemini response missing text part")
        return str(parts[0]["text"])

    async def _call_groq_json(
        self, *, system_prompt: str, user_prompt: str, json_schema: dict[str, Any]
    ) -> str:
        schema_str = json.dumps(json_schema)
        resp = await self._http.post(
            _GROQ_CHAT_URL,
            headers={
                "Authorization": f"Bearer {self._groq_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self._groq_chat_model,
                "temperature": 0.3,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "system",
                        "content": f"{system_prompt}\nReturn strictly JSON matching schema:\n{schema_str}",
                    },
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        choices = resp.json().get("choices", [])
        if not choices:
            raise ValueError("Groq returned zero choices")
        return str(choices[0]["message"]["content"])

    async def embed_768(self, text: str, *, task_type: str = "SEMANTIC_SIMILARITY") -> list[float]:
        """Generate L2-normalized 768-dim Matryoshka embeddings via Gemini REST API."""
        if not self._gemini_key:
            raise LLMUnavailableError("GEMINI_API_KEY required for embedding generation")

        url = f"{_GEMINI_BASE}/{self._gemini_embed_model}:embedContent"
        resp = await self._http.post(
            url,
            headers={"x-goog-api-key": self._gemini_key, "Content-Type": "application/json"},
            json={
                "model": f"models/{self._gemini_embed_model}",
                "taskType": task_type,
                "outputDimensionality": EMBEDDING_DIMENSIONS,
                "content": {"parts": [{"text": text[:8000]}]},
            },
        )
        resp.raise_for_status()
        values = [float(x) for x in resp.json().get("embedding", {}).get("values", [])]
        if len(values) != EMBEDDING_DIMENSIONS:
            raise ValueError(f"Expected {EMBEDDING_DIMENSIONS}-dim embedding, got {len(values)}")
        return l2_normalize(values)

    async def transcribe_media(
        self,
        *,
        media_bytes: bytes,
        filename: str,
        mime_type: str,
        language: str | None = None,
    ) -> TranscriptResult:
        """Transcribe audio/video via Groq whisper-large-v3-turbo in one verbose_json pass."""
        if not self._groq_key:
            raise LLMUnavailableError("GROQ_API_KEY required for Whisper transcription")

        data: dict[str, Any] = {
            "model": self._groq_whisper_model,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        if language:
            data["language"] = language

        resp = await self._http.post(
            _GROQ_TRANSCRIBE_URL,
            headers={"Authorization": f"Bearer {self._groq_key}"},
            data=data,
            files={"file": (filename, media_bytes, mime_type)},
        )
        resp.raise_for_status()
        payload = resp.json()
        text = str(payload.get("text", "")).strip()
        segments = payload.get("segments", [])
        srt = segments_to_srt(segments) if isinstance(segments, list) else ""
        if not srt and text:
            dur = float(payload.get("duration") or 5.0)
            srt = segments_to_srt([{"start": 0.0, "end": dur, "text": text}])
        return TranscriptResult(
            text=text,
            srt_content=srt,
            language=str(payload["language"]) if payload.get("language") else None,
            duration_sec=float(payload["duration"])
            if payload.get("duration") is not None
            else None,
        )
