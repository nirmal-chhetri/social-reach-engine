# C4 Architecture Diagrams — Social Reach Engine

This document models the **Social Reach Engine** across C4 Levels 1–3 plus the asynchronous publish state machine, aligned with [RFC-001](../rfc/001-system-architecture.md) and [PRD-001](../prd/001-mvp-v1.md).

---

## 1. C4 Level 1 — System Context

Shows the user, our system boundary, and external platform/AI/storage dependencies.

```mermaid
flowchart LR
    Creator["Creator / Operator<br/>(Browser UI)"]

    SRE["Social Reach Engine<br/>(Distribution, Reach Optimization & Analytics)"]

    subgraph SocialPlatforms["External Social Networks"]
        LI["LinkedIn API<br/>(Personal w_member_social)"]
        META["Meta Graph API<br/>(Instagram & Facebook Pages)"]
        YT["YouTube Data API v3<br/>(Videos, Shorts, Trends)"]
        TT["TikTok Open API<br/>(Draft Upload Inbox)"]
        XINT["X Web Intent<br/>(Assisted Zero-Cost Publish)"]
    end

    subgraph CloudServices["AI, Transcription & Storage"]
        R2["Cloudflare R2<br/>(Presigned Media + .srt Store)"]
        GEMINI["Google Gemini API<br/>(Free Tier LLM + Embeddings)"]
        GROQ["Groq API<br/>(Whisper Large-v3-Turbo + LLM Fallback)"]
    end

    Creator -->|"Drops asset, picks mode, reviews & schedules"| SRE
    Creator -.->|"1-click Assisted Publish (Phase 1)"| XINT
    Creator -->|"Direct browser upload via presigned PUT"| R2

    SRE -->|"OAuth, publish & insights"| LI
    SRE -->|"Container upload, publish & insights"| META
    SRE -->|"Resumable upload, captions & trends"| YT
    SRE -->|"Draft upload"| TT
    SRE -->|"Presigned URLs & media metadata"| R2
    SRE -->|"Hook/SEO adaptation & embeddings"| GEMINI
    SRE -->|"Audio-to-.srt & LLM fallback"| GROQ
```

---

## 2. C4 Level 2 — Container Architecture

Shows the runtime deployable containers sized for **\$0/month Phase 1** while preserving clean horizontal scaling for Phase 2.

```mermaid
flowchart TB
    Browser["Web App Container<br/>Next.js (App Router) + Tailwind + shadcn/ui<br/>Hosted on Cloudflare Pages ($0, commercial OK)"]

    API["Backend API Container<br/>Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0<br/>Hosted on Oracle Always Free ARM or Render Free"]

    Worker["Durable Job Orchestrator<br/>Inngest / Trigger.dev<br/>(Publish State Machine, Retries, Token Refresh, Metrics Sync)"]

    DB[("Primary Database & Vector Store<br/>Neon PostgreSQL + pgvector<br/>(Workspaces, Vault, Posts, Variants, Metrics, Style Memory)")]

    Redis[("Ephemeral Cache & Rate Limiter<br/>Upstash Redis<br/>(OAuth State, Locks, Trend Cache, 429 Windows)")]

    R2[("Object Storage<br/>Cloudflare R2 ($0 Egress)<br/>(Raw Media, .srt Subtitles, Thumbnails)")]

    Browser -->|"HTTPS JSON (JWT / Session)"| API
    Browser -->|"Presigned PUT (Direct Upload)"| R2
    API -->|"Async SQL / pgvector"| DB
    API -->|"Rate Limits & OAuth Nonce"| Redis
    API -->|"Presigned URLs & HeadObject"| R2
    API -->|"Emit Publish / Transcribe / Sync Events"| Worker
    Worker -->|"Invoke Internal Webhook / Service"| API
    Worker -->|"State & Idempotency Checks"| DB
```

---

## 3. C4 Level 3 — Backend Component Diagram (`apps/api`)

Shows the clean modular monolith boundaries inside `apps/api/src/`.

```mermaid
flowchart LR
    Routes["API Routes Layer<br/>(auth, media, posts, variants, analytics)"]
    Deps["Dependencies & Auth Guard<br/>(workspace_id scoping, request_id correlation)"]

    subgraph DomainServices["Domain Services (services/)"]
        Compat["CompatibilityEngine<br/>(Platform rules, media specs, mode checks)"]
        Opt["ReachOptimizer<br/>(Mode Router: EXACT | OPTIMIZE | GENERATE)"]
        Voice["StyleMemoryService<br/>(pgvector top-k winner retrieval)"]
        Trend["TrendCollector<br/>(YouTube mostPopular + Reddit/RSS)"]
        MediaSvc["MediaPipelineService<br/>(R2 presign, Whisper .srt, Vision alt_text)"]
        PubOrch["PublishOrchestrator<br/>(Idempotency, arm/confirm state machine)"]
        MetricsSvc["MetricsCollector<br/>(T+6h/24h/72h/7d sync & Reach Score)"]
        Vault["EncryptedTokenVault<br/>(AES-256-GCM / Fernet + auto-refresh)"]
    end

    subgraph Adapters["Infrastructure Adapters (adapters/)"]
        SocialRegistry["SocialAdapterRegistry<br/>(SocialPlatformAdapter ABC)"]
        LLMClient["DualLLMClient<br/>(Gemini Primary + Groq Fallback)"]
        R2Client["R2StorageClient<br/>(boto3 S3v4 + SSRF allowlist)"]
    end

    Routes --> Deps --> DomainServices
    Opt --> Compat
    Opt --> Voice
    Opt --> Trend
    Opt --> LLMClient
    MediaSvc --> R2Client
    MediaSvc --> LLMClient
    PubOrch --> Vault
    PubOrch --> SocialRegistry
    MetricsSvc --> Vault
    MetricsSvc --> SocialRegistry
```

---

## 4. Publish Variant State Machine (Two-Phase Safe Execution)

Designed from production lessons (Meta container polling, LinkedIn lacking native idempotency keys, and worker retries):

```mermaid
stateDiagram-v2
    [*] --> DRAFT: Created on Review Card
    DRAFT --> SCHEDULED: User clicks Publish Now or Schedule
    SCHEDULED --> PENDING_MEDIA: Worker acquires idempotency lock
    PENDING_MEDIA --> PENDING_MEDIA: Platform container processing (bounded poll)
    PENDING_MEDIA --> READY_TO_PUBLISH: Media container finished
    READY_TO_PUBLISH --> ARMING_FINALIZE: No native idempotency key (e.g. LinkedIn)
    READY_TO_PUBLISH --> PUBLISHED: Idempotent single-step create
    ARMING_FINALIZE --> PUBLISHED: Witnessed & finalized cleanly
    ARMING_FINALIZE --> UNKNOWN_OUTCOME: Network timeout during create (DO NOT blind retry)
    PENDING_MEDIA --> FAILED: Terminal 4xx / invalid media / max polls
    READY_TO_PUBLISH --> FAILED: Token revoked or bad body
    SCHEDULED --> ASSISTED_READY: X Assisted Mode (no API call)
```
