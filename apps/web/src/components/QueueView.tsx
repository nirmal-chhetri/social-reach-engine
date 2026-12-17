"use client";

import { useMemo, useState } from "react";
import {
  ArrowUpRight,
  Calendar,
  CalendarClock,
  Clock,
  ExternalLink,
  List,
  RefreshCw,
  RotateCcw,
} from "lucide-react";
import { BatchScheduleModal } from "@/components/BatchScheduleModal";
import { PlatformIcon } from "@/components/PlatformIcon";
import { ScheduleCalendarView } from "@/components/ScheduleCalendarView";
import { getPostCalendarMeta } from "@/lib/calendar";
import {
  PLATFORM_LABELS,
  type BatchScheduleItemPayload,
  type PostReviewResponse,
  type PublishStatus,
} from "@/lib/types";

interface QueueViewProps {
  posts: PostReviewResponse[];
  isLoading: boolean;
  retryingVariantId: string | null;
  isMutatingSchedule: boolean;
  onRefresh: () => Promise<void>;
  onOpenInReview: (post: PostReviewResponse) => void;
  onRetryVariant: (variantId: string) => Promise<void>;
  onReschedulePost: (postId: string, scheduledForIso: string) => Promise<void>;
  onUnschedulePost: (postId: string) => Promise<void>;
  onBatchSchedulePosts: (items: BatchScheduleItemPayload[]) => Promise<void>;
  onGoCompose: () => void;
}

type FilterMode = "all" | "scheduled" | "published" | "attention";
type QueueViewMode = "calendar" | "list";

function statusTone(status: PublishStatus): { label: string; dot: string; badge: string } {
  switch (status) {
    case "PUBLISHED":
      return {
        label: "Published",
        dot: "bg-[var(--ok)]",
        badge: "border-emerald-200 bg-[var(--ok-bg)] text-[var(--ok)]",
      };
    case "ASSISTED_READY":
      return {
        label: "X Intent Ready",
        dot: "bg-sky-600",
        badge: "border-sky-200 bg-sky-50 text-sky-700",
      };
    case "SCHEDULED":
      return {
        label: "Scheduled",
        dot: "bg-[var(--accent)]",
        badge: "border-blue-200 bg-blue-50 text-[var(--accent)]",
      };
    case "PENDING_MEDIA":
    case "READY_TO_PUBLISH":
    case "ARMING_FINALIZE":
      return {
        label: "Processing",
        dot: "bg-[var(--warn)]",
        badge: "border-amber-200 bg-[var(--warn-bg)] text-[var(--warn)]",
      };
    case "UNKNOWN_OUTCOME":
      return {
        label: "Verify Manually",
        dot: "bg-[var(--warn)]",
        badge: "border-amber-300 bg-[var(--warn-bg)] text-[var(--warn)]",
      };
    case "FAILED":
      return {
        label: "Failed",
        dot: "bg-[var(--danger)]",
        badge: "border-red-200 bg-[var(--danger-bg)] text-[var(--danger)]",
      };
    default:
      return {
        label: "Draft",
        dot: "bg-slate-400",
        badge: "border-[var(--border)] bg-[var(--bg)] text-[var(--muted)]",
      };
  }
}

