-- =============================================================================
-- Social Reach Engine — Production Supabase Row-Level Security (RLS) Policies
-- =============================================================================
-- Security guarantees (aligned with Supabase Security Checklist & Postgres Best Practices):
--   1. RLS enabled on ALL 11 tables in schema `public`.
--   2. Every policy uses `TO authenticated` (never deprecated `auth.role()`).
--   3. Every auth check wraps `auth.uid()` in `(select auth.uid())` for single-eval initPlan.
--   4. Ownership flows strictly through `public.users.auth_subject = (select auth.uid())::text`
--      and `public.workspaces.owner_user_id` — NEVER trusting JWT `user_metadata`.
--   5. Every `UPDATE` policy has BOTH `USING` and `WITH CHECK`, and every `INSERT` policy
--      has `WITH CHECK`, preventing `workspace_id` / `owner_user_id` reassignment or
--      cross-tenant foreign-key injection.
--   6. Every table with an `UPDATE` policy also has a matching `SELECT` policy.
--   7. Zero `SECURITY DEFINER` functions in `public`; zero `anon` access to tenant tables.
--   8. Least-privilege column grants protect `workspaces.plan_tier`, encrypted BYOK keys,
--      encrypted OAuth token ciphertexts, and API key hashes from direct PostgREST tamper/exfiltration.
--   9. Supporting B-tree indexes on RLS filter/join columns prevent sequential scans.
--
-- Idempotent: safe to re-run in Supabase SQL Editor or via psql after Alembic migrations.
-- =============================================================================

BEGIN;

-- -----------------------------------------------------------------------------
-- 1. Performance Indexes for RLS Ownership Lookups
-- -----------------------------------------------------------------------------
-- Existing schema already indexes:
--   - public.users(auth_subject) via UNIQUE constraint
--   - public.social_accounts(workspace_id, ...) via uq_social_account_workspace_platform_ext
--   - public.post_media_assets(post_id, media_asset_id) via PRIMARY KEY
--   - public.post_variants(workspace_id, created_at) via idx_post_variants_workspace_created
--   - public.post_variants(post_id, target_key) via uq_post_variant_post_target
--   - public.post_metrics(workspace_id, platform, captured_at) via idx_post_metrics_baseline
--   - public.post_metrics(variant_id, horizon_tag) via uq_post_metric_variant_horizon
-- Add remaining foreign-key / RLS predicate indexes:

CREATE INDEX IF NOT EXISTS idx_workspaces_owner_user_id
    ON public.workspaces (owner_user_id);

CREATE INDEX IF NOT EXISTS idx_media_assets_workspace_id
    ON public.media_assets (workspace_id);

CREATE INDEX IF NOT EXISTS idx_posts_workspace_id
    ON public.posts (workspace_id);

CREATE INDEX IF NOT EXISTS idx_post_media_assets_media_asset_id
    ON public.post_media_assets (media_asset_id);

CREATE INDEX IF NOT EXISTS idx_post_variants_social_account_id
    ON public.post_variants (social_account_id)
    WHERE social_account_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_post_variants_cover_asset_id
    ON public.post_variants (cover_asset_id)
    WHERE cover_asset_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_style_memory_workspace_id
    ON public.style_memory (workspace_id);

CREATE INDEX IF NOT EXISTS idx_workspace_api_keys_workspace_id
    ON public.workspace_api_keys (workspace_id);

-- -----------------------------------------------------------------------------
-- 2. Enable Row-Level Security on All 11 Tables in `public`
-- -----------------------------------------------------------------------------
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.social_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.media_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.post_media_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.post_variants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.post_metrics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.style_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trend_signals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workspace_api_keys ENABLE ROW LEVEL SECURITY;

-- -----------------------------------------------------------------------------
-- 3. Least-Privilege Role Grants (Zero `anon` Access; Column Hardening)
-- -----------------------------------------------------------------------------
REVOKE ALL ON TABLE
    public.users,
    public.workspaces,
    public.social_accounts,
    public.media_assets,
    public.post_media_assets,
    public.posts,
    public.post_variants,
    public.post_metrics,
    public.style_memory,
    public.trend_signals,
    public.workspace_api_keys
FROM anon;

-- `users`: authenticated users may view/create their own row and edit profile fields only.
REVOKE ALL ON TABLE public.users FROM authenticated;
GRANT SELECT, INSERT ON TABLE public.users TO authenticated;
GRANT UPDATE (email, display_name) ON TABLE public.users TO authenticated;

