#!/usr/bin/env python3
"""Antigravity lifecycle hook keeping docs/CODEMAP.md & docs/SYMBOL_INDEX.json fresh."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_codemap.py"
CODEMAP_PATH = REPO_ROOT / "docs" / "CODEMAP.md"


def _should_rebuild(payload: dict[str, object]) -> bool:
    event = str(payload.get("hookEventName", ""))
    if event == "SessionStart":
        return not CODEMAP_PATH.exists()

    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        if isinstance(args, dict):
            target_path = str(args.get("Path", "")).replace("\\", "/").lower()
            if "/apps/api/src/" in target_path or "/apps/web/src/" in target_path:
                return target_path.endswith((".py", ".ts", ".tsx"))
    return False


def main() -> int:
    raw = sys.stdin.read().strip()
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {}

    if isinstance(payload, dict) and _should_rebuild(payload):
        subprocess.run(  # noqa: S603
            [sys.executable, str(BUILD_SCRIPT)],
            cwd=str(REPO_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

    sys.stdout.write("{}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
