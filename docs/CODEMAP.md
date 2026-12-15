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
| `POST` | `/v1/billing/webhooks/lemonsqueezy` | `lemonsqueezy_webhook` | `apps/api/src/sre/api/routes/billing.py#L271-L328` |
| `POST` | `/v1/billing/webhooks/razorpay` | `razorpay_webhook` | `apps/api/src/sre/api/routes/billing.py#L332-L394` |
| `GET` | `/v1/workspaces/byok` | `get_workspace_byok_status` | `apps/api/src/sre/api/routes/byok.py#L48-L62` |
| `PUT` | `/v1/workspaces/byok` | `update_workspace_byok_keys` | `apps/api/src/sre/api/routes/byok.py#L66-L103` |
| `DELETE` | `/v1/workspaces/byok` | `delete_workspace_byok_keys` | `apps/api/src/sre/api/routes/byok.py#L107-L121` |
| `GET` | `/healthz` | `healthz` | `apps/api/src/sre/api/routes/health.py#L21-L23` |
| `GET` | `/readyz` | `readyz` | `apps/api/src/sre/api/routes/health.py#L27-L80` |
| `POST` | `/v1/internal/cron/refresh-tokens` | `run_token_refresh_cron` | `apps/api/src/sre/api/routes/internal.py#L80-L101` |
| `POST` | `/v1/internal/cron/dispatch-scheduled` | `run_scheduled_dispatch_cron` | `apps/api/src/sre/api/routes/internal.py#L105-L121` |
| `POST` | `/v1/internal/cron/sync-metrics` | `run_metrics_sync_cron` | `apps/api/src/sre/api/routes/internal.py#L125-L138` |
| `POST` | `/v1/internal/cron/cleanup-media` | `run_media_cleanup_cron` | `apps/api/src/sre/api/routes/internal.py#L142-L150` |
| `POST` | `/v1/media/presign` | `presign_media_upload` | `apps/api/src/sre/api/routes/media.py#L41-L70` |
| `POST` | `/v1/media/{asset_id}/complete` | `complete_media_upload` | `apps/api/src/sre/api/routes/media.py#L74-L101` |
| `POST` | `/v1/media/{asset_id}/transcribe` | `transcribe_media_asset` | `apps/api/src/sre/api/routes/media.py#L105-L146` |
| `PUT` | `/v1/media/local/{object_key:path}` | `put_local_media_object` | `apps/api/src/sre/api/routes/media.py#L159-L185` |
| `GET` | `/v1/media/local/{object_key:path}` | `get_local_media_object` | `apps/api/src/sre/api/routes/media.py#L189-L206` |
| `GET` | `/v1/oauth/meta/discover` | `discover_meta_oauth` | `apps/api/src/sre/api/routes/oauth.py#L94-L111` |
| `GET` | `/v1/oauth/meta/candidates/{selection_token}` | `get_meta_candidates` | `apps/api/src/sre/api/routes/oauth.py#L115-L130` |
| `POST` | `/v1/oauth/meta/select` | `select_meta_accounts` | `apps/api/src/sre/api/routes/oauth.py#L145-L192` |
| `GET` | `/v1/oauth/{platform}/start` | `oauth_start` | `apps/api/src/sre/api/routes/oauth.py#L196-L208` |
| `GET` | `/v1/oauth/{platform}/callback` | `oauth_callback` | `apps/api/src/sre/api/routes/oauth.py#L212-L263` |
| `GET` | `/v1/posts` | `list_posts` | `apps/api/src/sre/api/routes/posts.py#L77-L85` |
| `POST` | `/v1/posts/prepare` | `prepare_post` | `apps/api/src/sre/api/routes/posts.py#L89-L124` |
| `GET` | `/v1/posts/{post_id}` | `get_post` | `apps/api/src/sre/api/routes/posts.py#L128-L139` |
| `PATCH` | `/v1/posts/{post_id}/variants/{platform}` | `update_variant` | `apps/api/src/sre/api/routes/posts.py#L143-L170` |
| `PATCH` | `/v1/posts/{post_id}/variants/id/{variant_id}` | `update_variant_by_id` | `apps/api/src/sre/api/routes/posts.py#L174-L201` |
| `POST` | `/v1/posts/{post_id}/publish` | `publish_post` | `apps/api/src/sre/api/routes/posts.py#L205-L238` |
| `POST` | `/v1/posts/variants/{variant_id}/step` | `step_variant_execution` | `apps/api/src/sre/api/routes/posts.py#L242-L255` |
| `POST` | `/v1/posts/variants/{variant_id}/retry` | `retry_variant_execution` | `apps/api/src/sre/api/routes/posts.py#L259-L280` |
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
| `post_variants` | `PostVariant` | `id, workspace_id, post_id, social_account_id, platform, target_key, is_enabled, adapted_text…` | `apps/api/src/sre/db/models.py#L206-L261` |
| `post_metrics` | `PostMetric` | `id, workspace_id, variant_id, platform, horizon_tag, captured_at, impressions, views…` | `apps/api/src/sre/db/models.py#L264-L299` |
| `style_memory` | `StyleMemory` | `id, workspace_id, platform, source_post_text, structure_tags, performance_score, created_at` | `apps/api/src/sre/db/models.py#L302-L332` |
| `trend_signals` | `TrendSignal` | `id, topic_cluster, platform, source, title_or_hook, hook_pattern, outlier_score, captured_at` | `apps/api/src/sre/db/models.py#L335-L352` |