export function QueueView({
  posts,
  isLoading,
  retryingVariantId,
  isMutatingSchedule,
  onRefresh,
  onOpenInReview,
  onRetryVariant,
  onReschedulePost,
  onUnschedulePost,
  onBatchSchedulePosts,
  onGoCompose,
}: QueueViewProps) {
  const [viewMode, setViewMode] = useState<QueueViewMode>("calendar");
  const [isBatchModalOpen, setIsBatchModalOpen] = useState(false);
  const [filter, setFilter] = useState<FilterMode>("all");

  const readyDraftCount = useMemo(
    () => posts.filter((post) => getPostCalendarMeta(post).state === "ready_draft").length,
    [posts]
  );

  const filteredPosts = posts.filter((post) => {
    if (filter === "all") return true;
    if (filter === "scheduled") {
      return post.variants.some(
        (v) => v.publish_status === "SCHEDULED" || v.publish_status === "PENDING_MEDIA"
      );
    }
    if (filter === "published") {
      return post.variants.some(
        (v) => v.publish_status === "PUBLISHED" || v.publish_status === "ASSISTED_READY"
      );
    }
    return post.variants.some(
      (v) => v.publish_status === "FAILED" || v.publish_status === "UNKNOWN_OUTCOME"
    );
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div>
          <h2 className="text-balance text-lg font-semibold text-[var(--ink)]">
            Distribution Queue & History
          </h2>
          <p className="mt-0.5 text-sm text-[var(--muted)]">
            Plan releases on your local calendar, batch-schedule ready drafts, and retry failed channels safely.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Queue layout view"
            className="inline-flex rounded-lg border border-[var(--border)] bg-[var(--bg)] p-0.5 text-xs"
          >
            <button
              type="button"
              onClick={() => setViewMode("calendar")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                viewMode === "calendar"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
              Calendar
            </button>
            <button
              type="button"
              onClick={() => setViewMode("list")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                viewMode === "list"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <List className="h-3.5 w-3.5" aria-hidden="true" />
              List
            </button>
          </div>

          <button
            type="button"
            disabled={isLoading || isMutatingSchedule}
            onClick={() => setIsBatchModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-xs font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
            Batch Schedule{readyDraftCount > 0 ? ` (${readyDraftCount})` : ""}
          </button>

          <button
            type="button"
            disabled={isLoading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            {isLoading ? "Refreshing…" : "Refresh Queue"}
          </button>
        </div>
      </div>

      {viewMode === "calendar" ? (
        <ScheduleCalendarView
          posts={posts}
          retryingVariantId={retryingVariantId}
          isMutatingSchedule={isMutatingSchedule}
          onReschedulePost={onReschedulePost}
          onUnschedulePost={onUnschedulePost}
          onOpenInReview={onOpenInReview}
          onRetryVariant={onRetryVariant}
          onOpenBatchModal={() => setIsBatchModalOpen(true)}
          onGoCompose={onGoCompose}
        />
      ) : (
        <>
          {/* Filter Pills */}
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Queue filter">
        {(
          [
            { id: "all", label: `All (${posts.length})` },
            { id: "scheduled", label: "Scheduled & Pending" },
            { id: "published", label: "Published & Assisted" },
            { id: "attention", label: "Needs Attention" },
          ] as { id: FilterMode; label: string }[]
        ).map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setFilter(item.id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
              filter === item.id
                ? "bg-[var(--ink)] text-white"
                : "border border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--ink)]"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {filteredPosts.length === 0 ? (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] px-6 py-12 text-center">
          <p className="font-medium text-[var(--ink)]">No posts in this view yet</p>
          <p className="mt-1 text-sm text-[var(--muted)]">
            Prepare a Pre-Flight Review Card from Compose to queue or publish across your channels.
          </p>
          <button
            type="button"
            onClick={onGoCompose}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            Open Compose Workbench
            <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {filteredPosts.map((post) => {
            const firstLine =
              post.raw_text.trim().split("\n")[0] || post.source_url || "Media-only post";
            const createdLabel = post.created_at
              ? new Date(post.created_at).toLocaleString("en-US", {
                  month: "short",
                  day: "numeric",
                  hour: "2-digit",
                  minute: "2-digit",
                })
              : "Recent";

            return (
              <article
                key={post.id}
                className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">
                      <span className="rounded bg-[var(--surface-subtle)] px-2 py-0.5 font-medium text-[var(--ink)]">
                        {post.mode === "EXACT"
                          ? "Exact"
                          : post.mode === "OPTIMIZE"
                            ? "Optimize"
                            : "AI Draft"}
                      </span>
                      <span>{createdLabel}</span>
                    </div>
                    <p className="mt-2 line-clamp-2 text-sm font-medium text-[var(--ink)]">
                      {firstLine}
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => onOpenInReview(post)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    Open in Review
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>

                <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {post.variants.map((variant) => {
                    const tone = statusTone(variant.publish_status);
                    return (
                      <div
                        key={variant.id}
                        className={`rounded-lg border px-3 py-2.5 text-xs ${
                          variant.is_enabled
                            ? "border-[var(--border)] bg-[var(--bg)]"
                            : "border-[var(--border)] bg-[var(--surface)] opacity-55"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                            <PlatformIcon platform={variant.platform} colored className="h-3.5 w-3.5" />
                            {PLATFORM_LABELS[variant.platform]}
                          </span>
                          <span
                            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${tone.badge}`}
                          >
                            <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
                            {variant.is_enabled ? tone.label : "Skipped"}
                          </span>
                        </div>

                        {variant.scheduled_for && variant.publish_status === "SCHEDULED" ? (
                          <p className="mt-1.5 inline-flex items-center gap-1 text-[11px] text-[var(--muted)]">
                            <Clock className="h-3 w-3" aria-hidden="true" />
                            {new Date(variant.scheduled_for).toLocaleString()}
                          </p>
                        ) : null}

                        {variant.error_message ? (
                          <p className="mt-1.5 line-clamp-2 text-[11px] text-[var(--danger)]">
                            {variant.error_message}
                          </p>
                        ) : null}

                        <div className="mt-2 flex flex-wrap items-center gap-2">
                          {variant.publish_status === "FAILED" ? (
                            <button
                              type="button"
                              disabled={retryingVariantId === variant.id}
                              onClick={() => onRetryVariant(variant.id)}
                              className="inline-flex items-center gap-1 rounded border border-red-300 bg-white px-2 py-0.5 text-[11px] font-medium text-[var(--danger)] hover:bg-red-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                            >
                              <RotateCcw className="h-3 w-3" aria-hidden="true" />
                              {retryingVariantId === variant.id ? "Retrying…" : "Retry"}
                            </button>
                          ) : null}

                          {variant.release_url ? (
                            <a
                              href={variant.release_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 font-medium text-[var(--accent)] underline underline-offset-2"
                            >
                              {variant.publish_status === "ASSISTED_READY" ? "Open X Intent" : "View Post"}
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </article>
            );
          })}
        </div>
      )}
        </>
      )}

      <BatchScheduleModal
        isOpen={isBatchModalOpen}
        posts={posts}
        isSubmitting={isMutatingSchedule}
        onClose={() => setIsBatchModalOpen(false)}
        onSubmitBatch={onBatchSchedulePosts}
        onOpenInReview={onOpenInReview}
      />
    </div>
  );
}
