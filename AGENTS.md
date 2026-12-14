# Engineering Standards & Agent Rules (`AGENTS.md`)

This repository follows a **docs-as-code, writing-first engineering workflow**. Every change must preserve architectural clarity, strict type safety, security hygiene, and restrained UI craftsmanship.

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
- Backend: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy apps/api`, `uv run pytest`
- Frontend: `npm run typecheck`, `npm run lint`, `npm run test:e2e` (when `apps/web` is initialized)
