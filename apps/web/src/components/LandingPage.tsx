"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  CalendarClock,
  Check,
  Copy,
  Film,
  KeyRound,
  Lock,
  ShieldCheck,
  SlidersHorizontal,
  Terminal,
} from "lucide-react";
import { BrandMark, PlatformIcon } from "@/components/PlatformIcon";
import { getApiBaseUrl } from "@/lib/api";
import { PRICING_TIERS } from "@/lib/checkout";
import type { PlatformKind } from "@/lib/types";

type ProofTabId = "exact" | "optimize" | "mcp";

const SUPPORTED_PLATFORMS: readonly { platform: PlatformKind; label: string; detail: string }[] = [
  { platform: "linkedin", label: "LinkedIn", detail: "Direct OAuth" },
  { platform: "instagram", label: "Instagram Reels", detail: "Cover & Frame Offset" },
  { platform: "facebook", label: "Facebook Pages", detail: "Multi-Page Select" },
  { platform: "youtube", label: "YouTube Shorts", detail: "SRT & AI Disclosure" },
  { platform: "tiktok", label: "TikTok", detail: "Draft Inbox Upload" },
  { platform: "x", label: "X", detail: "Assisted ($0)" },
];

const MCP_SNIPPET = `POST /mcp HTTP/1.1
Authorization: Bearer sre_mcp_<scoped_draft_key>
Content-Type: application/json

{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "prepare_post",
    "arguments": {
      "mode": "EXACT",
      "raw_text": "Episode 14: built with AI video + verified pre-flight.",
      "target_platforms": ["tiktok", "youtube", "instagram"],
      "made_with_ai": true
    }
  }
}`;

const FAQS: readonly { question: string; answer: string }[] = [
  {
    question: "How does Post Exact guarantee zero AI rewriting?",
    answer:
      "When a post is prepared in Exact Mode, the backend enforces a strict byte-for-byte invariant: adapted_text must match your raw_text verbatim. Platform compatibility warnings and one-click skips still appear, while AI copy rewriting is completely blocked.",
  },
  {
    question: "Can I really use the Free tier without paying for managed AI?",
    answer:
      "Yes. Free includes 3 connected social channels, unlimited Exact Mode publishing, and 20 managed AI runs/day. If you add your own Google Gemini or Groq API key in AI Keys (BYOK), shared daily AI caps are bypassed immediately.",
  },
  {
    question: "Why does TikTok upload to Draft Inbox instead of forcing direct live posting?",
    answer:
      "TikTok's unaudited Content Posting API routes uploads directly into your TikTok Draft Inbox so you can preview audio, attach trending sounds, verify AI-generated labels, and publish safely without risking account flags or unapproved API blocks.",
  },
  {
    question: "Can an AI coding agent accidentally publish live via MCP?",
    answer:
      "No. Scoped Workspace API keys default to read + draft only, leaving publish unchecked unless you explicitly opt in. Even with draft keys, agents can prepare posts, attach packaging metadata, and queue drafts for your Pre-Flight Review without going live.",
  },
  {
    question: "How are my OAuth tokens and BYOK keys protected or deleted?",
    answer:
      "Every OAuth token and BYOK key is encrypted at rest with workspace-bound AES-256-GCM, and MCP keys are stored as one-way HMAC-SHA256 digests. You can disconnect any channel, purge BYOK keys, or revoke MCP keys in one click inside Studio.",
  },
];

