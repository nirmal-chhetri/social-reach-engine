# Social Reach Engine — Auto-Generated Codebase Map

> **Token-saving index** generated deterministically by `scripts/build_codemap.py`.
> Use `python scripts/code_query.py --symbol <Name>` or `--slice <Symbol>` instead of reading full files.

## 1. FastAPI Endpoints (`apps/api/src/sre/api/routes/`)

| Method | Endpoint | Handler | Location |
| :--- | :--- | :--- | :--- |
| `GET` | `/v1/analytics/overview` | `analytics_overview` | `apps/api/src/sre/api/routes/analytics.py#L42-L78` |
| `POST` | `/v1/analytics/sync` | `sync_workspace_metrics` | `apps/api/src/sre/api/routes/analytics.py#L82-L90` |
| `POST` | `/v1/analytics/variants/{variant_id}/metrics` | `record_variant_metrics` | `apps/api/src/sre/api/routes/analytics.py#L94-L133` |
| `GET` | `/v1/analytics/trends` | `list_trends` | `apps/api/src/sre/api/routes/analytics.py#L149-L158` |
| `POST` | `/v1/analytics/trends/ingest` | `ingest_trends` | `apps/api/src/sre/api/routes/analytics.py#L162-L200` |
| `GET` | `/v1/workspaces/api-keys` | `list_workspace_api_keys` | `apps/api/src/sre/api/routes/api_keys.py#L68-L82` |
| `POST` | `/v1/workspaces/api-keys` | `create_workspace_api_key` | `apps/api/src/sre/api/routes/api_keys.py#L86-L113` |
| `DELETE` | `/v1/workspaces/api-keys/{key_id}` | `revoke_workspace_api_key` | `apps/api/src/sre/api/routes/api_keys.py#L117-L134` |
| `POST` | `/v1/billing/webhooks/lemonsqueezy` | `lemonsqueezy_webhook` | `apps/api/src/sre/api/routes/billing.py#L272-L329` |
| `POST` | `/v1/billing/webhooks/razorpay` | `razorpay_webhook` | `apps/api/src/sre/api/routes/billing.py#L333-L407` |
| `GET` | `/v1/workspaces/byok` | `get_workspace_byok_status` | `apps/api/src/sre/api/routes/byok.py#L48-L62` |
| `PUT` | `/v1/workspaces/byok` | `update_workspace_byok_keys` | `apps/api/src/sre/api/routes/byok.py#L66-L103` |
| `DELETE` | `/v1/workspaces/byok` | `delete_workspace_byok_keys` | `apps/api/src/sre/api/routes/byok.py#L107-L121` |
| `GET` | `/healthz` | `healthz` | `apps/api/src/sre/api/routes/health.py#L22-L24` |
| `GET` | `/readyz` | `readyz` | `apps/api/src/sre/api/routes/health.py#L28-L96` |
| `POST` | `/v1/internal/cron/refresh-tokens` | `run_token_refresh_cron` | `apps/api/src/sre/api/routes/internal.py#L95-L117` |
| `POST` | `/v1/internal/cron/dispatch-scheduled` | `run_scheduled_dispatch_cron` | `apps/api/src/sre/api/routes/internal.py#L121-L137` |
| `POST` | `/v1/internal/cron/sync-metrics` | `run_metrics_sync_cron` | `apps/api/src/sre/api/routes/internal.py#L141-L154` |
| `POST` | `/v1/internal/cron/cleanup-media` | `run_media_cleanup_cron` | `apps/api/src/sre/api/routes/internal.py#L158-L169` |
| `POST` | `/v1/media/presign` | `presign_media_upload` | `apps/api/src/sre/api/routes/media.py#L42-L71` |
| `POST` | `/v1/media/{asset_id}/complete` | `complete_media_upload` | `apps/api/src/sre/api/routes/media.py#L75-L111` |
| `POST` | `/v1/media/{asset_id}/transcribe` | `transcribe_media_asset` | `apps/api/src/sre/api/routes/media.py#L115-L156` |
| `PUT` | `/v1/media/local/{object_key:path}` | `put_local_media_object` | `apps/api/src/sre/api/routes/media.py#L169-L195` |
| `GET` | `/v1/media/local/{object_key:path}` | `get_local_media_object` | `apps/api/src/sre/api/routes/media.py#L199-L216` |
| `GET` | `/v1/oauth/meta/discover` | `discover_meta_oauth` | `apps/api/src/sre/api/routes/oauth.py#L94-L111` |
| `GET` | `/v1/oauth/meta/candidates/{selection_token}` | `get_meta_candidates` | `apps/api/src/sre/api/routes/oauth.py#L115-L130` |
| `POST` | `/v1/oauth/meta/select` | `select_meta_accounts` | `apps/api/src/sre/api/routes/oauth.py#L145-L192` |
| `GET` | `/v1/oauth/{platform}/start` | `oauth_start` | `apps/api/src/sre/api/routes/oauth.py#L196-L208` |
| `GET` | `/v1/oauth/{platform}/callback` | `oauth_callback` | `apps/api/src/sre/api/routes/oauth.py#L212-L263` |
| `GET` | `/v1/posts` | `list_posts` | `apps/api/src/sre/api/routes/posts.py#L90-L106` |
| `POST` | `/v1/posts/batch-schedule` | `batch_schedule_posts` | `apps/api/src/sre/api/routes/posts.py#L110-L135` |
| `POST` | `/v1/posts/prepare` | `prepare_post` | `apps/api/src/sre/api/routes/posts.py#L139-L174` |
| `GET` | `/v1/posts/{post_id}` | `get_post` | `apps/api/src/sre/api/routes/posts.py#L178-L189` |
| `PATCH` | `/v1/posts/{post_id}/variants/{platform}` | `update_variant` | `apps/api/src/sre/api/routes/posts.py#L193-L224` |
| `PATCH` | `/v1/posts/{post_id}/variants/id/{variant_id}` | `update_variant_by_id` | `apps/api/src/sre/api/routes/posts.py#L228-L259` |
| `POST` | `/v1/posts/{post_id}/publish` | `publish_post` | `apps/api/src/sre/api/routes/posts.py#L263-L298` |
| `PATCH` | `/v1/posts/{post_id}/schedule` | `reschedule_post` | `apps/api/src/sre/api/routes/posts.py#L302-L325` |
| `DELETE` | `/v1/posts/{post_id}/schedule` | `unschedule_post` | `apps/api/src/sre/api/routes/posts.py#L329-L346` |
| `POST` | `/v1/posts/variants/{variant_id}/step` | `step_variant_execution` | `apps/api/src/sre/api/routes/posts.py#L350-L363` |
| `POST` | `/v1/posts/variants/{variant_id}/retry` | `retry_variant_execution` | `apps/api/src/sre/api/routes/posts.py#L367-L388` |
| `POST` | `/v1/workspaces/session` | `create_authenticated_session` | `apps/api/src/sre/api/routes/workspaces.py#L106-L132` |
| `POST` | `/v1/workspaces/bootstrap` | `bootstrap_workspace` | `apps/api/src/sre/api/routes/workspaces.py#L136-L198` |
| `GET` | `/v1/workspaces/accounts` | `list_workspace_accounts` | `apps/api/src/sre/api/routes/workspaces.py#L202-L214` |
| `DELETE` | `/v1/workspaces/accounts/{account_id}` | `disconnect_workspace_account` | `apps/api/src/sre/api/routes/workspaces.py#L218-L235` |

