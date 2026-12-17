"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  CalendarClock,
  Globe,
  X,
} from "lucide-react";
import { PlatformIcon } from "@/components/PlatformIcon";
import {
  buildCadenceSlots,
  combineLocalDateTimeToUtcIso,
  getLocalTimezoneSummary,
  getPostCalendarMeta,
  toLocalDateKey,
  type CadencePreset,
  type PostCalendarMeta,
} from "@/lib/calendar";
import type { BatchScheduleItemPayload, PostReviewResponse } from "@/lib/types";

interface BatchScheduleModalProps {
  isOpen: boolean;
  posts: PostReviewResponse[];
  isSubmitting: boolean;
  onClose: () => void;
  onSubmitBatch: (items: BatchScheduleItemPayload[]) => Promise<void>;
  onOpenInReview: (post: PostReviewResponse) => void;
}

const CADENCE_OPTIONS: Array<{ value: CadencePreset; label: string }> = [
  { value: "daily", label: "Daily (every day)" },
  { value: "every_2_days", label: "Every 2 days" },
  { value: "weekdays", label: "Weekdays (Mon–Fri)" },
  { value: "mwf", label: "Mon / Wed / Fri" },
];

function getTomorrowLocalKey(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return toLocalDateKey(d);
}

export function BatchScheduleModal({
  isOpen,
  posts,
  isSubmitting,
  onClose,
  onSubmitBatch,
  onOpenInReview,
}: BatchScheduleModalProps) {
  const metas = useMemo(() => posts.map((post) => getPostCalendarMeta(post)), [posts]);

  const readyDrafts = useMemo(
    () => metas.filter((m) => m.state === "ready_draft"),
    [metas]
  );
  const blockedDrafts = useMemo(
    () => metas.filter((m) => m.state === "blocked_draft"),
    [metas]
  );
  const occupiedDateKeys = useMemo(() => {
    const keys = new Set<string>();
    for (const m of metas) {
      if (m.state === "scheduled" && m.calendarDateKey) {
        keys.add(m.calendarDateKey);
      }
    }
    return keys;
  }, [metas]);

  const [orderedIds, setOrderedIds] = useState<string[]>([]);
  const [selectedSet, setSelectedSet] = useState<Set<string>>(new Set());
  const [startDateKey, setStartDateKey] = useState<string>(getTomorrowLocalKey);
  const [postingTime, setPostingTime] = useState<string>("10:00");
  const [cadence, setCadence] = useState<CadencePreset>("daily");
  const [skipOccupied, setSkipOccupied] = useState<boolean>(true);
  const [overrides, setOverrides] = useState<Record<string, { date: string; time: string }>>({});
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const tzSummary = useMemo(() => getLocalTimezoneSummary(), []);

  const handleClose = useCallback(() => {
    if (isSubmitting) return;
    setErrorMessage(null);
    onClose();
  }, [isSubmitting, onClose]);

  useEffect(() => {
    if (!isOpen) return;
    const ids = readyDrafts.map((m) => m.post.id);
    setOrderedIds(ids);
    setSelectedSet(new Set(ids));
    setStartDateKey(getTomorrowLocalKey());
    setPostingTime("10:00");
    setCadence("daily");
    setSkipOccupied(true);
    setOverrides({});
    setErrorMessage(null);
  }, [isOpen, readyDrafts]);

  useEffect(() => {
    if (!isOpen) return;
    closeBtnRef.current?.focus();
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        handleClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, handleClose]);

  const readyById = useMemo(() => {
    const map = new Map<string, PostCalendarMeta>();
    for (const m of readyDrafts) map.set(m.post.id, m);
    return map;
  }, [readyDrafts]);

  const selectedOrderedMetas = useMemo(
    () =>
      orderedIds
        .filter((id) => selectedSet.has(id))
        .map((id) => readyById.get(id))
        .filter((m): m is PostCalendarMeta => Boolean(m)),
    [orderedIds, selectedSet, readyById]
  );

  const autoSlots = useMemo(
    () =>
      buildCadenceSlots({
        count: selectedOrderedMetas.length,
        startDateKey,
        timeHHMM: postingTime,
        cadence,
        skipOccupiedDateKeys: skipOccupied ? occupiedDateKeys : undefined,
      }),
    [selectedOrderedMetas.length, startDateKey, postingTime, cadence, skipOccupied, occupiedDateKeys]
  );

  const previewRows = useMemo(
    () =>
      selectedOrderedMetas.map((meta, idx) => {
        const slot = autoSlots[idx];
        const manual = overrides[meta.post.id];
        const date = manual?.date ?? slot?.dateKey ?? startDateKey;
        const time = manual?.time ?? slot?.timeHHMM ?? postingTime;
        const utcIso = combineLocalDateTimeToUtcIso(date, time);
        return { meta, index: idx, date, time, utcIso };
      }),
    [selectedOrderedMetas, autoSlots, overrides, startDateKey, postingTime]
  );

  if (!isOpen) return null;

  function toggleSelection(id: string) {
    setSelectedSet((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function moveDraft(id: string, delta: -1 | 1) {
    setOrderedIds((prev) => {
      const idx = prev.indexOf(id);
      const target = idx + delta;
      if (idx < 0 || target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const current = copy[idx];
      const swapped = copy[target];
      if (!current || !swapped) return prev;
      copy[idx] = swapped;
      copy[target] = current;
      return copy;
    });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (isSubmitting || previewRows.length === 0) return;

    const payloadItems: BatchScheduleItemPayload[] = [];
    for (const row of previewRows) {
      if (!row.utcIso) {
        setErrorMessage(`Invalid date/time assigned to "${row.meta.title}".`);
        return;
      }
      if (new Date(row.utcIso).getTime() < Date.now() - 60_000) {
        setErrorMessage(`Slot for "${row.meta.title}" is in the past. Choose a future time.`);
        return;
      }
      payloadItems.push({ post_id: row.meta.post.id, scheduled_for: row.utcIso });
    }

    setErrorMessage(null);
    try {
      await onSubmitBatch(payloadItems);
      onClose();
    } catch (err: unknown) {
      setErrorMessage(err instanceof Error ? err.message : "Batch scheduling failed.");
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="batch-schedule-modal-title"
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_12px_32px_rgba(15,23,42,0.16)]"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border)] px-5 py-4">
          <div>
            <div className="flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <h2
                id="batch-schedule-modal-title"
                className="text-base font-semibold text-[var(--ink)]"
              >
                Batch Queue Scheduler
              </h2>
            </div>
            <p className="mt-1 text-xs text-[var(--muted)]">
              Order ready drafts, pick your release cadence, preview every local slot, and schedule
              atomically in one click.
            </p>
          </div>

          <button
            ref={closeBtnRef}
            type="button"
            aria-label="Close batch scheduler"
            disabled={isSubmitting}
            onClick={handleClose}
            className="rounded-md p-1.5 text-[var(--muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] disabled:opacity-50"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-1 flex-col overflow-hidden">
          <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
            {errorMessage ? (
              <div
                role="alert"
                className="rounded-lg border border-red-200 bg-[var(--danger-bg)] px-3.5 py-2.5 text-xs text-[var(--danger)]"
              >
                {errorMessage}
              </div>
            ) : null}

            {/* Step 1: Select & Order Ready Drafts */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  1. Select &amp; Order Ready Drafts
                </h3>
                <span className="font-mono-metrics tabular-nums text-xs text-[var(--muted)]">
                  {selectedOrderedMetas.length} / {readyDrafts.length} selected
                </span>
              </div>

              {readyDrafts.length === 0 ? (
                <div className="rounded-lg border border-dashed border-[var(--border)] bg-[var(--bg)] p-4 text-center text-xs text-[var(--muted)]">
                  No ready drafts available. Prepare drafts in Compose or resolve blocked items
                  below.
                </div>
              ) : (
                <ul className="divide-y divide-[var(--border)] rounded-lg border border-[var(--border)] bg-[var(--bg)]">
                  {orderedIds.map((id, idx) => {
                    const meta = readyById.get(id);
                    if (!meta) return null;
                    const checked = selectedSet.has(id);
                    return (
                      <li
                        key={id}
                        className="flex items-center justify-between gap-3 px-3 py-2 text-xs"
                      >
                        <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleSelection(id)}
                            disabled={isSubmitting}
                            className="h-3.5 w-3.5 accent-[var(--accent)]"
                          />
                          <span className="truncate font-medium text-[var(--ink)]">
                            {meta.title}
                          </span>
                          {meta.post.made_with_ai ? (
                            <span className="font-mono-metrics rounded bg-[var(--surface)] px-1.5 py-0.5 text-[10px] text-[var(--muted)]">
                              AI
                            </span>
                          ) : null}
                          <span className="flex items-center gap-1">
                            {meta.enabledPlatforms.map((plat) => (
                              <PlatformIcon key={plat} platform={plat} className="h-3 w-3" />
                            ))}
                          </span>
                        </label>

                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            aria-label={`Move "${meta.title}" up`}
                            disabled={idx === 0 || isSubmitting}
                            onClick={() => moveDraft(id, -1)}
                            className="rounded border border-[var(--border)] bg-[var(--surface)] p-1 text-[var(--muted)] hover:text-[var(--ink)] disabled:opacity-40"
                          >
                            <ArrowUp className="h-3 w-3" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            aria-label={`Move "${meta.title}" down`}
                            disabled={idx === orderedIds.length - 1 || isSubmitting}
                            onClick={() => moveDraft(id, 1)}
                            className="rounded border border-[var(--border)] bg-[var(--surface)] p-1 text-[var(--muted)] hover:text-[var(--ink)] disabled:opacity-40"
                          >
                            <ArrowDown className="h-3 w-3" aria-hidden="true" />
                          </button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {blockedDrafts.length > 0 ? (
                <div className="rounded-lg border border-amber-200 bg-[var(--warn-bg)] px-3 py-2.5 text-xs">
                  <p className="font-medium text-[var(--warn)]">
                    {blockedDrafts.length} draft(s) excluded due to unresolved compatibility errors
                  </p>
                  <ul className="mt-1.5 space-y-1">
                    {blockedDrafts.map((meta) => (
                      <li
                        key={meta.post.id}
                        className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--ink)]"
                      >
                        <span className="truncate">
                          {meta.title} —{" "}
                          <span className="text-[var(--muted)]">
                            {meta.blockingReasons.join("; ")}
                          </span>
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            onClose();
                            onOpenInReview(meta.post);
                          }}
                          className="inline-flex shrink-0 items-center gap-0.5 font-medium text-[var(--accent)] hover:underline"
                        >
                          Fix in Review
                          <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </section>

            {/* Step 2: Cadence Settings */}
            <section className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  2. Release Cadence
                </h3>
                <span className="font-mono-metrics inline-flex items-center gap-1 text-[11px] text-[var(--muted)]">
                  <Globe className="h-3 w-3" aria-hidden="true" />
                  {tzSummary.displayLabel}
                </span>
              </div>

              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <div>
                  <label
                    htmlFor="batch-start-date"
                    className="block text-xs font-medium text-[var(--ink)]"
                  >
                    Start date
                  </label>
                  <input
                    id="batch-start-date"
                    type="date"
                    value={startDateKey}
                    onChange={(e) => {
                      setStartDateKey(e.target.value);
                      setOverrides({});
                    }}
                    disabled={isSubmitting}
                    className="font-mono-metrics mt-1 w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
                  />
                </div>

                <div>
                  <label
                    htmlFor="batch-posting-time"
                    className="block text-xs font-medium text-[var(--ink)]"
                  >
                    Posting time
                  </label>
                  <input
                    id="batch-posting-time"
                    type="time"
                    value={postingTime}
                    onChange={(e) => {
                      setPostingTime(e.target.value);
                      setOverrides({});
                    }}
                    disabled={isSubmitting}
                    className="font-mono-metrics mt-1 w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
                  />
                </div>

                <div>
                  <label
                    htmlFor="batch-cadence-select"
                    className="block text-xs font-medium text-[var(--ink)]"
                  >
                    Cadence
                  </label>
                  <select
                    id="batch-cadence-select"
                    value={cadence}
                    onChange={(e) => {
                      setCadence(e.target.value as CadencePreset);
                      setOverrides({});
                    }}
                    disabled={isSubmitting}
                    className="mt-1 w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
                  >
                    {CADENCE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <label className="mt-3 inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--ink)]">
                <input
                  type="checkbox"
                  checked={skipOccupied}
                  onChange={(e) => {
                    setSkipOccupied(e.target.checked);
                    setOverrides({});
                  }}
                  disabled={isSubmitting}
                  className="h-3.5 w-3.5 accent-[var(--accent)]"
                />
                Skip days that already have scheduled posts
              </label>
            </section>

            {/* Step 3: Live Slot Preview */}
            {previewRows.length > 0 ? (
              <section className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  3. Slot Preview (Editable per Post)
                </h3>
                <div className="overflow-x-auto rounded-lg border border-[var(--border)]">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border)] bg-[var(--bg)] text-[11px] text-[var(--muted)]">
                        <th className="px-3 py-2 font-medium">#</th>
                        <th className="px-3 py-2 font-medium">Post</th>
                        <th className="px-3 py-2 font-medium">Local Date</th>
                        <th className="px-3 py-2 font-medium">Time</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)] bg-[var(--surface)]">
                      {previewRows.map((row) => (
                        <tr key={row.meta.post.id} data-testid="batch-preview-row">
                          <td className="font-mono-metrics tabular-nums px-3 py-2 text-[var(--muted)]">
                            {row.index + 1}
                          </td>
                          <td className="max-w-[260px] px-3 py-2">
                            <p className="truncate font-medium text-[var(--ink)]">
                              {row.meta.title}
                            </p>
                            <div className="mt-0.5 flex items-center gap-1">
                              {row.meta.enabledPlatforms.map((plat) => (
                                <PlatformIcon key={plat} platform={plat} className="h-3 w-3" />
                              ))}
                            </div>
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="date"
                              aria-label={`Slot date for ${row.meta.title}`}
                              value={row.date}
                              onChange={(e) =>
                                setOverrides((prev) => ({
                                  ...prev,
                                  [row.meta.post.id]: { date: e.target.value, time: row.time },
                                }))
                              }
                              disabled={isSubmitting}
                              className="font-mono-metrics rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-[11px] text-[var(--ink)]"
                            />
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="time"
                              aria-label={`Slot time for ${row.meta.title}`}
                              value={row.time}
                              onChange={(e) =>
                                setOverrides((prev) => ({
                                  ...prev,
                                  [row.meta.post.id]: { date: row.date, time: e.target.value },
                                }))
                              }
                              disabled={isSubmitting}
                              className="font-mono-metrics rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-[11px] text-[var(--ink)]"
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            ) : null}
          </div>

          {/* Footer */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] bg-[var(--bg)] px-5 py-3">
            <span className="text-xs text-[var(--muted)]">
              All-or-nothing commit: if any post fails validation, zero posts are scheduled.
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={isSubmitting}
                onClick={handleClose}
                className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isSubmitting || previewRows.length === 0}
                className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 py-1.5 text-xs font-medium text-white hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <CalendarClock className="h-3.5 w-3.5" aria-hidden="true" />
                {isSubmitting
                  ? "Scheduling…"
                  : `Schedule ${previewRows.length} ${previewRows.length === 1 ? "Post" : "Posts"}`}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
