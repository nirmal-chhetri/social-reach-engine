import type { PlatformKind, PostReviewResponse, PublishStatus } from "./types";

export type CalendarMode = "month" | "week";
export type CadencePreset = "daily" | "every_2_days" | "weekdays" | "mwf";

export type PostSchedulingState =
  | "inflight"
  | "scheduled"
  | "attention"
  | "published"
  | "ready_draft"
  | "blocked_draft";

export interface CalendarDayCell {
  dateKey: string;
  date: Date;
  dayNumber: number;
  inCurrentMonth: boolean;
  isToday: boolean;
}

export interface LocalTimezoneSummary {
  timeZone: string;
  offsetLabel: string;
  displayLabel: string;
}

export interface PostCalendarMeta {
  post: PostReviewResponse;
  state: PostSchedulingState;
  title: string;
  enabledPlatforms: PlatformKind[];
  scheduledIso: string | null;
  calendarDateKey: string | null;
  canReschedule: boolean;
  canUnschedule: boolean;
  blockingReasons: string[];
  assistedUrl: string | null;
}

export interface CadenceSlot {
  dateKey: string;
  timeHHMM: string;
  utcIso: string;
}

const INFLIGHT_STATUSES = new Set<PublishStatus>([
  "PENDING_MEDIA",
  "READY_TO_PUBLISH",
  "ARMING_FINALIZE",
]);
const SCHEDULABLE_STATUSES = new Set<PublishStatus>(["DRAFT", "SCHEDULED", "FAILED"]);

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

export function toLocalDateKey(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

export function parseLocalDateKey(dateKey: string): Date {
  const [yStr, mStr, dStr] = dateKey.split("-");
  const y = Number(yStr);
  const m = Number(mStr);
  const d = Number(dStr);
  return new Date(y, m - 1, d, 0, 0, 0, 0);
}

export function addDaysToLocalDateKey(dateKey: string, deltaDays: number): string {
  const base = parseLocalDateKey(dateKey);
  base.setDate(base.getDate() + deltaDays);
  return toLocalDateKey(base);
}

export function formatLocalDateTimeInputs(iso: string): { date: string; time: string } {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) {
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    return { date: toLocalDateKey(tomorrow), time: "10:00" };
  }
  return {
    date: toLocalDateKey(parsed),
    time: `${pad2(parsed.getHours())}:${pad2(parsed.getMinutes())}`,
  };
}

export function combineLocalDateTimeToUtcIso(dateStr: string, timeStr: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr) || !/^\d{2}:\d{2}$/.test(timeStr)) {
    return null;
  }
  const [y, m, d] = dateStr.split("-").map(Number);
  const [hh, mm] = timeStr.split(":").map(Number);
  if (
    y === undefined ||
    m === undefined ||
    d === undefined ||
    hh === undefined ||
    mm === undefined
  ) {
    return null;
  }
  const local = new Date(y, m - 1, d, hh, mm, 0, 0);
  if (Number.isNaN(local.getTime())) return null;
  return local.toISOString();
}

export function getLocalTimezoneSummary(now: Date = new Date()): LocalTimezoneSummary {
  const timeZone =
    typeof Intl !== "undefined"
      ? Intl.DateTimeFormat().resolvedOptions().timeZone || "Local"
      : "Local";
  const offsetMin = -now.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const absMin = Math.abs(offsetMin);
  const hrs = Math.floor(absMin / 60);
  const mins = absMin % 60;
  const offsetLabel = mins === 0 ? `UTC${sign}${hrs}` : `UTC${sign}${hrs}:${pad2(mins)}`;
  return {
    timeZone,
    offsetLabel,
    displayLabel: `${timeZone} (${offsetLabel})`,
  };
}

export function formatLocalTimeShort(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function formatLocalDateTimeFull(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function getMondayStart(anchor: Date): Date {
  const d = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate());
  const dayOfWeek = d.getDay(); // 0=Sun, 1=Mon...
  const diff = dayOfWeek === 0 ? -6 : 1 - dayOfWeek;
  d.setDate(d.getDate() + diff);
  return d;
}

export function buildWeekGrid(anchorDate: Date, today: Date = new Date()): CalendarDayCell[] {
  const todayKey = toLocalDateKey(today);
  const monday = getMondayStart(anchorDate);
  const cells: CalendarDayCell[] = [];
  for (let i = 0; i < 7; i += 1) {
    const cellDate = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i);
    const dateKey = toLocalDateKey(cellDate);
    cells.push({
      dateKey,
      date: cellDate,
      dayNumber: cellDate.getDate(),
      inCurrentMonth: cellDate.getMonth() === anchorDate.getMonth(),
      isToday: dateKey === todayKey,
    });
  }
  return cells;
}

export function buildMonthGrid(anchorDate: Date, today: Date = new Date()): CalendarDayCell[] {
  const todayKey = toLocalDateKey(today);
  const year = anchorDate.getFullYear();
  const month = anchorDate.getMonth();
  const firstOfMonth = new Date(year, month, 1);
  const lastOfMonth = new Date(year, month + 1, 0);

  const start = getMondayStart(firstOfMonth);
  const endMonday = getMondayStart(lastOfMonth);
  const gridEnd = new Date(endMonday.getFullYear(), endMonday.getMonth(), endMonday.getDate() + 6);

  const cells: CalendarDayCell[] = [];
  const cursor = new Date(start.getFullYear(), start.getMonth(), start.getDate());
  while (cursor <= gridEnd) {
    const cellDate = new Date(cursor.getFullYear(), cursor.getMonth(), cursor.getDate());
    const dateKey = toLocalDateKey(cellDate);
    cells.push({
      dateKey,
      date: cellDate,
      dayNumber: cellDate.getDate(),
      inCurrentMonth: cellDate.getMonth() === month,
      isToday: dateKey === todayKey,
    });
    cursor.setDate(cursor.getDate() + 1);
  }
  return cells;
}

