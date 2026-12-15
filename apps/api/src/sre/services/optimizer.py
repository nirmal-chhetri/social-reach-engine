"""4-stage Scientific Reach Optimizer honoring Exact Mode strict immutability."""

from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import DualLLMClient, LLMUnavailableError
from sre.db.models import MediaAsset, PlatformKind, UserMode
from sre.services.compatibility import PLATFORM_MAX_LENGTHS, assert_exact_mode_invariant
from sre.services.style_memory import StyleExemplar, StyleMemoryService
from sre.services.trends import TrendService, classify_hook_pattern

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_WORD_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9_-]{2,}\b")


class OptimizedVariantSchema(BaseModel):
    """Strict structured JSON response expected from Gemini/Groq."""

    adapted_text: str = Field(min_length=1)
    title: str | None = None
    seo_keywords: list[str] = Field(default_factory=list, max_length=10)
    alt_text: str | None = None


@dataclass(frozen=True)
class PreparedVariantDraft:
    """Output of mode-routed preparation prior to compatibility validation."""

    adapted_text: str
    title: str | None
    seo_keywords: list[str] = field(default_factory=list)
    alt_text: str | None = None
    structure_tags: dict[str, object] = field(default_factory=dict)


def extract_structure_tags(
    *,
    raw_text: str,
    media_assets: list[MediaAsset],
    source_url: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, object]:
    """Deterministically extract measurable structural features for closed-loop analytics."""
    words = raw_text.split()
    word_count = len(words)
    if word_count < 60:
        length_bucket = "short"
    elif word_count <= 180:
        length_bucket = "medium"
    else:
        length_bucket = "long"

    videos = [m for m in media_assets if m.mime_type.startswith("video/")]
    images = [m for m in media_assets if m.mime_type.startswith("image/")]
    if videos:
        dur = videos[0].duration_sec or 0.0
        post_format = "short_video" if dur <= 90.0 else "long_video"
    elif len(images) >= 2:
        post_format = "carousel"
    elif len(images) == 1:
        post_format = "image"
    else:
        post_format = "text"

    first_line = raw_text.strip().splitlines()[0] if raw_text.strip() else ""
    ts = (now_utc or datetime.now(UTC)).astimezone(UTC)

    return {
        "hook_type": classify_hook_pattern(first_line),
        "length_bucket": length_bucket,
        "format": post_format,
        "word_count": word_count,
        "has_link": bool(source_url or _URL_RE.search(raw_text)),
        "posting_hour_utc": ts.hour,
    }


def _extract_baseline_keywords(text: str, limit: int = 5) -> list[str]:
    stop = {"this", "that", "with", "from", "have", "your", "about", "what", "when", "will"}
    seen: list[str] = []
    for match in _WORD_RE.findall(text.lower()):
        if match not in stop and match not in seen:
            seen.append(match)
        if len(seen) >= limit:
            break
    return seen


def _clamp_to_limit(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 1].rstrip() + "…"


