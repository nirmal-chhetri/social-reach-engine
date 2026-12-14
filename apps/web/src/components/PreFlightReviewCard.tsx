"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  Lock,
  Send,
  XCircle,
} from "lucide-react";
import {
  PLATFORM_CHAR_LIMITS,
  PLATFORM_LABELS,
  type PlatformKind,
  type PostReviewResponse,
  type VariantResponse,
} from "@/lib/types";

interface PreFlightReviewCardProps {
  post: PostReviewResponse;
  isBusy: boolean;
  onUpdateVariant: (
    platform: PlatformKind,
    patch: {
      is_enabled?: boolean;
      adapted_text?: string;
      title?: string;
      seo_keywords?: string[];
      alt_text?: string;
    }
  ) => Promise<void>;
  onPublish: (options: { scheduledFor?: string; executeNow: boolean }) => Promise<void>;
}

const STATUS_BADGE: Record<string, { label: string; tone: string }> = {
  DRAFT: { label: "Draft", tone: "bg-[var(--surface-subtle)] text-[var(--muted)]" },
  SCHEDULED: { label: "Scheduled", tone: "bg-blue-50 text-[var(--accent)]" },
  PENDING_MEDIA: { label: "Processing Media", tone: "bg-[var(--warn-bg)] text-[var(--warn)]" },
  READY_TO_PUBLISH: { label: "Ready", tone: "bg-blue-50 text-[var(--accent)]" },
  ARMING_FINALIZE: { label: "Publishing", tone: "bg-blue-50 text-[var(--accent)]" },
  PUBLISHED: { label: "Published", tone: "bg-[var(--ok-bg)] text-[var(--ok)]" },
  ASSISTED_READY: { label: "Intent Ready", tone: "bg-blue-50 text-[var(--accent)]" },
  UNKNOWN_OUTCOME: {
    label: "Verify Account",
    tone: "bg-[var(--warn-bg)] text-[var(--warn)]",
  },
  FAILED: { label: "Failed", tone: "bg-[var(--danger-bg)] text-[var(--danger)]" },
};