## 3. Backend Modules & Top Symbols

- `apps/api/src/sre/adapters/llm/client.py` (247L): `LLMUnavailableError` (L19-L20), `TranscriptResult` (L24-L30), `l2_normalize` (L33-L38), `segments_to_srt` (L49-L62), `DualLLMClient` (L65-L247)
- `apps/api/src/sre/adapters/social/base.py` (144L): `MediaAssetPayload` (L20-L30), `VariantPayload` (L34-L46), `PublishStepResult` (L50-L58), `RawPlatformMetrics` (L62-L71), `OAuthTokenBundle` (L75-L80), `SocialPlatformAdapter` (L83-L144)
- `apps/api/src/sre/adapters/social/linkedin.py` (302L): `LinkedInAdapter` (L26-L302)
- `apps/api/src/sre/adapters/social/meta.py` (382L): `InstagramAdapter` (L25-L273), `FacebookAdapter` (L276-L382)
- `apps/api/src/sre/adapters/social/registry.py` (73L): `SocialAdapterRegistry` (L19-L73)
- `apps/api/src/sre/adapters/social/youtube_and_x.py` (259L): `YouTubeAdapter` (L30-L212), `XAssistedIntentAdapter` (L215-L259)
- `apps/api/src/sre/adapters/storage/local.py` (137L): `LocalStorageError` (L17-L18), `LocalDiskStorageClient` (L21-L137)
- `apps/api/src/sre/adapters/storage/r2.py` (226L): `PresignedUpload` (L38-L43), `StoredObjectInfo` (L47-L53), `StorageClientProtocol` (L56-L77), `sanitize_filename` (L80-L84), `StorageNotConfiguredError` (L87-L88), `R2StorageClient` (L91-L226)
- `apps/api/src/sre/api/deps.py` (328L): `get_app_settings` (L40-L43), `get_db_session` (L46-L55), `get_storage_client` (L58-L61), `get_media_service` (L64-L69), `get_llm_client` (L72-L75), `get_trend_service` (L78-L86)
- `apps/api/src/sre/api/schemas.py` (263L): `HealthResponse` (L14-L17), `ReadinessResponse` (L20-L24), `PresignMediaRequest` (L27-L32), `PresignMediaResponse` (L35-L41), `CompleteMediaResponse` (L44-L52), `PreparePostRequest` (L55-L65)
- `apps/api/src/sre/core/config.py` (105L): `Settings` (L14-L99), `get_settings` (L103-L105)
- `apps/api/src/sre/core/logging.py` (82L): `redact_value` (L31-L46), `JsonFormatter` (L49-L72), `configure_logging` (L75-L82)
- `apps/api/src/sre/core/security.py` (252L): `VaultError` (L23-L24), `MediaUrlRejectedError` (L27-L28), `TokenVault` (L47-L104), `validate_media_url` (L107-L130), `SessionTokenError` (L133-L134), `SessionClaims` (L138-L144)
- `apps/api/src/sre/db/base.py` (54L): `Base` (L14-L15), `StringArray` (L18-L35), `EmbeddingVector` (L38-L51)
- `apps/api/src/sre/db/models.py` (352L): `UserMode` (L34-L39), `PlatformKind` (L42-L50), `PublishStatus` (L53-L64), `User` (L67-L78), `Workspace` (L81-L96), `SocialAccount` (L99-L135)
- `apps/api/src/sre/db/session.py` (29L): `create_engine_and_sessionmaker` (L14-L23), `check_db_ready` (L26-L29)
- `apps/api/src/sre/main.py` (195L): `create_app` (L38-L192)
- `apps/api/src/sre/services/analytics.py` (342L): `PlatformOverviewStat` (L37-L48), `StructurePatternStat` (L52-L59), `WorkspaceAnalyticsOverview` (L63-L68), `compute_weighted_engagement` (L71-L82), `compute_engagement_density` (L85-L88), `compute_normalized_reach_score` (L91-L105)
- `apps/api/src/sre/services/byok.py` (361L): `WorkspaceNotFoundError` (L23-L24), `ByokValidationError` (L27-L28), `WorkspaceByokStatus` (L32-L42), `DecryptedByokKeys` (L46-L65), `PlanLimits` (L69-L74), `get_plan_limits` (L84-L87)
- `apps/api/src/sre/services/compatibility.py` (201L): `MediaSpec` (L24-L37), `CompatibilityIssue` (L41-L47), `check_platform_compatibility` (L50-L195), `assert_exact_mode_invariant` (L198-L201)
- `apps/api/src/sre/services/maintenance.py` (387L): `QuotaExceededError` (L30-L31), `TokenRefreshSummary` (L35-L41), `retry_async_with_jitter` (L44-L63), `QuotaGuard` (L66-L98), `TokenMaintenanceService` (L101-L170), `ScheduledDispatchSummary` (L174-L182)
- `apps/api/src/sre/services/media.py` (172L): `MediaValidationError` (L15-L16), `MediaNotFoundError` (L19-L20), `PresignMediaResult` (L24-L30), `VerifiedMediaResult` (L34-L42), `MediaService` (L45-L172)
- `apps/api/src/sre/services/oauth.py` (893L): `OAuthFlowError` (L30-L31), `OAuthSelectionNotFoundError` (L34-L35), `OAuthStateRecord` (L39-L45), `MetaCandidateInfo` (L49-L55), `MetaCandidateCredential` (L59-L68), `MetaDiscoveryResult` (L72-L78)
- `apps/api/src/sre/services/optimizer.py` (303L): `OptimizedVariantSchema` (L24-L30), `PreparedVariantDraft` (L34-L41), `extract_structure_tags` (L44-L83), `ReachOptimizer` (L105-L303)
- `apps/api/src/sre/services/posts.py` (420L): `PostConflictError` (L37-L38), `PostValidationError` (L41-L42), `PostNotFoundError` (L45-L46), `compute_idempotency_key` (L49-L53), `PostService` (L64-L420)
- `apps/api/src/sre/services/publisher.py` (272L): `PublishOrchestrator` (L41-L272)
- `apps/api/src/sre/services/style_memory.py` (118L): `StyleExemplar` (L18-L25), `cosine_similarity` (L28-L37), `StyleMemoryService` (L40-L118)
- `apps/api/src/sre/services/trends.py` (145L): `classify_hook_pattern` (L22-L32), `TrendService` (L35-L145)
- `apps/api/src/sre/services/vault.py` (137L): `DecryptedSocialCredentials` (L17-L27), `SocialAccountVaultService` (L30-L137)

