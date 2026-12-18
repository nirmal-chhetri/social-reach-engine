"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Calendar as CalendarIcon,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Clock,
  ExternalLink,
  Globe,
  Layers,
  Lock,
  RotateCcw,
  Undo2,
  X,
} from "lucide-react";
import { PlatformIcon } from "@/components/PlatformIcon";
import {
  addDaysToLocalDateKey,
  buildMonthGrid,
  buildWeekGrid,
  combineLocalDateTimeToUtcIso,
  formatCalendarHeading,
  formatLocalDateTimeFull,
  formatLocalDateTimeInputs,
  formatLocalTimeShort,
  getLocalTimezoneSummary,
  getPostCalendarMeta,
  toLocalDateKey,
  type CalendarMode,
  type PostCalendarMeta,
  type PostSchedulingState,
} from "@/lib/calendar";
import { PLATFORM_LABELS, type PlatformKind, type PostReviewResponse } from "@/lib/types";

interface ScheduleCalendarViewProps {
  posts: PostReviewResponse[];
  retryingVariantId: string | null;
  isMutatingSchedule: boolean;
  onReschedulePost: (postId: string, scheduledForIso: string) => Promise<void>;
  onUnschedulePost: (postId: string) => Promise<void>;
  onOpenInReview: (post: PostReviewResponse) => void;
  onRetryVariant: (variantId: string) => Promise<void>;
  onOpenBatchModal: () => void;
  onGoCompose: () => void;
}

const WEEKDAY_HEADERS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const FILTER_PLATFORMS: PlatformKind[] = [
  "linkedin",
  "instagram",
  "facebook",
  "youtube",
  "tiktok",
  "x",
];

function stateBadgeStyle(state: PostSchedulingState): { label: string; dot: string; pill: string } {
  switch (state) {
    case "scheduled":
      return {
        label: "Scheduled",
        dot: "bg-[var(--accent)]",
        pill: "border-blue-200 bg-blue-50 text-[var(--accent)]",
      };
    case "inflight":
      return {
        label: "Processing",
        dot: "bg-[var(--warn)]",
        pill: "border-amber-200 bg-[var(--warn-bg)] text-[var(--warn)]",
      };
    case "published":
      return {
        label: "Published",
        dot: "bg-[var(--ok)]",
        pill: "border-emerald-200 bg-[var(--ok-bg)] text-[var(--ok)]",
      };
    case "attention":
      return {
        label: "Attention",
        dot: "bg-[var(--danger)]",
        pill: "border-red-200 bg-[var(--danger-bg)] text-[var(--danger)]",
      };
    case "blocked_draft":
      return {
        label: "Needs Fix",
        dot: "bg-[var(--warn)]",
        pill: "border-amber-200 bg-[var(--warn-bg)] text-[var(--warn)]",
      };
    default:
      return {
        label: "Ready Draft",
        dot: "bg-slate-400",
        pill: "border-[var(--border)] bg-[var(--bg)] text-[var(--muted)]",
      };
  }
}

