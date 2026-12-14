# ADR-0001: Next.js + FastAPI Modular Monolith Monorepo

- **Status:** Accepted
- **Date:** 2026-12-14
- **Owners:** Engineering Lead

## Context
We need a production-grade architecture for a distribution-first cross-platform social engine that:
1. Fits a **\$0/month Phase 1 budget** with minimal operational complexity.
2. Plays to strong Python AI/data-science workflows (`pgvector` embeddings, Whisper transcription orchestration, statistical metric normalization, LLM structured outputs).
3. Delivers a crisp, reactive progressive-disclosure web UI (`Drop -> Pre-Flight Review Card -> Publish/Schedule`).
4. Avoids splitting a single-developer codebase into premature microservices while remaining cleanly extractable in Phase 2.

We evaluated:
- **Option A:** Forking `postiz-app` (NestJS + Prisma + Temporal + Elasticsearch, AGPL-3.0).
- **Option B:** Full TypeScript Next.js monolith (Next.js Route Handlers + Prisma).
- **Option C:** Split-stack modular monolith in one Git repo (`apps/web` on Next.js App Router + `apps/api` on Python 3.12 / FastAPI + SQLAlchemy 2.0).

## Decision
We choose **Option C**: a single monorepo containing `apps/web` (Next.js App Router + Tailwind + `shadcn/ui`, hosted on Cloudflare Pages) and `apps/api` (Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + Pydantic v2, typed strictly with `mypy --strict`).

We will use the cloned `postiz-app` repository strictly as a clean-room reference for platform API quirks (rate limits, media container lifecycles, OAuth scopes, error signatures)—never copying AGPL-licensed code into our commercial-ready codebase.

## Consequences
- **Positive:**
  - Zero AGPL-3.0 copyleft contamination on future SaaS commercialization.
  - Native Python ecosystem for `pgvector`, `httpx`, `cryptography`, `scipy`/`numpy` post-mortem analysis, and AI orchestration.
  - Strict REST/OpenAPI contract between `apps/web` and `apps/api` enables independent deployment on Cloudflare Pages and Oracle ARM / Render.
  - Single repo keeps PRs atomic across docs, API contracts, migrations, and UI.
- **Negative / Trade-offs:**
  - Two toolchains (`uv`/Python + `npm`/TypeScript) in CI and local dev.
  - Requires explicit OpenAPI type generation or shared contract tests so frontend and backend schemas never drift.