-- `workspaces`: protect `plan_tier` and encrypted BYOK keys from direct Data API tampering/reads.
REVOKE ALL ON TABLE public.workspaces FROM authenticated;
GRANT SELECT (id, name, owner_user_id, plan_tier, created_at)
    ON TABLE public.workspaces TO authenticated;
GRANT INSERT (id, name, owner_user_id)
    ON TABLE public.workspaces TO authenticated;
GRANT UPDATE (name)
    ON TABLE public.workspaces TO authenticated;

-- `social_accounts`: never expose encrypted OAuth token blobs over PostgREST.
-- Token writes happen exclusively through trusted server-side FastAPI (`service_role`).
REVOKE ALL ON TABLE public.social_accounts FROM authenticated;
GRANT SELECT (
    id,
    workspace_id,
    platform,
    external_account_id,
    display_name,
    account_handle,
    token_expires_at,
    scopes,
    status,
    created_at,
    updated_at
) ON TABLE public.social_accounts TO authenticated;
GRANT DELETE ON TABLE public.social_accounts TO authenticated;

-- Tenant content & analytics tables: full CRUD gated strictly by RLS workspace policies.
REVOKE ALL ON TABLE
    public.media_assets,
    public.post_media_assets,
    public.posts,
    public.post_variants,
    public.post_metrics,
    public.style_memory
FROM authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    public.media_assets,
    public.post_media_assets,
    public.posts,
    public.post_variants,
    public.post_metrics,
    public.style_memory
TO authenticated;

-- `trend_signals`: global read-only catalog for registered authenticated users; writes are server-only.
REVOKE ALL ON TABLE public.trend_signals FROM authenticated;
GRANT SELECT ON TABLE public.trend_signals TO authenticated;

-- `workspace_api_keys`: never expose `key_hash` or permit client-side hash minting over PostgREST.
-- Key minting happens exclusively through trusted server-side FastAPI (`service_role`).
REVOKE ALL ON TABLE public.workspace_api_keys FROM authenticated;
GRANT SELECT (
    id,
    workspace_id,
    name,
    key_prefix,
    scopes,
    last_used_at,
    expires_at,
    revoked_at,
    created_at
) ON TABLE public.workspace_api_keys TO authenticated;
GRANT UPDATE (revoked_at) ON TABLE public.workspace_api_keys TO authenticated;
GRANT DELETE ON TABLE public.workspace_api_keys TO authenticated;

-- -----------------------------------------------------------------------------
-- 4. Table 1/10: `public.users`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "users_select_own" ON public.users;
CREATE POLICY "users_select_own"
    ON public.users
    FOR SELECT
    TO authenticated
    USING (auth_subject = (select auth.uid())::text);

DROP POLICY IF EXISTS "users_insert_own" ON public.users;
CREATE POLICY "users_insert_own"
    ON public.users
    FOR INSERT
    TO authenticated
    WITH CHECK (auth_subject = (select auth.uid())::text);

DROP POLICY IF EXISTS "users_update_own" ON public.users;
CREATE POLICY "users_update_own"
    ON public.users
    FOR UPDATE
    TO authenticated
    USING (auth_subject = (select auth.uid())::text)
    WITH CHECK (auth_subject = (select auth.uid())::text);

-- -----------------------------------------------------------------------------
-- 5. Table 2/10: `public.workspaces`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "workspaces_select_own" ON public.workspaces;
CREATE POLICY "workspaces_select_own"
    ON public.workspaces
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.users u
            WHERE u.id = workspaces.owner_user_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "workspaces_insert_own" ON public.workspaces;
