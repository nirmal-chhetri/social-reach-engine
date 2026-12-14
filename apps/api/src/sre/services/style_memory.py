"""Pgvector-backed brand voice memory with portable SQLite cosine ranking fallback."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sre.adapters.llm.client import l2_normalize
from sre.db.models import PlatformKind, StyleMemory


@dataclass(frozen=True)
class StyleExemplar:
    """Retrieved historical winning post ranked by similarity and empirical performance."""

    source_post_text: str
    structure_tags: dict[str, Any]
    performance_score: float
    similarity: float
    combined_rank: float


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute exact cosine similarity cleanly across arbitrary lists of equal length."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


class StyleMemoryService:
    """Stores high-performing posts and retrieves style-matched exemplars via pgvector."""

    async def save_winner(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        source_post_text: str,
        structure_tags: dict[str, Any],
        embedding: list[float],
        performance_score: float,
    ) -> StyleMemory:
        """Persist L2-normalized winner embedding into workspace style_memory."""
        entry = StyleMemory(
            workspace_id=workspace_id,
            platform=platform,
            source_post_text=source_post_text,
            structure_tags=dict(structure_tags),
            embedding=l2_normalize(embedding),
            performance_score=float(performance_score),
        )
        session.add(entry)
        await session.flush()
        return entry

    async def retrieve_top_exemplars(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        platform: PlatformKind,
        query_embedding: list[float],
        limit: int = 4,
    ) -> list[StyleExemplar]:
        """Rank winners by 0.7 * cosine_similarity + 0.3 * clipped performance_score."""
        norm_query = l2_normalize(query_embedding)
        bind = session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else "sqlite"

        candidates: list[tuple[StyleMemory, float]] = []
        if dialect_name == "postgresql":
            dist_expr = StyleMemory.embedding.cosine_distance(norm_query)
            stmt = (
                select(StyleMemory, (1.0 - dist_expr).label("similarity"))
                .where(
                    StyleMemory.workspace_id == workspace_id,
                    StyleMemory.platform == platform,
                )
                .order_by(dist_expr.asc())
                .limit(max(limit * 3, 12))
            )
            for row, sim in await session.execute(stmt):
                candidates.append((row, float(sim)))
        else:
            stmt_all = select(StyleMemory).where(
                StyleMemory.workspace_id == workspace_id,
                StyleMemory.platform == platform,
            )
            for entry in (await session.execute(stmt_all)).scalars():
                sim = cosine_similarity(norm_query, list(entry.embedding))
                candidates.append((entry, sim))

        ranked: list[StyleExemplar] = []
        for entry, sim in candidates:
            perf_norm = min(max(entry.performance_score, 0.0), 3.0) / 3.0
            rank = 0.7 * max(0.0, sim) + 0.3 * perf_norm
            ranked.append(
                StyleExemplar(
                    source_post_text=entry.source_post_text,
                    structure_tags=dict(entry.structure_tags),
                    performance_score=entry.performance_score,
                    similarity=round(sim, 4),
                    combined_rank=round(rank, 4),
                )
            )
        ranked.sort(key=lambda item: item.combined_rank, reverse=True)
        return ranked[:limit]
