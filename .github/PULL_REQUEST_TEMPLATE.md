## Summary
<!-- What does this PR change and why? Link the PRD, RFC, or ADR. -->

- Linked Doc / Issue:
- Areas / Files Touched:

## Type of Change
- [ ] Docs / RFC / ADR
- [ ] Feature (`feat:`)
- [ ] Bug fix (`fix:`)
- [ ] Refactor / Chore / CI

## Engineering & Security Checks
- [ ] Scope kept minimal (no unrelated refactors or drive-by formatting changes).
- [ ] AST codemap refreshed (`uv run python scripts/build_codemap.py --check` passes).
- [ ] No secrets, OAuth tokens, or `.env` values committed or logged.
- [ ] `Exact Mode` invariant preserved (verbatim text untouched when `mode == EXACT`).
- [ ] External API calls include explicit timeouts, retries, and idempotency keys where applicable.
- [ ] Database changes include reversible Alembic migration & `workspace_id` tenant scoping.
- [ ] Architectural decisions recorded in `docs/adr/` if introducing/changing a core choice.

## Test Evidence
<!-- Paste exact commands run after final edit and their observed results. -->
- `ruff` / `mypy` / `pytest`:
- `tsc` / `eslint` / Playwright:
