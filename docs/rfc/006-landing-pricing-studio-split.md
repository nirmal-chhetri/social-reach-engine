# RFC 006 — Public Landing Page, Pricing / Checkout Funnel & `/studio` Route Split

- **Status:** Accepted
- **Date:** 2026-12-17
- **Slice:** 4 of 4 (Pre-Deploy Conversion & Route Architecture)
- **Related:** `apps/api/src/sre/api/routes/billing.py`, `apps/api/src/sre/services/byok.py`, `apps/web/src/lib/checkout.ts`, `apps/web/src/components/StudioWorkspace.tsx`, `apps/web/src/components/LandingPage.tsx`

---

## 1. Objective

Turn the root URL (`/`) into a fast, static-exported **Public Landing Page & Pricing Funnel** engineered for creators and AI-video builders while moving the authenticated Social Reach Studio cleanly to **`/studio`**. Preserve \$0/month static hosting on Cloudflare Pages (`output: "export"`), strict workspace-attributed checkout integrity, and zero broken OAuth/auth/legal redirects post-deploy.

---

## 2. Route Architecture & Static Export Contract

| Route | Purpose | Export Artifact (`output: "export"`) |
| :--- | :--- | :--- |
| `/` | Public Landing Page, interactive Mode/MCP Proof Card, Pricing, Security Strip, FAQ | `apps/web/out/index.html` |
| `/studio` | Authenticated Social Reach Studio (`Compose`, `Queue`, `Analytics`, `BYOK & Plan`, `MCP & Keys`) | `apps/web/out/studio.html` / `out/studio/index.html` |
| `/integrations/social/[platform]` | Static-generated OAuth callback handoff (`linkedin`, `instagram`, `facebook`, `youtube`, `tiktok`) | `apps/web/out/integrations/social/*/index.html` |
| `/privacy`, `/terms`, `/data-deletion` | Legal & platform compliance disclosures (Meta, LinkedIn, YouTube, TikTok, X) | Static HTML pages |

Client navigation hooks (`useSearchParams`) inside `/studio` are wrapped in React `<Suspense>` so `next build` under `output: "export"` completes with zero dynamic-rendering bailouts.

---

### Studio attachment review

Each attachment can be removed from the composer without deleting stored files or modifying existing drafts or scheduled posts. Starting an upload or removing an attachment closes the current review. Prepare a fresh review to publish the updated selection. Attachment changes and review preparation must not overlap with publishing or each other.

## 3. Post-Deploy Redirect Inventory

Every redirect target is migrated explicitly so no login or social connection drops back on the marketing page:

1. **Social OAuth Callbacks (`apps/web/src/components/OAuthCallbackHandler.tsx`):**
   - Backend `apps/api/src/sre/services/oauth.py` continues redirecting to `{frontend_url}/integrations/social/{platform}`.
   - Upon completion (single-channel or Meta multi-channel selection), `OAuthCallbackHandler` redirects to `/studio?connected={platform}`.
   - Cancel and error recovery links point to `/studio`.
2. **Supabase Google OAuth (`apps/web/src/components/StudioWorkspace.tsx`):**
   - `handleGoogleSignIn()` sets `redirect_to` to `${window.location.origin}/studio` (preserving `?upgrade=pro|agency` when active).
   - **Production note:** Add `https://<domain>/studio` to the Supabase project's Redirect URLs allowlist during deployment.
   - Supabase can return a callback failure in the query, the fragment, or both. Remove authentication parameters from browser history on receipt. Show a fixed recovery message with email sign-in available. Keep unrelated Studio navigation parameters. Never render provider error descriptions, which may contain a Google authorization code.
3. **Legacy Root Hash Guard (`apps/web/src/components/LandingPage.tsx`):**
   - A lightweight client `useEffect` detects `#access_token=...` fragments on `/` (in case an OAuth provider falls back to the root Site URL) and forwards directly via `window.location.replace("/studio" + window.location.hash)`.
4. **Legal & Compliance Pages (`/privacy`, `/terms`, `/data-deletion`):**
   - `"Back to Studio"` links point to `/studio`; footers also include a `"Home"` link to `/`.
   - Privacy Policy, Terms of Service, and Data Deletion explicitly disclose **TikTok** (TikTok Content Posting API Draft Inbox) alongside Meta, LinkedIn, YouTube, and X.

---

## 4. Pricing Alignment & Billing Trust Boundary

Frontend pricing metadata (`apps/web/src/lib/checkout.ts`) is the single source of truth shared between `/` and `ByokSettingsModal` and matches backend `PLAN_TIER_LIMITS` (`apps/api/src/sre/services/byok.py`) verbatim:

| Tier | Display Price | Connected Channels | Managed AI Runs / Day | Studio Deep Link |
| :--- | :--- | :--- | :--- | :--- |
| **Free** | `$0/mo` | 3 accounts | 20/day (unlimited with BYOK Gemini/Groq) | `/studio?mode=signup` |
| **Pro** | `$12/mo` | 25 accounts | 500/day (+ optional BYOK override) | `/studio?upgrade=pro` |
| **Agency** | `$39/mo` | 100 accounts | 5,000/day (+ optional BYOK override) | `/studio?upgrade=agency` |

### Checkout Attribution & Security Invariants
- **No Unauthenticated Orphaning:** Clicking `"Upgrade to Pro"` or `"Upgrade to Agency"` on `/` routes through `/studio?upgrade=pro|agency`. Logged-out visitors are prompted to sign in or create a workspace first (with a clear upgrade intent banner); once `workspaceId` resolves, `ByokSettingsModal` opens automatically with the requested tier highlighted and a workspace-attributed checkout URL.
- **LemonSqueezy Hosted Checkout Attribution:** `buildCheckoutUrl()` validates `https:` protocol (rejecting malformed or non-HTTPS URLs) and appends `checkout[custom][workspace_id]`, `checkout[custom][plan_tier]`, and optional `checkout[email]` matching `POST /v1/billing/webhooks/lemonsqueezy`.
- **Razorpay `payment_link.paid` Hardening:** `POST /v1/billing/webhooks/razorpay` additionally accepts `payment_link.paid` events and reads `payload.payment_link.entity.notes` (`workspace_id`, `plan_tier`, `plan_name`) and `description` alongside subscription/payment notes.
- **Zero Client-Side Plan Spoofing:** Returning to `/studio?billing=success` polls `GET /v1/workspaces/byok` up to 3 times to reflect webhook-verified `Workspace.plan_tier`. Client URL parameters never unlock paid quotas or mutate plan state.

---

## 5. Verification Plan

1. Backend: `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` (including Razorpay `payment_link.paid` upgrade & idempotent replay test).
2. Frontend: `tsc --noEmit`, `eslint`, `next build` (`output: "export"` confirming `/` and `/studio` static artifacts).
3. E2E: All 4 existing Studio specs updated to `/studio` + new `apps/web/tests/e2e/landing-pricing.spec.ts` (6 Playwright specs passing).
4. Codemap: `python scripts/build_codemap.py --check` (`CODEMAP_OK`).
