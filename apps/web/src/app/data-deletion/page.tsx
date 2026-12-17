import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Data Deletion Instructions — Social Reach Engine",
  description: "How to disconnect social channels, purge BYOK API keys, or request full workspace data deletion.",
};

export default function DataDeletionPage() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-[var(--ink)]">
              User Data Deletion Instructions
            </h1>
            <p className="mt-1 text-xs text-[var(--muted)]">
              Social Reach Engine · Self-Service &amp; Full Workspace Removal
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
            <h2 className="text-base font-semibold">1. Disconnect a Social Channel Immediately</h2>
            <p className="text-[var(--muted)]">
              To stop Social Reach Engine from accessing any connected Facebook Page, Instagram
              Business account, LinkedIn profile, YouTube channel, or TikTok account:
            </p>
            <ol className="list-decimal space-y-1 pl-5 text-[var(--muted)]">
              <li>Open the Social Reach Engine workbench.</li>
              <li>
                In the <strong>Connected Channels</strong> bar at the top of the workspace, click
                the disconnect (<strong>×</strong>) icon next to the channel you want to remove.
              </li>
              <li>
                Stored OAuth tokens for that channel are immediately deactivated and removed from
                active publishing workflows.
              </li>
            </ol>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">2. Purge Stored BYOK API Keys</h2>
            <p className="text-[var(--muted)]">
              Open <strong>AI Keys (BYOK)</strong> in the top navigation bar and click{" "}
              <strong>Purge all keys</strong> (or <strong>Clear</strong> beside an individual
              provider) to erase encrypted Gemini or Groq keys from your workspace immediately.
            </p>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">3. Revoke Access Directly on Third-Party Platforms</h2>
            <ul className="list-disc space-y-1 pl-5 text-[var(--muted)]">
              <li>
                <strong>Facebook / Instagram (Meta):</strong> Go to Facebook Settings &rarr;
                Security and Login &rarr; Business Integrations, select{" "}
                <em>Social Reach Engine</em>, and click <strong>Remove</strong>.
              </li>
              <li>
                <strong>Google / YouTube:</strong> Visit your Google Account Permissions page
                (Third-party apps &amp; services) and revoke access for{" "}
                <em>Social Reach Engine</em>.
              </li>
              <li>
                <strong>LinkedIn:</strong> Open LinkedIn Settings &rarr; Data Privacy &rarr;
                Permitted Services and remove <em>Social Reach Engine</em>.
              </li>
              <li>
                <strong>TikTok:</strong> Open TikTok Settings &rarr; Security and permissions &rarr;
                Manage app permissions and remove <em>Social Reach Engine</em>.
              </li>
            </ul>
          </section>

          <section className="space-y-2">
            <h2 className="text-base font-semibold">4. Request Complete Workspace Deletion</h2>
            <p className="text-[var(--muted)]">
              To permanently delete your workspace record, post drafts, uploaded media assets, style
              memory, and analytics history, send a deletion request from your registered workspace
              email address to the workspace administrator with subject line{" "}
              <code className="rounded bg-[var(--bg)] px-1.5 py-0.5 text-xs text-[var(--ink)]">
                Delete Social Reach Engine Workspace
              </code>
              . Complete deletion requests are processed within 7 days.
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
          <Link href="/terms" className="hover:text-[var(--ink)] hover:underline">
            Terms of Service
          </Link>
        </footer>
      </div>
    </main>
  );
}