CREATE POLICY "workspaces_insert_own"
    ON public.workspaces
    FOR INSERT
    TO authenticated
    WITH CHECK (
        plan_tier = 'free'
        AND encrypted_gemini_key IS NULL
        AND encrypted_groq_key IS NULL
        AND EXISTS (
            SELECT 1
            FROM public.users u
            WHERE u.id = workspaces.owner_user_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "workspaces_update_own" ON public.workspaces;
CREATE POLICY "workspaces_update_own"
    ON public.workspaces
    FOR UPDATE
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.users u
            WHERE u.id = workspaces.owner_user_id
              AND u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.users u
            WHERE u.id = workspaces.owner_user_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 6. Table 3/10: `public.social_accounts`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "social_accounts_select_own" ON public.social_accounts;
CREATE POLICY "social_accounts_select_own"
    ON public.social_accounts
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "social_accounts_insert_own" ON public.social_accounts;
CREATE POLICY "social_accounts_insert_own"
    ON public.social_accounts
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "social_accounts_update_own" ON public.social_accounts;
CREATE POLICY "social_accounts_update_own"
    ON public.social_accounts
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "social_accounts_delete_own" ON public.social_accounts;
CREATE POLICY "social_accounts_delete_own"
    ON public.social_accounts
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 7. Table 4/10: `public.media_assets`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "media_assets_select_own" ON public.media_assets;
CREATE POLICY "media_assets_select_own"
    ON public.media_assets
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "media_assets_insert_own" ON public.media_assets;
CREATE POLICY "media_assets_insert_own"
    ON public.media_assets
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "media_assets_update_own" ON public.media_assets;
CREATE POLICY "media_assets_update_own"
    ON public.media_assets
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "media_assets_delete_own" ON public.media_assets;
CREATE POLICY "media_assets_delete_own"
    ON public.media_assets
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 8. Table 5/10: `public.posts`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "posts_select_own" ON public.posts;
CREATE POLICY "posts_select_own"
    ON public.posts
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "posts_insert_own" ON public.posts;
CREATE POLICY "posts_insert_own"
    ON public.posts
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "posts_update_own" ON public.posts;
CREATE POLICY "posts_update_own"
    ON public.posts
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "posts_delete_own" ON public.posts;
CREATE POLICY "posts_delete_own"
    ON public.posts
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 9. Table 6/10: `public.post_media_assets`
--    Enforces that BOTH `post_id` and `media_asset_id` belong to the SAME
--    workspace owned by `(select auth.uid())::text`.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "post_media_assets_select_own" ON public.post_media_assets;
CREATE POLICY "post_media_assets_select_own"
    ON public.post_media_assets
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.posts p
            INNER JOIN public.workspaces w ON w.id = p.workspace_id
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE p.id = post_media_assets.post_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "post_media_assets_insert_own" ON public.post_media_assets;
CREATE POLICY "post_media_assets_insert_own"
    ON public.post_media_assets
    FOR INSERT
    TO authenticated
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.posts p
            INNER JOIN public.media_assets m
                ON m.id = post_media_assets.media_asset_id
               AND m.workspace_id = p.workspace_id
            INNER JOIN public.workspaces w ON w.id = p.workspace_id
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE p.id = post_media_assets.post_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "post_media_assets_update_own" ON public.post_media_assets;
CREATE POLICY "post_media_assets_update_own"
    ON public.post_media_assets
    FOR UPDATE
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.posts p
            INNER JOIN public.workspaces w ON w.id = p.workspace_id
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE p.id = post_media_assets.post_id
              AND u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.posts p
            INNER JOIN public.media_assets m
                ON m.id = post_media_assets.media_asset_id
               AND m.workspace_id = p.workspace_id
            INNER JOIN public.workspaces w ON w.id = p.workspace_id
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE p.id = post_media_assets.post_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "post_media_assets_delete_own" ON public.post_media_assets;
CREATE POLICY "post_media_assets_delete_own"
    ON public.post_media_assets
    FOR DELETE
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.posts p
            INNER JOIN public.workspaces w ON w.id = p.workspace_id
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE p.id = post_media_assets.post_id
              AND u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 10. Table 7/10: `public.post_variants`
--     Also enforces same-workspace consistency for `post_id` and `social_account_id`.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "post_variants_select_own" ON public.post_variants;
CREATE POLICY "post_variants_select_own"
    ON public.post_variants
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "post_variants_insert_own" ON public.post_variants;
CREATE POLICY "post_variants_insert_own"
    ON public.post_variants
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
        AND EXISTS (
            SELECT 1
            FROM public.posts p
            WHERE p.id = post_variants.post_id
              AND p.workspace_id = post_variants.workspace_id
        )
        AND (
            post_variants.social_account_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.social_accounts sa
                WHERE sa.id = post_variants.social_account_id
                  AND sa.workspace_id = post_variants.workspace_id
            )
        )
        AND (
            post_variants.cover_asset_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.media_assets ma
                WHERE ma.id = post_variants.cover_asset_id
                  AND ma.workspace_id = post_variants.workspace_id
            )
        )
    );

