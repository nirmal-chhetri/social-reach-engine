# ADR-0003: Direct Platform OAuth (Dev/Testing Mode) Over Paid Aggregator APIs

- **Status:** Accepted
- **Date:** 2026-12-14
- **Owners:** Engineering Lead

## Context
Publishing across LinkedIn, Instagram, Facebook Pages, YouTube, and TikTok can be built either via:
- **Option A:** Paid unified social API aggregators (e.g., Ayrshare starting at ~\$149–\$299/mo, SocialAPI.ai ~\$109/mo, Upload-Post ~\$24/mo, Zernio free up to 2 accounts).
- **Option B:** Direct platform OAuth 2.0 integrations wrapped behind an internal `SocialPlatformAdapter` interface, starting in each platform's free Developer/Testing Mode for Phase 1.

## Decision
We choose **Option B**: build direct OAuth 2.0 adapters (`LinkedInAdapter`, `InstagramAdapter`, `FacebookAdapter`, `YouTubeAdapter`, plus optional `TikTokDraftAdapter`) behind a strict `SocialPlatformAdapter` abstract interface in `apps/api`.

Platform Dev/Testing constraints are explicitly handled in product UX rather than bypassed:
- **LinkedIn (`w_member_social`):** Free and public immediately for personal profiles.
- **Meta (Instagram + Facebook Pages):** Free and 100% public in Development Mode for App Admin/Tester accounts (60-day token refresh daemon required).
- **YouTube Data API v3:** Free (100 uploads/day bucket within 10k units/day), but unverified projects created after July 28, 2020 force `videos.insert` to `private`; UX labels uploads cleanly as *"Uploaded as Private Draft — 1-tap publish in YouTube Studio"* until Phase 2 OAuth + Compliance Audit passes.
- **TikTok:** Uses Draft Inbox (`video.upload`) rather than unaudited `Direct Post` (`SELF_ONLY` lock).

## Consequences
- **Positive:**
  - **\$0/month** marginal API cost across Meta, LinkedIn, YouTube, and TikTok—no per-profile middleman tax.
  - Deep control over async container state machines, AI disclosure flags (`made_with_ai`), `.srt` caption tracks, and high-signal insights (sends, saves, retention).
  - Clean `SocialPlatformAdapter` abstraction still allows swapping in a unified API later for an individual niche network by modifying a single adapter class.
- **Negative / Trade-offs:**
  - Higher upfront adapter implementation effort vs. calling one REST aggregator.
  - Phase 2 multi-user public onboarding requires passing formal App Review / Compliance Audits for Meta, Google/YouTube, and TikTok.
