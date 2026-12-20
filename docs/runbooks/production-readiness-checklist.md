# Production Readiness Review (PRR) Checklist

Track verification status honestly between **local code/CI verification** and **live zero-cost cloud deployment** ([deploy-zero-cost.md](deploy-zero-cost.md)).

## 1. Security & Secrets
- [x] `TOKEN_ENCRYPTION_KEY` uses 32-byte AES-256-GCM + AAD (`workspace_id:platform`) with key rotation (`test_security.py`).
- [x] OAuth flows enforce `S256` PKCE + single-use workspace-bound CSRF `state` (`test_milestone3_e2e.py`).
- [x] Zero plaintext OAuth tokens in DB rows, API responses, or structured JSON logs (`test_logging.py`, `test_api_and_vault.py`).
- [x] R2 media URL validator rejects non-HTTPS, IP literals, embedded credentials, and non-allowlisted hosts (`test_security.py`).
- [x] All tenant queries filter strictly by `workspace_id` (`test_api_and_vault.py`).

## 2. Correctness & Invariants
- [x] `Exact Mode` invariant preserves `adapted_text == raw_text` with zero LLM calls (`test_posts_and_publish.py`, `test_milestone3_e2e.py`, `studio.spec.ts`).
- [x] Unique SHA-256 `idempotency_key` + terminal guards prevent duplicate publishes on worker retry (`test_posts_and_publish.py`).
- [x] LinkedIn `ARMING_FINALIZE` transitions ambiguous timeouts to `UNKNOWN_OUTCOME` instead of double-posting (`test_social_adapters.py`, `test_posts_and_publish.py`).
- [x] Compatibility Engine blocks invalid submits (e.g., IG text-only, YT without video) prior to queueing (`test_compatibility.py`, `studio.spec.ts`).

## 3. Resilience & Observability
- [x] `/healthz` and `/readyz` verify DB, Redis, and R2 readiness cleanly (`test_api_and_vault.py`, `test_workspace_bootstrap.py`).
- [x] Structured JSON logs attach `request_id` / `workspace_id` and redact credentials + `X-Amz-Signature` (`test_logging.py`).
- [x] Outbound `httpx.AsyncClient` sets explicit connect/read/write/pool timeouts plus `retry_async_with_jitter` (`test_prr_guardrails.py`).
- [x] Daily token-refresh cron (`/v1/internal/cron/refresh-tokens`) tested against expiring Meta & revoked LinkedIn tokens (`test_prr_guardrails.py`).

## 4. Budget & Quota Guardrails (\$0 Phase 1)
- [x] `QuotaGuard` enforces daily ceilings for Groq Whisper (`<= 100 req/day`) and YouTube API (`< 9,500 units/day safety ceiling under 10,000`) (`test_prr_guardrails.py`).
- [x] Live zero-cost stack provisioned: Supabase Free (`Postgres + pgvector + RLS + Auth + sre-media-prod`), Render Free API (`/readyz` `db: ok`, `r2: ok`), Cloudflare Pages (`apps/web/out`), and GitHub Actions `Background Workers` workflow (`.github/workflows/cron.yml`).
- [ ] Configure 14-day object lifecycle cleanup / verify `SRE_API_URL` & `SRE_CRON_SECRET` GitHub Actions secrets, and add a tighter external free cron pinger (e.g., `cron-job.org` every 15 min) because GitHub Actions throttles free scheduled crons to ~4–6h cadence.
- [ ] Complete external portals: Supabase custom SMTP (or disable Confirm email), LemonSqueezy/Razorpay checkout URLs + webhook secrets, and TikTok/LinkedIn/Meta OAuth credentials (YouTube OAuth is live).

## 5. Quality Gates (CI)
- [x] `uv run ruff check apps/api` and `uv run ruff format --check apps/api` pass cleanly.
- [x] `uv run mypy apps/api/src` (`strict = true`) passes cleanly.
- [x] `uv run pytest` passes across unit + integration suites.
- [x] Frontend `tsc --noEmit`, ESLint, `next build` (`output: "export"`), and Playwright E2E pass cleanly.
