"""Legal $0 trend ingestion from YouTube mostPopular (1 quota unit) and public RSS/JSON feeds."""

from __future__ import annotations

import html
import re
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.db.models import PlatformKind, TrendSignal

_YT_POPULAR_URL = "https://www.googleapis.com/youtube/v3/videos"
_RSS_TITLE_RE = re.compile(
    r"<title(?:\s[^>]*)?>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</title>",
    re.IGNORECASE | re.DOTALL,
)


def classify_hook_pattern(title: str) -> str:
    """Heuristically classify headline/hook pattern without LLM cost."""
    stripped = title.strip()
    lower = stripped.lower()
    if stripped.endswith("?") or lower.startswith(("why ", "how ", "what ", "is ")):
        return "question"
    if any(ch.isdigit() for ch in stripped[:18]):
        return "stat_or_list"
    if lower.startswith(("stop ", "don't ", "never ", "unpopular ")):
        return "contrarian"
    return "statement"


class TrendService:
    """Fetches legal zero-cost trend signals and queries top patterns per platform."""

    def __init__(self, http_client: httpx.AsyncClient, *, youtube_api_key: str = "") -> None:
        self._http = http_client
        self._youtube_api_key = youtube_api_key.strip()

    async def ingest_youtube_most_popular(
        self,
        session: AsyncSession,
        *,
        topic_cluster: str = "tech_ai",
        video_category_id: str = "28",
        region_code: str = "US",
        max_results: int = 10,
    ) -> list[TrendSignal]:
        """Ingest YouTube trending titles via videos.list(chart='mostPopular') — 1 unit/call."""
        if not self._youtube_api_key:
            return []

        resp = await self._http.get(
            _YT_POPULAR_URL,
            params={
                "part": "snippet,statistics",
                "chart": "mostPopular",
                "regionCode": region_code,
                "videoCategoryId": video_category_id,
                "maxResults": str(min(max_results, 25)),
                "key": self._youtube_api_key,
            },
        )
        resp.raise_for_status()
        items = resp.json().get("items", [])

        ingested: list[TrendSignal] = []
        for idx, item in enumerate(items):
            snippet = item.get("snippet", {})
            title = str(snippet.get("title", "")).strip()
            if not title:
                continue
            stats: dict[str, Any] = item.get("statistics", {})
            views = max(1, int(stats.get("viewCount", 1)))
            comments = int(stats.get("commentCount", 0))
            outlier = round(min(5.0, (comments / (views**0.5)) + max(0.5, 2.0 - idx * 0.1)), 3)
            signal = TrendSignal(
                topic_cluster=topic_cluster,
                platform=PlatformKind.YOUTUBE,
                source="youtube_most_popular",
                title_or_hook=title[:240],
                hook_pattern=classify_hook_pattern(title),
                outlier_score=outlier,
            )
            session.add(signal)
            ingested.append(signal)

        await session.flush()
        return ingested

    async def ingest_rss_feed(
        self,
        session: AsyncSession,
        *,
        feed_url: str,
        topic_cluster: str,
        platform: PlatformKind = PlatformKind.LINKEDIN,
        source_label: str = "rss_feed",
        max_items: int = 10,
    ) -> list[TrendSignal]:
        """Ingest public RSS/Atom headlines legally without XML entity expansion risks."""
        resp = await self._http.get(feed_url, follow_redirects=True)
        resp.raise_for_status()

        titles = [
            html.unescape(match).strip()
            for match in _RSS_TITLE_RE.findall(resp.text)
            if html.unescape(match).strip()
        ]

        # Skip channel/feed root title if multiple items parsed
        candidate_titles = titles[1:] if len(titles) > 1 else titles
        ingested: list[TrendSignal] = []
        for rank, title in enumerate(candidate_titles[:max_items]):
            signal = TrendSignal(
                topic_cluster=topic_cluster,
                platform=platform,
                source=source_label,
                title_or_hook=title[:240],
                hook_pattern=classify_hook_pattern(title),
                outlier_score=round(max(1.0, 2.5 - rank * 0.15), 2),
            )
            session.add(signal)
            ingested.append(signal)

        await session.flush()
        return ingested

    async def get_recent_signals(
        self,
        session: AsyncSession,
        *,
        platform: PlatformKind | None = None,
        limit: int = 5,
    ) -> list[TrendSignal]:
        """Return highest-outlier recent trend hooks."""
        stmt = select(TrendSignal)
        if platform is not None:
            stmt = stmt.where(TrendSignal.platform == platform)
        stmt = stmt.order_by(
            TrendSignal.captured_at.desc(), TrendSignal.outlier_score.desc()
        ).limit(limit)
        return list((await session.execute(stmt)).scalars())
