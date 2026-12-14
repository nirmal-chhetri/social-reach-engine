"""Unit tests for structured JSON logging and secret redaction."""

import json
import logging

from sre.core.logging import JsonFormatter, request_id_ctx, workspace_id_ctx


def test_json_formatter_scrubs_tokens_and_presigned_signatures() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="sre.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Upload https://r2.example.com/a.mp4?X-Amz-Signature=deadbeef123&x=1",
        args=(),
        exc_info=None,
    )
    record.extra_fields = {
        "access_token": "super-secret-oauth",
        "nested": {"refresh_token": "secret-refresh", "platform": "linkedin"},
    }

    req_tok = request_id_ctx.set("req-123")
    ws_tok = workspace_id_ctx.set("ws-456")
    try:
        parsed = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(req_tok)
        workspace_id_ctx.reset(ws_tok)

    assert parsed["request_id"] == "req-123"
    assert parsed["workspace_id"] == "ws-456"
    assert "deadbeef123" not in parsed["message"]
    assert "X-Amz-Signature=[REDACTED]" in parsed["message"]
    assert parsed["access_token"] == "[REDACTED]"
    assert parsed["nested"]["refresh_token"] == "[REDACTED]"
    assert parsed["nested"]["platform"] == "linkedin"
