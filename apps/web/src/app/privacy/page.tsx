import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Privacy Policy — Social Reach Engine",
  description: "How Social Reach Engine collects, encrypts, uses, and deletes workspace and connected social account data.",
};

export default function PrivacyPolicyPage() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-[var(--ink)]">
              Privacy Policy
            </h1>
            <p className="mt-1 text-xs text-[var(--muted)]">
              Social Reach Engine · Effective December 2026
            </p>
          </div>
          <Link
            href="/studio"
            className="inline-flex items-center rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            Back to Studio
          </Link>
        </div>

        <div className="mt-6 space-y-6 text-sm leading-relaxed text-[var(--ink)]">
          <section className="space-y-2">
            <h2 className="text-base font-semibold">1. Information We Collect</h2>
            <p className="text-[var(--muted)]">
              When you create a workspace or connect social media channels, Social Reach Engine
              stores only the data required to operate cross-platform publishing and performance
              analytics:
            </p>
            <ul className="list-disc space-y-1 pl-5 text-[var(--muted)]">
              <li>Workspace account details (email address and display name).</li>
              <li>
                OAuth 2.0 access tokens, refresh tokens, and channel identifiers (LinkedIn,
                Instagram Business, Facebook Pages, YouTube channels, and TikTok accounts) you
                explicitly authorize.
              </li>
              <li>
                Post drafts, platform overrides, scheduling metadata, uploaded media assets, and
                post-level performance metrics retrieved from connected channels.
              </li>
              <li>
                Optional Bring-Your-Own-Key (BYOK) AI provider API keys (Google Gemini or Groq) if
                you choose to supply them.
              </li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">2. Encryption &amp; Tenant Isolation</h2>
            <p className="text-[var(--muted)]">
              All OAuth tokens and optional BYOK provider keys are encrypted at rest using
              AES-256-GCM with per-workspace Additional Authenticated Data (AAD). Plaintext secrets
              are never returned to the browser after saving and are redacted from structured
              application logs.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">3. How We Use Data</h2>
            <p className="text-[var(--muted)]">
              We use your data strictly to prepare post drafts, publish user-approved content to
              your selected social accounts, and synchronize channel engagement insights back to
              your workspace. We never sell personal data, run third-party advertising trackers, or
              publish content without your explicit action or scheduled instruction.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">4. Third-Party Platform APIs</h2>
            <p className="text-[var(--muted)]">
              Connecting third-party platforms relies on their official APIs, including Meta Graph
              API (Facebook Pages and Instagram Business), LinkedIn API, YouTube API Services, and
              the TikTok Content Posting API (Draft Inbox). Use of YouTube integrations is also
              governed by the Google Privacy Policy and YouTube Terms of Service. You can revoke API
              access at any time directly inside Social Reach Engine or via each platform&apos;s
              security settings.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">5. Data Retention &amp; Deletion</h2>
            <p className="text-[var(--muted)]">
              Disconnecting a channel removes its active OAuth credentials from publishing workflows
              immediately. Temporary media assets are automatically cleaned up after publishing
              windows expire. For step-by-step account and data deletion instructions, visit our{" "}
              <Link
                href="/data-deletion"
                className="font-medium text-[var(--accent)] underline underline-offset-2"
              >
                Data Deletion page
              </Link>
              .
            </p>
          </section>
        </div>

        <footer className="mt-8 flex flex-wrap items-center gap-4 border-t border-[var(--border)] pt-4 text-xs text-[var(--muted)]">
          <Link href="/" className="hover:text-[var(--ink)] hover:underline">
            Home
          </Link>
          <Link href="/terms" className="hover:text-[var(--ink)] hover:underline">
            Terms of Service
          </Link>
          <Link href="/data-deletion" className="hover:text-[var(--ink)] hover:underline">
            Data Deletion
          </Link>
        </footer>
      </div>
    </main>
  );
}
