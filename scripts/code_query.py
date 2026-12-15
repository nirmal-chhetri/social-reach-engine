#!/usr/bin/env python3
"""Zero-waste codebase symbol, route, caller, and exact-slice lookup CLI.

Examples:
    python scripts/code_query.py --symbol PublishOrchestrator
    python scripts/code_query.py --route /v1/posts
    python scripts/code_query.py --slice PublishOrchestrator.execute_variant
    python scripts/code_query.py --file services/oauth.py
    python scripts/code_query.py --callers sync_variant_from_platform
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
INDEX_PATH = REPO_ROOT / "docs" / "SYMBOL_INDEX.json"


def _load_index() -> dict[str, Any]:
    if not INDEX_PATH.exists():
        print(
            "docs/SYMBOL_INDEX.json missing. Run `python scripts/build_codemap.py` first.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return dict(json.loads(INDEX_PATH.read_text(encoding="utf-8")))


def _all_files(index: dict[str, Any]) -> list[dict[str, Any]]:
    return list(index.get("python_files", [])) + list(index.get("typescript_files", []))


def cmd_summary(index: dict[str, Any]) -> int:
    py_count = len(index.get("python_files", []))
    ts_count = len(index.get("typescript_files", []))
    route_count = len(index.get("api_routes", []))
    model_count = len(index.get("db_models", []))
    print(
        f"social-reach-engine: {py_count} Python modules, {ts_count} TS/TSX files, "
        f"{route_count} API routes, {model_count} DB tables."
    )
    return 0


def cmd_symbol(index: dict[str, Any], query: str) -> int:
    q = query.lower()
    hits = 0
    for f in _all_files(index):
        for sym in f.get("symbols", []):
            if q in sym["name"].lower() or q in sym.get("signature", "").lower():
                doc = f" — {sym['doc']}" if sym.get("doc") else ""
                print(
                    f"[{sym['kind']}] {sym['name']} -> {f['path']}:{sym['start_line']}-{sym['end_line']}\n"
                    f"  {sym['signature']}{doc}"
                )
                hits += 1
    if hits == 0:
        print(f"No symbols matched '{query}'.")
    return 0


def cmd_route(index: dict[str, Any], query: str) -> int:
    q = query.lower()
    hits = 0
    for r in index.get("api_routes", []):
        if q in r["path"].lower() or q in r["handler"].lower():
            print(
                f"{r['method']} {r['path']} -> {r['handler']} ({r['file']}:{r['start_line']}-{r['end_line']})"
            )
            hits += 1
    for nr in index.get("next_routes", []):
        if q in nr["route"].lower() or q in nr["file"].lower():
            print(f"NEXT {nr['route']} ({nr['file']}, {nr['lines']}L)")
            hits += 1
    if hits == 0:
        print(f"No routes matched '{query}'.")
    return 0


def cmd_file(index: dict[str, Any], path_substr: str) -> int:
    q = path_substr.lower()
    matched = 0
    for f in _all_files(index):
        if q in f["path"].lower():
            matched += 1
            print(f"FILE: {f['path']} ({f['lines']} lines)")
            for sym in f.get("symbols", []):
                print(
                    f"  L{sym['start_line']}-L{sym['end_line']} [{sym['kind']}] {sym['signature']}"
                )
    if matched == 0:
        print(f"No indexed files matched '{path_substr}'.")
    return 0


def cmd_slice(index: dict[str, Any], target: str) -> int:
    # Support explicit file:start-end or exact/partial symbol name
    if ":" in target and "-" in target.rsplit(":", 1)[1]:
        file_part, range_part = target.rsplit(":", 1)
        try:
            start_s, end_s = range_part.split("-", 1)
            start_line, end_line = int(start_s), int(end_s)
            candidate = REPO_ROOT / file_part
            if candidate.exists():
                _print_lines(candidate, start_line, end_line)
                return 0
        except ValueError:
            pass

    q = target.lower()
    exact: list[tuple[str, dict[str, Any]]] = []
    partial: list[tuple[str, dict[str, Any]]] = []
    for f in _all_files(index):
        for sym in f.get("symbols", []):
            if sym["name"].lower() == q:
                exact.append((f["path"], sym))
            elif q in sym["name"].lower():
                partial.append((f["path"], sym))

    matches = exact or partial
    if not matches:
        print(f"Symbol '{target}' not found in index.", file=sys.stderr)
        return 1

    for rel_path, sym in matches[:3]:
        print(f"=== {rel_path}:{sym['start_line']}-{sym['end_line']} ({sym['name']}) ===")
        _print_lines(REPO_ROOT / rel_path, sym["start_line"], sym["end_line"])
    if len(matches) > 3:
        print(f"... ({len(matches) - 3} more matches; pass exact Class.method to narrow)")
    return 0


def _print_lines(path: Path, start: int, end: int) -> None:
    all_lines = path.read_text(encoding="utf-8").splitlines()
    lo = max(1, start)
    hi = min(len(all_lines), end)
    for idx in range(lo, hi + 1):
        print(f"{idx:4d}: {all_lines[idx - 1]}")


def cmd_callers(index: dict[str, Any], symbol: str) -> int:
    hits = 0
    for f in _all_files(index):
        path = REPO_ROOT / f["path"]
        if not path.exists():
            continue
        for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if symbol in line:
                print(f"{f['path']}:{idx}: {line.strip()}")
                hits += 1
    if hits == 0:
        print(f"No occurrences of '{symbol}' found.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Token-efficient codebase lookup")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--summary", action="store_true", help="Print codebase size summary")
    group.add_argument("--symbol", help="Find symbol definitions and exact line ranges")
    group.add_argument("--route", help="Find FastAPI or Next.js routes")
    group.add_argument("--file", help="Show symbol outline for matching file path")
    group.add_argument("--slice", help="Print only exact lines for symbol or path:start-end")
    group.add_argument("--callers", help="List call sites across Python and TypeScript")
    args = parser.parse_args()

    index = _load_index()
    if args.summary:
        return cmd_summary(index)
    if args.symbol:
        return cmd_symbol(index, args.symbol)
    if args.route:
        return cmd_route(index, args.route)
    if args.file:
        return cmd_file(index, args.file)
    if args.slice:
        return cmd_slice(index, args.slice)
    if args.callers:
        return cmd_callers(index, args.callers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
