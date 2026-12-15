# Deployment & Zero-Cost Operations Runbook (100% Card-Free Stack)

This runbook deploys **Social Reach Engine** at **\$0.00/month** with **zero credit card required** across production-ready free tiers, supporting multi-tenant SaaS auth, Row-Level Security, direct-to-S3 media uploads, automated cron workers, and optional LemonSqueezy / Razorpay billing webhooks.

| Layer | Provider (Card-Free Tier) | Included Allowance |
| :--- | :--- | :--- |
| **Auth + PostgreSQL + `pgvector` + RLS** | **Supabase Free** | `50,000` MAU Auth, `500 MB` Postgres + `pgvector`, full RLS |
| **Object Storage (S3v4)** | **Backblaze B2 Free** *(or Cloudflare R2)* | `10 GB` storage, S3-compatible presigned `PUT`, free daily egress |
| **FastAPI Backend (`apps/api`)** | **Render Free (`render.yaml`)** | `750` web hrs/mo, automatic `uv` + Alembic migrations + Uvicorn |
| **Static Frontend (`apps/web/out`)** | **Cloudflare Pages Free** | Unlimited sites & bandwidth on global edge, zero card required |
| **Scheduled Cron Workers** | **GitHub Actions Cron** | `2,000` min/mo private repos (unlimited public repos) |
| **AI & Rate-Limit (Optional)** | **Gemini Free + Groq Free + Upstash Free** | Free-tier AI fallback + per-workspace BYOK encrypted keys |

---

## 1. Supabase (50k MAU Auth + PostgreSQL + `pgvector` + RLS)

