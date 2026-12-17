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
import { NativePreviewMockup } from "@/components/NativePreviewMockup";
import { PlatformIcon } from "@/components/PlatformIcon";
import { VariantPackagingControls } from "@/components/ShortFormPackagingPanel";
import {
  PLATFORM_CHAR_LIMITS,
  PLATFORM_LABELS,
  type PlatformKind,
  type PostReviewResponse,
  type SocialAccountSummary,
  type UploadedMediaSummary,
  type VariantResponse,
} from "@/lib/types";

interface PreFlightReviewCardProps {
  post: PostReviewResponse;
  workspaceName: string;
  accounts?: SocialAccountSummary[];
  uploadedMedia: UploadedMediaSummary[];
  localVideoFile?: File | null;
  isBusy: boolean;
  onUploadCoverImage?: (file: File) => Promise<string | null>;
  onUpdateVariant: (
    variantId: string,
    patch: {
      is_enabled?: boolean;
      adapted_text?: string;
      title?: string;
      seo_keywords?: string[];
      alt_text?: string;
      cover_asset_id?: string | null;
      clear_cover?: boolean;
      thumb_offset_ms?: number | null;
      clear_thumb_offset?: boolean;
    }
  ) => Promise<boolean>;
  onPublish: (options: { scheduledFor?: string; executeNow: boolean }) => Promise<void>;
}

const STATUS_META: Record<string, { label: string; dot: string; pill: string }> = {
  DRAFT: {
    label: "Draft",
    dot: "bg-slate-400",
    pill: "bg-[var(--surface-subtle)] text-[var(--muted)]",
  },
  SCHEDULED: {
    label: "Scheduled",
    dot: "bg-[var(--accent)]",
    pill: "bg-blue-50 text-[var(--accent)]",
  },
  PENDING_MEDIA: {
    label: "Processing",
    dot: "bg-amber-500",
    pill: "bg-[var(--warn-bg)] text-[var(--warn)]",
  },
  READY_TO_PUBLISH: {
    label: "Ready",
    dot: "bg-[var(--accent)]",
    pill: "bg-blue-50 text-[var(--accent)]",
  },
  ARMING_FINALIZE: {
    label: "Publishing",
    dot: "bg-[var(--accent)]",
    pill: "bg-blue-50 text-[var(--accent)]",
  },
  PUBLISHED: {
    label: "Published",
    dot: "bg-[var(--ok)]",
    pill: "bg-[var(--ok-bg)] text-[var(--ok)]",
  },
  ASSISTED_READY: {
    label: "Intent ready",
    dot: "bg-[var(--accent)]",
    pill: "bg-blue-50 text-[var(--accent)]",
  },
  UNKNOWN_OUTCOME: {
    label: "Verify live",
    dot: "bg-amber-500",
    pill: "bg-[var(--warn-bg)] text-[var(--warn)]",
  },
  FAILED: {
    label: "Failed",
    dot: "bg-[var(--danger)]",
    pill: "bg-[var(--danger-bg)] text-[var(--danger)]",
  },
};

