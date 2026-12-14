# ADR-0002: Zero-Cost Phase 1 Infrastructure (Cloudflare Pages + Neon pgvector + R2 + Inngest/Upstash)

- **Status:** Accepted
- **Date:** 2026-12-14
- **Owners:** Engineering Lead

## Context
Phase 1 validates live reach and workflow ergonomics on the founder's personal accounts over 30 days at **\$0.00/month**, while keeping a commercial-friendly path if Month-1 metrics succeed. Free-tier hosting traps often break apps mid-experiment:
- **Vercel Hobby** prohibits commercial/monetized projects in its Terms of Service.
- **Render Free Postgres** permanently deletes databases after 30 days.
- **Supabase Free** pauses inactive projects after 7 days.
- Meta's Instagram Graph API requires **public HTTPS media URLs** to ingest videos and images, and routing large video uploads through free-tier backend RAM causes OOM crashes.

## Decision
Select the following verified \$0/month infrastructure stack:
1. **Frontend:** **Cloudflare Pages** (commercial use permitted on Free Tier, unlimited sites, 100k Workers req/day).
2. **Backend Compute:** **Oracle Cloud Always Free ARM** (`VM.Standard.A1.Flex`, up to 2 OCPU / 12 GB RAM) primary, or **Render Free** web service fallback if ARM capacity is unavailable in region.
3. **Database + Vector Store:** **Neon Postgres + `pgvector`** (1 GB storage, 100 CU-hours/month, serverless auto-suspend without 7-day deletion/manual unpause traps).
4. **Media Object Storage:** **Cloudflare R2** (10 GB/month storage, 1M writes, 10M reads, **\$0 egress fees**) paired with direct browser-to-R2 presigned `PUT` URLs.
5. **Durable Scheduler & Cache:** **Upstash Redis** (500k commands/month, 250 MB) for ephemeral locks/rate-limits + **Inngest** (50k runs/month) or **Trigger.dev** (\$5 free credits) for durable retries and delayed `T+6h/24h/72h/7d` jobs.
6. **AI & Transcription:** **Google Gemini Free Tier** (primary LLM + text embeddings) + **Groq Free Tier** (`whisper-large-v3-turbo` for `.srt` subtitles, 100 req/day and 2 hrs audio/day, plus LLM fallback).

## Consequences
- **Positive:**
  - Strict \$0/month burn during Month-1 validation with zero commercial ToS violations on frontend hosting.
  - Presigned direct-to-R2 uploads eliminate video RAM pressure on the backend.
  - Durable external scheduler guarantees delayed `T+24h/7d` analytics and scheduled posts survive free-tier API cold starts or restarts.
  - Zero egress fees on R2 protect against Meta/YouTube media-pull bandwidth charges.
- **Negative / Trade-offs:**
  - Neon serverless cold-starts (~0.5–1.5s after idle) require explicit connection-pool settings (`pool_pre_ping=True`, sensible connect timeouts).
  - Requires keeping R2 media objects clean (lifecycle TTL on orphaned drafts) to stay well within 10 GB.