DROP POLICY IF EXISTS "post_variants_update_own" ON public.post_variants;
CREATE POLICY "post_variants_update_own"
    ON public.post_variants
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
        AND EXISTS (
            SELECT 1
            FROM public.posts p
            WHERE p.id = post_variants.post_id
              AND p.workspace_id = post_variants.workspace_id
        )
        AND (
            post_variants.social_account_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.social_accounts sa
                WHERE sa.id = post_variants.social_account_id
                  AND sa.workspace_id = post_variants.workspace_id
            )
        )
        AND (
            post_variants.cover_asset_id IS NULL
            OR EXISTS (
                SELECT 1
                FROM public.media_assets ma
                WHERE ma.id = post_variants.cover_asset_id
                  AND ma.workspace_id = post_variants.workspace_id
            )
        )
    );

DROP POLICY IF EXISTS "post_variants_delete_own" ON public.post_variants;
CREATE POLICY "post_variants_delete_own"
    ON public.post_variants
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 11. Table 8/10: `public.post_metrics`
--     Also enforces same-workspace consistency for `variant_id`.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "post_metrics_select_own" ON public.post_metrics;
CREATE POLICY "post_metrics_select_own"
    ON public.post_metrics
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "post_metrics_insert_own" ON public.post_metrics;
CREATE POLICY "post_metrics_insert_own"
    ON public.post_metrics
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
        AND EXISTS (
            SELECT 1
            FROM public.post_variants pv
            WHERE pv.id = post_metrics.variant_id
              AND pv.workspace_id = post_metrics.workspace_id
        )
    );

DROP POLICY IF EXISTS "post_metrics_update_own" ON public.post_metrics;
CREATE POLICY "post_metrics_update_own"
    ON public.post_metrics
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
        AND EXISTS (
            SELECT 1
            FROM public.post_variants pv
            WHERE pv.id = post_metrics.variant_id
              AND pv.workspace_id = post_metrics.workspace_id
        )
    );

DROP POLICY IF EXISTS "post_metrics_delete_own" ON public.post_metrics;
CREATE POLICY "post_metrics_delete_own"
    ON public.post_metrics
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 12. Table 9/10: `public.style_memory`
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "style_memory_select_own" ON public.style_memory;
CREATE POLICY "style_memory_select_own"
    ON public.style_memory
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "style_memory_insert_own" ON public.style_memory;
CREATE POLICY "style_memory_insert_own"
    ON public.style_memory
    FOR INSERT
    TO authenticated
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "style_memory_update_own" ON public.style_memory;
CREATE POLICY "style_memory_update_own"
    ON public.style_memory
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "style_memory_delete_own" ON public.style_memory;
CREATE POLICY "style_memory_delete_own"
    ON public.style_memory
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 13. Table 10/10: `public.trend_signals`
--     Global public-trend catalog: read-only for registered authenticated users
--     (rejects anonymous sign-ins without a `public.users` record). Writes are
--     performed strictly by trusted backend ingestion (`service_role`).
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "trend_signals_select_registered_users" ON public.trend_signals;
CREATE POLICY "trend_signals_select_registered_users"
    ON public.trend_signals
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.users u
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

-- -----------------------------------------------------------------------------
-- 14. Table 11/11: `public.workspace_api_keys`
--     Scoped MCP / agent API keys. `key_hash` is excluded from authenticated
--     column grants; owners may view metadata and revoke/delete their own keys.
-- -----------------------------------------------------------------------------
DROP POLICY IF EXISTS "workspace_api_keys_select_own" ON public.workspace_api_keys;
CREATE POLICY "workspace_api_keys_select_own"
    ON public.workspace_api_keys
    FOR SELECT
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "workspace_api_keys_update_own" ON public.workspace_api_keys;
CREATE POLICY "workspace_api_keys_update_own"
    ON public.workspace_api_keys
    FOR UPDATE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    )
    WITH CHECK (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

DROP POLICY IF EXISTS "workspace_api_keys_delete_own" ON public.workspace_api_keys;
CREATE POLICY "workspace_api_keys_delete_own"
    ON public.workspace_api_keys
    FOR DELETE
    TO authenticated
    USING (
        workspace_id IN (
            SELECT w.id
            FROM public.workspaces w
            INNER JOIN public.users u ON u.id = w.owner_user_id
            WHERE u.auth_subject = (select auth.uid())::text
        )
    );

COMMIT;
