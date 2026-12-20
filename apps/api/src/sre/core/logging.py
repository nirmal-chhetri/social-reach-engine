"""Structured JSON logging with correlation context and secret redaction."""

import contextvars
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)
workspace_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "workspace_id", default=None
)

_SENSITIVE_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "authorization",
    "api_key",
    "key_hash",
    "signature",
    "ticket",
)
_QUERY_SECRET_RE = re.compile(
    r"(X-Amz-Signature|access_token|refresh_token)=([^&\s]+)",
    re.IGNORECASE,
)
_MCP_KEY_RE = re.compile(r"sre_mcp_[A-Za-z0-9_-]+")


def redact_value(value: Any) -> Any:
    """Recursively scrub sensitive credentials from structured log fields."""
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(part in key_lower for part in _SENSITIVE_KEY_PARTS):
                sanitized[str(k)] = "[REDACTED]"
            else:
                sanitized[str(k)] = redact_value(v)
        return sanitized
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        scrubbed = _QUERY_SECRET_RE.sub(r"\1=[REDACTED]", value)
        return _MCP_KEY_RE.sub("sre_mcp_[REDACTED]", scrubbed)
    return value


class JsonFormatter(logging.Formatter):
    """Emit single-line JSON logs with correlation IDs and scrubbed secrets."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_value(record.getMessage()),
        }
        req_id = request_id_ctx.get()
        ws_id = workspace_id_ctx.get()
        if req_id:
            payload["request_id"] = req_id
        if ws_id:
            payload["workspace_id"] = ws_id

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(redact_value(extra_fields))

        if record.exc_info:
            payload["exception"] = redact_value(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger to emit structured JSON."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    # HTTPX info records include OAuth query strings and resumable upload URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
