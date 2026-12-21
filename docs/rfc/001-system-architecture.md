# RFC-001: System Architecture, Data Model, Contracts & Scientific Reach Pipeline

- **Status:** Proposed for Review (Stage 2)
- **Linked Docs:** [PR/FAQ-001](../prfaq/001-social-distribution-engine.md) | [PRD-001](../prd/001-mvp-v1.md) | [C4 Diagrams](../c4/architecture.md) | [ADRs 0001–0004](../adr/0001-nextjs-fastapi-monorepo.md)
- **Authors:** Engineering Lead
- **Last Updated:** 2026-12-14

---

## 1. Context & Scope

This RFC specifies the exact database schema, API contracts, `SocialPlatformAdapter` protocol, scientific reach-optimization pipeline, and security/reliability controls for **Social Reach Engine v1** (`$0/month` Phase 1 deployment, multi-tenant-ready for Phase 2).

### Goals
1. **Zero Data Drift & Strict Invariants:** Enforce `workspace_id` tenant isolation, unique `idempotency_key` publishing locks, encrypted OAuth tokens at rest, and byte-for-byte `Exact Mode` fidelity in code and DB constraints.
2. **Safe Multi-Platform Async Execution:** Model media container polling and non-idempotent finalization (e.g., LinkedIn lacking native idempotency keys) explicitly in a persistent state machine.
3. **Empirical Closed-Loop Learning:** Replace vague "make it viral" prompting with measurable structural features, `pgvector` style retrieval, and platform-normalized reach scoring.

### Non-Goals
- Paid unified aggregator integrations, multi-seat RBAC billing, or horizontal multi-region sharding (deferred to Phase 2).

---

## 2. Logical Architecture & Modules (`apps/api`)

Refer to [docs/c4/architecture.md](../c4/architecture.md) for C4 Levels 1–3 and the publish state machine.

```text
apps/api/
├── alembic/                    # Backward-compatible SQL migrations
├── src/sre/
│   ├── core/                   # Config (Pydantic Settings), logging, crypto, SSRF allowlist
│   ├── db/                     # Async SQLAlchemy 2.0 engine, models, repositories
│   ├── adapters/
│   │   ├── social/             # SocialPlatformAdapter ABC + LinkedIn, Meta, YouTube, X-Intent
│   │   ├── llm/                # DualLLMClient (Gemini Primary + Groq Fallback)
│   │   └── storage/            # R2StorageClient (S3v4 presigned PUT/GET)
│   ├── services/               # CompatibilityEngine, ReachOptimizer, StyleMemory, Metrics, Publisher
│   └── api/                    # Thin FastAPI routers (/v1/*, /healthz, /readyz)
└── tests/
    ├── unit/                   # 70-80% (pure rules, scoring, crypto, mode invariants)
    └── integration/            # 15-20% (FastAPI + DB + mocked platform HTTP transports)
```

---

## 3. PostgreSQL + `pgvector` Data Model

All primary keys use `UUID` (`gen_random_uuid()`). All tenant-owned tables store `workspace_id` with composite indexes on `(workspace_id, ...)`.

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TYPE user_mode AS ENUM ('EXACT', 'OPTIMIZE', 'GENERATE');
CREATE TYPE platform_kind AS ENUM ('linkedin', 'instagram', 'facebook', 'youtube', 'tiktok', 'x');
CREATE TYPE publish_status AS ENUM (
    'DRAFT', 'SCHEDULED', 'PENDING_MEDIA', 'READY_TO_PUBLISH',
    'ARMING_FINALIZE', 'PUBLISHED', 'ASSISTED_READY', 'UNKNOWN_OUTCOME', 'FAILED'
);

CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    auth_subject    TEXT UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE workspaces (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    owner_user_id   UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE social_accounts (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id            UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    platform                platform_kind NOT NULL,
    external_account_id     TEXT NOT NULL,
    display_name            TEXT NOT NULL,
    account_handle          TEXT,
    encrypted_access_token  BYTEA NOT NULL,      -- Versioned AES-256-GCM ciphertext (AAD = workspace_id:platform)
    encrypted_refresh_token BYTEA,
    token_expires_at        TIMESTAMPTZ,
    scopes                  TEXT[] NOT NULL DEFAULT '{}',
    status                  TEXT NOT NULL DEFAULT 'active', -- active | expiring | revoked
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, platform, external_account_id)
);

