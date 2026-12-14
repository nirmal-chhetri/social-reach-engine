# ADR-0004: Assisted Web-Intent Publishing for X (Twitter) in Phase 1

- **Status:** Accepted
- **Date:** 2026-12-14
- **Owners:** Engineering Lead

## Context
Unlike Meta, LinkedIn, YouTube, and TikTok, X (Twitter) eliminated its free API write tier and enforces pay-per-use credits (~$0.005/read, ~$0.015/post write, and **~$0.20/post write containing a URL**). Funding prepaid X API credits violates the Phase 1 **\$0.00/month** constraint and creates severe unit-economics risk if generalized to free-tier SaaS users later.

## Decision
In Phase 1, X is integrated via an **`XAssistedIntentAdapter`** implementing `SocialPlatformAdapter`:
- Runs full compatibility checks (character count, link-penalty advisory suggesting moving external URLs to a reply, media compatibility warning).
- Generates `OPTIMIZE` / `GENERATE` variants or preserves `EXACT` text identically.
- Instead of calling X's paid write API, surfaces an **`ASSISTED_READY`** state in the Pre-Flight Review Card with **1-Click Copy + Open `https://twitter.com/intent/tweet?text=...`**, followed by an optional *"Paste Posted X URL"* field so the user can still record the post in history.
- Paid `XApiAdapter` execution is deferred strictly to Phase 2 metered/paid tiers.

## Consequences
- **Positive:**
  - **\$0.00** cost for X distribution in Phase 1 while keeping X hooks and copy optimization inside the single 3-step workflow.
  - Prevents surprise margin loss from the ~\$0.20/link-post API fee.
- **Negative / Trade-offs:**
  - Requires one manual browser click to submit on X and does not pull automated X API metrics in Phase 1 (user can optionally log manual metrics or wait until Phase 2).

