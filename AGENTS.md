# Engineering Standards & Agent Rules (`AGENTS.md`)

This repository follows a **docs-as-code, writing-first engineering workflow**. Every change must preserve architectural clarity, strict type safety, security hygiene, and restrained UI craftsmanship.

## 0. Zero-Token-Waste Code Navigation Protocol
To avoid scanning directories or reading whole files repeatedly:
1. **Check the auto-generated AST Codebase Map below first** (`docs/CODEMAP.md`)—it already lists every route, database model, backend module, and React component with exact line ranges.
2. **Use `python scripts/code_query.py` before opening full files:**
   - `python scripts/code_query.py --symbol <Name>` -> exact file path, signature, docstring, and line numbers
   - `python scripts/code_query.py --route </v1/...>` -> FastAPI or Next.js route + handler lines
   - `python scripts/code_query.py --slice <Class.method>` -> prints ONLY that exact function/method slice
   - `python scripts/code_query.py --callers <Symbol>` -> exact call sites across Python and TypeScript
3. **Read targeted line ranges only:** Use `read_file` with tight `StartLine` / `EndLine` around the lines reported by `docs/CODEMAP.md` or `scripts/code_query.py`. Keep `docs/CODEMAP.md` and `docs/SYMBOL_INDEX.json` synchronized (auto-updated by `.agents/hooks.json`; verify manually via `python scripts/build_codemap.py --check`).

@[Codebase Map](docs/CODEMAP.md)

## 1. Docs-First Workflow
- **Do not write production feature code before aligning on specs:**
  - Product scope lives in `docs/prfaq/` and `docs/prd/`.
  - Technical designs & API/schema contracts live in `docs/rfc/` and `docs/c4/`.
  - Permanent architectural choices live in `docs/adr/` (immutable; supersede with a new ADR rather than rewriting history).
- Keep PRs small, focused, and tied to a milestone or ADR. Use Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`).

## 2. Backend (`apps/api` — Python 3.12+ / FastAPI)
- **Strict Typing:** All production code must pass `mypy --strict`. Use Pydantic v2 models for request/response boundaries and explicit domain enums/dataclasses.
- **Lint & Format:** Must pass `ruff check .` and `ruff format --check .` with zero warnings.
- **Layering & Modularity:**
  - Routes (`api/routes/`) stay thin: auth/workspace resolution, schema validation, and service calls only.
  - Domain logic (`services/`) handles optimization, compatibility checks, and orchestration.
  - Platform integrations (`adapters/social/`) implement `SocialPlatformAdapter` cleanly—never leak platform-specific HTTP details into routes or UI schemas.
- **Resilience & Safety:**
  - Every external HTTP call (`httpx`) must set an explicit timeout (`timeout=15.0` or tighter) and structured retry/backoff policy where idempotent.
  - Every scheduled publish job must enforce a unique `idempotency_key` before calling a platform API.
  - **Exact Mode Invariant:** When `post.mode == "EXACT"`, AI rewriting is strictly forbidden—`adapted_text` must equal `raw_text` byte-for-byte. Only compatibility warnings/suggestions may be surfaced.
- **Security:**
  - OAuth access/refresh tokens must be encrypted at rest (`AES-256-GCM` / `cryptography.fernet`) before database persistence.
  - Never log access tokens, refresh tokens, `Authorization` headers, or presigned URL secrets.
  - Every database table storing user/brand data must scope queries by `workspace_id`.

## 3. Frontend (`apps/web` — Next.js App Router + Tailwind + shadcn/ui)
- **Anti-Slop UI Rules:**
  - Never use generic AI-template defaults (e.g., purple/neon gradients, oversized rounded hero cards, glowing borders, filler KPI cards, or stock emoji clutter).
  - Follow a strict **4pt / 8pt spacing scale** (`p-2`, `p-4`, `p-6`, `gap-4`) and semantic CSS design tokens (`--background`, `--foreground`, `--card`, `--border`, `--muted`, `--primary`, `--destructive`).
  - Use intentional typography (paired sans + monospace for metrics/timestamps/JSON/status pills; `tabular-nums` for all analytics counts).
  - **Progressive Disclosure UX:** Keep the default screen focused on a 3-step flow (**Drop Content -> Unified Pre-Flight Review -> Publish/Schedule**). Platform-specific controls stay collapsed behind clean platform pills until explicitly expanded.
- **Type Safety & Testing:**
  - Must pass `tsc --noEmit`, ESLint, and Playwright E2E smoke tests for critical flows.

## 4. Verification Before Done
No task or PR is complete unless the relevant checks have been run after the final edit and pass:
- Backend: `uv run ruff check apps/api`, `uv run ruff format --check apps/api`, `uv run mypy apps/api/src`, `uv run pytest`
- Frontend: `npm --prefix apps/web run typecheck`, `npm --prefix apps/web run lint`, `npm --prefix apps/web run test:e2e`
- Codemap: `uv run python scripts/build_codemap.py --check`

## 5. Multi-Contributor & Parallel Agent Rules
Multiple humans and AI agents (Antigravity, Codex, etc.) work in parallel on this repository. Follow these rules on every task:
- **Never commit directly to `main`:** Create a short-lived feature branch (`<type>/<owner>-<topic>`, e.g. `feat/alex-billing-ui`) from up-to-date `main` and merge via Pull Request. Never force-push `main` or another contributor's branch.
- **Strict change scope (no drive-by refactors):** Only edit files directly required for the assigned issue/task. Do not reformat, rename, or reorganize unrelated code or shared hotspots (`apps/web/src/app/page.tsx`, `apps/api/src/sre/db/models.py`, `apps/api/src/sre/api/schemas.py`, `apps/web/src/lib/api.ts`, `apps/web/src/lib/types.ts`). Keep edits to shared files minimal and additive; extract new UI features into standalone components under `apps/web/src/components/`.
- **Contract-first & isolated DB migrations:** Agree on API/schema contracts before parallel backend/frontend work. Ship Alembic/SQL schema changes in small standalone PRs merged early; never share a mutable local dev database across contributors.
- **Auto-generated codemap hygiene:** Not all agents execute `.agents/hooks.json`. Run `python scripts/build_codemap.py` before committing whenever Python/TypeScript routes, models, or symbols change (CI enforces `--check`). Never manually edit merge conflicts in `docs/CODEMAP.md` or `docs/SYMBOL_INDEX.json`—accept either side and re-run `python scripts/build_codemap.py`.
- **Keep PRs small & reviewable:** Target focused, single-concern PRs. See `CONTRIBUTING.md` for full Git sync, onboarding, and conflict-resolution instructions.
