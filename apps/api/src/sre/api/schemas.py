"""Pydantic v2 request and response contracts for Milestone 1 endpoints."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness response schema."""

    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    """Readiness probe status across database, Redis, and Cloudflare R2."""

    status: Literal["ready", "degraded"]
    checks: dict[str, str]


class PresignMediaRequest(BaseModel):
    """Request to initiate a direct-to-R2 browser upload."""

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=128)
    byte_size: int = Field(gt=0)


class PresignMediaResponse(BaseModel):
    """Presigned upload details issued to the browser."""

    asset_id: uuid.UUID
    r2_key: str
    upload_url: str
    expires_in_sec: int


class CompleteMediaResponse(BaseModel):
    """Confirmed R2 media asset metadata."""

    asset_id: uuid.UUID
    r2_key: str
    byte_size: int
    mime_type: str
    public_url: str
    upload_verified: bool
