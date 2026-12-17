#!/usr/bin/env python3
"""Deterministic AST Codebase Map & Symbol Index generator for Social Reach Engine.

Generates:
- docs/SYMBOL_INDEX.json (complete AST index of Python & TypeScript symbols + line ranges)
- docs/CODEMAP.md (<14 KB compact architectural reference embedded via AGENTS.md)

Usage:
    python scripts/build_codemap.py
    python scripts/build_codemap.py --check
"""

from __future__ import annotations

import argparse
import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
API_SRC_DIR = REPO_ROOT / "apps" / "api" / "src" / "sre"
WEB_TS_EXTRACTOR = REPO_ROOT / "scripts" / "extract_ts_symbols.mjs"
CODEMAP_PATH = REPO_ROOT / "docs" / "CODEMAP.md"
INDEX_PATH = REPO_ROOT / "docs" / "SYMBOL_INDEX.json"

CODEMAP_SOFT_CAP_BYTES = 14_000


def _unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    return ast.unparse(node)


def _format_fn_sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args: list[str] = []
    for arg in node.args.posonlyargs + node.args.args:
        if arg.arg in ("self", "cls"):
            continue
        ann = f": {_unparse(arg.annotation)}" if arg.annotation else ""
        args.append(f"{arg.arg}{ann}")
    if node.args.kwonlyargs:
        args.append("*")
        for arg in node.args.kwonlyargs:
            ann = f": {_unparse(arg.annotation)}" if arg.annotation else ""
            args.append(f"{arg.arg}{ann}")
    ret = f" -> {_unparse(node.returns)}" if node.returns else ""
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    joined = ", ".join(args)
    if len(joined) > 90:
        joined = ", ".join(a.split(":")[0] for a in args)
    return f"{prefix}{node.name}({joined}){ret}"


def _extract_route_decorator(
    decorators: list[ast.expr], router_prefix: str
) -> tuple[str, str] | None:
    http_methods = {"get", "post", "put", "patch", "delete"}
    for dec in decorators:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "router"
            and func.attr.lower() in http_methods
        ):
            sub_path = ""
            if (
                dec.args
                and isinstance(dec.args[0], ast.Constant)
                and isinstance(dec.args[0].value, str)
            ):
                sub_path = dec.args[0].value
            full_path = f"{router_prefix.rstrip('/')}/{sub_path.lstrip('/')}".rstrip("/") or "/"
            return func.attr.upper(), full_path
    return None


def _extract_router_prefix(tree: ast.Module) -> str:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "router" in targets and isinstance(node.value, ast.Call):
                for kw in node.value.keywords:
                    if (
                        kw.arg == "prefix"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ):
                        return kw.value.value
    return ""


