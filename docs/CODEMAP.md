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
| `GET` | `/healthz` | `healthz` | `apps/api/src/sre/api/routes/health.py#L21-L23` |
| `GET` | `/readyz` | `readyz` | `apps/api/src/sre/api/routes/health.py#L27-L80` |
| `POST` | `/v1/internal/cron/refresh-tokens` | `run_token_refresh_cron` | `apps/api/src/sre/api/routes/internal.py#L80-L101` |
| `POST` | `/v1/internal/cron/dispatch-scheduled` | `run_scheduled_dispatch_cron` | `apps/api/src/sre/api/routes/internal.py#L105-L121` |
| `POST` | `/v1/internal/cron/sync-metrics` | `run_metrics_sync_cron` | `apps/api/src/sre/api/routes/internal.py#L125-L138` |
| `POST` | `/v1/internal/cron/cleanup-media` | `run_media_cleanup_cron` | `apps/api/src/sre/api/routes/internal.py#L142-L150` |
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
| `POST` | `/v1/workspaces/session` | `create_authenticated_session` | `apps/api/src/sre/api/routes/workspaces.py#L102-L128` |
| `POST` | `/v1/workspaces/bootstrap` | `bootstrap_workspace` | `apps/api/src/sre/api/routes/workspaces.py#L132-L195` |
| `GET` | `/v1/workspaces/accounts` | `list_workspace_accounts` | `apps/api/src/sre/api/routes/workspaces.py#L199-L211` |
| `DELETE` | `/v1/workspaces/accounts/{account_id}` | `disconnect_workspace_account` | `apps/api/src/sre/api/routes/workspaces.py#L215-L232` |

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
- `apps/api/src/sre/adapters/social/base.py` (151L): `MediaAssetPayload` (L20-L33), `VariantPayload` (L37-L53), `PublishStepResult` (L57-L65), `RawPlatformMetrics` (L69-L78), `OAuthTokenBundle` (L82-L87), `SocialPlatformAdapter` (L90-L151)
- `apps/api/src/sre/adapters/social/linkedin.py` (302L): `LinkedInAdapter` (L26-L302)
- `apps/api/src/sre/adapters/social/meta.py` (390L): `InstagramAdapter` (L25-L281), `FacebookAdapter` (L284-L390)
- `apps/api/src/sre/adapters/social/registry.py` (82L): `SocialAdapterRegistry` (L20-L82)
- `apps/api/src/sre/adapters/social/tiktok.py` (378L): `compute_tiktok_chunk_plan` (L41-L59), `validate_tiktok_upload_url` (L62-L74), `TikTokAdapter` (L77-L378)
- `apps/api/src/sre/adapters/social/youtube_and_x.py` (399L): `YouTubeAdapter` (L37-L352), `XAssistedIntentAdapter` (L355-L399)
- `apps/api/src/sre/adapters/storage/local.py` (137L): `LocalStorageError` (L17-L18), `LocalDiskStorageClient` (L21-L137)
- `apps/api/src/sre/adapters/storage/r2.py` (226L): `PresignedUpload` (L38-L43), `StoredObjectInfo` (L47-L53), `StorageClientProtocol` (L56-L77), `sanitize_filename` (L80-L84), `StorageNotConfiguredError` (L87-L88), `R2StorageClient` (L91-L226)
- `apps/api/src/sre/api/deps.py` (348L): `get_app_settings` (L41-L44), `get_db_session` (L47-L56), `get_storage_client` (L59-L62), `get_media_service` (L65-L70), `get_llm_client` (L73-L76), `get_trend_service` (L79-L87)
- `apps/api/src/sre/api/schemas.py` (301L): `HealthResponse` (L14-L17), `ReadinessResponse` (L20-L24), `PresignMediaRequest` (L27-L32), `PresignMediaResponse` (L35-L41), `CompleteMediaRequest` (L44-L49), `CompleteMediaResponse` (L52-L63)
- `apps/api/src/sre/core/config.py` (128L): `Settings` (L14-L122), `get_settings` (L126-L128)
- `apps/api/src/sre/core/logging.py` (85L): `redact_value` (L33-L49), `JsonFormatter` (L52-L75), `configure_logging` (L78-L85)
- `apps/api/src/sre/core/security.py` (252L): `VaultError` (L23-L24), `MediaUrlRejectedError` (L27-L28), `TokenVault` (L47-L104), `validate_media_url` (L107-L130), `SessionTokenError` (L133-L134), `SessionClaims` (L138-L144)
- `apps/api/src/sre/db/base.py` (54L): `Base` (L14-L15), `StringArray` (L18-L35), `EmbeddingVector` (L38-L51)
- `apps/api/src/sre/db/models.py` (383L): `UserMode` (L34-L39), `PlatformKind` (L42-L50), `PublishStatus` (L53-L64), `User` (L67-L78), `Workspace` (L81-L96), `SocialAccount` (L99-L135)
- `apps/api/src/sre/db/session.py` (29L): `create_engine_and_sessionmaker` (L14-L23), `check_db_ready` (L26-L29)
- `apps/api/src/sre/main.py` (246L): `create_app` (L42-L243)
- `apps/api/src/sre/mcp/cli.py` (165L): `run_stdio_server` (L70-L156), `main` (L159-L161)
- `apps/api/src/sre/mcp/security.py` (356L): `McpAuthorizationError` (L28-L34), `McpAuthContext` (L38-L45), `require_mcp_auth` (L53-L63), `build_api_key_service` (L66-L74), `build_transport_security_settings` (L95-L151), `McpSecurityMiddleware` (L195-L349)
- `apps/api/src/sre/mcp/server.py` (995L): `McpRuntime` (L61-L70), `build_mcp_server` (L325-L995)
- `apps/api/src/sre/services/analytics.py` (342L): `PlatformOverviewStat` (L37-L48), `StructurePatternStat` (L52-L59), `WorkspaceAnalyticsOverview` (L63-L68), `compute_weighted_engagement` (L71-L82), `compute_engagement_density` (L85-L88), `compute_normalized_reach_score` (L91-L105)
- `apps/api/src/sre/services/api_keys.py` (262L): `ApiKeyError` (L23-L24), `ApiKeyValidationError` (L27-L28), `ApiKeyNotFoundError` (L31-L32), `ApiKeyAuthError` (L35-L36), `ApiKeySummary` (L40-L51), `MintedApiKey` (L55-L62)
- `apps/api/src/sre/services/byok.py` (361L): `WorkspaceNotFoundError` (L23-L24), `ByokValidationError` (L27-L28), `WorkspaceByokStatus` (L32-L42), `DecryptedByokKeys` (L46-L65), `PlanLimits` (L69-L74), `get_plan_limits` (L84-L87)
- `apps/api/src/sre/services/compatibility.py` (360L): `MediaSpec` (L29-L46), `CompatibilityIssue` (L50-L56), `check_platform_compatibility` (L59-L354), `assert_exact_mode_invariant` (L357-L360)
- `apps/api/src/sre/services/maintenance.py` (387L): `QuotaExceededError` (L30-L31), `TokenRefreshSummary` (L35-L41), `retry_async_with_jitter` (L44-L63), `QuotaGuard` (L66-L98), `TokenMaintenanceService` (L101-L170), `ScheduledDispatchSummary` (L174-L182)
- `apps/api/src/sre/services/media.py` (187L): `MediaValidationError` (L15-L16), `MediaNotFoundError` (L19-L20), `PresignMediaResult` (L24-L30), `VerifiedMediaResult` (L34-L45), `MediaService` (L48-L187)
- `apps/api/src/sre/services/oauth.py` (975L): `OAuthFlowError` (L30-L31), `OAuthSelectionNotFoundError` (L34-L35), `OAuthStateRecord` (L39-L45), `MetaCandidateInfo` (L49-L55), `MetaCandidateCredential` (L59-L68), `MetaDiscoveryResult` (L72-L78)
- `apps/api/src/sre/services/optimizer.py` (303L): `OptimizedVariantSchema` (L24-L30), `PreparedVariantDraft` (L34-L41), `extract_structure_tags` (L44-L83), `ReachOptimizer` (L105-L303)
- `apps/api/src/sre/services/posts.py` (666L): `PostConflictError` (L37-L38), `PostValidationError` (L41-L42), `PostNotFoundError` (L45-L46), `BatchScheduleEntry` (L75-L79), `compute_idempotency_key` (L94-L98), `PostService` (L109-L666)
- `apps/api/src/sre/services/publisher.py` (313L): `PublishOrchestrator` (L41-L313)
- `apps/api/src/sre/services/style_memory.py` (118L): `StyleExemplar` (L18-L25), `cosine_similarity` (L28-L37), `StyleMemoryService` (L40-L118)
- `apps/api/src/sre/services/trends.py` (145L): `classify_hook_pattern` (L22-L32), `TrendService` (L35-L145)
- `apps/api/src/sre/services/vault.py` (137L): `DecryptedSocialCredentials` (L17-L27), `SocialAccountVaultService` (L30-L137)

## 4. Frontend App & Components (`apps/web/src/`)

- `apps/web/src/app/data-deletion/page.tsx` (112L) **[Route `/data-deletion`]**: `metadata` (L4-L7), `DataDeletionPage` (L9-L111)
- `apps/web/src/app/integrations/social/[platform]/page.tsx` (33L) **[Route `/integrations/social/[platform]`]**: `generateStaticParams` (L7-L9), `SocialOAuthCallbackPage` (L11-L32)
- `apps/web/src/app/layout.tsx` (19L): `metadata` (L6-L10), `RootLayout` (L12-L18)
- `apps/web/src/app/page.tsx` (19L) **[Route `/`]**: `metadata` (L4-L14), `HomePage` (L16-L18)

*(Truncated at 14KB cap — use `scripts/code_query.py` for full index.)*
