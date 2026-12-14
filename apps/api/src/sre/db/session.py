"""Async database engine, session factory, and health probe."""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_engine_and_sessionmaker(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Build an async engine tuned for serverless PostgreSQL or test SQLite."""
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        kwargs.pop("pool_pre_ping", None)
    engine = create_async_engine(database_url, **kwargs)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, session_factory


async def check_db_ready(session: AsyncSession) -> bool:
    """Verify database connectivity with a minimal SELECT 1 probe."""
    result = await session.execute(text("SELECT 1"))
    return bool(result.scalar_one() == 1)
