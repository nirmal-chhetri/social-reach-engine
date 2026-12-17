# RFC-003: Multi-Tenant MCP Server & Scoped Workspace API Keys

- **Status:** Accepted for Implementation
- **Date:** 2026-12-16
- **Branch:** `feat/mcp-server-foundation`
- **Target Cost:** \$0.00/month (mounted inside existing FastAPI service on Render Free + Supabase Free)

## 1. Overview & Motivation
Social Reach Engine exposes a production-hardened **Model Context Protocol (MCP)** server so external AI agents (Antigravity, Claude Desktop, Cursor, n8n, custom AI-video generation pipelines) can inspect connected accounts, upload media, draft/optimize posts, review compatibility rules, pull closed-loop analytics/trends, and (when explicitly authorized) schedule or publish content—while preserving strict creator control (`EXACT` mode byte-for-byte invariant, Pre-Flight drafts by default, and `made_with_ai` disclosures).

## 2. Transport Architecture & Deployment Resilience
- **Primary Transport (Remote / Hosted):** **Stateless Streamable HTTP** (`stateless_http=True`, `json_response=True`) mounted inside `create_app()` (`apps/api/src/sre/main.py`) at `/mcp`.
  - Stateless HTTP guarantees zero broken sessions across Render Free idle spin-downs, restarts, and future rolling code updates.
  - FastAPI's `lifespan` wraps `mcp.session_manager.run()` so mounted ASGI task groups initialize and shut down deterministically without crashes.
- **Secondary Transport (Local Desktop / CLI):** Thin `stdio` entrypoint (`apps/api/src/sre/mcp/cli.py`, invoked via `uv run python -m sre.mcp.cli`) authenticating from the `SRE_MCP_API_KEY` environment variable and reusing the exact same service-backed MCP handlers.

## 3. Authentication, Scopes & Data Model
### `workspace_api_keys` Table (Migration `0003_workspace_api_keys`)
| Column | Type | Notes |
| :--- | :--- | :--- |
| `id` | `UUID` PK | Key identifier |
| `workspace_id` | `UUID` FK → `workspaces.id` (`ON DELETE CASCADE`) | Indexed tenant boundary |
| `name` | `Text` | Human label (e.g., `"AI Video Pipeline"`) |
| `key_prefix` | `Text` | Non-secret prefix (first 12 chars of token) for display/audit |
| `key_hash` | `Text` (`UNIQUE`) | HMAC-SHA256 hex digest keyed with server secret; raw token never stored |
| `scopes` | `StringArray` | Subset of `{"read", "draft", "publish"}`; defaults to `["read", "draft"]` |
| `last_used_at` | `TIMESTAMPTZ` (nullable) | Updated best-effort on authenticated use |
| `expires_at` | `TIMESTAMPTZ` (nullable) | Optional UTC expiry timestamp |
| `revoked_at` | `TIMESTAMPTZ` (nullable) | Soft revocation; immediately rejects further auth |
| `created_at` | `TIMESTAMPTZ` | Creation timestamp |

- **Token Format:** `sre_mcp_<32-byte urlsafe random>` returned **once** on creation (`POST /v1/workspaces/api-keys`).
- **REST Management Routes (`apps/api/src/sre/api/routes/api_keys.py`):** Protected by `get_current_workspace_id`:
  - `GET /v1/workspaces/api-keys` — list key metadata (never returns raw tokens or `key_hash`).
  - `POST /v1/workspaces/api-keys` — mint scoped key (default `["read", "draft"]`).
  - `DELETE /v1/workspaces/api-keys/{key_id}` — immediately revoke key (`revoked_at = now`).
- **Supabase RLS (`apps/api/supabase/rls_policies.sql`):**
  - RLS enabled on `public.workspace_api_keys` with supporting B-tree index on `workspace_id`.
  - Zero `anon` privileges.
  - `authenticated` granted column-scoped `SELECT` excluding `key_hash`, plus owner-gated `UPDATE (revoked_at)` / `DELETE` (minting happens exclusively through FastAPI `service_role` / DB owner so hash derivation stays server-side).

## 4. Defense-in-Depth Security Threat Model
1. **Confused-Deputy & Cross-Tenant Isolation:** ASGI Bearer middleware resolves the hashed token via constant-time `hmac.compare_digest` and binds `(workspace_id, scopes, api_key_id)` into request-scoped `ContextVar`s. MCP tools NEVER accept `workspace_id` or credentials as parameters.
2. **DNS Rebinding & Untrusted Origins:** ASGI middleware validates `Origin` (when present) and `Host` against an allowlist built from `Settings.frontend_url`, `Settings.api_public_base_url`, and (non-production only) loopback hosts (`localhost`, `127.0.0.1`, `[::1]`). Untrusted `Origin` returns `403`.
3. **Rate Limiting & Quota Protection:** Every MCP HTTP request enforces a per-workspace `QuotaGuard` rate limit (Redis-backed with in-memory fallback), and `prepare_post_draft` enforces `WorkspaceByokService.check_and_consume_prepare_quota` so runaway agent loops cannot exhaust free-tier Gemini/Groq/Supabase quotas.
4. **Secret Hygiene:** `sre_mcp_*` tokens are added to `sre.core.logging` redaction patterns. Tool responses sanitize exceptions into structured error payloads and never leak OAuth tokens, BYOK keys, `key_hash`, or SQL tracebacks.
5. **Creator Control & Safe Publishing:**
   - Server-side scope enforcement gates every tool (`read`, `draft`, `publish`), never trusting MCP `ToolAnnotations` as a security boundary.
   - `mode="EXACT"` strictly enforces `adapted_text == raw_text` byte-for-byte via `PostService` + `assert_exact_mode_invariant`.
   - `publish_or_schedule_post` requires BOTH the `publish` scope AND explicit `confirm_publish=True`, delegating to `PublishOrchestrator` with idempotency keys.

## 5. MCP Tool & Resource Contracts (`apps/api/src/sre/mcp/`)
### Tools
| Tool | Scope | Annotations | Service Delegation |
| :--- | :--- | :--- | :--- |
| `list_connected_accounts` | `read` | read-only, idempotent | `SocialAccount` workspace query (metadata only) |
| `prepare_post_draft` | `draft` | non-destructive | `PostService.prepare_post` + BYOK/quota check |
| `update_post_variant` | `draft` | idempotent | `PostService.update_variant_by_id` |
| `list_posts` | `read` | read-only, idempotent | `PostService.list_posts` |
| `get_post` | `read` | read-only, idempotent | `PostService.get_post` |
| `publish_or_schedule_post` | `publish` | destructive, open-world | `PublishOrchestrator.publish_or_schedule` (requires `confirm_publish=True`) |
| `presign_media_upload` | `draft` | non-destructive | `MediaService.presign_upload` |
| `get_analytics_overview` | `read` | read-only, idempotent | `AnalyticsService.get_overview` |
| `list_trends` | `read` | read-only, idempotent | `TrendService.list_recent` |

### Resources (`read` scope)
- `sre://workspace/accounts`
- `sre://workspace/analytics/overview`
- `sre://workspace/trends`

## 6. Post-Deployment Upgrade Compatibility
- Migrations are strictly additive and reversible (`alembic upgrade head` / `downgrade -1`), automatically applied by `render.yaml` before Uvicorn boots.
- Zero local-only assumptions in production paths (`STORAGE_BACKEND=local` remains forbidden when `app_env == "production"`, `allowed_hosts`/`allowed_origins` derive dynamically from settings).