export function formatCalendarHeading(anchorDate: Date, mode: CalendarMode): string {
  if (mode === "month") {
    return anchorDate.toLocaleDateString(undefined, { month: "long", year: "numeric" });
  }
  const week = buildWeekGrid(anchorDate);
  const first = week[0]?.date;
  const last = week[week.length - 1]?.date;
  if (!first || !last) return "";
  const firstLabel = first.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  const lastLabel = last.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
  return `${firstLabel} – ${lastLabel}`;
}

export function getPostCalendarMeta(post: PostReviewResponse): PostCalendarMeta {
  const enabledVariants = post.variants.filter((v) => v.is_enabled);
  const enabledPlatforms = Array.from(new Set(enabledVariants.map((v) => v.platform)));

  const blockingReasons: string[] = [];
  if (enabledVariants.length === 0) {
    blockingReasons.push("No platforms enabled");
  }
  for (const variant of enabledVariants) {
    const errors = variant.compatibility?.errors ?? [];
    if (errors.length > 0) {
      const codes = errors.map((e) => e.code).join(", ");
      blockingReasons.push(`${variant.platform}: ${codes}`);
    }
  }

  const hasInflight = enabledVariants.some((v) => INFLIGHT_STATUSES.has(v.publish_status));
  const hasScheduled = enabledVariants.some((v) => v.publish_status === "SCHEDULED");
  const hasAttention = enabledVariants.some(
    (v) => v.publish_status === "FAILED" || v.publish_status === "UNKNOWN_OUTCOME"
  );
  const hasPublished = enabledVariants.some(
    (v) => v.publish_status === "PUBLISHED" || v.publish_status === "ASSISTED_READY"
  );
  const hasSchedulable = enabledVariants.some((v) => SCHEDULABLE_STATUSES.has(v.publish_status));

  let state: PostSchedulingState;
  if (hasInflight) {
    state = "inflight";
  } else if (hasScheduled) {
    state = "scheduled";
  } else if (hasAttention) {
    state = "attention";
  } else if (hasPublished && !hasSchedulable) {
    state = "published";
  } else if (blockingReasons.length > 0 || !hasSchedulable) {
    if (!hasSchedulable && blockingReasons.length === 0) {
      blockingReasons.push("No schedulable variants remain");
    }
    state = "blocked_draft";
  } else {
    state = "ready_draft";
  }

  // Pick earliest explicit scheduled_for among enabled variants, falling back to created_at for published/attention items.
  const scheduledTimes = enabledVariants
    .map((v) => v.scheduled_for)
    .filter((iso): iso is string => Boolean(iso))
    .sort((a, b) => new Date(a).getTime() - new Date(b).getTime());

  const scheduledIso = scheduledTimes[0] ?? null;
  let calendarDateKey: string | null = null;
  if (scheduledIso) {
    const parsed = new Date(scheduledIso);
    if (!Number.isNaN(parsed.getTime())) {
      calendarDateKey = toLocalDateKey(parsed);
    }
  } else if ((hasPublished || hasAttention || hasInflight) && post.created_at) {
    const parsed = new Date(post.created_at);
    if (!Number.isNaN(parsed.getTime())) {
      calendarDateKey = toLocalDateKey(parsed);
    }
  }

  const firstLine =
    post.raw_text.trim().split("\n")[0]?.trim() || post.source_url || "Media-only post";
  const assistedUrl =
    enabledVariants.find((v) => v.publish_status === "ASSISTED_READY" && v.release_url)
      ?.release_url ?? null;

  return {
    post,
    state,
    title: firstLine,
    enabledPlatforms,
    scheduledIso,
    calendarDateKey,
    canReschedule: !hasInflight && hasSchedulable && blockingReasons.length === 0,
    canUnschedule: !hasInflight && hasScheduled,
    blockingReasons,
    assistedUrl,
  };
}

export function buildCadenceSlots(options: {
  count: number;
  startDateKey: string;
  timeHHMM: string;
  cadence: CadencePreset;
  skipOccupiedDateKeys?: Set<string>;
}): CadenceSlot[] {
  const { count, startDateKey, timeHHMM, cadence, skipOccupiedDateKeys } = options;
  if (count <= 0) return [];
  const slots: CadenceSlot[] = [];
  const usedKeys = new Set<string>(skipOccupiedDateKeys ?? []);

  let cursorKey = startDateKey;
  let safetyGuard = 0;

  while (slots.length < count && safetyGuard < 365) {
    safetyGuard += 1;
    const candidateDate = parseLocalDateKey(cursorKey);
    const dow = candidateDate.getDay(); // 0 Sun .. 6 Sat

    const matchesCadenceDay =
      cadence === "daily" ||
      cadence === "every_2_days" ||
      (cadence === "weekdays" && dow >= 1 && dow <= 5) ||
      (cadence === "mwf" && (dow === 1 || dow === 3 || dow === 5));

    if (matchesCadenceDay && !usedKeys.has(cursorKey)) {
      const utcIso = combineLocalDateTimeToUtcIso(cursorKey, timeHHMM);
      if (utcIso) {
        slots.push({ dateKey: cursorKey, timeHHMM, utcIso });
        usedKeys.add(cursorKey);
        cursorKey = addDaysToLocalDateKey(cursorKey, cadence === "every_2_days" ? 2 : 1);
        continue;
      }
    }
    cursorKey = addDaysToLocalDateKey(cursorKey, 1);
  }

  return slots;
}
