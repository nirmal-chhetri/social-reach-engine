# Deployment & Zero-Cost Phase 1 Operations Runbook

This runbook deploys **Social Reach Engine** at **\$0.00/month** across free-tier infrastructure without violating commercial Terms of Service ([ADR-0002](../adr/0002-neon-r2-inngest-zero-cost-stack.md)).

---

## 1. Database & Vector Store (Neon PostgreSQL + `pgvector`)
1. Create a free Neon project (`1 GB` storage, `100 CU-hours/mo`).
2. Copy the pooled connection string using the `postgresql+asyncpg://` scheme (`ssl=require`).
3. Run Alembic migrations from `apps/api`:
   ```bash
   cd apps/api
   DATABASE_URL="postgresql+asyncpg://..." uv run alembic upgrade head
   ```

## 2. Object Storage (Cloudflare R2 — \$0 Egress)
1. Create bucket `sre-media-prod` (`10 GB/mo` free, `1M` writes, `10M` reads).
2. Configure **CORS** on the bucket to allow direct browser `PUT` uploads from your Cloudflare Pages origin (`https://<your-site>.pages.dev`).
3. Attach a public read custom domain (`https://media.<yourdomain>`) and set `ALLOWED_MEDIA_HOSTS=media.<yourdomain>` + `R2_PUBLIC_BASE_URL=https://media.<yourdomain>`.
4. **14-Day Draft Cleanup Policy:** Add an R2 Object Lifecycle Rule on prefix `workspaces/` to automatically abort incomplete multipart uploads after `1` day and expire unreferenced temporary uploads if needed to stay safely inside `10 GB`.

## 3. Upstash Redis & Daily Cron
1. Provision a free Upstash Redis database (`500k` commands/mo) and set `REDIS_URL=rediss://...`.
2. Generate secrets cleanly:
   - `TOKEN_ENCRYPTION_KEY`: 32-byte urlsafe base64 key.
   - `CRON_SECRET`: random 32-byte URL-safe token.
3. Schedule a daily HTTP `POST` (`02:00 UTC`) via Inngest, Trigger.dev, or GitHub Actions to:
   `https://<api-host>/v1/internal/cron/refresh-tokens?within_days=7` with header `X-Cron-Secret: <CRON_SECRET>`.

## 4. Backend (`apps/api`) & Frontend (`apps/web`)
- **Backend:** Deploy FastAPI (`uvicorn sre.main:app --app-dir apps/api/src --host 0.0.0.0 --port 8000`) on Oracle Cloud Always Free ARM (`VM.Standard.A1.Flex`, 2 OCPU / 12 GB RAM) or Render Free fallback.
- **Frontend (Cloudflare Pages):**
  1. Build static bundle:
     ```bash
     cd apps/web
     NEXT_PUBLIC_API_BASE_URL="https://<api-host>" npm run build
     ```
  2. Deploy `apps/web/out` to **Cloudflare Pages** (`npx wrangler pages deploy apps/web/out --project-name social-reach-engine`).
