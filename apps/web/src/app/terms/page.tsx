import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Terms of Service — Social Reach Engine",
  description: "Terms governing use of Social Reach Engine workspaces, connected social channels, and publishing quotas.",
};

export default function TermsOfServicePage() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-[var(--ink)]">
              Terms of Service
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
            <h2 className="text-base font-semibold">1. Scope of Service</h2>
            <p className="text-[var(--muted)]">
              Social Reach Engine provides a cross-platform social publishing workbench allowing
              authorized users to draft, adapt, preview, schedule, and publish content across
              connected social channels, as well as review post engagement analytics.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">2. Account &amp; Content Responsibility</h2>
            <p className="text-[var(--muted)]">
              You retain full ownership of all text, images, video, and metadata you create or
              upload. You are solely responsible for ensuring that published content complies with
              applicable laws and the terms of every connected platform (including Meta, LinkedIn,
              YouTube, TikTok, and X). When using YouTube features, you agree to be bound by the
              YouTube Terms of Service.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">3. AI Modes &amp; BYOK Keys</h2>
            <p className="text-[var(--muted)]">
              Exact Mode publishes your verbatim text without AI modification. Optimize and Generate
              modes use large language models to propose platform-specific drafts that you must
              review before publishing. If you configure Bring-Your-Own-Key (BYOK) provider keys,
              API usage billed to those keys is governed by your direct agreement with Google or
              Groq.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">4. Plan Tiers &amp; Fair Use</h2>
            <p className="text-[var(--muted)]">
              Workspaces are subject to published plan limits for connected social accounts and
              daily shared AI preparation runs (with Exact Mode remaining unlimited and BYOK keys
              bypassing shared AI quotas). Automated abuse, spam publishing, or attempts to bypass
              rate limits may result in workspace suspension.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">5. Availability &amp; Disclaimers</h2>
            <p className="text-[var(--muted)]">
              Publishing delivery depends on third-party social network API availability and
              platform review policies. The service is provided &ldquo;as is&rdquo; without
              warranties of uninterrupted delivery or guaranteed algorithmic reach.
            </p>
          </section>
        </div>

        <footer className="mt-8 flex flex-wrap items-center gap-4 border-t border-[var(--border)] pt-4 text-xs text-[var(--muted)]">
          <Link href="/" className="hover:text-[var(--ink)] hover:underline">
            Home
          </Link>
          <Link href="/privacy" className="hover:text-[var(--ink)] hover:underline">
            Privacy Policy
          </Link>
          <Link href="/data-deletion" className="hover:text-[var(--ink)] hover:underline">
            Data Deletion
          </Link>
        </footer>
      </div>
    </main>
  );
}