## 4. Frontend App & Components (`apps/web/src/`)

- `apps/web/src/app/data-deletion/page.tsx` (105L) **[Route `/data-deletion`]**: `metadata` (L4-L7), `DataDeletionPage` (L9-L104)
- `apps/web/src/app/integrations/social/[platform]/page.tsx` (33L) **[Route `/integrations/social/[platform]`]**: `generateStaticParams` (L7-L9), `SocialOAuthCallbackPage` (L11-L32)
- `apps/web/src/app/layout.tsx` (19L): `metadata` (L6-L10), `RootLayout` (L12-L18)
- `apps/web/src/app/page.tsx` (890L) **[Route `/`]**: `HomePage` (L877-L889)
- `apps/web/src/app/privacy/page.tsx` (115L) **[Route `/privacy`]**: `metadata` (L4-L7), `PrivacyPolicyPage` (L9-L114)
- `apps/web/src/app/terms/page.tsx` (94L) **[Route `/terms`]**: `metadata` (L4-L7), `TermsOfServicePage` (L9-L93)
- `apps/web/src/components/AnalyticsView.tsx` (296L): `AnalyticsView` (L30-L295)
- `apps/web/src/components/ByokSettingsModal.tsx` (500L): `ByokSettingsModal` (L69-L499)
- `apps/web/src/components/ComposeWorkbench.tsx` (528L): `ComposeWorkbench` (L60-L527)
- `apps/web/src/components/NativePreviewMockup.tsx` (192L): `NativePreviewMockup` (L88-L191)
- `apps/web/src/components/OAuthCallbackHandler.tsx` (251L): `OAuthCallbackHandler` (L19-L250)
- `apps/web/src/components/PlatformIcon.tsx` (74L): `PLATFORM_BRAND_HEX` (L5-L12), `PlatformIcon` (L34-L49), `BrandMark` (L52-L73)
- `apps/web/src/components/PreFlightReviewCard.tsx` (652L): `PreFlightReviewCard` (L92-L651)
- `apps/web/src/components/QueueView.tsx` (281L): `QueueView` (L69-L280)
- `apps/web/src/lib/api.ts` (368L): `getStoredAuthToken` (L20-L23), `setStoredAuthToken` (L25-L32), `ApiError` (L34-L41), `apiClient` (L84-L367)
- `apps/web/src/lib/supabaseAuth.ts` (104L): `SupabaseAuthResult` (L5-L9), `isSupabaseAuthConfigured` (L11-L13), `supabaseSignInWithPassword` (L55-L68), `supabaseSignUpWithPassword` (L70-L84), `getSupabaseGoogleOAuthUrl` (L86-L92)
- `apps/web/src/lib/types.ts` (170L): `UserMode` (L1-L1), `PlatformKind` (L3-L3), `PublishStatus` (L5-L14), `CompatibilityIssue` (L16-L21), `VariantCompatibility` (L23-L26)

## 5. Verification & Test Suites

- Backend: `uv run ruff check apps/api`, `uv run ruff format --check apps/api`, `uv run mypy apps/api/src`, `uv run pytest`
- Frontend: `npm --prefix apps/web run typecheck`, `lint`, `build`, `test:e2e`
- Codemap check: `python scripts/build_codemap.py --check`
