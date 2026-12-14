# Production Readiness Review (PRR) Checklist

Nothing moves to live personal testing (Phase 1) or public SaaS (Phase 2) without passing every item below.

## 1. Security & Secrets
- [ ] `TOKEN_ENCRYPTION_KEY` generated cleanly (32-byte key) and excluded from Git.
- [ ] All OAuth flows enforce PKCE + Redis-backed CSRF `state` with short TTL.
- [ ] Zero plaintext OAuth tokens in DB rows, error traces, or structured logs.
- [ ] R2 media URL validator rejects non-HTTPS or non-allowlisted hosts (SSRF guard).
- [ ] Every API query scoping user resources filters strictly by `workspace_id`.

## 2. Correctness & Invariants
- [ ] `Exact Mode` test passes: `adapted_text == raw_text` with zero LLM invocations.
- [ ] Unique `idempotency_key` prevents duplicate publishes on simulated worker retry.
- [ ] LinkedIn `ARMING_FINALIZE` transitions ambiguous timeouts to `UNKNOWN_OUTCOME` instead of double-posting.
- [ ] Compatibility Engine blocks invalid submits (e.g., IG text-only, YT without video) before queueing.

## 3. Resilience & Observability
- [ ] `/healthz` and `/readyz` return accurate live/dependency readiness status.
- [ ] Structured JSON logs include `request_id`, `workspace_id`, `post_id`, `variant_id`, and `platform`.
- [ ] Every external `httpx` client defines explicit timeouts and bounded retries with jitter.
- [ ] Daily token-refresh daemon tested against mock expiring Meta (60-day) and OAuth tokens.

## 4. Budget & Quota Guardrails (\$0 Phase 1)
- [ ] Upstash Redis daily counters enforce Groq Whisper (`<= 100 req/day`, `<= 2h audio/day`) and YouTube API (`< 10,000 units/day`) safety ceilings.
- [ ] Orphaned draft media in R2 has a 14-day cleanup/TTL policy to stay under 10 GB.
- [ ] Frontend deployed on Cloudflare Pages (commercial-OK free tier).

## 5. Quality Gates (CI)
- [ ] `uv run ruff check .` and `uv run ruff format --check .` pass cleanly.
- [ ] `uv run mypy apps/api/src` passes with zero errors (`--strict`).
- [ ] `uv run pytest` (unit + integration) passes cleanly.
- [ ] Frontend `tsc --noEmit`, ESLint, and Playwright E2E critical flow pass cleanly.