export function PreFlightReviewCard({
  post,
  isBusy,
  onUpdateVariant,
  onPublish,
}: PreFlightReviewCardProps) {
  const [activeTab, setActiveTab] = useState<"overview" | PlatformKind>("overview");
  const [scheduleInput, setScheduleInput] = useState<string>("");
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const [draftEdits, setDraftEdits] = useState<
    Record<string, { text?: string; title?: string; alt?: string; keywords?: string }>
  >({});

  const enabledVariants = post.variants.filter((v) => v.is_enabled);
  const blockingIssues = enabledVariants.flatMap((v) =>
    v.compatibility.errors.map((err) => ({ platform: v.platform, ...err }))
  );
  const warnings = enabledVariants.flatMap((v) =>
    v.compatibility.warnings.map((w) => ({ platform: v.platform, ...w }))
  );

  const primaryVariant = enabledVariants[0] ?? post.variants[0];
  const selectedVariant: VariantResponse | undefined =
    activeTab === "overview"
      ? undefined
      : post.variants.find((v) => v.platform === activeTab);

  const isExactLocked = post.mode === "EXACT";
  const isPostAlreadySent =
    enabledVariants.length > 0 &&
    enabledVariants.every((v) =>
      ["PUBLISHED", "ASSISTED_READY", "UNKNOWN_OUTCOME", "SCHEDULED"].includes(v.publish_status)
    );

  async function handleCopyText(id: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      // Clipboard unavailable in restricted context
    }
  }

  return (
    <section
      aria-labelledby="preflight-heading"
      className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-4">
        <div className="min-w-0">
          <h2 id="preflight-heading" className="text-balance text-lg font-semibold text-[var(--ink)]">
            Pre-Flight Review
          </h2>
          <p className="mt-1 text-sm text-[var(--muted)]">
            Mode:{" "}
            <span className="font-medium text-[var(--ink)]">
              {post.mode === "EXACT"
                ? "Post Exact (Verbatim)"
                : post.mode === "OPTIMIZE"
                  ? "Optimize for Reach"
                  : "AI Draft"}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="schedule-datetime" className="sr-only">
            Optional schedule time
          </label>
          <input
            id="schedule-datetime"
            name="scheduledFor"
            type="datetime-local"
            value={scheduleInput}
            onChange={(e) => setScheduleInput(e.target.value)}
            className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          />
          <button
            type="button"
            disabled={isBusy || blockingIssues.length > 0 || enabledVariants.length === 0}
            onClick={() =>
              onPublish({
                scheduledFor: scheduleInput ? new Date(scheduleInput).toISOString() : undefined,
                executeNow: !scheduleInput,
              })
            }
            className="inline-flex items-center gap-2 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white transition-[background-color,opacity] hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            {isBusy ? "Publishing…" : scheduleInput ? "Schedule Post" : "Publish Now"}
          </button>
        </div>
      </div>

      {/* Compatibility & Advisories */}
      {(blockingIssues.length > 0 || warnings.length > 0) && (
        <div className="mt-4 space-y-2" aria-live="polite">
          {blockingIssues.map((issue) => (
            <div
              key={`${issue.platform}-${issue.code}`}
              className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm"
            >
              <div className="flex items-start gap-2.5 text-[var(--danger)]">
                <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div>
                  <span className="font-semibold">{PLATFORM_LABELS[issue.platform]}:</span>{" "}
                  <span>{issue.message}</span>
                </div>
              </div>
              <button
                type="button"
                disabled={isBusy}
                onClick={() => onUpdateVariant(issue.platform, { is_enabled: false })}
                className="rounded border border-red-300 bg-white px-2.5 py-1 text-xs font-medium text-[var(--danger)] transition-[background-color] hover:bg-red-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Skip {PLATFORM_LABELS[issue.platform]}
              </button>
            </div>
          ))}

          {warnings.map((warn) => (
            <div
              key={`${warn.platform}-${warn.code}`}
              className="flex items-start gap-2.5 rounded-md border border-amber-200 bg-[var(--warn-bg)] px-4 py-2.5 text-sm text-[var(--warn)]"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div>
                <span className="font-semibold">{PLATFORM_LABELS[warn.platform]}:</span>{" "}
                <span>{warn.message}</span>
                {warn.suggested_action ? (
                  <span className="ml-1 text-xs opacity-90">({warn.suggested_action})</span>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Progressive Disclosure Platform Strip */}
      <div
        role="tablist"
        aria-label="Platform review tabs"
        className="mt-5 flex flex-wrap items-center gap-2 border-b border-[var(--border)] pb-3"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "overview"}
          onClick={() => setActiveTab("overview")}
          className={`rounded-md px-3 py-1.5 text-sm font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
            activeTab === "overview"
              ? "bg-[var(--ink)] text-white"
              : "bg-[var(--surface-subtle)] text-[var(--muted)] hover:text-[var(--ink)]"
          }`}
        >
          Unified Summary
        </button>

        {post.variants.map((variant) => {
          const badge = STATUS_BADGE[variant.publish_status] ?? STATUS_BADGE.DRAFT;
          const isSelected = activeTab === variant.platform;
          return (
            <button
              key={variant.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              onClick={() => setActiveTab(variant.platform)}
              className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-sm font-medium transition-[color,background-color,border-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                isSelected
                  ? "border-[var(--accent)] bg-blue-50 text-[var(--accent)]"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
              } ${!variant.is_enabled ? "opacity-55" : ""}`}
            >
              <span>{PLATFORM_LABELS[variant.platform]}</span>
              {!variant.is_enabled ? (
                <span className="text-xs text-[var(--muted)]">Skipped</span>
              ) : (
                <span className={`rounded px-1.5 py-0.5 text-xs ${badge?.tone ?? ""}`}>
                  {badge?.label ?? variant.publish_status}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Overview vs Single-Platform Editor */}
      {activeTab === "overview" && primaryVariant ? (
        <div className="mt-5 space-y-4">
          <div className="rounded-md border border-[var(--border)] bg-[var(--bg)] p-4">
            <div className="mb-2 flex items-center justify-between gap-2 text-xs text-[var(--muted)]">
              <span>
                Preview ({PLATFORM_LABELS[primaryVariant.platform]} ·{" "}
                <span className="font-mono-metrics">
                  {primaryVariant.adapted_text.length} /{" "}
                  {PLATFORM_CHAR_LIMITS[primaryVariant.platform]}
                </span>{" "}
                chars)
              </span>
              {isExactLocked ? (
                <span className="inline-flex items-center gap-1 font-medium text-[var(--ink)]">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Verbatim Exact Lock
                </span>
              ) : null}
            </div>
            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-[var(--ink)]">
              {primaryVariant.adapted_text || "Media-only post (no caption text)."}
            </p>
            {primaryVariant.seo_keywords.length > 0 ? (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {primaryVariant.seo_keywords.map((kw) => (
                  <span
                    key={kw}
                    className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 text-xs text-[var(--muted)]"
                  >
                    {kw}
                  </span>
                ))}
              </div>
            ) : null}
          </div>

          {/* Publish Status Outcomes */}
          <div className="grid gap-2.5 sm:grid-cols-2">
            {post.variants.map((v) => (
              <div
                key={v.id}
                className="flex items-center justify-between gap-3 rounded-md border border-[var(--border)] px-3.5 py-2.5 text-sm"
              >
                <div className="min-w-0">
                  <p className="font-medium text-[var(--ink)]">{PLATFORM_LABELS[v.platform]}</p>
                  <p className="truncate font-mono-metrics text-xs text-[var(--muted)]">
                    {!v.is_enabled
                      ? "Skipped"
                      : v.error_message || v.publish_status}
                  </p>
                </div>

                {v.publish_status === "ASSISTED_READY" && v.release_url ? (
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleCopyText(v.id, v.adapted_text)}
                      className="inline-flex items-center gap-1 rounded border border-[var(--border)] px-2 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      {copiedId === v.id ? "Copied" : "Copy"}
                    </button>
                    <a
                      href={v.release_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded bg-[var(--accent)] px-2.5 py-1 text-xs font-medium text-white hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      Open X Intent
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    </a>
                  </div>
                ) : v.release_url ? (
                  <a
                    href={v.release_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-[var(--accent)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    View Live
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  </a>
                ) : isPostAlreadySent && v.publish_status === "PUBLISHED" ? (
                  <CheckCircle2 className="h-4 w-4 text-[var(--ok)]" aria-hidden="true" />
                ) : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {/* Focused Single-Platform Editor */}
      {selectedVariant ? (
        <div className="mt-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm font-medium text-[var(--ink)]">
              <input
                type="checkbox"
                checked={selectedVariant.is_enabled}
                onChange={(e) =>
                  onUpdateVariant(selectedVariant.platform, { is_enabled: e.target.checked })
                }
                className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
              />
              Publish to {PLATFORM_LABELS[selectedVariant.platform]}
            </label>

            <span className="font-mono-metrics text-xs text-[var(--muted)]">
              {(draftEdits[selectedVariant.platform]?.text ?? selectedVariant.adapted_text).length}{" "}
              / {PLATFORM_CHAR_LIMITS[selectedVariant.platform]} chars
            </span>
          </div>

          {selectedVariant.platform === "youtube" ? (
            <div>
              <label
                htmlFor="variant-yt-title"
                className="mb-1 block text-sm font-medium text-[var(--ink)]"
              >
                YouTube Title
              </label>
              <input
                id="variant-yt-title"
                type="text"
                maxLength={100}
                value={draftEdits[selectedVariant.platform]?.title ?? selectedVariant.title ?? ""}
                onChange={(e) =>
                  setDraftEdits((prev) => ({
                    ...prev,
                    [selectedVariant.platform]: {
                      ...prev[selectedVariant.platform],
                      title: e.target.value,
                    },
                  }))
                }
                placeholder="Concise searchable title…"
                className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              />
            </div>
          ) : null}

          <div>
            <div className="mb-1 flex items-center justify-between">
              <label
                htmlFor="variant-text-editor"
                className="text-sm font-medium text-[var(--ink)]"
              >
                {PLATFORM_LABELS[selectedVariant.platform]} Copy
              </label>
              {isExactLocked ? (
                <span className="inline-flex items-center gap-1 text-xs text-[var(--muted)]">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  Locked by Exact Mode
                </span>
              ) : null}
            </div>
            <textarea
              id="variant-text-editor"
              rows={5}
              readOnly={isExactLocked}
              value={draftEdits[selectedVariant.platform]?.text ?? selectedVariant.adapted_text}
              onChange={(e) =>
                setDraftEdits((prev) => ({
                  ...prev,
                  [selectedVariant.platform]: {
                    ...prev[selectedVariant.platform],
                    text: e.target.value,
                  },
                }))
              }
              className={`w-full rounded-md border border-[var(--border)] px-3 py-2 text-sm leading-relaxed text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                isExactLocked ? "bg-[var(--bg)] text-[var(--muted)]" : "bg-[var(--surface)]"
              }`}
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="variant-keywords"
                className="mb-1 block text-sm font-medium text-[var(--ink)]"
              >
                Semantic SEO Keywords (comma-separated)
              </label>
              <input
                id="variant-keywords"
                type="text"
                value={
                  draftEdits[selectedVariant.platform]?.keywords ??
                  selectedVariant.seo_keywords.join(", ")
                }
                onChange={(e) =>
                  setDraftEdits((prev) => ({
                    ...prev,
                    [selectedVariant.platform]: {
                      ...prev[selectedVariant.platform],
                      keywords: e.target.value,
                    },
                  }))
                }
                placeholder="systems design, latency, observability…"
                className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              />
            </div>

            <div>
              <label
                htmlFor="variant-alt-text"
                className="mb-1 block text-sm font-medium text-[var(--ink)]"
              >
                Image Alt Text (Accessibility + Indexing)
              </label>
              <input
                id="variant-alt-text"
                type="text"
                maxLength={1000}
                value={draftEdits[selectedVariant.platform]?.alt ?? selectedVariant.alt_text ?? ""}
                onChange={(e) =>
                  setDraftEdits((prev) => ({
                    ...prev,
                    [selectedVariant.platform]: {
                      ...prev[selectedVariant.platform],
                      alt: e.target.value,
                    },
                  }))
                }
                placeholder="Describe key visual elements clearly…"
                className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              />
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="button"
              disabled={isBusy || !draftEdits[selectedVariant.platform]}
              onClick={async () => {
                const edit = draftEdits[selectedVariant.platform];
                if (!edit) return;
                await onUpdateVariant(selectedVariant.platform, {
                  ...(edit.text !== undefined && !isExactLocked ? { adapted_text: edit.text } : {}),
                  ...(edit.title !== undefined ? { title: edit.title } : {}),
                  ...(edit.alt !== undefined ? { alt_text: edit.alt } : {}),
                  ...(edit.keywords !== undefined
                    ? {
                        seo_keywords: edit.keywords
                          .split(",")
                          .map((s) => s.trim())
                          .filter(Boolean),
                      }
                    : {}),
                });
              }}
              className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color,opacity] hover:bg-[var(--surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Save Platform Override
            </button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