CREATE TABLE media_assets (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id     UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    r2_key           TEXT NOT NULL UNIQUE,
    mime_type        TEXT NOT NULL,
    byte_size        BIGINT NOT NULL CHECK (byte_size > 0),
    width            INT,
    height           INT,
    duration_sec     REAL,
    transcript_text  TEXT,
    subtitle_r2_key  TEXT,
    generated_alt    TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE posts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    mode            user_mode NOT NULL DEFAULT 'OPTIMIZE',
    raw_text        TEXT NOT NULL DEFAULT '',
    source_url      TEXT,
    made_with_ai    BOOLEAN NOT NULL DEFAULT FALSE,
    status          TEXT NOT NULL DEFAULT 'draft',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE post_media_assets (
    post_id         UUID NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    media_asset_id  UUID NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
    sort_order      INT NOT NULL DEFAULT 0 CHECK (sort_order >= 0),
    PRIMARY KEY (post_id, media_asset_id)
);

CREATE TABLE post_variants (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id      UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    post_id           UUID NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    social_account_id UUID REFERENCES social_accounts(id) ON DELETE SET NULL,
    platform          platform_kind NOT NULL,
    is_enabled        BOOLEAN NOT NULL DEFAULT TRUE,
    adapted_text      TEXT NOT NULL DEFAULT '',
    title             TEXT,
    seo_keywords      TEXT[] NOT NULL DEFAULT '{}',
    alt_text          TEXT,
    structure_tags    JSONB NOT NULL DEFAULT '{}'::jsonb,
    compatibility     JSONB NOT NULL DEFAULT '{"errors": [], "warnings": []}'::jsonb,
    scheduled_for     TIMESTAMPTZ,
    idempotency_key   TEXT NOT NULL UNIQUE,
    publish_status    publish_status NOT NULL DEFAULT 'DRAFT',
    pending_data      JSONB,                    -- Opaque media container / arm state
    external_post_id  TEXT,
    release_url       TEXT,
    error_code        TEXT,
    error_message     TEXT,
    retry_count       INT NOT NULL DEFAULT 0,
    published_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (post_id, platform)
);

CREATE INDEX idx_post_variants_schedule
    ON post_variants (publish_status, scheduled_for)
    WHERE publish_status IN ('SCHEDULED', 'PENDING_MEDIA', 'READY_TO_PUBLISH');

CREATE TABLE post_metrics (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id      UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    variant_id        UUID NOT NULL REFERENCES post_variants(id) ON DELETE CASCADE,
    platform          platform_kind NOT NULL,
    horizon_tag       TEXT NOT NULL CHECK (horizon_tag IN ('T+6h', 'T+24h', 'T+72h', 'T+7d')),
    captured_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    impressions       BIGINT NOT NULL DEFAULT 0,
    views             BIGINT NOT NULL DEFAULT 0,
    watch_time_avg_s  REAL,
    likes             BIGINT NOT NULL DEFAULT 0,
    comments          BIGINT NOT NULL DEFAULT 0,
    shares_sends      BIGINT NOT NULL DEFAULT 0,
    saves             BIGINT NOT NULL DEFAULT 0,
    normalized_score  REAL NOT NULL DEFAULT 0.0,
    UNIQUE (variant_id, horizon_tag)
);

CREATE INDEX idx_post_metrics_baseline
    ON post_metrics (workspace_id, platform, captured_at DESC);

CREATE TABLE style_memory (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id      UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    platform          platform_kind NOT NULL,
    source_post_text  TEXT NOT NULL,
    structure_tags    JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding         vector(768) NOT NULL,
    performance_score REAL NOT NULL DEFAULT 0.0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_style_memory_embedding
    ON style_memory USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE TABLE trend_signals (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    topic_cluster TEXT NOT NULL,
    platform      platform_kind NOT NULL,
    source        TEXT NOT NULL,                -- 'youtube_most_popular' | 'reddit_rss' | 'google_trends'
    title_or_hook TEXT NOT NULL,
    hook_pattern  TEXT,
    outlier_score REAL NOT NULL DEFAULT 1.0,
    captured_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

---

## 4. Platform Constraints & `SocialPlatformAdapter` Contract

### 4.1 Verified Platform Rule Matrix (Encoded in `CompatibilityEngine`)

| Platform | Max Text Length | Media Rules | Phase 1 Publish Behavior | Reference Notes |
| :--- | :--- | :--- | :--- | :--- |
| **LinkedIn** | `3000` chars | Video: max `1` item; Image carousel: `>= 2` images (PDF compile); Comment: text-only | Direct OAuth (`w_member_social`), public | Lacks native idempotency key $\rightarrow$ requires `ARMING_FINALIZE` guard |
| **Instagram** | `2200` chars | `>= 1` media required (text-only rejected); Carousel max `20`; `alt_text <= 1000` chars | Meta Graph `v25.0` Dev Mode, public for Admin/Tester | Async container upload + status polling before publish; requires public HTTPS R2 URL |
| **Facebook Page** | `63206` chars | Text, photos, or video; video accepts optional title | Meta Graph `v25.0` Dev Mode, public for Admin/Tester | Supports `made_with_ai` disclosure flag (`v27.0`+) |
| **YouTube** | `5000` chars desc | Exactly `1` video (`mp4`); tags total `<= 500` chars; title required (`<= 100`) | Private drafts must request both `privacyStatus=private` and `notifySubscribers=false` when starting a resumable upload. | Surfaces clear UI badge *"Private Draft — 1-tap publish in YT Studio"* + uploads `.srt` |
| **X (Twitter)** | `280` chars | Optional media; **URL costs ~\$0.20 via paid API** | `$0` `ASSISTED_READY` Web Intent | Warns if URL is in body; offers 1-click intent + optional link-in-reply split |

### 4.2 Python Adapter Interface (`SocialPlatformAdapter`)

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

@dataclass(frozen=True)
class CompatibilityIssue:
    severity: Literal["error", "warning"]
    code: str
    message: str
    suggested_action: str | None = None

@dataclass(frozen=True)
class PublishStepResult:
    state: Literal["PENDING_MEDIA", "READY_TO_PUBLISH", "ARMING_FINALIZE", "PUBLISHED", "ASSISTED_READY", "UNKNOWN_OUTCOME", "FAILED"]
    pending_data: dict[str, object] | None = None
    external_post_id: str | None = None
    release_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None

class SocialPlatformAdapter(ABC):
    platform: str
    max_text_length: int

    @abstractmethod
    def validate_compatibility(self, variant: "VariantPayload", media: list["MediaAssetPayload"]) -> list[CompatibilityIssue]:
        """Pure deterministic rule check; zero network calls."""

    @abstractmethod
    async def initiate_publish(self, variant: "VariantPayload", media: list["MediaAssetPayload"], access_token: str) -> PublishStepResult:
        """Starts upload/container creation or returns ASSISTED_READY."""

    @abstractmethod
    async def check_status(self, pending_data: dict[str, object], access_token: str) -> PublishStepResult:
        """Polls media container status or checks armed attempt witness."""

    @abstractmethod
    async def finalize_publish(self, pending_data: dict[str, object], access_token: str) -> PublishStepResult:
        """Executes final publish mutation cleanly once media is ready."""

    @abstractmethod
    async def fetch_metrics(self, external_post_id: str, access_token: str) -> "RawPlatformMetrics | None":
        """Pulls impressions, views, watch time, likes, comments, shares, saves."""

    @abstractmethod
    async def refresh_token(self, refresh_token: str) -> "OAuthTokenBundle":
        """Rotates access/refresh token pair cleanly."""
```

**Idempotent State-Machine Guarantee:**
1. Worker acquires lock on `post_variants.idempotency_key`. If `publish_status` is already `PUBLISHED` or `UNKNOWN_OUTCOME`, worker **exits without mutating**.
2. For providers lacking server-side idempotency keys (LinkedIn), `finalize_publish` first transitions DB row to `ARMING_FINALIZE` (`attempting=True` persisted *before* outbound HTTP `POST`), then makes the single publish call. If an HTTP timeout/connection drop leaves the result ambiguous, status becomes `UNKNOWN_OUTCOME` and surfaces a manual *"Verify if live"* check to the operator rather than double-posting.

---

## 5. OpenAPI v1 Endpoint Contracts (`apps/api/v1`)

- `GET /healthz` $\rightarrow$ `200 {"status": "ok"}` (process alive).
- `GET /readyz` $\rightarrow$ `200 {"status": "ready", "checks": {"db": "ok", "redis": "ok", "r2": "ok"}}` (`503` if any dependency fails).
- `POST /v1/media/presign` $\rightarrow$ Body: `{filename, mime_type, byte_size}` $\rightarrow$ Returns `{asset_id, r2_key, upload_url, expires_in_sec}`. Rejects unsupported MIME types or oversized payloads before issuing URL.
- `POST /v1/media/{asset_id}/complete` $\rightarrow$ Triggers `HeadObject` verification in R2 + optional Groq Whisper `.srt` transcription / Vision `alt_text` extraction.
- `POST /v1/posts/prepare` $\rightarrow$ Body: `{mode, raw_text, source_url?, media_asset_ids[], target_platforms[], made_with_ai}` $\rightarrow$ Runs `CompatibilityEngine` + Mode Router (`EXACT` skips AI strictly; `OPTIMIZE` runs 4-stage pipeline; `GENERATE` creates draft), persists `posts` + `post_variants`, returns unified Pre-Flight Review Card DTO.
- `PATCH /v1/posts/{post_id}/variants/{platform}` $\rightarrow$ Saves user overrides (`adapted_text`, `title`, `seo_keywords`, `alt_text`, `is_enabled`) and re-runs deterministic `CompatibilityEngine`.
- `POST /v1/posts/{post_id}/publish` $\rightarrow$ Body: `{scheduled_for?: ISO8601}` $\rightarrow$ Validates zero `severity == "error"` on enabled variants, assigns deterministic `idempotency_key = sha256(variant_id + scheduled_epoch)`, transitions variants to `SCHEDULED` (or `ASSISTED_READY` for X), and emits durable Inngest/Trigger.dev events.
- `GET /v1/oauth/{platform}/start` & `GET /v1/oauth/{platform}/callback` $\rightarrow$ PKCE + Redis-backed CSRF `state` verification + encrypted token persistence.
- `GET /v1/analytics/overview?window=30d` $\rightarrow$ Returns per-platform normalized reach scores, high-signal breakdown (`shares_sends`, `saves`, `comments`), and empirical `structure_tags` correlation leaderboard.

---

## 6. Scientific Reach Optimization & Closed-Loop Math

### 6.1 `Exact Mode` Strict Invariant
When `post.mode == "EXACT"`:
- LLM generation/rewriting endpoints are **never invoked** on copy.
- `variant.adapted_text == post.raw_text` is enforced by service assertion and covered by unit/integration tests.
- Only `CompatibilityEngine` rules (character budget check, missing media for IG/YT, X link-fee notice) execute.

### 6.2 `Optimize Mode` 4-Stage Pipeline
1. **Structural Feature Extraction (Deterministic + Classifier):**
   Extracts `structure_tags = {hook_type: "question" | "contrarian" | "stat" | "story" | "how_to", length_bucket: "short" | "medium" | "long", format: "text" | "image" | "carousel" | "short_video" | "long_video", has_link: bool, posting_hour_utc: int}`.
2. **RAG Style Retrieval (`pgvector`):**
   Embeds `raw_text` (or audio transcript) with Gemini `text-embedding-004` (`768` dims) and queries top `k=4` historical winners from `style_memory` scoped to `(workspace_id, platform)` ranked by `0.7 * cosine_similarity + 0.3 * normalized_score_clipped`.
3. **Trend Grounding:**
   Pulls top fresh signals from `trend_signals` (YouTube `videos.list(chart="mostPopular")` at 1 quota unit/call + curated Reddit JSON / Google Trends RSS) matching topic cluster.
4. **Structured Adaptation (Pydantic Schema Output) + Accessibility Packaging:**
   - **Video/Audio:** Groq `whisper-large-v3-turbo` generates `.srt` + clean transcript used for accurate spoken keywords.
   - **Images:** Vision pass generates concise descriptive `alt_text` ($\le 200$ chars default, max $1000$).
   - **Copy:** Gemini Flash (Groq Llama fallback on `429`) outputs per-platform hook + woven semantic phrases (no hashtag spam) matching strict Pydantic constraints (`<= max_text_length`).

### 6.3 Platform-Normalized Reach Score (`Post-Mortem Engine`)
Raw vanity metrics (e.g., 5,000 Shorts views vs. 400 LinkedIn impressions) cannot be compared linearly. At each snapshot horizon ($h \in \{6\text{h}, 24\text{h}, 72\text{h}, 7\text{d}\}$):

1. **Weighted Engagement ($E_w$):** Prioritizes algorithmic distribution signals (shares/DMs, saves, comments) over passive likes:
   $$E_w = 1.0 \cdot \text{likes} + 3.0 \cdot \text{comments} + 4.5 \cdot \text{saves} + 5.0 \cdot \text{shares\_sends}$$
   *(For video posts where `watch_time_avg_s` is reported, apply a bounded retention multiplier $m_r = \text{clip}(1 + \frac{\text{watch\_time\_avg\_s}}{30}, 1.0, 2.0)$ to $E_w$.)*
2. **Exposure Denominator ($V$):** $V = \max(\text{impressions}, \text{views}, 1)$.
3. **Engagement Density ($D$):** $D = \frac{E_w}{\sqrt{V}}$ (square-root dampening prevents extreme spikes on tiny $V < 20$ samples while rewarding high share/save conversion).
4. **Cross-Platform Baseline Ratio ($\text{normalized\_score}$):** Divide $D$ by the workspace's rolling 30-day median $D_{\text{median}}(p)$ on that platform $p$ (defaulting to a cold-start prior $D_0(p)$ when $< 5$ posts exist):
   $$\text{normalized\_score} = \text{clip}\left(\frac{D}{\max(D_{\text{baseline}}(p), 0.1)}, 0.0, 5.0\right)$$

**Why this works scientifically:** A score of `1.0` always means *"performed at your baseline for that network"*, while `>= 2.0` reliably flags true **outlier structures** regardless of whether the post ran on LinkedIn, Instagram, or YouTube. When a post hits `normalized_score >= 1.5` at `T+72h`, its text + `structure_tags` + embedding are promoted into `style_memory`.

---

## 7. Cross-Cutting Concerns

### 7.1 Security & Privacy
- **Token Vault Encryption:** Versioned **AES-256-GCM** (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) with random 96-bit nonces and Associated Authenticated Data (`AAD = f"{workspace_id}:{platform}"`) keyed by `TOKEN_ENCRYPTION_KEY` (base64 32-byte key). Prefixing ciphertext with a 1-byte/string key version (`v1:<nonce+tag+ct>`) supports zero-downtime key rotation (`TOKEN_ENCRYPTION_LEGACY_KEYS`) and prevents cross-tenant token swapping.
- **SSRF Protection:** Backend R2 reads and platform media fetchers validate URLs against `ALLOWED_MEDIA_HOST` (strictly our R2 public CDN/bucket host, HTTPS only, private IP ranges blocked).
- **OAuth Hardening:** PKCE (`S256`) + cryptographic `state` stored in Upstash Redis with `10 min` TTL.
- **Log Redaction:** Structured JSON logger strips `Authorization`, `access_token`, `refresh_token`, and signed query strings.

### 7.2 Reliability & Budget Protection
- **Timeouts:** All outbound HTTP calls via `httpx.AsyncClient` enforce `connect=5.0s, read=15.0s` (or dedicated streaming timeout for R2/YouTube resumable upload chunks).
- **Rate Limits & Quotas:** Daily token-bucket guards in Upstash Redis cap YouTube `search`/upload calls inside `10,000 units/day`, Groq Whisper inside `100 req/day` and `2 hrs audio/day`, and Meta posts inside `100/24h`.
- **Token Refresh Daemon:** Daily Inngest/Trigger.dev cron queries `social_accounts` where `token_expires_at < now() + interval '7 days'` and rotates tokens preemptively.

---

## 8. Alternatives Considered & Trade-Offs

| Decision Area | Chosen Approach | Rejected Alternative | Reason for Rejection |
| :--- | :--- | :--- | :--- |
| **Media Upload Path** | Browser direct-to-R2 presigned `PUT` | Proxy upload through FastAPI | Free backend RAM (512 MB on Render Free) crashes on large 1080p video uploads. |
| **Workflow Engine** | External Inngest / Trigger.dev | In-process APScheduler / Celery | Free web instances sleep or restart; in-memory timers miss `T+6h..7d` jobs and scheduled posts. |
| **Analytics Comparison** | Baseline-normalized engagement density | Raw views or simple likes | Skewed by platform scale differences (YouTube impressions vs LinkedIn feed) and ignores saves/sends. |
| **LinkedIn Publishing** | Explicit `ARMING_FINALIZE` guard | Blind retry on HTTP timeout | LinkedIn `/rest/posts` lacks idempotency keys; blind retries cause duplicate posts. |