def _first_docline(node: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    doc = ast.get_docstring(node) or ""
    return doc.strip().splitlines()[0].strip() if doc.strip() else ""


def _parse_python_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    rel_path = path.relative_to(REPO_ROOT).as_posix()
    router_prefix = _extract_router_prefix(tree)

    symbols: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [_unparse(b) for b in node.bases]
            class_entry: dict[str, Any] = {
                "kind": "class",
                "name": node.name,
                "signature": f"class {node.name}({', '.join(bases)})"
                if bases
                else f"class {node.name}",
                "doc": _first_docline(node),
                "start_line": node.lineno,
                "end_line": node.end_lineno or node.lineno,
            }
            symbols.append(class_entry)

            table_name: str | None = None
            columns: list[str] = []
            for item in node.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        if (
                            isinstance(t, ast.Name)
                            and t.id == "__tablename__"
                            and isinstance(item.value, ast.Constant)
                            and isinstance(item.value.value, str)
                        ):
                            table_name = item.value.value
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    ann_str = _unparse(item.annotation)
                    if (
                        "Mapped[" in ann_str
                        and not ann_str.startswith("Mapped[list")
                        and ":" not in item.target.id
                    ):
                        columns.append(item.target.id)
                elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name.startswith("__") and item.name != "__init__":
                        continue
                    symbols.append(
                        {
                            "kind": "method",
                            "name": f"{node.name}.{item.name}",
                            "signature": _format_fn_sig(item),
                            "doc": _first_docline(item),
                            "start_line": item.lineno,
                            "end_line": item.end_lineno or item.lineno,
                        }
                    )

            if table_name:
                models.append(
                    {
                        "table": table_name,
                        "class": node.name,
                        "columns": columns,
                        "path": rel_path,
                        "start_line": node.lineno,
                        "end_line": node.end_lineno or node.lineno,
                    }
                )

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            route_meta = _extract_route_decorator(node.decorator_list, router_prefix)
            if route_meta is not None:
                method, full_path = route_meta
                routes.append(
                    {
                        "method": method,
                        "path": full_path,
                        "handler": node.name,
                        "file": rel_path,
                        "start_line": node.lineno,
                        "end_line": node.end_lineno or node.lineno,
                    }
                )
            symbols.append(
                {
                    "kind": "function",
                    "name": node.name,
                    "signature": _format_fn_sig(node),
                    "doc": _first_docline(node),
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                }
            )

    return {
        "path": rel_path,
        "language": "python",
        "lines": len(text.splitlines()),
        "doc": _first_docline(tree),
        "routes": routes,
        "models": models,
        "symbols": symbols,
    }


def _collect_ts_index() -> list[dict[str, Any]]:
    node_bin = shutil.which("node") or "node"
    proc = subprocess.run(  # noqa: S603
        [node_bin, str(WEB_TS_EXTRACTOR)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    files: list[dict[str, Any]] = data.get("files", [])
    return files


def _build_index() -> dict[str, Any]:
    py_paths = sorted(
        (p for p in API_SRC_DIR.rglob("*.py") if p.name != "__init__.py"),
        key=lambda p: p.relative_to(REPO_ROOT).as_posix(),
    )
    py_files = [_parse_python_file(p) for p in py_paths]
    ts_files = _collect_ts_index()

    all_routes: list[dict[str, Any]] = []
    all_models: list[dict[str, Any]] = []
    for pf in py_files:
        all_routes.extend(pf["routes"])
        all_models.extend(pf["models"])

    next_routes = [
        {
            "route": tf["next_route"],
            "file": tf["path"],
            "lines": tf["lines"],
        }
        for tf in ts_files
        if tf.get("next_route")
    ]

    test_files = sorted(
        p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "apps").rglob("test_*.py")
    ) + sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in (REPO_ROOT / "apps" / "web" / "tests").rglob("*.spec.ts")
    )

    return {
        "repo": "social-reach-engine",
        "python_files": py_files,
        "typescript_files": ts_files,
        "api_routes": all_routes,
        "db_models": all_models,
        "next_routes": next_routes,
        "tests": test_files,
    }


def _render_codemap(index: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Social Reach Engine — Auto-Generated Codebase Map",
        "",
        "> **Token-saving index** generated deterministically by `scripts/build_codemap.py`.",
        "> Use `python scripts/code_query.py --symbol <Name>` or `--slice <Symbol>` instead of reading full files.",
        "",
        "## 1. FastAPI Endpoints (`apps/api/src/sre/api/routes/`)",
        "",
        "| Method | Endpoint | Handler | Location |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for r in index["api_routes"]:
        lines.append(
            f"| `{r['method']}` | `{r['path']}` | `{r['handler']}` | `{r['file']}#L{r['start_line']}-L{r['end_line']}` |"
        )

    lines.extend(
        [
            "",
            "## 2. Database Tables (`apps/api/src/sre/db/models.py`)",
            "",
            "| Table | Model | Key Columns | Location |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )
    for m in index["db_models"]:
        cols = ", ".join(m["columns"][:8]) + ("…" if len(m["columns"]) > 8 else "")
        lines.append(
            f"| `{m['table']}` | `{m['class']}` | `{cols}` | `{m['path']}#L{m['start_line']}-L{m['end_line']}` |"
        )

    lines.extend(["", "## 3. Backend Modules & Top Symbols", ""])
    for pf in index["python_files"]:
        if pf["path"].startswith("apps/api/src/sre/api/routes/"):
            continue
        top_syms = [
            f"`{s['name']}` (L{s['start_line']}-L{s['end_line']})"
            for s in pf["symbols"]
            if s["kind"] in ("class", "function") and not s["name"].startswith("_")
        ][:6]
        sym_str = ", ".join(top_syms) if top_syms else pf["doc"]
        lines.append(f"- `{pf['path']}` ({pf['lines']}L): {sym_str}")

    lines.extend(["", "## 4. Frontend App & Components (`apps/web/src/`)", ""])
    for tf in index["typescript_files"]:
        exports = [
            f"`{s['name']}` (L{s['start_line']}-L{s['end_line']})"
            for s in tf["symbols"]
            if s.get("exported") and "." not in s["name"]
        ][:5]
        route_note = f" **[Route `{tf['next_route']}`]**" if tf.get("next_route") else ""
        exp_str = ", ".join(exports)
        lines.append(f"- `{tf['path']}` ({tf['lines']}L){route_note}: {exp_str}")

    lines.extend(
        [
            "",
            "## 5. Verification & Test Suites",
            "",
            "- Backend: `uv run ruff check apps/api`, `uv run ruff format --check apps/api`, `uv run mypy apps/api/src`, `uv run pytest`",
            "- Frontend: `npm --prefix apps/web run typecheck`, `lint`, `build`, `test:e2e`",
            "- Codemap check: `python scripts/build_codemap.py --check`",
        ]
    )

    rendered = "\n".join(lines).rstrip() + "\n"
    if len(rendered.encode("utf-8")) > CODEMAP_SOFT_CAP_BYTES:
        # Compact route/module descriptions automatically if repo grows significantly
        trimmed = rendered.encode("utf-8")[: CODEMAP_SOFT_CAP_BYTES - 120].decode(
            "utf-8", errors="ignore"
        )
        rendered = (
            trimmed.rsplit("\n", 1)[0]
            + "\n\n*(Truncated at 14KB cap — use `scripts/code_query.py` for full index.)*\n"
        )
    return rendered


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or verify CODEMAP.md and SYMBOL_INDEX.json")
    parser.add_argument(
        "--check", action="store_true", help="Fail if generated files differ on disk"
    )
    args = parser.parse_args()

    index = _build_index()
    rendered_json = json.dumps(index, indent=2, sort_keys=False) + "\n"
    rendered_md = _render_codemap(index)

    if args.check:
        ok = True
        if not CODEMAP_PATH.exists() or CODEMAP_PATH.read_text(encoding="utf-8") != rendered_md:
            print(f"OUT OF DATE: {CODEMAP_PATH.relative_to(REPO_ROOT)}", file=sys.stderr)
            ok = False
        if not INDEX_PATH.exists() or INDEX_PATH.read_text(encoding="utf-8") != rendered_json:
            print(f"OUT OF DATE: {INDEX_PATH.relative_to(REPO_ROOT)}", file=sys.stderr)
            ok = False
        if not ok:
            print("Run `python scripts/build_codemap.py` to regenerate.", file=sys.stderr)
            return 1
        print(f"CODEMAP_OK ({len(rendered_md.encode('utf-8'))} bytes)")
        return 0

    CODEMAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    CODEMAP_PATH.write_text(rendered_md, encoding="utf-8", newline="\n")
    INDEX_PATH.write_text(rendered_json, encoding="utf-8", newline="\n")
    print(
        f"Updated {CODEMAP_PATH.relative_to(REPO_ROOT)} ({len(rendered_md.encode('utf-8'))} bytes) "
        f"and {INDEX_PATH.relative_to(REPO_ROOT)} ({len(rendered_json.encode('utf-8'))} bytes)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
