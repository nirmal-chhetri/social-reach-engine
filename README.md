# Social Reach Engine

A distribution-first, AI-assisted cross-platform social media optimization and publishing engine—built with a Big Tech docs-as-code workflow on a **$0/month Phase 1 budget**.

## Core Philosophy
1. **Distribution & Reach First (Not "AI Slop"):** Bring your own media, link, or draft. Publish verbatim (`Exact Mode`), let the engine optimize hooks/SEO/subtitles (`Optimize Mode`), or optionally generate a draft (`Generate Mode`).
2. **Progressive Disclosure UX:** Drop content -> inspect one clean Pre-Flight Review Card -> publish everywhere in one click; expand per-platform overrides only when needed.
3. **Closed-Loop Analytics:** Track real post outcomes (`T+6h`, `24h`, `72h`, `7d`) weighted by shares/sends, saves, comments, and watch time, then feed winning structures back into future optimizations.

## Repository Layout
- `docs/prfaq/` — Amazon-style Working Backwards PR/FAQ
- `docs/prd/` — Product Requirements Documents (goals, non-goals, flows, SLIs/KPIs)
- `docs/rfc/` — Technical Design Docs & API/schema contracts
- `docs/c4/` — Mermaid C4 architecture diagrams
- `docs/adr/` — Architecture Decision Records
- `docs/runbooks/` — Incident & Production Readiness Review (PRR) checklists
- `apps/api/` — Python 3.12 + FastAPI backend, platform adapters, and AI reach pipeline
- `apps/web/` — Next.js (App Router) + Tailwind + shadcn/ui frontend

## Governance
- Read [AGENTS.md](AGENTS.md) before modifying code or UI components.
- Read [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, branching, parallel work, and multi-agent workflow rules.
