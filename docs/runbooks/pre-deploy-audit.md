# Pre-Deploy Security & Production Readiness Audit (`$0` Stack)

- **Date:** 2026-12-17
- **Branch:** `feat/mcp-server-foundation`
- **Target Architecture:** Cloudflare Pages (`output: "export"`) + Render Free (FastAPI + MCP `/mcp`) + Supabase Free (PostgreSQL + RLS + Auth) + Cloudflare R2 / Backblaze B2 (S3 media) + GitHub Actions Cron

---

## 1. 8-Domain Audit Matrix

| # | Domain | Status | Verified Controls & Remediations Applied |
| :- | :--- | :--- | :--- |
| 1 | **CORS & MCP Transport Security** | **Remediated & Verified** | Stripped `http://localhost:3000` and `http://127.0.0.1:3000` from `CORSMiddleware` when `APP_ENV=production` and added `CORS_ALLOWED_ORIGINS` (`apps/api/src/sre/main.py`, `apps/api/src/sre/core/config.py`). Verified `McpSecurityMiddleware` (`apps/api/src/sre/mcp/security.py`) rejects untrusted `Origin` (`403`), untrusted `Host` (`421`), missing/revoked/expired Bearer keys (`401`), and honors `RENDER_EXTERNAL_HOSTNAME`. |
| 2 | **Secrets, Fail-Closed Boot & API Headers** | **Remediated & Verified** | Added `validate_production_settings()` (`apps/api/src/sre/core/config.py`) invoked at `lifespan` start (`apps/api/src/sre/main.py`) refusing production boot on `STORAGE_BACKEND=local`, default all-zero `TOKEN_ENCRYPTION_KEY`, SQLite `DATABASE_URL`, `AUTH_REQUIRE_LOGIN=false`, empty `AUTH_SECRET_KEY`/`CRON_SECRET`, or `media.example.invalid`. Disabled `/docs`, `/redoc`, `/openapi.json` in production. Added `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`. Verified `core/logging.py` redacts `sre_mcp_*`, `key_hash`, tokens, secrets, and presigned query signatures. |
| 3 | **Supabase RLS, Pooler & Auth Redirects** | **Remediated & Verified** | Verified `apps/api/supabase/rls_policies.sql` enforces RLS, zero `anon` access, and column-level `authenticated` grants across all 11 tables (hiding `workspaces.encrypted_*_key`, `social_accounts.encrypted_*_token`, and `workspace_api_keys.key_hash`, and enforcing same-workspace `cover_asset_id`). Tuned Postgres pool in `apps/api/src/sre/db/session.py` (`pool_size=3`, `max_overflow=2`, `pool_recycle=1800`) and auto-disabled asyncpg prepared statement cache (`statement_cache_size=0`) on port `6543` transaction pooler URLs in both `session.py` and `apps/api/alembic/env.py`. |
| 4 | **Cloudflare Pages Export & Edge Headers** | **Remediated & Verified** | Added `apps/web/public/_headers` (exported to `apps/web/out/_headers`) setting `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Strict-Transport-Security`, and static-export-compatible CSP. Verified static export of `/`, `/studio`, `/privacy`, `/terms`, `/data-deletion`, and all 5 `/integrations/social/[platform]` routes. |
| 5 | **Render Free Runtime, Readiness & Cron** | **Remediated & Verified** | Updated `/readyz` (`apps/api/src/sre/api/routes/health.py`) to probe S3 storage whenever `R2_ACCOUNT_ID` OR `S3_ENDPOINT_URL` (Backblaze B2) is configured. Hardened `.github/workflows/cron.yml` with a 6-attempt `/healthz` cold-start warmup loop, `--max-time 60` timeouts, and `POST /v1/internal/cron/cleanup-media`. Updated `.github/workflows/ci.yml` to run `build_codemap.py --check` in `api-quality` and `npm run build` in `web-quality`. |
| 6 | **Cloudflare R2 / Backblaze B2 Media Security** | **Verified** | Presigned uploads enforce workspace-scoped keys, MIME allowlists, and `max_upload_bytes` (`apps/api/src/sre/services/media.py`, `apps/api/src/sre/adapters/storage/r2.py`). Outbound media fetches enforce `validate_media_url` SSRF allowlist (`apps/api/src/sre/core/security.py`), including TikTok `upload_url` host checks (`apps/api/src/sre/adapters/social/tiktok.py`). |
| 7 | **LemonSqueezy & Razorpay Webhooks** | **Verified** | Both endpoints (`apps/api/src/sre/api/routes/billing.py`) fail closed (`503`) if webhook secrets are unset, verify raw-body HMAC-SHA256 in constant time, enforce UUID validation on `workspace_id`, handle upgrade/downgrade/idempotent replay + Razorpay `payment_link.paid`. Client checkout (`apps/web/src/lib/checkout.ts`) enforces HTTPS URLs and `/studio?billing=success` polls backend status without client-side tier spoofing. |
| 8 | **Automated Verification** | **Verified** | Covered by `ruff`, `mypy --strict`, `pytest` (including `test_production_hardening.py`, `test_billing_webhooks.py`, `test_mcp_server.py`, `test_api_keys.py`, `test_tiktok_and_short_form.py`, `test_calendar_batch_schedule.py`), `tsc --noEmit`, `eslint`, `next build`, and 6 Playwright E2E specs. |

---

## 2. Go-Live External Dashboard Checklist

Complete these settings once when deploying live at `$0/month`:

