# RFC-005: TikTok Draft Inbox Adapter & Short-Form Video Packaging

- **Status:** Accepted for Implementation
- **Date:** 2026-12-17
- **Target Cost:** \$0.00/month (Render Free 512 MB RAM safe; zero server-side `ffmpeg`)

## 1. Overview & Motivation
Short-form AI-video growth depends on reliable cross-posting to **TikTok**, **YouTube Shorts**, and **Instagram Reels** with platform-native packaging: accurate aspect/duration checks, `.srt` subtitles, custom cover thumbnails / frame offsets, and `made_with_ai` disclosures—without exceeding Render Free's 512 MB RAM / 0.1 CPU limits.

## 2. Additive Schema, Migration (`0004_short_form_packaging`) & Supabase RLS
- `media_assets` already persists `width`, `height`, `duration_sec`, and `subtitle_r2_key`—no migration required on `media_assets`.
- Add two nullable, reversible columns on `post_variants`:
  - `cover_asset_id` (`UUID`, nullable, FK → `media_assets.id` `ON DELETE SET NULL`, partial index `WHERE cover_asset_id IS NOT NULL`)
  - `thumb_offset_ms` (`Integer`, nullable, `CHECK (thumb_offset_ms IS NULL OR thumb_offset_ms >= 0)`)
- **RLS & Tenant Security:** `apps/api/supabase/rls_policies.sql` enforces `cover_asset_id` (when non-null) belongs to the same `workspace_id` in `public.media_assets`; `PostService.update_variant` enforces the exact same cross-tenant check server-side.
- **Backwards-Compatible Media Metadata:** `POST /v1/media/{asset_id}/complete` accepts an optional JSON body (`width`, `height`, `duration_sec`) probed client-side via HTML5 `<video preload="metadata">`.

## 3. TikTok Content Posting API v2 (Draft Inbox)
- **OAuth v2 PKCE (`OAuthService`):**
  - Authorize: `https://www.tiktok.com/v2/auth/authorize/` using `client_key` (not `client_id`), `scope=user.info.basic,video.upload`, PKCE `S256`.
  - Token Exchange & Refresh: `POST https://open.tiktokapis.com/v2/oauth/token/` (`application/x-www-form-urlencoded`). Refresh rotates `refresh_token`, persisted atomically by `TokenMaintenanceService`.
  - User Profile: `GET https://open.tiktokapis.com/v2/user/info/?fields=open_id,display_name`.
- **Chunked `FILE_UPLOAD` (`TikTokAdapter`):**
  - `initiate_publish` → `POST https://open.tiktokapis.com/v2/post/publish/inbox/video/init/` (`source: "FILE_UPLOAD"`), avoiding TikTok's R2/B2 domain-ownership verification blocker.
  - Floor-division chunking per TikTok v2 spec: if `video_size <= 10 MB`, `chunk_size = video_size`, `total_chunk_count = 1`; else `chunk_size = 10 MB`, `total_chunk_count = video_size // chunk_size` (final chunk carries remainder `< 20 MB`, well under TikTok's 128 MB cap and Render Free's 512 MB RAM ceiling).
  - Returned `upload_url` is validated against an HTTPS TikTok host allowlist (`*.tiktokapis.com`, `*.tiktokcdn*.com`) before streaming.
  - `finalize_publish` streams bounded chunks via `PUT {upload_url}` with `Content-Range: bytes {start}-{end}/{total}` and transitions to `PENDING_MEDIA`.
  - `check_status` polls `POST https://open.tiktokapis.com/v2/post/publish/status/fetch/` (`PROCESSING_UPLOAD` → `PENDING_MEDIA`; `SEND_TO_USER_INBOX` / `PUBLISH_COMPLETE` → `PUBLISHED` with TikTok Studio link + inbox note; `FAILED` → `FAILED`).

## 4. YouTube Shorts & Instagram Reels Packaging
- **YouTube (`YouTubeAdapter` + `youtube.force-ssl` OAuth scope):**
  - After video upload returns `video_id`, best-effort attach:
    1. `.srt` captions via multipart `POST https://www.googleapis.com/upload/youtube/v3/captions?uploadType=multipart&part=snippet`.
    2. Custom JPEG/PNG thumbnail (`<= 2 MB`) via `POST https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={video_id}`.
  - **Non-Fatal Packaging Invariant:** Any `4xx`/`5xx` on captions or thumbnail NEVER marks the published video `FAILED`; warnings are recorded in `pending_data["packaging_warnings"]` and surfaced on `VariantResponse`.
- **Instagram Reels (`InstagramAdapter`):**
  - For single-video `media_type=REELS`, passes SSRF-validated `cover_url` (JPEG `<= 8 MB`) when a custom cover is set, else passes `thumb_offset` (ms) when `thumb_offset_ms` is set.

## 5. Short-Form Compatibility & Zero-Cost Browser UX
- `compatibility.py`: TikTok (`video/*` required, max `600s`, landscape warning, Draft Inbox notice), YouTube (updated **180s** Shorts vertical/square window, missing `.srt` suggestion, JPEG/PNG `<= 2 MB` thumbnail check), Instagram Reels (`3s–900s` bounds, `>90s` & landscape warnings, JPEG `<= 8 MB` cover & `thumb_offset_ms` bounds).
- Client-side `videoPackaging.ts` probes `width`/`height`/`duration_sec` and captures `<= 2 MB` JPEG cover frames via `<video>` + `<canvas>` with guaranteed `URL.revokeObjectURL` cleanup.
- `ShortFormPackagingPanel.tsx` displays video specs, `.srt` status, and Reels/YouTube cover controls only when a video is attached.
- Static export parity: `apps/web/src/app/integrations/social/[platform]/page.tsx` includes `"tiktok"` in `generateStaticParams()`.