1. **Create a card-free Supabase project** at [supabase.com](https://supabase.com).
2. **Copy the IPv4 Session Pooler URI** (**Connect -> Connection String -> Session Pooler**, port `5432`) and rewrite the scheme for SQLAlchemy async:
   ```text
   postgresql+asyncpg://postgres.<project-ref>:<db-password>@aws-0-<region>.pooler.supabase.com:5432/postgres?ssl=require
   ```
   > **Why Session Pooler (port `5432`)?** Render Free outbound networking is IPv4-only (Supabase Direct DB is IPv6-only), and `asyncpg` uses prepared statements by default, which require Session Pooler mode (Transaction Pooler on port `6543` disables prepared statements unless `statement_cache_size=0`).
3. **Copy Supabase Auth credentials** (**Project Settings -> API**):
   - `SUPABASE_URL`: `https://<project-ref>.supabase.co`
   - `SUPABASE_JWT_SECRET`: Legacy HS256 JWT Secret (used by `verify_supabase_jwt` in `sre.core.security`).
   - Under **Authentication -> URL Configuration**, add `https://<your-site>.pages.dev/**` to **Redirect URLs**.
4. **Run Alembic migrations** (creates all 10 tables and executes `CREATE EXTENSION IF NOT EXISTS vector`):
   ```bash
   cd apps/api
   DATABASE_URL="postgresql+asyncpg://postgres.<project-ref>:<db-password>@aws-0-<region>.pooler.supabase.com:5432/postgres?ssl=require" \
     uv run alembic upgrade head
   ```
5. **Apply production Row-Level Security (RLS) policies** across all 10 tables in `public` (`users`, `workspaces`, `social_accounts`, `media_assets`, `post_media_assets`, `posts`, `post_variants`, `post_metrics`, `style_memory`, `trend_signals`):
   - Paste and execute [`apps/api/supabase/rls_policies.sql`](../../apps/api/supabase/rls_policies.sql) in the **Supabase SQL Editor** (or via `psql "$DIRECT_OR_POOLER_PSQL_URL" -f apps/api/supabase/rls_policies.sql`).
   - Open **Database -> Advisors (Security Advisor)** (or run `supabase db advisors`) and verify **zero** RLS disabled errors, **zero** `SECURITY DEFINER` warnings, and **zero** exposed token columns.

---

## 2. Backblaze B2 (10 GB Card-Free S3 Object Storage)

Backblaze B2 provides **10 GB free S3-compatible storage without requiring a credit card** (Cloudflare R2 remains a drop-in alternative if you already have a card on file).

1. **Create a Backblaze account** and open **B2 Cloud Storage -> Buckets -> Create a Bucket**:
   - **Bucket Name:** `sre-media-prod` (globally unique)
   - **Files in Bucket are:** `Public` (required so LinkedIn, Instagram, Facebook, and YouTube servers can pull media over HTTPS)
   - Note the bucket's **Endpoint** (`s3.<region>.backblazeb2.com`, e.g., `s3.us-east-005.backblazeb2.com`) and **Region** (`us-east-005`).
2. **Create a scoped Application Key** (**App Keys -> Add a New Application Key**):
   - Restrict access to bucket `sre-media-prod` with `Read and Write` permissions.
   - Save `keyID` (`R2_ACCESS_KEY_ID`) and `applicationKey` (`R2_SECRET_ACCESS_KEY`) immediately.
3. **Configure CORS for direct browser presigned `PUT` uploads** using AWS CLI (or B2 S3 API):
   ```json
   {
     "CORSRules": [
       {
         "AllowedOrigins": [
           "https://<your-site>.pages.dev",
           "http://localhost:3000"
         ],
         "AllowedMethods": ["GET", "PUT", "HEAD"],
         "AllowedHeaders": ["*"],
         "ExposeHeaders": ["ETag"],
         "MaxAgeSeconds": 3600
       }
     ]
   }
   ```
   ```bash
   AWS_ACCESS_KEY_ID="<b2-keyID>" \
   AWS_SECRET_ACCESS_KEY="<b2-applicationKey>" \
   aws s3api put-bucket-cors \
     --bucket sre-media-prod \
     --cors-configuration file://cors.json \
     --endpoint-url "https://s3.<region>.backblazeb2.com"
   ```
   > Backblaze rejects empty `AllowedOrigins` strings and limits `MaxAgeSeconds` to `0..86400`.
4. **Configure a 14-day Lifecycle Rule** in the B2 bucket UI on prefix `workspaces/` to automatically expire/delete old temporary uploads and stay comfortably within `10 GB`.
5. **Set Backend Storage Environment Variables** (used by `R2StorageClient` in `sre.adapters.storage.r2`):
   ```env
   STORAGE_BACKEND=s3
   S3_ENDPOINT_URL=https://s3.<region>.backblazeb2.com
   S3_REGION=<region>
   R2_ACCESS_KEY_ID=<b2-keyID>
   R2_SECRET_ACCESS_KEY=<b2-applicationKey>
   R2_BUCKET_NAME=sre-media-prod
   R2_PUBLIC_BASE_URL=https://sre-media-prod.s3.<region>.backblazeb2.com
   ALLOWED_MEDIA_HOSTS=sre-media-prod.s3.<region>.backblazeb2.com
   ```
   > `ALLOWED_MEDIA_HOSTS` **must** match the exact hostname in `R2_PUBLIC_BASE_URL` to pass the SSRF guard (`validate_media_url`).

---

## 3. Render Free Backend (`render.yaml` Blueprint)

Render's `plan: free` web service requires **no credit card** and automatically provisions `uv` whenever `uv.lock` is present at the repository root.

1. **Generate the 32-byte AES-256-GCM vault key locally:**
   ```bash
   python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```
2. **Import the Blueprint** in the Render Dashboard (**New + -> Blueprint**), pointing to your GitHub repository containing [`render.yaml`](../../render.yaml).
   - **Build Command:** `uv sync --frozen --no-dev`
   - **Start Command:** `(cd apps/api && uv run --no-sync alembic upgrade head) && uv run --no-sync uvicorn sre.main:app --app-dir apps/api/src --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/healthz`
3. **Populate `sync: false` environment variables** in Render:
   - **Core:** `DATABASE_URL`, `TOKEN_ENCRYPTION_KEY`, `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, `FRONTEND_URL`, `API_PUBLIC_BASE_URL`
   - **Storage:** `S3_ENDPOINT_URL`, `S3_REGION`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_BASE_URL`, `ALLOWED_MEDIA_HOSTS`
   - **Optional Cache / AI / OAuth / Billing:** `REDIS_URL` (Upstash Free), `GEMINI_API_KEY`, `GROQ_API_KEY`, `YOUTUBE_API_KEY`, `LINKEDIN_*`, `META_*`, `GOOGLE_*`, `LEMONSQUEEZY_WEBHOOK_SECRET`, `RAZORPAY_WEBHOOK_SECRET`
   - Note: `AUTH_SECRET_KEY` and `CRON_SECRET` are auto-generated by the Blueprint (`generateValue: true`); copy `CRON_SECRET` from Render's Environment tab for GitHub Actions in Step 5.
4. **Verify deployment health:**
   ```bash
   curl -fsS https://<your-render-service>.onrender.com/healthz
   curl -fsS https://<your-render-service>.onrender.com/readyz
   ```
   > **Free-tier cold starts:** Render Free spins down after 15 minutes of inactivity (~50s cold boot). The GitHub Actions cron below uses `--max-time 90` to ride out cold starts cleanly.

---

## 4. Cloudflare Pages Static Frontend (`apps/web/out`)

`apps/web/next.config.ts` exports a 100% static Next.js bundle (`output: "export"`) into `apps/web/out` — no credit card or Node runtime needed on Cloudflare Pages.

### Option A — Deploy via Wrangler CLI (Fastest)
```bash
cd apps/web
npm ci
NEXT_PUBLIC_API_BASE_URL="https://<your-render-service>.onrender.com" npm run build
npx wrangler login
npx wrangler pages deploy out --project-name social-reach-engine
```

### Option B — Git-Connected Auto Deploys
1. Open **Cloudflare Dashboard -> Workers & Pages -> Create -> Pages -> Connect to Git** (no credit card required).
2. Configure build settings:
   - **Root directory:** `apps/web`
   - **Build command:** `npm run build`
   - **Build output directory:** `out`
   - **Environment variable (Production & Preview):**
     - `NEXT_PUBLIC_API_BASE_URL=https://<your-render-service>.onrender.com`
3. After your `https://social-reach-engine.pages.dev` URL is live:
   - Set `FRONTEND_URL=https://social-reach-engine.pages.dev` on Render.
   - Register OAuth callback URLs (`https://social-reach-engine.pages.dev/integrations/social/<platform>`) in LinkedIn, Meta, and Google developer consoles.

---

## 5. GitHub Actions Cron (All 4 Maintenance Endpoints)

Because Render Free does not include paid Cron Jobs, **GitHub Actions** drives all four authenticated maintenance endpoints using `X-Cron-Secret`:

| Endpoint | Purpose | Recommended Cadence |
| :--- | :--- | :--- |
| `POST /v1/internal/cron/dispatch-scheduled` | Publishes due `SCHEDULED` & advances `PENDING_MEDIA` variants | Every 15 min |
| `POST /v1/internal/cron/sync-metrics` | Polls `T+6h`, `T+24h`, `T+72h`, `T+7d` platform insights | Every 15–60 min |
| `POST /v1/internal/cron/refresh-tokens?within_days=7` | Proactively rotates expiring OAuth access/refresh tokens | Daily (or every 15m; idempotent) |
| `POST /v1/internal/cron/cleanup-media?older_than_hours=24` | Prunes expired unattached `media_assets` to stay under 10 GB B2 | Daily (or every 15m; idempotent) |

### Setup Steps
1. Open your GitHub repository -> **Settings -> Secrets and variables -> Actions -> New repository secret**:
   - `SRE_API_URL`: `https://<your-render-service>.onrender.com`
   - `SRE_CRON_SECRET`: exact value of `CRON_SECRET` from Render
2. Ensure [`.github/workflows/cron.yml`](../../.github/workflows/cron.yml) invokes all four endpoints with a cold-start-tolerant timeout (`--max-time 90`):
   ```yaml
   name: Background Workers

   on:
     workflow_dispatch:
     schedule:
       - cron: "*/15 * * * *"

   jobs:
     trigger-workers:
       name: Dispatch Scheduled Posts & Maintenance
       runs-on: ubuntu-latest
       steps:
         - name: Call internal worker endpoints
           env:
             SRE_API_URL: ${{ secrets.SRE_API_URL }}
             SRE_CRON_SECRET: ${{ secrets.SRE_CRON_SECRET }}
           run: |
             if [ -z "$SRE_API_URL" ]; then
               echo "SRE_API_URL repository secret not set; skipping."
               exit 0
             fi
             base="${SRE_API_URL%/}"
             curl -fsS --max-time 90 -X POST "$base/v1/internal/cron/dispatch-scheduled" -H "X-Cron-Secret: $SRE_CRON_SECRET"
             curl -fsS --max-time 90 -X POST "$base/v1/internal/cron/sync-metrics" -H "X-Cron-Secret: $SRE_CRON_SECRET"
             curl -fsS --max-time 90 -X POST "$base/v1/internal/cron/refresh-tokens?within_days=7" -H "X-Cron-Secret: $SRE_CRON_SECRET"
             curl -fsS --max-time 90 -X POST "$base/v1/internal/cron/cleanup-media?older_than_hours=24" -H "X-Cron-Secret: $SRE_CRON_SECRET"
   ```
3. Trigger **Actions -> Background Workers -> Run workflow** once manually to verify HTTP `200` responses across all four jobs.

---

## 6. Subscription Billing Webhooks (LemonSqueezy & Razorpay)

Both billing webhooks verify raw-body **HMAC-SHA256** signatures fail-closed (`401` on missing/forged signatures, `503` if signing secret is unconfigured) and update `workspaces.plan_tier` (`free` / `pro` / `agency`) idempotently:

- **LemonSqueezy (Global Merchant of Record):**
  - Webhook URL: `https://<your-render-service>.onrender.com/v1/billing/webhooks/lemonsqueezy`
  - Header: `X-Signature`
  - Env var on Render: `LEMONSQUEEZY_WEBHOOK_SECRET`
  - Checkout metadata: pass `custom_data: { "workspace_id": "<uuid>", "plan_tier": "pro" | "agency" }`
- **Razorpay (India / UPI / Cards):**
  - Webhook URL: `https://<your-render-service>.onrender.com/v1/billing/webhooks/razorpay`
  - Header: `X-Razorpay-Signature`
  - Env var on Render: `RAZORPAY_WEBHOOK_SECRET`
  - Subscription metadata: pass `notes: { "workspace_id": "<uuid>", "plan_tier": "pro" | "agency" }`