class ReachOptimizer:
    """Mode-aware 4-stage optimizer balancing reach, SEO, and user voice fidelity."""

    def __init__(
        self,
        *,
        llm_client: DualLLMClient | None = None,
        style_memory: StyleMemoryService | None = None,
        trend_service: TrendService | None = None,
    ) -> None:
        self._llm = llm_client
        self._style = style_memory or StyleMemoryService()
        self._trends = trend_service

    async def _generate_draft_from_context(
        self,
        *,
        mode: UserMode,
        platform: PlatformKind,
        raw_text: str,
        source_url: str | None,
        transcripts: list[str],
        combined_context: str,
        default_alt: str | None,
        structure_tags: dict[str, object],
        exemplars: list[StyleExemplar],
        trend_hooks: list[str],
        explicit_title: str | None = None,
    ) -> PreparedVariantDraft:
        max_len = PLATFORM_MAX_LENGTHS[platform]
        if self._llm is not None and self._llm.has_llm_credentials:
            system_prompt = (
                f"You optimize a creator's draft strictly for {platform.value} discovery and retention. "
                "Never use cliché AI filler ('In today's fast-paced world', 'Unlock the power of', emoji spam) "
                "or 30-hashtag blocks. Preserve the author's concrete voice from their past winners, "
                "craft an authentic opening hook, weave natural semantic SEO keywords into prose, "
                f"and keep adapted_text <= {max_len} characters."
            )
            exemplar_block = (
                "\n".join(
                    f"- [score={e.performance_score:.2f}] {e.source_post_text[:280]}"
                    for e in exemplars
                )
                or "None yet."
            )
            trend_block = "\n".join(f"- {h}" for h in trend_hooks) or "None supplied."
            user_prompt = (
                f"Mode: {mode.value}\n"
                f"Target Platform: {platform.value} (max {max_len} chars)\n"
                f"Author Draft / Prompt:\n{raw_text}\n\n"
                f"Source URL: {source_url or 'None'}\n"
                f"Spoken Audio Transcripts:\n{chr(10).join(transcripts) or 'None'}\n\n"
                f"Past Winning Posts (Voice Anchors):\n{exemplar_block}\n\n"
                f"Current Niche Trend Hooks:\n{trend_block}\n"
            )
            try:
                out = await self._llm.generate_structured(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema_cls=OptimizedVariantSchema,
                )
                clamped_text = _clamp_to_limit(out.adapted_text.strip(), max_len)
                resolved_title = (
                    explicit_title
                    or (out.title[:100] if out.title else None)
                    or (
                        clamped_text.splitlines()[0][:80]
                        if platform == PlatformKind.YOUTUBE
                        else None
                    )
                )
                return PreparedVariantDraft(
                    adapted_text=clamped_text,
                    title=resolved_title,
                    seo_keywords=[kw.strip() for kw in out.seo_keywords if kw.strip()][:8],
                    alt_text=out.alt_text[:1000] if out.alt_text else default_alt,
                    structure_tags=structure_tags,
                )
            except LLMUnavailableError:
                pass

        fallback_seed = raw_text.strip() or (
            transcripts[0][:300] if transcripts else f"Update on {source_url or 'project'}"
        )
        return PreparedVariantDraft(
            adapted_text=_clamp_to_limit(fallback_seed, max_len),
            title=explicit_title
            or (fallback_seed.splitlines()[0][:80] if platform == PlatformKind.YOUTUBE else None),
            seo_keywords=_extract_baseline_keywords(combined_context),
            alt_text=default_alt,
            structure_tags=structure_tags,
        )

    async def prepare_variants_batch(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        mode: UserMode,
        platforms: list[PlatformKind],
        raw_text: str,
        source_url: str | None,
        media_assets: list[MediaAsset],
        platform_titles: dict[PlatformKind, str] | None = None,
    ) -> dict[PlatformKind, PreparedVariantDraft]:
        """Prepare multiple platform variants concurrently with shared single query embedding."""
        structure_tags = extract_structure_tags(
            raw_text=raw_text, media_assets=media_assets, source_url=source_url
        )
        default_alt = next((m.generated_alt for m in media_assets if m.generated_alt), None)
        titles = platform_titles or {}

        if mode == UserMode.EXACT:
            assert_exact_mode_invariant(mode=mode, raw_text=raw_text, adapted_text=raw_text)
            return {
                plat: PreparedVariantDraft(
                    adapted_text=raw_text,
                    title=titles.get(plat),
                    seo_keywords=[],
                    alt_text=default_alt,
                    structure_tags=structure_tags,
                )
                for plat in platforms
            }

        transcripts = [m.transcript_text for m in media_assets if m.transcript_text]
        combined_context = "\n".join(part for part in [raw_text, *transcripts] if part).strip()

        query_vec: list[float] | None = None
        if self._llm is not None and combined_context:
            try:
                query_vec = await self._llm.embed_768(combined_context, task_type="RETRIEVAL_QUERY")
            except Exception:
                query_vec = None

        context_by_platform: dict[PlatformKind, tuple[list[StyleExemplar], list[str]]] = {}
        for plat in platforms:
            exemplars: list[StyleExemplar] = []
            if query_vec is not None:
                try:
                    exemplars = await self._style.retrieve_top_exemplars(
                        session,
                        workspace_id=workspace_id,
                        platform=plat,
                        query_embedding=query_vec,
                        limit=4,
                    )
                except Exception:
                    exemplars = []

            trend_hooks: list[str] = []
            if self._trends is not None:
                signals = await self._trends.get_recent_signals(session, platform=plat, limit=4)
                trend_hooks = [s.title_or_hook for s in signals]
            context_by_platform[plat] = (exemplars, trend_hooks)

        tasks = [
            self._generate_draft_from_context(
                mode=mode,
                platform=plat,
                raw_text=raw_text,
                source_url=source_url,
                transcripts=transcripts,
                combined_context=combined_context,
                default_alt=default_alt,
                structure_tags=structure_tags,
                exemplars=context_by_platform[plat][0],
                trend_hooks=context_by_platform[plat][1],
                explicit_title=titles.get(plat),
            )
            for plat in platforms
        ]
        results = await asyncio.gather(*tasks)
        return dict(zip(platforms, results, strict=True))

    async def prepare_variant(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        mode: UserMode,
        platform: PlatformKind,
        raw_text: str,
        source_url: str | None,
        media_assets: list[MediaAsset],
        explicit_title: str | None = None,
    ) -> PreparedVariantDraft:
        """Prepare a single platform variant strictly obeying EXACT vs OPTIMIZE vs GENERATE."""
        batch = await self.prepare_variants_batch(
            session,
            workspace_id=workspace_id,
            mode=mode,
            platforms=[platform],
            raw_text=raw_text,
            source_url=source_url,
            media_assets=media_assets,
            platform_titles={platform: explicit_title} if explicit_title is not None else None,
        )
        return batch[platform]
