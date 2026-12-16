# Contributing to Social Reach Engine

This guide keeps multiple contributors—and multiple AI coding agents (Antigravity, Codex, Claude Code, etc.)—shipping in parallel without colliding.

## 1. Quick Local Setup
1. **Clone & install dependencies:**
   ```bash
   uv sync
   npm --prefix apps/web ci
   ```
2. **Create local env files (never commit `.env*`):**
   - Copy `apps/api/.env.example` to `apps/api/.env`
   - Copy `apps/web/.env.example` to `apps/web/.env.local`
   - Ask a maintainer out-of-band for shared dev keys. Whenever you add a new env var, document it in `.env.example`.
3. **Set your local Git identity** (especially important if sharing a GitHub account temporarily):
   ```bash
   git config user.name "YourName"
   git config user.email "you@example.com"
   ```
4. **Use your own local DB:** Local SQLite (`sre_dev.db`) and `.sre_media/` are gitignored. Never point multiple developers at the same mutable dev database while iterating on schema changes.

## 2. Branch & Pull Request Workflow
**Rule #1: Nobody pushes directly to `main`.** Every change enters `main` via a Pull Request after CI passes.

```bash
# 1. Start from up-to-date main
git checkout main
git pull origin main
git checkout -b feat/yourname-short-topic

# 2. Commit focused, intentional changes (avoid blind `git add .`)
git status
git add <specific-files>
git commit -m "feat: concise description"

# 3. Push and open a PR into main
git push -u origin feat/yourname-short-topic
```

- **Branch naming:** `<type>/<owner>-<short-topic>` (e.g. `feat/nirma-billing-cta`, `fix/alex-meta-refresh`).
- **Stay synced while working:** When teammates merge into `main`, bring those commits into your branch early:
  ```bash
  git fetch origin
  git merge origin/main
  ```
- **Merging:** Prefer **Squash and Merge** on GitHub so `main` stays linear and any feature can be reverted in one commit. Never force-push `main` or a teammate's branch.
- **Cleanup after merge:**
  ```bash
  git checkout main
  git pull origin main
  git branch -d feat/yourname-short-topic
  ```

## 3. Avoiding Collisions When Working in Parallel
- **Claim work first:** Create/assign a GitHub Issue before coding and list the main area/files you will touch.
- **Lock contracts first:** When splitting backend (`apps/api/`) and frontend (`apps/web/`), agree on endpoints and payload shapes first (`docs/rfc/`, `apps/api/src/sre/api/schemas.py`, `apps/web/src/lib/types.ts`).
- **Respect shared hotspots:** Keep edits minimal and additive in central files (`apps/web/src/app/page.tsx`, `apps/api/src/sre/db/models.py`, `apps/api/src/sre/api/schemas.py`, `apps/web/src/lib/api.ts`, `apps/web/src/lib/types.ts`, `apps/api/src/sre/main.py`). Put new UI views/modals in standalone components under `apps/web/src/components/`.
- **Database migrations:** Ship schema/migration changes in tiny standalone PRs merged early so parallel branches do not create conflicting Alembic heads.
- **GitHub team scaling:** As more contributors join, give each person their own GitHub account (Collaborators or a GitHub Org) and enable **Branch Protection on `main`** (require PRs, require CI checks, block force pushes).

## 4. Resolving Merge Conflicts
- **Normal source files:** Run `git merge origin/main`, resolve the `<<<<<<<` / `=======` / `>>>>>>>` blocks, re-run tests, then `git add <files>` and `git commit`.
- **Auto-generated codemap files (`docs/CODEMAP.md`, `docs/SYMBOL_INDEX.json`):** Never resolve these by hand. Pick either side and regenerate:
  ```bash
  git checkout --ours docs/CODEMAP.md docs/SYMBOL_INDEX.json
  python scripts/build_codemap.py
  git add docs/CODEMAP.md docs/SYMBOL_INDEX.json
  git commit
  ```

## 5. Working with AI Coding Agents (Antigravity, Codex, etc.)
- **Shared rules:** Every agent reads `AGENTS.md`. Do not override its scope or verification rules.
- **No drive-by refactors:** Instruct your agent to touch only files required for the assigned issue—unrelated reformatting causes most multi-agent conflicts.
- **Codemap refresh (important for Codex & other agents):** `.agents/hooks.json` auto-updates the codemap only in Antigravity. When using Codex or another tool, run `python scripts/build_codemap.py` before committing so CI's `--check` passes.
- **Cross-agent review:** Before merging a teammate's PR, fetch their branch (`git fetch origin`) and ask your agent to review `git diff main...origin/<branch>`.

## 6. Pre-Push Verification
Run the relevant checks (same commands as `.github/workflows/ci.yml`) before pushing:

```bash
# Backend
uv run ruff check apps/api
uv run ruff format --check apps/api
uv run mypy apps/api/src
uv run pytest

# Frontend
npm --prefix apps/web run typecheck
npm --prefix apps/web run lint

# AST Codemap freshness
uv run python scripts/build_codemap.py --check
```