## 2. Database Tables (`apps/api/src/sre/db/models.py`)

| Table | Model | Key Columns | Location |
| :--- | :--- | :--- | :--- |
| `users` | `User` | `id, email, display_name, auth_subject, created_at` | `apps/api/src/sre/db/models.py#L67-L78` |
| `workspaces` | `Workspace` | `id, name, owner_user_id, plan_tier, encrypted_gemini_key, encrypted_groq_key, created_at` | `apps/api/src/sre/db/models.py#L81-L96` |
| `social_accounts` | `SocialAccount` | `id, workspace_id, platform, external_account_id, display_name, account_handle, encrypted_access_token, encrypted_refresh_token…` | `apps/api/src/sre/db/models.py#L99-L135` |
| `media_assets` | `MediaAsset` | `id, workspace_id, r2_key, mime_type, byte_size, width, height, duration_sec…` | `apps/api/src/sre/db/models.py#L138-L160` |
| `post_media_assets` | `PostMediaAsset` | `post_id, media_asset_id, sort_order` | `apps/api/src/sre/db/models.py#L163-L175` |
| `posts` | `Post` | `id, workspace_id, mode, raw_text, source_url, made_with_ai, status, created_at…` | `apps/api/src/sre/db/models.py#L178-L203` |
| `post_variants` | `PostVariant` | `id, workspace_id, post_id, social_account_id, platform, target_key, is_enabled, adapted_text…` | `apps/api/src/sre/db/models.py#L206-L270` |
| `post_metrics` | `PostMetric` | `id, workspace_id, variant_id, platform, horizon_tag, captured_at, impressions, views…` | `apps/api/src/sre/db/models.py#L273-L308` |
| `style_memory` | `StyleMemory` | `id, workspace_id, platform, source_post_text, structure_tags, performance_score, created_at` | `apps/api/src/sre/db/models.py#L311-L341` |
| `trend_signals` | `TrendSignal` | `id, topic_cluster, platform, source, title_or_hook, hook_pattern, outlier_score, captured_at` | `apps/api/src/sre/db/models.py#L344-L361` |
| `workspace_api_keys` | `WorkspaceApiKey` | `id, workspace_id, name, key_prefix, key_hash, last_used_at, expires_at, revoked_at…` | `apps/api/src/sre/db/models.py#L364-L383` |