export function ScheduleCalendarView({
  posts,
  retryingVariantId,
  isMutatingSchedule,
  onReschedulePost,
  onUnschedulePost,
  onOpenInReview,
  onRetryVariant,
  onOpenBatchModal,
  onGoCompose,
}: ScheduleCalendarViewProps) {
  const [calendarMode, setCalendarMode] = useState<CalendarMode>("month");
  const [anchorDate, setAnchorDate] = useState<Date>(() => new Date());
  const [platformFilter, setPlatformFilter] = useState<PlatformKind | "all">("all");
  const [selectedPostId, setSelectedPostId] = useState<string | null>(null);
  const [expandedDayKeys, setExpandedDayKeys] = useState<Record<string, boolean>>({});

  // Inspector reschedule form state
  const [editDate, setEditDate] = useState<string>("");
  const [editTime, setEditTime] = useState<string>("10:00");
  const [confirmUnschedule, setConfirmUnschedule] = useState(false);
  const [inspectorError, setInspectorError] = useState<string | null>(null);

  const tzSummary = useMemo(() => getLocalTimezoneSummary(), []);

  const metas = useMemo(() => posts.map((post) => getPostCalendarMeta(post)), [posts]);

  const filteredMetas = useMemo(() => {
    if (platformFilter === "all") return metas;
    return metas.filter((m) => m.enabledPlatforms.includes(platformFilter));
  }, [metas, platformFilter]);

  const postsByDay = useMemo(() => {
    const map = new Map<string, PostCalendarMeta[]>();
    for (const meta of filteredMetas) {
      if (!meta.calendarDateKey) continue;
      const existing = map.get(meta.calendarDateKey) ?? [];
      existing.push(meta);
      map.set(meta.calendarDateKey, existing);
    }
    for (const [, list] of map) {
      list.sort((a, b) => {
        const ta = a.scheduledIso ? new Date(a.scheduledIso).getTime() : 0;
        const tb = b.scheduledIso ? new Date(b.scheduledIso).getTime() : 0;
        return ta - tb;
      });
    }
    return map;
  }, [filteredMetas]);

  const unscheduledDrafts = useMemo(
    () =>
      filteredMetas.filter(
        (m) => m.state === "ready_draft" || m.state === "blocked_draft"
      ),
    [filteredMetas]
  );

  const readyDraftCount = useMemo(
    () => metas.filter((m) => m.state === "ready_draft").length,
    [metas]
  );

  const dayCells = useMemo(
    () => (calendarMode === "month" ? buildMonthGrid(anchorDate) : buildWeekGrid(anchorDate)),
    [anchorDate, calendarMode]
  );

  const selectedMeta = useMemo(
    () => (selectedPostId ? metas.find((m) => m.post.id === selectedPostId) ?? null : null),
    [metas, selectedPostId]
  );

  useEffect(() => {
    if (!selectedMeta) return;
    setConfirmUnschedule(false);
    setInspectorError(null);
    if (selectedMeta.scheduledIso) {
      const formatted = formatLocalDateTimeInputs(selectedMeta.scheduledIso);
      setEditDate(formatted.date);
      setEditTime(formatted.time);
    } else {
      const tomorrow = new Date();
      tomorrow.setDate(tomorrow.getDate() + 1);
      setEditDate(toLocalDateKey(tomorrow));
      setEditTime("10:00");
    }
  }, [selectedMeta?.post.id, selectedMeta?.scheduledIso, selectedMeta]);

  function shiftPeriod(direction: -1 | 1) {
    setAnchorDate((prev) => {
      const next = new Date(prev.getFullYear(), prev.getMonth(), prev.getDate());
      if (calendarMode === "month") {
        next.setMonth(next.getMonth() + direction);
      } else {
        next.setDate(next.getDate() + direction * 7);
      }
      return next;
    });
  }

  function applyQuickShift(deltaDays: number) {
    const baseDateKey = editDate || toLocalDateKey(new Date());
    setEditDate(addDaysToLocalDateKey(baseDateKey, deltaDays));
    setInspectorError(null);
  }

  async function handleSaveSchedule(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedMeta || isMutatingSchedule) return;
    const utcIso = combineLocalDateTimeToUtcIso(editDate, editTime);
    if (!utcIso) {
      setInspectorError("Choose a valid local date and time.");
      return;
    }
    if (new Date(utcIso).getTime() < Date.now() - 60_000) {
      setInspectorError("Pick a future date and time.");
      return;
    }
    setInspectorError(null);
    try {
      await onReschedulePost(selectedMeta.post.id, utcIso);
      // Jump calendar anchor to the newly scheduled date so the moved chip stays visible
      const movedDate = new Date(utcIso);
      if (!Number.isNaN(movedDate.getTime())) {
        setAnchorDate(movedDate);
      }
    } catch (err: unknown) {
      setInspectorError(err instanceof Error ? err.message : "Could not save schedule.");
    }
  }

  async function handleConfirmUnschedule() {
    if (!selectedMeta || isMutatingSchedule) return;
    setInspectorError(null);
    try {
      await onUnschedulePost(selectedMeta.post.id);
      setConfirmUnschedule(false);
    } catch (err: unknown) {
      setInspectorError(err instanceof Error ? err.message : "Could not move post to draft.");
    }
  }

  return (
    <div className="space-y-4">
      {/* Calendar Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--bg)] p-0.5">
            <button
              type="button"
              aria-label="Previous period"
              onClick={() => shiftPeriod(-1)}
              className="rounded-md p-1.5 text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setAnchorDate(new Date())}
              className="rounded-md px-2.5 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Today
            </button>
            <button
              type="button"
              aria-label="Next period"
              onClick={() => shiftPeriod(1)}
              className="rounded-md p-1.5 text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <h3 className="text-sm font-semibold text-[var(--ink)]">
            {formatCalendarHeading(anchorDate, calendarMode)}
          </h3>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            data-testid="calendar-timezone-pill"
            className="font-mono-metrics tabular-nums inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-[11px] text-[var(--muted)]"
          >
            <Globe className="h-3 w-3" aria-hidden="true" />
            {tzSummary.displayLabel}
          </span>

          <div
            role="group"
            aria-label="Calendar range mode"
            className="inline-flex rounded-lg border border-[var(--border)] bg-[var(--bg)] p-0.5 text-xs"
          >
            <button
              type="button"
              onClick={() => setCalendarMode("month")}
              className={`rounded-md px-2.5 py-1 font-medium transition-[color,background-color] ${
                calendarMode === "month"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              Month
            </button>
            <button
              type="button"
              onClick={() => setCalendarMode("week")}
              className={`rounded-md px-2.5 py-1 font-medium transition-[color,background-color] ${
                calendarMode === "week"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              Week
            </button>
          </div>
        </div>
      </div>

      {/* Platform Filter Strip */}
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter calendar by platform">
        <button
          type="button"
          onClick={() => setPlatformFilter("all")}
          className={`rounded-md px-2.5 py-1 text-xs font-medium transition-[color,background-color] ${
            platformFilter === "all"
              ? "bg-[var(--ink)] text-white"
              : "border border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--ink)]"
          }`}
        >
          All Platforms
        </button>
        {FILTER_PLATFORMS.map((platform) => (
          <button
            key={platform}
            type="button"
            onClick={() => setPlatformFilter(platform)}
            className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-[color,background-color] ${
              platformFilter === platform
                ? "bg-[var(--ink)] text-white"
                : "border border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--ink)]"
            }`}
          >
            <PlatformIcon platform={platform} className="h-3 w-3" />
            {PLATFORM_LABELS[platform]}
          </button>
        ))}
      </div>

      {/* Calendar Grid */}
      <div className="overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="grid grid-cols-7 border-b border-[var(--border)] bg-[var(--bg)]">
          {WEEKDAY_HEADERS.map((dayLabel) => (
            <div
              key={dayLabel}
              className="px-2.5 py-2 text-center text-[11px] font-semibold uppercase tracking-wide text-[var(--muted)]"
            >
              {dayLabel}
            </div>
          ))}
        </div>

        <div className="grid grid-cols-7 divide-x divide-y divide-[var(--border)]">
          {dayCells.map((cell) => {
            const cellPosts = postsByDay.get(cell.dateKey) ?? [];
            const isExpanded = Boolean(expandedDayKeys[cell.dateKey]);
            const maxVisible = calendarMode === "month" ? 3 : 20;
            const visiblePosts = isExpanded ? cellPosts : cellPosts.slice(0, maxVisible);
            const hiddenCount = Math.max(0, cellPosts.length - visiblePosts.length);

            return (
              <div
                key={cell.dateKey}
                data-testid={`calendar-day-${cell.dateKey}`}
                className={`p-2 ${calendarMode === "week" ? "min-h-[210px]" : "min-h-[116px]"} ${
                  cell.inCurrentMonth || calendarMode === "week"
                    ? "bg-[var(--surface)]"
                    : "bg-[var(--bg)]/65"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span
                    className={`font-mono-metrics tabular-nums inline-flex h-6 min-w-6 items-center justify-center rounded-md px-1 text-xs font-medium ${
                      cell.isToday
                        ? "bg-[var(--accent)] text-white"
                        : cell.inCurrentMonth || calendarMode === "week"
                          ? "text-[var(--ink)]"
                          : "text-[var(--muted)]/60"
                    }`}
                  >
                    {cell.dayNumber}
                  </span>
                  {cellPosts.length > 0 ? (
                    <span className="font-mono-metrics tabular-nums text-[10px] text-[var(--muted)]">
                      {cellPosts.length}
                    </span>
                  ) : null}
                </div>

                <div className="mt-1.5 space-y-1.5">
                  {visiblePosts.map((meta) => {
                    const tone = stateBadgeStyle(meta.state);
                    const isSelected = selectedPostId === meta.post.id;
                    const timeLabel = meta.scheduledIso
                      ? formatLocalTimeShort(meta.scheduledIso)
                      : meta.post.created_at
                        ? formatLocalTimeShort(meta.post.created_at)
                        : "--:--";

                    return (
                      <div
                        key={meta.post.id}
                        className={`rounded-md border transition-[border-color,background-color] ${
                          isSelected
                            ? "border-[var(--accent)] bg-blue-50/70"
                            : "border-[var(--border)] bg-[var(--bg)] hover:border-[var(--border-strong)]"
                        }`}
                      >
                        <button
                          type="button"
                          data-testid="calendar-post-chip"
                          onClick={() => setSelectedPostId(meta.post.id)}
                          className="w-full px-2 py-1.5 text-left focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--accent)]"
                        >
                          <div className="flex items-center justify-between gap-1">
                            <span className="flex items-center gap-1">
                              <span
                                className={`h-1.5 w-1.5 shrink-0 rounded-full ${tone.dot}`}
                                aria-hidden="true"
                              />
                              <span className="font-mono-metrics tabular-nums text-[10px] font-medium text-[var(--muted)]">
                                {timeLabel}
                              </span>
                            </span>

                            <span className="flex items-center gap-1">
                              {meta.post.made_with_ai ? (
                                <span className="font-mono-metrics rounded bg-[var(--surface)] px-1 text-[9px] font-semibold text-[var(--muted)]">
                                  AI
                                </span>
                              ) : null}
                              <span className="flex items-center gap-0.5">
                                {meta.enabledPlatforms.slice(0, 3).map((plat) => (
                                  <PlatformIcon key={plat} platform={plat} className="h-3 w-3" />
                                ))}
                              </span>
                            </span>
                          </div>

                          <p className="mt-0.5 truncate text-[11px] font-medium text-[var(--ink)]">
                            {meta.title}
                          </p>
                        </button>

                        {meta.assistedUrl ? (
                          <div className="border-t border-[var(--border)]/70 px-2 py-1">
                            <a
                              href={meta.assistedUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[10px] font-medium text-sky-700 hover:underline"
                            >
                              Open X Intent
                              <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                            </a>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}

                  {hiddenCount > 0 ? (
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedDayKeys((prev) => ({ ...prev, [cell.dateKey]: true }))
                      }
                      className="font-mono-metrics w-full rounded border border-dashed border-[var(--border)] py-0.5 text-center text-[10px] font-medium text-[var(--muted)] hover:text-[var(--ink)]"
                    >
                      +{hiddenCount} more
                    </button>
                  ) : isExpanded && cellPosts.length > maxVisible ? (
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedDayKeys((prev) => ({ ...prev, [cell.dateKey]: false }))
                      }
                      className="font-mono-metrics w-full py-0.5 text-center text-[10px] text-[var(--muted)] hover:text-[var(--ink)]"
                    >
                      Show less
                    </button>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Slot Inspector Panel */}
      {selectedMeta ? (
        <section
          aria-label="Scheduled post inspector"
          data-testid="calendar-slot-inspector"
          className="rounded-xl border border-[var(--border-strong)] bg-[var(--surface)] p-5 shadow-[0_2px_8px_rgba(15,23,42,0.06)]"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium ${stateBadgeStyle(selectedMeta.state).pill}`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${stateBadgeStyle(selectedMeta.state).dot}`}
                    aria-hidden="true"
                  />
                  {stateBadgeStyle(selectedMeta.state).label}
                </span>
                <span className="rounded bg-[var(--surface-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink)]">
                  {selectedMeta.post.mode}
                </span>
                {selectedMeta.post.made_with_ai ? (
                  <span className="font-mono-metrics rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-0.5 text-[11px] text-[var(--muted)]">
                    Made with AI
                  </span>
                ) : null}
              </div>

              <h4 className="text-sm font-semibold text-[var(--ink)]">{selectedMeta.title}</h4>

              {selectedMeta.scheduledIso ? (
                <p className="font-mono-metrics tabular-nums flex flex-wrap items-center gap-x-2 text-xs text-[var(--muted)]">
                  <span className="inline-flex items-center gap-1 text-[var(--ink)]">
                    <Clock className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
                    {formatLocalDateTimeFull(selectedMeta.scheduledIso)}
                  </span>
                  <span>({tzSummary.offsetLabel})</span>
                </p>
              ) : (
                <p className="text-xs text-[var(--muted)]">
                  Not scheduled yet — choose a local date and time below to queue this draft.
                </p>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => onOpenInReview(selectedMeta.post)}
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Open in Review
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                aria-label="Close slot inspector"
                onClick={() => setSelectedPostId(null)}
                className="rounded-md p-1.5 text-[var(--muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>

          {inspectorError ? (
            <div
              role="alert"
              className="mt-3 rounded-lg border border-red-200 bg-[var(--danger-bg)] px-3 py-2 text-xs text-[var(--danger)]"
            >
              {inspectorError}
            </div>
          ) : null}

          {/* Per-Platform Variant Badges */}
          <div className="mt-4 flex flex-wrap gap-2">
            {selectedMeta.post.variants.map((variant) => (
              <div
                key={variant.id}
                className="inline-flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs"
              >
                <PlatformIcon platform={variant.platform} className="h-3.5 w-3.5" />
                <span className="font-medium text-[var(--ink)]">
                  {PLATFORM_LABELS[variant.platform]}
                </span>
                <span className="font-mono-metrics text-[11px] text-[var(--muted)]">
                  {!variant.is_enabled ? "SKIPPED" : variant.publish_status}
                </span>
                {variant.publish_status === "ASSISTED_READY" && variant.release_url ? (
                  <a
                    href={variant.release_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-medium text-sky-700 hover:underline"
                  >
                    Open X Intent
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                ) : null}
                {variant.publish_status === "FAILED" ? (
                  <button
                    type="button"
                    disabled={retryingVariantId === variant.id}
                    onClick={() => onRetryVariant(variant.id)}
                    className="inline-flex items-center gap-1 rounded border border-red-200 bg-[var(--surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--danger)] hover:bg-[var(--danger-bg)] disabled:opacity-50"
                  >
                    <RotateCcw className="h-3 w-3" aria-hidden="true" />
                    {retryingVariantId === variant.id ? "Retrying…" : "Retry"}
                  </button>
                ) : null}
              </div>
            ))}
          </div>

          {/* Schedule / Reschedule / Move to Draft Controls */}
          <div className="mt-4 border-t border-[var(--border)] pt-4">
            {selectedMeta.canReschedule ? (
              <form onSubmit={handleSaveSchedule} className="space-y-3">
                <div className="flex flex-wrap items-end gap-3">
                  <div>
                    <label
                      htmlFor="inspector-schedule-date"
                      className="block text-xs font-medium text-[var(--ink)]"
                    >
                      Schedule date
                    </label>
                    <input
                      id="inspector-schedule-date"
                      type="date"
                      value={editDate}
                      onChange={(e) => setEditDate(e.target.value)}
                      disabled={isMutatingSchedule}
                      className="font-mono-metrics mt-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none"
                    />
                  </div>

                  <div>
                    <label
                      htmlFor="inspector-schedule-time"
                      className="block text-xs font-medium text-[var(--ink)]"
                    >
                      Local time ({tzSummary.offsetLabel})
                    </label>
                    <input
                      id="inspector-schedule-time"
                      type="time"
                      value={editTime}
                      onChange={(e) => setEditTime(e.target.value)}
                      disabled={isMutatingSchedule}
                      className="font-mono-metrics mt-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none"
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={isMutatingSchedule}
                      onClick={() => applyQuickShift(1)}
                      className="font-mono-metrics rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      +1 day
                    </button>
                    <button
                      type="button"
                      disabled={isMutatingSchedule}
                      onClick={() => applyQuickShift(3)}
                      className="font-mono-metrics rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      +3 days
                    </button>
                    <button
                      type="button"
                      disabled={isMutatingSchedule}
                      onClick={() => applyQuickShift(7)}
                      className="font-mono-metrics rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      +1 week
                    </button>
                  </div>

                  <button
                    type="submit"
                    disabled={isMutatingSchedule}
                    className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] px-3.5 py-1.5 text-xs font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
                    {isMutatingSchedule
                      ? "Saving…"
                      : selectedMeta.canUnschedule
                        ? "Save Reschedule"
                        : "Schedule Post"}
                  </button>
                </div>
              </form>
            ) : (
              <div className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs text-[var(--muted)]">
                <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                {selectedMeta.state === "inflight"
                  ? "Processing in flight — rescheduling is locked to prevent duplicate posts."
                  : selectedMeta.state === "published"
                    ? "Already published — schedule is locked."
                    : `Resolve compatibility issues in Review before scheduling (${selectedMeta.blockingReasons.join("; ")}).`}
              </div>
            )}

            {selectedMeta.canUnschedule ? (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                {confirmUnschedule ? (
                  <>
                    <button
                      type="button"
                      disabled={isMutatingSchedule}
                      onClick={handleConfirmUnschedule}
                      className="inline-flex items-center gap-1 rounded-md bg-[var(--danger)] px-3 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
                    >
                      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                      {isMutatingSchedule ? "Moving…" : "Confirm move to draft"}
                    </button>
                    <button
                      type="button"
                      disabled={isMutatingSchedule}
                      onClick={() => setConfirmUnschedule(false)}
                      className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)]"
                    >
                      Cancel
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={isMutatingSchedule}
                    onClick={() => setConfirmUnschedule(true)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs font-medium text-[var(--muted)] hover:border-red-300 hover:bg-[var(--danger-bg)] hover:text-[var(--danger)]"
                  >
                    <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Move to Draft
                  </button>
                )}
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {/* Unscheduled Drafts Tray */}
      <section
        data-testid="unscheduled-drafts-tray"
        className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[var(--muted)]" aria-hidden="true" />
            <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
              Unscheduled Drafts
            </h3>
            <span className="font-mono-metrics tabular-nums rounded bg-[var(--bg)] px-2 py-0.5 text-[11px] text-[var(--ink)]">
              {unscheduledDrafts.length}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {readyDraftCount > 0 ? (
              <button
                type="button"
                onClick={onOpenBatchModal}
                className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] px-3 py-1.5 text-xs font-medium text-white hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                <CalendarIcon className="h-3.5 w-3.5" aria-hidden="true" />
                Batch Schedule ({readyDraftCount} ready)
              </button>
            ) : (
              <button
                type="button"
                onClick={onGoCompose}
                className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
              >
                New Draft in Compose
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>

        {unscheduledDrafts.length === 0 ? (
          <p className="mt-3 text-xs text-[var(--muted)]">
            All drafts are either scheduled or published. Prepare new drafts in Compose to queue
            your next batch.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-[var(--border)]">
            {unscheduledDrafts.map((meta) => (
              <li
                key={meta.post.id}
                data-testid="unscheduled-draft-row"
                className="flex flex-wrap items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-xs font-medium text-[var(--ink)]">
                      {meta.title}
                    </span>
                    {meta.post.made_with_ai ? (
                      <span className="font-mono-metrics rounded bg-[var(--bg)] px-1.5 py-0.5 text-[10px] text-[var(--muted)]">
                        AI
                      </span>
                    ) : null}
                    <span className="flex items-center gap-1">
                      {meta.enabledPlatforms.map((plat) => (
                        <PlatformIcon key={plat} platform={plat} className="h-3 w-3" />
                      ))}
                    </span>
                  </div>
                  {meta.blockingReasons.length > 0 ? (
                    <p className="mt-0.5 text-[11px] text-[var(--warn)]">
                      Blocked: {meta.blockingReasons.join(" · ")}
                    </p>
                  ) : null}
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  {meta.canReschedule ? (
                    <button
                      type="button"
                      onClick={() => setSelectedPostId(meta.post.id)}
                      className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
                    >
                      Pick Slot
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => onOpenInReview(meta.post)}
                    className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)]"
                  >
                    {meta.blockingReasons.length > 0 ? "Fix in Review" : "Review"}
                    <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