export function LandingPage() {
  const [activeProofTab, setActiveProofTab] = useState<ProofTabId>("exact");
  const [copiedMcp, setCopiedMcp] = useState(false);

  // Legacy Supabase root redirect safety net: forward #access_token=... directly to /studio
  // Also pre-warm the free-tier API backend silently on deployed origins while the visitor reads /
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.location.hash.includes("access_token=")) {
      window.location.replace(`/studio${window.location.hash}`);
      return;
    }
    const host = window.location.hostname;
    if (host !== "localhost" && host !== "127.0.0.1") {
      void fetch(`${getApiBaseUrl()}/healthz`, { mode: "no-cors" }).catch(() => {});
    }
  }, []);

  async function handleCopyMcpSnippet() {
    if (typeof navigator === "undefined" || !navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(MCP_SNIPPET);
      setCopiedMcp(true);
      window.setTimeout(() => setCopiedMcp(false), 2000);
    } catch {
      // Ignore clipboard failures in restricted contexts
    }
  }

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-[var(--ink)] focus:px-3 focus:py-2 focus:text-sm focus:text-white"
      >
        Skip to main content
      </a>

      {/* Sticky Top Header */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-2.5 sm:gap-4 sm:px-6 sm:py-3">
          <Link
            href="/"
            className="flex min-w-0 items-center gap-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] sm:gap-2.5"
          >
            <BrandMark className="h-7 w-7 shrink-0 sm:h-8 sm:w-8" />
            <span
              className="truncate text-[14px] font-semibold tracking-tight text-[var(--ink)] sm:text-[15px]"
              translate="no"
            >
              Social Reach Engine
            </span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden items-center gap-6 text-sm text-[var(--muted)] md:flex">
            <a href="#workflow" className="transition-colors hover:text-[var(--ink)]">
              Workflow
            </a>
            <a href="#mcp" className="transition-colors hover:text-[var(--ink)]">
              MCP
            </a>
            <a href="#pricing" className="transition-colors hover:text-[var(--ink)]">
              Pricing
            </a>
            <a href="#faq" className="transition-colors hover:text-[var(--ink)]">
              FAQ
            </a>
          </nav>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Link
              href="/studio"
              className="whitespace-nowrap rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] sm:px-3 sm:text-[13px]"
            >
              Sign In
            </Link>
            <Link
              href="/studio?mode=signup"
              className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg bg-[var(--accent)] px-2.5 py-1.5 text-[12px] font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] sm:gap-1.5 sm:px-3.5 sm:text-[13px]"
            >
              <span className="sm:hidden">Open Studio</span>
              <span className="hidden sm:inline">Open Studio Free</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </div>

        {/* Compact mobile quick-jump bar */}
        <nav
          aria-label="Mobile section navigation"
          className="flex items-center justify-around border-t border-[var(--border)] bg-[var(--bg)]/80 px-3 py-1.5 text-xs font-medium text-[var(--muted)] md:hidden"
        >
          <a href="#workflow" className="px-2 py-0.5 transition-colors hover:text-[var(--ink)]">
            Workflow
          </a>
          <a href="#mcp" className="px-2 py-0.5 transition-colors hover:text-[var(--ink)]">
            MCP
          </a>
          <a href="#pricing" className="px-2 py-0.5 transition-colors hover:text-[var(--ink)]">
            Pricing
          </a>
          <a href="#faq" className="px-2 py-0.5 transition-colors hover:text-[var(--ink)]">
            FAQ
          </a>
        </nav>
      </header>

      <main id="main-content">
        {/* Hero + Interactive Pre-Flight Proof Card */}
        <section className="mx-auto max-w-6xl px-4 pb-12 pt-12 sm:px-6 sm:pt-16">
          <div className="grid items-start gap-8 lg:grid-cols-12">
            <div className="space-y-6 lg:col-span-6">
              <div className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium text-[var(--muted)]">
                <span className="h-1.5 w-1.5 rounded-full bg-[var(--ok)]" aria-hidden="true" />
                <span>Creator Workbench + Short-Form Packaging + MCP Server</span>
              </div>

              <h1 className="text-3xl font-semibold tracking-tight text-[var(--ink)] sm:text-4xl sm:leading-[1.15]">
                Publish everywhere without surrendering creative control.
              </h1>

              <p className="max-w-xl text-base leading-relaxed text-[var(--muted)]">
                Drop your post or 9:16 AI video once. Lock copy verbatim in{" "}
                <strong className="font-semibold text-[var(--ink)]">Exact Mode</strong> or adapt per
                platform with style memory, inspect every compatibility check pre-flight, schedule
                atomically, or connect your pipeline over{" "}
                <code className="font-mono-metrics rounded bg-[var(--surface)] px-1.5 py-0.5 text-[13px] text-[var(--ink)]">
                  /mcp
                </code>
                .
              </p>

              <div className="flex flex-wrap items-center gap-3">
                <Link
                  href="/studio?mode=signup"
                  className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Start Free in Studio
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
                <a
                  href="#pricing"
                  className="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2.5 text-sm font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  View Pricing
                </a>
              </div>

              {/* Supported Platforms Strip */}
              <div className="pt-2">
                <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted)]">
                  Supported Distribution Targets
                </p>
                <ul className="mt-2.5 flex flex-wrap gap-2">
                  {SUPPORTED_PLATFORMS.map((item) => (
                    <li
                      key={item.platform}
                      className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs"
                    >
                      <PlatformIcon
                        platform={item.platform}
                        colored={item.platform !== "x"}
                        className="h-3.5 w-3.5"
                      />
                      <span className="font-medium text-[var(--ink)]">{item.label}</span>
                      <span className="text-[var(--muted)]">· {item.detail}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            {/* Interactive Mode & Pre-Flight Proof Card */}
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_2px_8px_rgba(15,23,42,0.04)] lg:col-span-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-4 py-3">
                <span className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  Interactive Pre-Flight Preview
                </span>
                <div
                  role="tablist"
                  aria-label="Preview modes"
                  className="flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-1"
                >
                  <button
                    type="button"
                    role="tab"
                    id="proof-tab-exact"
                    aria-selected={activeProofTab === "exact"}
                    aria-controls="proof-panel-exact"
                    onClick={() => setActiveProofTab("exact")}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                      activeProofTab === "exact"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Post Exact
                  </button>
                  <button
                    type="button"
                    role="tab"
                    id="proof-tab-optimize"
                    aria-selected={activeProofTab === "optimize"}
                    aria-controls="proof-panel-optimize"
                    onClick={() => setActiveProofTab("optimize")}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                      activeProofTab === "optimize"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Optimize
                  </button>
                  <button
                    type="button"
                    role="tab"
                    id="proof-tab-mcp"
                    aria-selected={activeProofTab === "mcp"}
                    aria-controls="proof-panel-mcp"
                    onClick={() => setActiveProofTab("mcp")}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                      activeProofTab === "mcp"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    MCP Agent Call
                  </button>
                </div>
              </div>

              <div className="p-4 sm:p-5">
                {activeProofTab === "exact" ? (
                  <div
                    role="tabpanel"
                    id="proof-panel-exact"
                    aria-labelledby="proof-tab-exact"
                    className="space-y-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 rounded-md border border-emerald-200 bg-[var(--ok-bg)] px-2.5 py-1 text-xs font-medium text-[var(--ok)]">
                        <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                        Verbatim Exact Lock — 0 AI rewrites
                      </span>
                      <span className="font-mono-metrics text-xs text-[var(--muted)]">
                        adapted_text === raw_text
                      </span>
                    </div>

                    <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3.5 text-sm leading-relaxed text-[var(--ink)]">
                      &ldquo;Shipped our AI short-form workflow: 1 upload, verified captions, zero
                      rewrites unless I ask.&rdquo;
                    </div>

                    <div className="space-y-2 text-xs">
                      <div className="flex items-center justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2">
                        <span className="inline-flex items-center gap-2 font-medium text-[var(--ink)]">
                          <PlatformIcon platform="linkedin" colored className="h-3.5 w-3.5" />
                          LinkedIn
                        </span>
                        <span className="font-mono-metrics text-[var(--ok)]">READY · 94 / 3000 chars</span>
                      </div>
                      <div className="flex items-center justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2">
                        <span className="inline-flex items-center gap-2 font-medium text-[var(--ink)]">
                          <PlatformIcon platform="x" className="h-3.5 w-3.5 text-[var(--ink)]" />
                          X Assisted Intent
                        </span>
                        <span className="font-mono-metrics text-[var(--ok)]">READY · $0 API cost</span>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-[var(--warn-bg)] px-3 py-2">
                        <span className="inline-flex items-center gap-2 font-medium text-[var(--warn)]">
                          <PlatformIcon platform="instagram" colored className="h-3.5 w-3.5" />
                          Instagram requires media asset
                        </span>
                        <span className="rounded border border-amber-300 bg-[var(--surface)] px-2 py-0.5 font-medium text-[var(--ink)]">
                          1-click Skip Instagram
                        </span>
                      </div>
                    </div>
                  </div>
                ) : activeProofTab === "optimize" ? (
                  <div
                    role="tabpanel"
                    id="proof-panel-optimize"
                    aria-labelledby="proof-tab-optimize"
                    className="space-y-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--ink)]">
                        <Film className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                        Short-Form Video Packaging
                      </span>
                      <span className="font-mono-metrics text-xs text-[var(--ok)]">
                        1080×1920 · 42s · 9:16
                      </span>
                    </div>

                    <div className="grid gap-2.5 sm:grid-cols-2">
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 text-xs">
                        <div className="flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                          <PlatformIcon platform="youtube" colored className="h-3.5 w-3.5" />
                          YouTube Shorts
                        </div>
                        <ul className="mt-2 space-y-1 text-[var(--muted)]">
                          <li className="font-mono-metrics">· Whisper .srt attached</li>
                          <li className="font-mono-metrics">· containsSyntheticMedia: true</li>
                          <li className="font-mono-metrics">· Custom cover ≤ 2 MB</li>
                        </ul>
                      </div>

                      <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 text-xs">
                        <div className="flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                          <PlatformIcon platform="instagram" colored className="h-3.5 w-3.5" />
                          Reels &amp; TikTok Inbox
                        </div>
                        <ul className="mt-2 space-y-1 text-[var(--muted)]">
                          <li className="font-mono-metrics">· Reels thumb_offset_ms: 4500</li>
                          <li className="font-mono-metrics">· TikTok chunked FILE_UPLOAD</li>
                          <li className="font-mono-metrics">· Draft Inbox safe review</li>
                        </ul>
                      </div>
                    </div>

                    <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] px-3 py-2 text-xs text-[var(--muted)]">
                      Every platform adaptation stays editable before publish—with single-channel
                      override saves and fresh-post state isolation.
                    </div>
                  </div>
                ) : (
                  <div
                    role="tabpanel"
                    id="proof-panel-mcp"
                    aria-labelledby="proof-tab-mcp"
                    className="space-y-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ink)]">
                        <Terminal className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                        Streamable HTTP <code className="font-mono-metrics">/mcp</code> &amp; local{" "}
                        <code className="font-mono-metrics">stdio</code>
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleCopyMcpSnippet()}
                        className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                      >
                        {copiedMcp ? (
                          <>
                            <Check className="h-3 w-3 text-[var(--ok)]" aria-hidden="true" />
                            Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" aria-hidden="true" />
                            Copy
                          </>
                        )}
                      </button>
                    </div>
                    <pre className="overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 font-mono-metrics text-[11px] leading-relaxed text-[var(--ink)]">
                      <code>{MCP_SNIPPET}</code>
                    </pre>
                    <p className="text-xs text-[var(--muted)]">
                      Scoped keys default to <code className="font-mono-metrics">read + draft</code>{" "}
                      so AI pipelines can prepare drafts and batch schedules safely.
                    </p>
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Three Core Pillars */}
        <section id="workflow" className="border-t border-[var(--border)] bg-[var(--surface)] py-14">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold uppercase tracking-wide text-[var(--accent)]">
                Built for Real Publishing Workflows
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-[var(--ink)]">
                Three steps from raw asset to scheduled distribution
              </h2>
              <p className="mt-2 text-sm text-[var(--muted)]">
                Drop your content once, inspect every platform rule in a unified pre-flight review,
                and schedule or publish with zero surprises.
              </p>
            </div>

            <div className="mt-8 grid gap-5 md:grid-cols-3">
              <article className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-6">
                <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--surface)] text-[var(--accent)]">
                  <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-[var(--ink)]">
                  Strict Creator Control
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-[var(--muted)]">
                  Choose <strong className="font-medium text-[var(--ink)]">Post Exact</strong> for a
                  hard byte-for-byte verbatim lock,{" "}
                  <strong className="font-medium text-[var(--ink)]">Optimize</strong> to adapt hooks
                  from your style memory, or{" "}
                  <strong className="font-medium text-[var(--ink)]">Generate</strong> from bullets
                  or links.
                </p>
              </article>

              <article className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-6">
                <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--surface)] text-[var(--accent)]">
                  <Film className="h-4 w-4" aria-hidden="true" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-[var(--ink)]">
                  Short-Form &amp; AI-Video Ready
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-[var(--muted)]">
                  Client-side 9:16 video probing, one-click Groq Whisper{" "}
                  <code className="font-mono-metrics text-xs">.srt</code> captions, YouTube Shorts
                  thumbnails + <code className="font-mono-metrics text-xs">made_with_ai</code>{" "}
                  disclosures, Reels cover frames, and TikTok Draft Inbox uploads.
                </p>
              </article>

              <article className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-6">
                <div className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--surface)] text-[var(--accent)]">
                  <CalendarClock className="h-4 w-4" aria-hidden="true" />
                </div>
                <h3 className="mt-4 text-base font-semibold text-[var(--ink)]">
                  Visual Calendar &amp; Batch Queue
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-[var(--muted)]">
                  Plan releases on a timezone-aware Month &amp; Week calendar, schedule batches
                  atomically with daily or Mon/Wed/Fri cadences, reschedule in one click, or pull
                  slots back to drafts cleanly.
                </p>
              </article>
            </div>
          </div>
        </section>

        {/* MCP & Agent-Callable Section */}
        <section id="mcp" className="border-t border-[var(--border)] py-14">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <div className="grid items-center gap-8 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 sm:p-8 lg:grid-cols-12">
              <div className="space-y-4 lg:col-span-7">
                <p className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--accent)]">
                  <Terminal className="h-3.5 w-3.5" aria-hidden="true" />
                  Model Context Protocol (MCP)
                </p>
                <h2 className="text-2xl font-semibold tracking-tight text-[var(--ink)]">
                  Plug your AI video pipeline or coding agent straight into your publishing studio
                </h2>
                <p className="text-sm leading-relaxed text-[var(--muted)]">
                  Generate scoped workspace API keys inside Studio and connect Antigravity, Cursor,
                  Claude Desktop, or custom automation scripts over stateless Streamable HTTP{" "}
                  <code className="font-mono-metrics text-xs text-[var(--ink)]">/mcp</code> or local{" "}
                  <code className="font-mono-metrics text-xs text-[var(--ink)]">stdio</code>.
                </p>
                <ul className="grid gap-2 pt-1 text-xs text-[var(--ink)] sm:grid-cols-2">
                  <li className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 shrink-0 text-[var(--ok)]" aria-hidden="true" />
                    <span>
                      Granular <code className="font-mono-metrics">read / draft / publish</code>{" "}
                      scopes
                    </span>
                  </li>
                  <li className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 shrink-0 text-[var(--ok)]" aria-hidden="true" />
                    <span>Zero raw key retention after creation</span>
                  </li>
                  <li className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 shrink-0 text-[var(--ok)]" aria-hidden="true" />
                    <span>Copy-ready config snippets for major MCP clients</span>
                  </li>
                  <li className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 shrink-0 text-[var(--ok)]" aria-hidden="true" />
                    <span>Idempotent batch scheduling &amp; pre-flight checks</span>
                  </li>
                </ul>
              </div>

              <div className="space-y-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4 lg:col-span-5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-[var(--ink)]">Available MCP Tool Surface</span>
                  <span className="font-mono-metrics text-[var(--muted)]">HTTP + stdio</span>
                </div>
                <ul className="divide-y divide-[var(--border)] font-mono-metrics text-xs">
                  <li className="flex items-center justify-between py-2">
                    <span className="text-[var(--ink)]">prepare_post</span>
                    <span className="text-[var(--muted)]">scope: draft</span>
                  </li>
                  <li className="flex items-center justify-between py-2">
                    <span className="text-[var(--ink)]">update_post_variant</span>
                    <span className="text-[var(--muted)]">scope: draft</span>
                  </li>
                  <li className="flex items-center justify-between py-2">
                    <span className="text-[var(--ink)]">batch_schedule_posts</span>
                    <span className="text-[var(--muted)]">scope: draft</span>
                  </li>
                  <li className="flex items-center justify-between py-2">
                    <span className="text-[var(--ink)]">publish_post</span>
                    <span className="text-[var(--warn)]">scope: publish</span>
                  </li>
                  <li className="flex items-center justify-between py-2">
                    <span className="text-[var(--ink)]">get_analytics_overview</span>
                    <span className="text-[var(--muted)]">scope: read</span>
                  </li>
                </ul>
                <Link
                  href="/studio?mode=signup"
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Generate Your First Scoped MCP Key
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
            </div>
          </div>
        </section>

        {/* Transparent Pricing */}
        <section id="pricing" className="border-t border-[var(--border)] bg-[var(--surface)] py-14">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold uppercase tracking-wide text-[var(--accent)]">
                Transparent Pricing
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-[var(--ink)]">
                Start free with BYOK. Upgrade only when your channels grow.
              </h2>
              <p className="mt-2 text-sm text-[var(--muted)]">
                Every tier includes Exact Mode, Short-Form Packaging, Visual Calendar, and the MCP
                Server. Plan limits map directly to backend workspace enforcement.
              </p>
            </div>

            <div className="mt-8 grid gap-5 lg:grid-cols-3">
              {PRICING_TIERS.map((tier) => {
                const isPopular = tier.id === "pro";
                return (
                  <div
                    key={tier.id}
                    data-testid={`pricing-card-${tier.id}`}
                    className={`flex flex-col justify-between rounded-xl border p-6 ${
                      isPopular
                        ? "border-[var(--accent)] bg-[var(--surface)] shadow-[0_4px_16px_rgba(29,78,216,0.08)]"
                        : "border-[var(--border)] bg-[var(--bg)]"
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-base font-semibold text-[var(--ink)]">{tier.name}</h3>
                        {tier.badge ? (
                          <span className="rounded-md bg-[var(--accent)]/10 px-2 py-0.5 text-[11px] font-semibold text-[var(--accent)]">
                            {tier.badge}
                          </span>
                        ) : null}
                      </div>

                      <div className="mt-4 flex items-baseline gap-1">
                        <span className="font-mono-metrics tabular-nums text-3xl font-semibold tracking-tight text-[var(--ink)]">
                          {tier.priceMonthly}
                        </span>
                        <span className="text-sm text-[var(--muted)]">{tier.cadence}</span>
                      </div>

                      <p className="mt-2 text-xs leading-relaxed text-[var(--muted)]">
                        {tier.tagline}
                      </p>

                      <div className="mt-4 space-y-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2.5 font-mono-metrics tabular-nums text-xs">
                        <div className="text-[var(--ink)]">{tier.accountsLimit}</div>
                        <div className="text-[var(--muted)]">{tier.aiRunsLimit}</div>
                      </div>

                      <ul className="mt-4 space-y-2 text-xs text-[var(--ink)]">
                        {tier.highlights.map((feature) => (
                          <li key={feature} className="flex items-start gap-2">
                            <Check
                              className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--ok)]"
                              aria-hidden="true"
                            />
                            <span>{feature}</span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="mt-6 pt-2">
                      <Link
                        href={tier.studioHref}
                        className={`inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-4 py-2.5 text-sm font-medium transition-[background-color,border-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                          isPopular
                            ? "bg-[var(--accent)] text-white hover:bg-[var(--accent-hover)]"
                            : "border border-[var(--border)] bg-[var(--surface)] text-[var(--ink)] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)]"
                        }`}
                      >
                        {tier.ctaLabel}
                        <ArrowRight className="h-4 w-4" aria-hidden="true" />
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-4 py-3 text-xs text-[var(--muted)]">
              <span>
                Secure LemonSqueezy &amp; Razorpay checkout · Instant HMAC-SHA256 webhook
                activation · Cancel anytime.
              </span>
              <span className="font-mono-metrics text-[var(--ink)]">
                No hidden API markups · Bring your own Gemini/Groq keys on any tier
              </span>
            </div>
          </div>
        </section>

        {/* Security Architecture Strip */}
        <section className="border-t border-[var(--border)] py-10">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <div className="grid gap-4 md:grid-cols-3">
              <div className="flex items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent)]" aria-hidden="true" />
                <div>
                  <h3 className="text-sm font-semibold text-[var(--ink)]">
                    AES-256-GCM Token Vault
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[var(--muted)]">
                    OAuth tokens and BYOK keys are encrypted with per-workspace AAD and never
                    returned in plaintext after saving.
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <KeyRound
                  className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent)]"
                  aria-hidden="true"
                />
                <div>
                  <h3 className="text-sm font-semibold text-[var(--ink)]">
                    Hashed Scoped MCP Keys
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[var(--muted)]">
                    API keys are stored strictly as HMAC-SHA256 digests with least-privilege scopes
                    and instant revocation.
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <ShieldCheck
                  className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent)]"
                  aria-hidden="true"
                />
                <div>
                  <h3 className="text-sm font-semibold text-[var(--ink)]">
                    Workspace Tenant Isolation
                  </h3>
                  <p className="mt-1 text-xs leading-relaxed text-[var(--muted)]">
                    Every query is scoped by <code className="font-mono-metrics">workspace_id</code>{" "}
                    with Supabase Row-Level Security and signed billing webhooks.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Creator FAQ */}
        <section id="faq" className="border-t border-[var(--border)] bg-[var(--surface)] py-14">
          <div className="mx-auto max-w-4xl px-4 sm:px-6">
            <h2 className="text-2xl font-semibold tracking-tight text-[var(--ink)]">
              Frequently Asked Questions
            </h2>
            <dl className="mt-6 divide-y divide-[var(--border)] rounded-xl border border-[var(--border)] bg-[var(--bg)]">
              {FAQS.map((item) => (
                <div key={item.question} className="p-5">
                  <dt className="text-sm font-semibold text-[var(--ink)]">{item.question}</dt>
                  <dd className="mt-2 text-sm leading-relaxed text-[var(--muted)]">
                    {item.answer}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-[var(--border)] bg-[var(--bg)] py-8">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 text-xs text-[var(--muted)] sm:px-6">
          <div className="flex items-center gap-2">
            <BrandMark className="h-5 w-5 shrink-0" />
            <span className="font-medium text-[var(--ink)]">Social Reach Engine</span>
          </div>

          <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-5">
            <Link href="/studio" className="hover:text-[var(--ink)] hover:underline">
              Studio
            </Link>
            <a href="#pricing" className="hover:text-[var(--ink)] hover:underline">
              Pricing
            </a>
            <Link href="/privacy" className="hover:text-[var(--ink)] hover:underline">
              Privacy Policy
            </Link>
            <Link href="/terms" className="hover:text-[var(--ink)] hover:underline">
              Terms of Service
            </Link>
            <Link href="/data-deletion" className="hover:text-[var(--ink)] hover:underline">
              Data Deletion
            </Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