export function PreFlightReviewCard({
  post,
  workspaceName,
  accounts = [],
  uploadedMedia,
  localVideoFile = null,
  isBusy,
  onUploadCoverImage,
  onUpdateVariant,
  onPublish,
}: PreFlightReviewCardProps) {
  const [activeTab, setActiveTab] = useState<"overview" | string>("overview");
  const [scheduleInput, setScheduleInput] = useState<string>("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [draftEdits, setDraftEdits] = useState<
    Record<string, { text?: string; title?: string; alt?: string; keywords?: string }>
  >({});

  const accountsById = new Map(accounts.map((a) => [a.account_id, a]));
  const platformCounts = new Map<PlatformKind, number>();
  const platformIndexById = new Map<string, number>();
  for (const v of post.variants) {
    const nextIdx = (platformCounts.get(v.platform) ?? 0) + 1;
    platformCounts.set(v.platform, nextIdx);
    platformIndexById.set(v.id, nextIdx);
  }

  function getAccountDisplayName(variant: VariantResponse): string | null {
    if (variant.account_label) return variant.account_label;
    if (variant.social_account_id) {
      return accountsById.get(variant.social_account_id)?.display_name ?? null;
    }
    return null;
  }

  function getVariantDisplayLabel(variant: VariantResponse): string {
    const base = PLATFORM_LABELS[variant.platform];
    const accountName = getAccountDisplayName(variant);
    const hasMultiple = (platformCounts.get(variant.platform) ?? 0) > 1;
    if (hasMultiple) {
      return accountName
        ? `${base} · ${accountName}`
        : `${base} #${platformIndexById.get(variant.id) ?? 1}`;
    }
    return accountName ? `${base} · ${accountName}` : base;
  }

  const enabledVariants = post.variants.filter((v) => v.is_enabled);
  const blockingIssues = enabledVariants.flatMap((v) =>
    v.compatibility.errors.map((err) => ({
      variantId: v.id,
      platform: v.platform,
      label: getVariantDisplayLabel(v),
      ...err,
    }))
  );
  const warnings = enabledVariants.flatMap((v) =>
    v.compatibility.warnings.map((w) => ({
      variantId: v.id,
      platform: v.platform,
      label: getVariantDisplayLabel(v),
      ...w,
    }))
  );

  // Pick the first error-free enabled channel for the summary preview (fallback to first enabled/any)
  const primaryVariant =
    enabledVariants.find((v) => v.compatibility.errors.length === 0) ??
    enabledVariants[0] ??
    post.variants[0];

  const selectedVariant: VariantResponse | undefined =
    activeTab === "overview"
      ? undefined
      : post.variants.find((v) => v.id === activeTab);

  const selectedAccountName = selectedVariant ? getAccountDisplayName(selectedVariant) : null;
  const selectedVariantLabel = selectedVariant ? getVariantDisplayLabel(selectedVariant) : "";
  const currentDraft = selectedVariant ? draftEdits[selectedVariant.id] : undefined;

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

  const gridColsClass =
    post.variants.length >= 3 ? "sm:grid-cols-2 lg:grid-cols-3" : "sm:grid-cols-2";

  return (
    <section
      aria-labelledby="preflight-heading"
      className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 id="preflight-heading" className="text-balance text-lg font-semibold text-[var(--ink)]">
              Pre-Flight Review
            </h2>
            <span className="inline-flex items-center gap-1 rounded-md bg-[var(--surface-subtle)] px-2 py-0.5 text-xs font-medium text-[var(--ink)]">
              {isExactLocked ? <Lock className="h-3 w-3" aria-hidden="true" /> : null}
              {post.mode === "EXACT"
                ? "Verbatim Exact Lock"
                : post.mode === "OPTIMIZE"
                  ? "Optimize for Reach"
                  : "AI Draft"}
            </span>
          </div>
          <p className="mt-1 text-xs text-[var(--muted)]">
            {enabledVariants.length} channel{enabledVariants.length === 1 ? "" : "s"} active
            {blockingIssues.length > 0
              ? ` · ${blockingIssues.length} blocker${blockingIssues.length === 1 ? "" : "s"} to resolve`
              : " · ready to distribute"}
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
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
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
            className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white transition-[background-color,opacity] hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <Send className="h-4 w-4" aria-hidden="true" />
            {isBusy ? "Publishing…" : scheduleInput ? "Schedule Post" : "Publish Now"}
          </button>
        </div>
      </div>

      {/* Inline Compatibility Blockers & Warnings */}
      {(blockingIssues.length > 0 || warnings.length > 0) && (
        <div className="mt-4 space-y-2" aria-live="polite">
          {blockingIssues.map((issue) => (
            <div
              key={`${issue.variantId}-${issue.code}`}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm"
            >
              <div className="flex items-start gap-2.5 text-[var(--danger)]">
                <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div>
                  <span className="font-semibold">{issue.label}:</span>{" "}
                  <span>{issue.message}</span>
                </div>
              </div>
              <button
                type="button"
                disabled={isBusy}
                onClick={() => onUpdateVariant(issue.variantId, { is_enabled: false })}
                className="rounded-md border border-red-300 bg-white px-2.5 py-1 text-xs font-medium text-[var(--danger)] transition-[background-color] hover:bg-red-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Skip {issue.label}
              </button>
            </div>
          ))}

          {warnings.map((warn) => (
            <div
              key={`${warn.variantId}-${warn.code}`}
              className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-[var(--warn-bg)] px-4 py-2.5 text-sm text-[var(--warn)]"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div>
                <span className="font-semibold">{warn.label}:</span>{" "}
                <span>{warn.message}</span>
                {warn.suggested_action ? (
                  <span className="ml-1 text-xs opacity-90">({warn.suggested_action})</span>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Progressive Disclosure Channel Strip */}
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
          className={`rounded-md px-3 py-1.5 text-[13px] font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
            activeTab === "overview"
              ? "bg-[var(--ink)] text-white"
              : "bg-[var(--surface-subtle)] text-[var(--muted)] hover:text-[var(--ink)]"
          }`}
        >
          Unified Summary
        </button>

        {post.variants.map((variant) => {
          const meta = STATUS_META[variant.publish_status] ?? STATUS_META.DRAFT;
          const isSelected = activeTab === variant.id;
          const accountName = getAccountDisplayName(variant);
          const hasMultiple = (platformCounts.get(variant.platform) ?? 0) > 1;
          const disambiguator = accountName
            ? accountName
            : hasMultiple
              ? `#${platformIndexById.get(variant.id) ?? 1}`
              : null;
          return (
            <button
              key={variant.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              onClick={() => setActiveTab(variant.id)}
              className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-[13px] font-medium transition-[color,background-color,border-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                isSelected
                  ? "border-[var(--accent)] bg-blue-50/70 text-[var(--accent)]"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
              } ${!variant.is_enabled ? "opacity-55" : ""}`}
            >
              <PlatformIcon platform={variant.platform} colored={variant.is_enabled} />
              <span>{PLATFORM_LABELS[variant.platform]}</span>
              {disambiguator ? (
                <span className="max-w-[140px] truncate text-xs font-normal text-[var(--muted)]">
                  · {disambiguator}
                </span>
              ) : null}
              {!variant.is_enabled ? (
                <span className="text-[11px] text-[var(--muted)]">Skipped</span>
              ) : (
                <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] ${meta?.pill ?? ""}`}>
                  {meta?.label ?? "Draft"}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Unified Summary View: Native Preview + Balanced Status Grid */}
      {activeTab === "overview" && primaryVariant ? (
        <div className="mt-5 space-y-5">
          <NativePreviewMockup
            variant={primaryVariant}
            workspaceName={getAccountDisplayName(primaryVariant) ?? workspaceName}
            media={uploadedMedia}
          />

          <div className={`grid gap-3 ${gridColsClass}`}>
            {post.variants.map((v) => {
              const meta = STATUS_META[v.publish_status] ?? STATUS_META.DRAFT;
              const accountName = getAccountDisplayName(v);
              const hasMultiple = (platformCounts.get(v.platform) ?? 0) > 1;
              return (
                <div
                  key={v.id}
                  className="flex flex-col justify-between gap-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg)]/60 p-3.5 text-sm"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <PlatformIcon
                        platform={v.platform}
                        colored={v.is_enabled}
                        className="h-4 w-4 shrink-0"
                      />
                      <div className="min-w-0 leading-tight">
                        <p className="truncate font-medium text-[var(--ink)]">
                          {PLATFORM_LABELS[v.platform]}
                        </p>
                        {accountName || hasMultiple ? (
                          <p className="truncate text-xs text-[var(--muted)]">
                            {accountName ?? `Account #${platformIndexById.get(v.id) ?? 1}`}
                          </p>
                        ) : null}
                      </div>
                    </div>
                    {isPostAlreadySent && v.publish_status === "PUBLISHED" ? (
                      <CheckCircle2 className="h-4 w-4 text-[var(--ok)]" aria-hidden="true" />
                    ) : (
                      <span
                        className={`inline-flex items-center gap-1.5 text-xs ${
                          !v.is_enabled ? "text-[var(--muted)]" : "text-[var(--ink)]"
                        }`}
                      >
                        <span
                          aria-hidden="true"
                          className={`h-1.5 w-1.5 rounded-full ${
                            !v.is_enabled ? "bg-slate-300" : meta?.dot ?? "bg-slate-400"
                          }`}
                        />
                        {!v.is_enabled ? "Skipped" : meta?.label ?? "Draft"}
                      </span>
                    )}
                  </div>

                  <p className="truncate text-xs text-[var(--muted)]">
                    {!v.is_enabled
                      ? "Excluded from this run"
                      : v.error_message ||
                        (v.compatibility.errors.length > 0
                          ? v.compatibility.errors[0]?.message
                          : `${v.adapted_text.length} / ${PLATFORM_CHAR_LIMITS[v.platform]} chars`)}
                  </p>

                  {v.publish_status === "ASSISTED_READY" && v.release_url ? (
                    <div className="flex items-center gap-2 pt-0.5">
                      <button
                        type="button"
                        onClick={() => handleCopyText(v.id, v.adapted_text)}
                        className="inline-flex items-center gap-1 rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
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
                      className="inline-flex items-center gap-1 text-xs font-medium text-[var(--accent)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      View Live
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    </a>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Single-Variant Split Editor + Live Native Mockup */}
      {selectedVariant ? (
        <div className="mt-5 grid gap-6 lg:grid-cols-[1.15fr_0.85fr]">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm font-medium text-[var(--ink)]">
                <input
                  type="checkbox"
                  checked={selectedVariant.is_enabled}
                  onChange={(e) =>
                    onUpdateVariant(selectedVariant.id, { is_enabled: e.target.checked })
                  }
                  className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
                />
                Publish to {selectedVariantLabel}
              </label>

              <span className="font-mono-metrics text-xs text-[var(--muted)]">
                {(currentDraft?.text ?? selectedVariant.adapted_text).length}{" "}
                / {PLATFORM_CHAR_LIMITS[selectedVariant.platform]} chars
              </span>
            </div>

            {selectedVariant.platform === "youtube" ? (
              <div>
                <label
                  htmlFor="variant-yt-title"
                  className="mb-1 block text-[13px] font-medium text-[var(--ink)]"
                >
                  YouTube Title
                </label>
                <input
                  id="variant-yt-title"
                  type="text"
                  maxLength={100}
                  value={currentDraft?.title ?? selectedVariant.title ?? ""}
                  onChange={(e) =>
                    setDraftEdits((prev) => ({
                      ...prev,
                      [selectedVariant.id]: {
                        ...prev[selectedVariant.id],
                        title: e.target.value,
                      },
                    }))
                  }
                  placeholder="Concise searchable title…"
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                />
              </div>
            ) : null}

            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <label
                    htmlFor="variant-text-editor"
                    className="text-[13px] font-medium text-[var(--ink)]"
                  >
                    {PLATFORM_LABELS[selectedVariant.platform]} Copy
                  </label>
                  {selectedAccountName ? (
                    <span className="rounded bg-[var(--surface-subtle)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--muted)]">
                      {selectedAccountName}
                    </span>
                  ) : null}
                </div>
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
                value={currentDraft?.text ?? selectedVariant.adapted_text}
                onChange={(e) =>
                  setDraftEdits((prev) => ({
                    ...prev,
                    [selectedVariant.id]: {
                      ...prev[selectedVariant.id],
                      text: e.target.value,
                    },
                  }))
                }
                className={`w-full rounded-lg border border-[var(--border)] px-3 py-2 text-sm leading-relaxed text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                  isExactLocked ? "bg-[var(--bg)] text-[var(--muted)]" : "bg-[var(--surface)]"
                }`}
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="variant-keywords"
                  className="mb-1 block text-[13px] font-medium text-[var(--ink)]"
                >
                  Semantic SEO Keywords
                </label>
                <input
                  id="variant-keywords"
                  type="text"
                  value={currentDraft?.keywords ?? selectedVariant.seo_keywords.join(", ")}
                  onChange={(e) =>
                    setDraftEdits((prev) => ({
                      ...prev,
                      [selectedVariant.id]: {
                        ...prev[selectedVariant.id],
                        keywords: e.target.value,
                      },
                    }))
                  }
                  placeholder="systems design, latency…"
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                />
              </div>

              <div>
                <label
                  htmlFor="variant-alt-text"
                  className="mb-1 block text-[13px] font-medium text-[var(--ink)]"
                >
                  Image Alt Text
                </label>
                <input
                  id="variant-alt-text"
                  type="text"
                  maxLength={1000}
                  value={currentDraft?.alt ?? selectedVariant.alt_text ?? ""}
                  onChange={(e) =>
                    setDraftEdits((prev) => ({
                      ...prev,
                      [selectedVariant.id]: {
                        ...prev[selectedVariant.id],
                        alt: e.target.value,
                      },
                    }))
                  }
                  placeholder="Describe key visuals clearly…"
                  className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                />
              </div>
            </div>

            {onUploadCoverImage ? (
              <VariantPackagingControls
                variant={selectedVariant}
                videoMedia={uploadedMedia.find((m) => m.mime_type.startsWith("video/")) ?? null}
                localVideoFile={localVideoFile}
                isBusy={isBusy}
                onUploadCoverImage={onUploadCoverImage}
                onUpdateVariant={onUpdateVariant}
              />
            ) : null}

            <div className="flex justify-end">
              <button
                type="button"
                disabled={isBusy || !currentDraft}
                onClick={async () => {
                  const edit = draftEdits[selectedVariant.id];
                  if (!edit) return;
                  const saved = await onUpdateVariant(selectedVariant.id, {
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
                  if (saved) {
                    setDraftEdits((prev) => {
                      const next = { ...prev };
                      delete next[selectedVariant.id];
                      return next;
                    });
                  }
                }}
                className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color,opacity] hover:bg-[var(--surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Save Platform Override
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-xs font-medium text-[var(--muted)]">Live Feed Preview</p>
            <NativePreviewMockup
              variant={selectedVariant}
              workspaceName={selectedAccountName ?? workspaceName}
              media={uploadedMedia}
              overrideText={currentDraft?.text}
              overrideTitle={currentDraft?.title}
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}