### A. Supabase Free (Database + Auth)
1. **Run Migrations First:** Deploy Render (which runs `alembic upgrade head` on start) OR run `alembic upgrade head` against your Supabase Postgres URI.
2. **Apply RLS Policies:** Paste and run `apps/api/supabase/rls_policies.sql` in the **Supabase SQL Editor** (idempotent).
3. **Database URI for Render Free:**
   - Recommended: **Session Pooler** IPv4 URI (port `5432`): `postgresql+asyncpg://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?ssl=require`
   - Transaction Pooler (port `6543`) is also supported automatically (`statement_cache_size=0`).
4. **Supabase Auth → URL Configuration:**
   - **Site URL:** `https://<your-frontend-domain>`
   - **Redirect URLs:**
     - `https://<your-frontend-domain>/studio`
     - `https://<your-frontend-domain>/studio?*`
   - Copy **Project URL** → `SUPABASE_URL` (Render) & `NEXT_PUBLIC_SUPABASE_URL` (Cloudflare Pages).
   - Copy **Anon Key** → `NEXT_PUBLIC_SUPABASE_ANON_KEY` (Cloudflare Pages).
   - Copy **JWT Secret** → `SUPABASE_JWT_SECRET` (Render).

### B. Render Free (Backend API + MCP Server)
1. Connect repository using `render.yaml` Blueprint.
2. Generate a unique 32-byte AES-256-GCM master key locally and paste into `TOKEN_ENCRYPTION_KEY`:
   ```bash
   python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```
3. Set required Render env vars (`APP_ENV=production`, `AUTH_REQUIRE_LOGIN=true`, `STORAGE_BACKEND=s3`, `DATABASE_URL`, `FRONTEND_URL=https://<your-frontend-domain>`, optional `CORS_ALLOWED_ORIGINS` if using custom + `*.pages.dev` domains, `API_PUBLIC_BASE_URL=https://<your-render-service>.onrender.com`, R2/B2 credentials, `R2_PUBLIC_BASE_URL`, `ALLOWED_MEDIA_HOSTS`, `GEMINI_API_KEY`, `GROQ_API_KEY`).
4. Verify `GET https://<your-render-service>.onrender.com/readyz` returns `{"status":"ready","checks":{"db":"ok","r2":"ok",...}}` and `GET /docs` returns `404`.
5. Copy Render's auto-generated `CRON_SECRET` and API URL into **GitHub → Settings → Secrets and variables → Actions**:
   - `SRE_API_URL` = `https://<your-render-service>.onrender.com`
   - `SRE_CRON_SECRET` = `<CRON_SECRET from Render>`

### C. Cloudflare Pages (Static Frontend)
1. **Build settings:**
   - Root directory: `apps/web`
   - Build command: `npm run build`
   - Build output directory: `out`
2. **Environment variables (Production & Preview):**
   - `NEXT_PUBLIC_API_BASE_URL` = `https://<your-render-service>.onrender.com`
   - `NEXT_PUBLIC_SUPABASE_URL` = `https://<project-ref>.supabase.co`
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY` = `<anon-key>`
   - `NEXT_PUBLIC_PRO_CHECKOUT_URL` = `<LemonSqueezy/Razorpay Pro HTTPS checkout URL>`
   - `NEXT_PUBLIC_AGENCY_CHECKOUT_URL` = `<LemonSqueezy/Razorpay Agency HTTPS checkout URL>`
3. After first deploy, verify response headers on `https://<your-frontend-domain>/` include `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Strict-Transport-Security`, and `Content-Security-Policy`.

### D. Cloudflare R2 / Backblaze B2 Bucket CORS
Configure bucket CORS so direct browser presigned `PUT` uploads and preview fetches work strictly from your frontend origin:
```json
[
  {
    "AllowedOrigins": ["https://<your-frontend-domain>"],
    "AllowedMethods": ["PUT", "GET", "HEAD"],
    "AllowedHeaders": ["Content-Type", "Content-Length", "x-amz-*"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```
Ensure the public bucket hostname matches both `R2_PUBLIC_BASE_URL` and `ALLOWED_MEDIA_HOSTS` on Render.

### E. Social OAuth Apps (Meta, LinkedIn, Google/YouTube, TikTok)
Register these exact Redirect / Callback URIs in each developer portal:
- LinkedIn: `https://<your-frontend-domain>/integrations/social/linkedin`
- Instagram: `https://<your-frontend-domain>/integrations/social/instagram`
- Facebook: `https://<your-frontend-domain>/integrations/social/facebook`
- Google / YouTube: `https://<your-frontend-domain>/integrations/social/youtube`
- TikTok: `https://<your-frontend-domain>/integrations/social/tiktok`
- Privacy Policy URL: `https://<your-frontend-domain>/privacy`
- Terms of Service URL: `https://<your-frontend-domain>/terms`
- Data Deletion URL: `https://<your-frontend-domain>/data-deletion`

### F. LemonSqueezy / Razorpay Billing Webhooks
- **LemonSqueezy Webhook URL:** `https://<your-render-service>.onrender.com/v1/billing/webhooks/lemonsqueezy` → set signing secret in Render as `LEMONSQUEEZY_WEBHOOK_SECRET`.
- **Razorpay Webhook URL:** `https://<your-render-service>.onrender.com/v1/billing/webhooks/razorpay` → set signing secret in Render as `RAZORPAY_WEBHOOK_SECRET`.
- **Post-Checkout Return URL:** Configure both providers to redirect buyers back to `https://<your-frontend-domain>/studio?billing=success` (Studio polls backend status automatically without client-side tier trust).