## 3. Backend Modules & Top Symbols

- `apps/api/src/sre/adapters/llm/client.py` (247L): `LLMUnavailableError` (L19-L20), `TranscriptResult` (L24-L30), `l2_normalize` (L33-L38), `segments_to_srt` (L49-L62), `DualLLMClient` (L65-L247)
- `apps/api/src/sre/adapters/social/base.py` (158L): `MediaAssetPayload` (L20-L33), `VariantPayload` (L37-L53), `PublishStepResult` (L57-L65), `publish_error_state` (L68-L72), `RawPlatformMetrics` (L76-L85), `OAuthTokenBundle` (L89-L94)
- `apps/api/src/sre/adapters/social/linkedin.py` (303L): `LinkedInAdapter` (L27-L303)
- `apps/api/src/sre/adapters/social/meta.py` (391L): `InstagramAdapter` (L26-L282), `FacebookAdapter` (L285-L391)
- `apps/api/src/sre/adapters/social/registry.py` (82L): `SocialAdapterRegistry` (L20-L82)
- `apps/api/src/sre/adapters/social/tiktok.py` (378L): `compute_tiktok_chunk_plan` (L41-L59), `validate_tiktok_upload_url` (L62-L74), `TikTokAdapter` (L77-L378)
- `apps/api/src/sre/adapters/social/youtube_and_x.py` (400L): `YouTubeAdapter` (L38-L353), `XAssistedIntentAdapter` (L356-L400)
- `apps/api/src/sre/adapters/storage/local.py` (142L): `LocalStorageError` (L17-L18), `LocalDiskStorageClient` (L21-L142)
- `apps/api/src/sre/adapters/storage/r2.py` (233L): `PresignedUpload` (L40-L45), `StoredObjectInfo` (L49-L55), `StorageClientProtocol` (L58-L81), `sanitize_filename` (L84-L88), `StorageNotConfiguredError` (L91-L92), `R2StorageClient` (L95-L233)
- `apps/api/src/sre/api/deps.py` (389L): `get_app_settings` (L42-L45), `get_db_session` (L48-L57), `get_storage_client` (L60-L63), `get_media_service` (L66-L71), `get_llm_client` (L74-L77), `get_trend_service` (L80-L88)
- `apps/api/src/sre/api/schemas.py` (301L): `HealthResponse` (L14-L17), `ReadinessResponse` (L20-L24), `PresignMediaRequest` (L27-L32), `PresignMediaResponse` (L35-L41), `CompleteMediaRequest` (L44-L49), `CompleteMediaResponse` (L52-L63)
- `apps/api/src/sre/core/config.py` (170L): `Settings` (L15-L124), `validate_production_settings` (L127-L164), `get_settings` (L168-L170)
- `apps/api/src/sre/core/logging.py` (88L): `redact_value` (L34-L50), `JsonFormatter` (L53-L76), `configure_logging` (L79-L88)
- `apps/api/src/sre/core/security.py` (441L): `VaultError` (L28-L29), `MediaUrlRejectedError` (L32-L33), `TokenVault` (L52-L109), `validate_media_url` (L112-L135), `SessionTokenError` (L138-L139), `SessionClaims` (L143-L149)
- `apps/api/src/sre/db/base.py` (54L): `Base` (L14-L15), `StringArray` (L18-L35), `EmbeddingVector` (L38-L51)
- `apps/api/src/sre/db/models.py` (383L): `UserMode` (L34-L39), `PlatformKind` (L42-L50), `PublishStatus` (L53-L64), `User` (L67-L78), `Workspace` (L81-L96), `SocialAccount` (L99-L135)
- `apps/api/src/sre/db/session.py` (48L): `uses_transaction_pooler` (L15-L24), `create_engine_and_sessionmaker` (L27-L42), `check_db_ready` (L45-L48)
- `apps/api/src/sre/main.py` (255L): `create_app` (L42-L252)
- `apps/api/src/sre/mcp/cli.py` (165L): `run_stdio_server` (L70-L156), `main` (L159-L161)
- `apps/api/src/sre/mcp/security.py` (356L): `McpAuthorizationError` (L28-L34), `McpAuthContext` (L38-L45), `require_mcp_auth` (L53-L63), `build_api_key_service` (L66-L74), `build_transport_security_settings` (L95-L151), `McpSecurityMiddleware` (L195-L349)
- `apps/api/src/sre/mcp/server.py` (995L): `McpRuntime` (L61-L70), `build_mcp_server` (L325-L995)
- `apps/api/src/sre/services/analytics.py` (342L): `PlatformOverviewStat` (L37-L48), `StructurePatternStat` (L52-L59), `WorkspaceAnalyticsOverview` (L63-L68), `compute_weighted_engagement` (L71-L82), `compute_engagement_density` (L85-L88), `compute_normalized_reach_score` (L91-L105)
- `apps/api/src/sre/services/api_keys.py` (262L): `ApiKeyError` (L23-L24), `ApiKeyValidationError` (L27-L28), `ApiKeyNotFoundError` (L31-L32), `ApiKeyAuthError` (L35-L36), `ApiKeySummary` (L40-L51), `MintedApiKey` (L55-L62)
- `apps/api/src/sre/services/byok.py` (361L): `WorkspaceNotFoundError` (L23-L24), `ByokValidationError` (L27-L28), `WorkspaceByokStatus` (L32-L42), `DecryptedByokKeys` (L46-L65), `PlanLimits` (L69-L74), `get_plan_limits` (L84-L87)
- `apps/api/src/sre/services/compatibility.py` (360L): `MediaSpec` (L29-L46), `CompatibilityIssue` (L50-L56), `check_platform_compatibility` (L59-L354), `assert_exact_mode_invariant` (L357-L360)
- `apps/api/src/sre/services/maintenance.py` (501L): `consume_worker_ticket` (L43-L58), `workers_healthy` (L61-L82), `QuotaExceededError` (L85-L86), `TokenRefreshSummary` (L90-L97), `retry_async_with_jitter` (L100-L119), `QuotaGuard` (L122-L154)
- `apps/api/src/sre/services/media.py` (187L): `MediaValidationError` (L15-L16), `MediaNotFoundError` (L19-L20), `PresignMediaResult` (L24-L30), `VerifiedMediaResult` (L34-L45), `MediaService` (L48-L187)
- `apps/api/src/sre/services/oauth.py` (965L): `OAuthFlowError` (L30-L31), `OAuthSelectionNotFoundError` (L34-L35), `OAuthStateRecord` (L39-L45), `MetaCandidateInfo` (L49-L55), `MetaCandidateCredential` (L59-L68), `MetaDiscoveryResult` (L72-L78)
- `apps/api/src/sre/services/optimizer.py` (303L): `OptimizedVariantSchema` (L24-L30), `PreparedVariantDraft` (L34-L41), `extract_structure_tags` (L44-L83), `ReachOptimizer` (L105-L303)
- `apps/api/src/sre/services/posts.py` (708L): `PostConflictError` (L37-L38), `PostValidationError` (L41-L42), `PostNotFoundError` (L45-L46), `BatchScheduleEntry` (L75-L79), `compute_idempotency_key` (L94-L98), `PostService` (L109-L708)
- `apps/api/src/sre/services/publisher.py` (330L): `unknown_result` (L36-L41), `PublishOrchestrator` (L44-L330)
- `apps/api/src/sre/services/style_memory.py` (118L): `StyleExemplar` (L18-L25), `cosine_similarity` (L28-L37), `StyleMemoryService` (L40-L118)
- `apps/api/src/sre/services/trends.py` (145L): `classify_hook_pattern` (L22-L32), `TrendService` (L35-L145)
- `apps/api/src/sre/services/vault.py` (138L): `DecryptedSocialCredentials` (L17-L27), `SocialAccountVaultService` (L30-L138)

## 4. Frontend App & Components (`apps/web/src/`)

- `apps/web/src/app/data-deletion/page.tsx` (112L) **[Route `/data-deletion`]**: `metadata` (L4-L7), `DataDeletionPage` (L9-L111)
- `apps/web/src/app/integrations/social/[platform]/page.tsx` (33L) **[Route `/integrations/social/[platform]`]**: `generateStaticParams` (L7-L9), `SocialOAuthCallbackPage` (L11-L32)
- `apps/web/src/app/layout.tsx` (54L): `metadata` (L10-L45), `RootLayout` (L47-L53)

*(Truncated at 14KB cap — use `scripts/code_query.py` for full index.)*
