# PR/FAQ-001: Social Reach Engine — Distribution-First Cross-Platform Publishing & Reach Optimization

- **Status:** Draft for Review
- **Stage:** Stage 1 — Product Clarity ("Working Backwards")
- **Target Phase 1 Budget:** \$0/month (Personal Production Validation)

---

## 1. Press Release

**FOR IMMEDIATE RELEASE**

### Social Reach Engine Eliminates Cross-Platform Posting Burnout and "AI Slop" With One-Drop Compatibility, Data-Backed Optimization, and Closed-Loop Reach Analytics

**Creators and indie builders can now drop a video, image, link, or raw idea once, verify platform compatibility in seconds, and publish everywhere—either verbatim or optimized for each platform's discovery engine.**

Today, creators and solo operators face an unfair trade-off: spend hours manually reformatting hooks, aspect ratios, subtitles, and SEO keywords for Instagram, LinkedIn, YouTube, TikTok, Facebook, and X—or hand their voice over to generic "AI social tools" that spam robotic captions and 30-hashtag blocks audiences ignore.

**Social Reach Engine** flips the model from *AI content-mill* to **distribution-first reach engineering**:
1. **Simple 3-Step Flow:** Drop any asset (video, Shorts, image, link, or text) $\rightarrow$ review one unified Pre-Flight Card $\rightarrow$ click Publish or Auto-Schedule. Granular per-platform tabs stay out of the way until you expand them.
2. **Three Explicit Control Modes:** Choose **Exact Mode** (zero AI edits—your text and media go out verbatim, with only compatibility checks), **Optimize Mode** (default: platform-native opening hooks, semantic SEO keywords woven naturally into copy, Groq Whisper `.srt` video captions, and image `alt_text`), or **Generate Mode** (draft from scratch only when explicitly requested).
3. **Closed-Loop Reach Memory:** Instead of guessing what works, the engine captures post performance over time (`T+6h`, `24h`, `72h`, `7d`), weights real distribution signals (shares/sends, saves, comments, watch time) over vanity likes, and preserves your top-performing voice in `pgvector` style memory.

> *"I don't want an AI pretending to be me. I want to drop my raw work once, catch silly platform mistakes before posting, get smart reach tweaks when I ask for them, and see real numbers on what actually got shared."* — Target Solo Creator, Month-1 Validation

---

## 2. Customer FAQ

**Q1. Why not just use Buffer, Metricool, or ChatGPT?**
- **Buffer / Metricool** focus on scheduling calendars and charge per channel or require manual rewrites/repackaging per network. Their AI assistants do generic text rewriting without closed-loop learning from your own historical winners or automatic Whisper `.srt` subtitle + `alt_text` packaging.
- **ChatGPT + manual posting** produces cliché "AI slop" unless you maintain messy prompt templates, lacks direct upload/scheduling, and has zero memory of which post structures earned actual shares and watch time on each platform.

**Q2. Will the AI change my words without asking?**
No. **Exact Mode** is a strict invariant: your text is published byte-for-byte unchanged. Even in **Optimize Mode**, nothing publishes blindly—you see the proposed hook/keyword tweaks and compatibility alerts on one Pre-Flight Review Card before approving.

**Q3. Is the interface overwhelming like enterprise tools?**
No. By default, you see a single drop zone, a mode toggle (`Optimize` / `Exact` / `Draft`), and one Pre-Flight Review Card. Expanding individual platform tabs (LinkedIn, Instagram, YouTube, TikTok, X) is completely optional.

**Q4. Can I still customize just LinkedIn or just Instagram if I want to?**
Yes. Clicking any connected platform pill expands only that platform's variant editor (custom text, title, subtitles, or skip toggle) without forcing you to configure every network.

---

## 3. Internal & Technical FAQ (Unit Economics, API Gates & Risks)

**Q5. How do we operate Phase 1 (30-day validation on a brand-new account) at \$0/month?**
- **Frontend:** Next.js (App Router) on **Cloudflare Pages** (commercial use permitted on Free Tier, unlike Vercel Hobby).
- **Backend API & AI Orchestration:** Python 3.12 + FastAPI on **Oracle Cloud Always Free ARM** (`2 OCPU / 12 GB RAM`) or **Render Free** fallback.
- **Database + Vector Search:** **Neon Postgres + `pgvector`** (1 GB storage, 100 CU-hrs/mo, never permanently deletes after 30 days like Render Postgres or auto-pauses after 7 days like Supabase).
- **Media Storage:** **Cloudflare R2** (10 GB/mo storage, \$0 egress) with direct browser-to-R2 presigned uploads so large video files bypass backend RAM.
- **Durable Jobs:** **Upstash Redis** (500k commands/mo) + **Inngest** (50k runs/mo) or **Trigger.dev** (\$5 free compute).
- **AI & Subtitles:** **Google Gemini Free Tier** + **Groq Free Tier** (`whisper-large-v3-turbo`, 100 req/day and 2 hrs audio/day free).

**Q6. What hard platform API restrictions exist in Phase 1 before formal App Reviews?**
1. **X (Twitter):** Free write API tier no longer exists (pay-per-use credits: ~\$0.015/post, ~\$0.20/post with a link, ~\$0.005/read). *Phase 1 Mitigation:* **1-Click Assisted Web Intent** (`twitter.com/intent/tweet` + clipboard copy) at **\$0**.
2. **YouTube Data API v3:** Unverified Google Cloud projects created after July 28, 2020 have `videos.insert` **forced to `private`** even for test users (100 uploads/day bucket). *Phase 1 Mitigation:* Upload cleanly with optimized title/description/tags/`.srt` as a private draft + 1-tap publish in YouTube Studio while applying for Google OAuth + YouTube Compliance Audit for Phase 2.
3. **Meta (Instagram Reels/Images/Carousels + Facebook Pages):** Development Mode allows **\$0 public publishing** for Admin/Developer/Tester roles on Professional IG accounts linked to a FB Page (100 posts/24h cap, 60-day token expiry, requires public HTTPS media URLs served via R2).
4. **LinkedIn:** Personal profile posting (`w_member_social`) is **\$0 and self-serve immediately**; Company Pages require gated review.
5. **TikTok:** Unaudited `Direct Post` is restricted to `SELF_ONLY` (max 5 users/24h). *Phase 1 Mitigation:* Use Upload/Draft Inbox (`video.upload`) for 1-tap publish in TikTok mobile app until Phase 2 UI compliance audit.

**Q7. Why build multi-tenant from Day 1 if Phase 1 has only 1 user?**
Adding `workspace_id` across schema tables and encapsulating platforms behind `SocialPlatformAdapter` costs minimal effort up front and guarantees zero schema/architecture rewrite if Month-1 engagement justifies opening Phase 2 commercial SaaS tiers.

**Q8. What is the Month-1 Kill/Pivot Gate?**
If 30 days of consistent real-account publishing fails to demonstrate time savings (>50% faster cross-posting vs. manual workflow) or measurable lift in reach-weighted metrics (shares/sends, saves, retention, comments) under **Optimize Mode**, we pivot the wedge or halt commercialization before spending money on paid infrastructure or lengthy compliance audits.
