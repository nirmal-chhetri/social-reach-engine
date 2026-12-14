"""SQLAlchemy 2.0 declarative base and dialect-portable column types."""

from typing import Any

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import JSON, Text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator, TypeEngine


class Base(AsyncAttrs, DeclarativeBase):
    """Shared async-aware declarative base for all ORM models."""


class StringArray(TypeDecorator[list[str]]):
    """Stores list[str] as PostgreSQL TEXT[] and falls back to JSON for SQLite tests."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.ARRAY(Text()))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[str] | None, dialect: Dialect) -> list[str] | None:
        return list(value) if value is not None else None

    def process_result_value(self, value: Any, dialect: Dialect) -> list[str]:
        if value is None:
            return []
        return [str(item) for item in value]


class EmbeddingVector(TypeDecorator[list[float]]):
    """Stores 768-dim float vectors in pgvector on PostgreSQL or JSON in SQLite tests."""

    impl = JSON
    cache_ok = True

    def __init__(self, dimensions: int = 768) -> None:
        super().__init__()
        self._dimensions = dimensions

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(VECTOR(self._dimensions))
        return dialect.type_descriptor(JSON())


JSONVariant: TypeEngine[Any] = JSON().with_variant(postgresql.JSONB(), "postgresql")
