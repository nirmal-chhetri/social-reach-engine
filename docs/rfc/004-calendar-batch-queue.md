# RFC-004: Visual Schedule Calendar, Safe Rescheduling & Atomic Batch Queue

- **Status:** Accepted for Implementation
- **Date:** 2026-12-17
- **Target Cost:** \$0.00/month (zero new infrastructure, zero database migrations)

## 1. Overview & Motivation
Creators managing a multi-platform release schedule—especially batch-producing 5–7 short-form AI videos per week—need a visual Month/Week calendar in their local timezone, an atomic Batch Queue scheduler with slot previews, and safe reschedule/unschedule actions without risking duplicate publishes when background cron workers run.

## 2. Zero-Migration Schema Reuse
Reuses existing columns and composite indexes on `post_variants`:
- `scheduled_for` (`TIMESTAMPTZ`, UTC)
- `publish_status` (`PublishStatus` enum)
- `idempotency_key` (`UNIQUE` deterministic SHA-256 hash)
- `idx_post_variants_schedule (publish_status, scheduled_for)`
- `idx_post_variants_workspace_created (workspace_id, created_at)`

## 3. Variant State-Transition Matrix & Double-Post Safety
| Current Variant State | `schedule` / `reschedule` / `batch-schedule` | `unschedule` (Move to Draft) |
| :--- | :--- | :--- |
| `DRAFT` | Allowed → `SCHEDULED` (new UTC `scheduled_for` + deterministic `idempotency_key`) | `409 Conflict` (if no variants are `SCHEDULED`) |
| `SCHEDULED` | Allowed → `SCHEDULED` (updated `scheduled_for` + recomputed `idempotency_key`) | Allowed → `DRAFT`, `scheduled_for = NULL`, fresh `draft:{variant_id}:{rand}` key |
| `FAILED` | Allowed → `SCHEDULED` (clears stale error fields) | Skipped (`409` if no `SCHEDULED` variants exist) |
| `PENDING_MEDIA`, `READY_TO_PUBLISH`, `ARMING_FINALIZE` | **Rejected (`409 Conflict`)** — prevents racing an in-flight publish worker | **Rejected (`409 Conflict`)** |
| `PUBLISHED`, `ASSISTED_READY`, `UNKNOWN_OUTCOME` | Preserved untouched (`409 Conflict` if zero schedulable variants remain) | Preserved untouched (`409` if zero `SCHEDULED` variants exist) |

### Additional Invariants
1. **Past-Timestamp Rejection:** `reschedule` and `batch-schedule` require `scheduled_for >= now_utc - 60s` (60s clock-skew grace), otherwise `422 Unprocessable Content`.
2. **Exact Mode & Compatibility Gate:** Every enabled variant is re-checked against `assert_exact_mode_invariant` and zero compatibility errors before scheduling.
3. **All-or-Nothing Batch Atomicity:** `POST /v1/posts/batch-schedule` (1–50 unique `post_id`s) validates ownership, state guards, compatibility, and timestamps for **every** item before mutating any row.
4. **Timezone Contract:** Backend accepts and stores UTC ISO-8601 timestamps; frontend renders local calendar day cells (`YYYY-MM-DD` in browser timezone), displays an explicit timezone label, and converts selected local dates/times to UTC ISO-8601 on submission.

## 4. API & MCP Contracts
### REST Endpoints (`apps/api/src/sre/api/routes/posts.py`)
- `GET /v1/posts?limit=100&scheduled_from=<iso>&scheduled_to=<iso>` — optional UTC window filter so older drafts scheduled into future months stay visible.
- `PATCH /v1/posts/{post_id}/schedule` (`{ scheduled_for }`) → `PostReviewResponse`
- `DELETE /v1/posts/{post_id}/schedule` → `PostReviewResponse`
- `POST /v1/posts/batch-schedule` (`{ items: [{ post_id, scheduled_for }] }`) → `list[PostReviewResponse]`

### MCP Tools (`apps/api/src/sre/mcp/server.py`)
- `reschedule_post` (`publish` scope, requires `confirm_publish=True`)
- `unschedule_post` (`publish` scope)
- `batch_schedule_posts` (`publish` scope, requires `confirm_publish=True`)

## 5. Frontend Architecture (Static-Export Ready)
- `apps/web/src/lib/calendar.ts` — pure native `Date` + `Intl.DateTimeFormat` Month/Week grid builders, local day bucketing, and deterministic cadence generator (`daily`, `every_2_days`, `weekdays`, `mwf`, optional skip-occupied-days).
- `apps/web/src/components/ScheduleCalendarView.tsx` — Month/Week visual calendar with local timezone pill, platform filters, ready drafts tray, and keyboard-accessible Slot Inspector (Reschedule picker, quick `+1d / +3d / +1w`, inline 2-step Move to Draft, Open in Review, X Intent quick link, Retry).
- `apps/web/src/components/BatchScheduleModal.tsx` — Multi-select ready drafts with Up/Down ordering, cadence controls, live per-slot preview with per-row overrides, and atomic submit.
- `apps/web/src/components/QueueView.tsx` — Defaults to Calendar view with 1-click `Calendar | List` switcher and `Batch Schedule` action inside the existing Queue tab.
