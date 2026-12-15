"use client";

import { ArrowUpRight, RefreshCw, TrendingUp } from "lucide-react";
import { PlatformIcon } from "@/components/PlatformIcon";
import {
  PLATFORM_LABELS,
  type AnalyticsOverviewResponse,
  type TrendSignalItem,
} from "@/lib/types";

interface AnalyticsViewProps {
  overview: AnalyticsOverviewResponse | null;
  trends: TrendSignalItem[];
  isLoading: boolean;
  onRefresh: () => Promise<void>;
  onSyncMetrics: () => Promise<void>;
  onIngestTrends: () => Promise<void>;
  onGoCompose: () => void;
}

const numberFmt = new Intl.NumberFormat("en-US");

const SIGNAL_WEIGHTS = [
  { label: "Shares & Sends", weight: "5.0×", pct: 100, color: "bg-[#1D4ED8]" },
  { label: "Saves", weight: "4.5×", pct: 90, color: "bg-[#3B82F6]" },
  { label: "Comments", weight: "3.0×", pct: 60, color: "bg-[#64748B]" },
  { label: "Likes", weight: "1.0×", pct: 20, color: "bg-[#CBD5E1]" },
];

export function AnalyticsView({
  overview,
  trends,
  isLoading,
  onRefresh,
  onSyncMetrics,
  onIngestTrends,
  onGoCompose,
}: AnalyticsViewProps) {
  const totalPosts = overview
    ? overview.platforms.reduce((acc, p) => acc + p.variants_measured, 0)
    : 0;
  const totalHighSignal = overview
    ? overview.platforms.reduce(
        (acc, p) => acc + p.total_shares_sends + p.total_saves + p.total_comments,
        0
      )
    : 0;
  const topPattern = overview?.top_patterns[0] ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div>
          <h2 className="text-balance text-lg font-semibold text-[var(--ink)]">
            Closed-Loop Reach Performance
          </h2>
          <p className="mt-0.5 text-sm text-[var(--muted)]">
            Normalized against each platform’s rolling baseline so LinkedIn impressions and YouTube
            Shorts compare fairly.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={onIngestTrends}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <TrendingUp className="h-4 w-4" aria-hidden="true" />
            Ingest Free Trends
          </button>
          <button
            type="button"
            disabled={isLoading}
            onClick={onSyncMetrics}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Sync Insights
          </button>
          <button
            type="button"
            disabled={isLoading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-sm font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            {isLoading ? "Refreshing…" : "Refresh Metrics"}
          </button>
        </div>
      </div>

      {/* 3-Metric Editorial KPI Summary */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">Measured Variants (30d)</p>
          <p className="mt-1.5 font-mono-metrics text-2xl font-semibold text-[var(--ink)]">
            {numberFmt.format(totalPosts)}
          </p>
          <p className="mt-1 text-xs text-[var(--muted)]">Snapshots at T+6h, 24h, 72h & 7d</p>
        </div>

        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">High-Signal Actions</p>
          <p className="mt-1.5 font-mono-metrics text-2xl font-semibold text-[var(--ink)]">
            {numberFmt.format(totalHighSignal)}
          </p>
          <p className="mt-1 text-xs text-[var(--muted)]">Shares, sends, saves & comments</p>
        </div>

        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">Top Winning Structure</p>
          <p className="mt-1.5 font-mono-metrics text-2xl font-semibold text-[var(--ok)]">
            {topPattern ? `${topPattern.avg_normalized_score.toFixed(2)}×` : "—"}
          </p>
          <p className="mt-1 truncate text-xs text-[var(--muted)]">
            {topPattern
              ? `${PLATFORM_LABELS[topPattern.platform]} · ${topPattern.hook_type} (${topPattern.post_format})`
              : "Awaiting first T+24h snapshot"}
          </p>
        </div>
      </div>

      {/* Platform Table with Baseline Multiplier Bars */}
      <div className="overflow-x-auto rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <table className="w-full border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--muted)]">
              <th className="px-4 py-3">Platform</th>
              <th className="px-4 py-3 text-right">Posts</th>
              <th className="px-4 py-3 text-right">Impressions / Views</th>
              <th className="px-4 py-3 text-right">Shares / Sends</th>
              <th className="px-4 py-3 text-right">Saves</th>
              <th className="px-4 py-3 text-right">Comments</th>
              <th className="px-4 py-3 text-right">Normalized Score</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border)] tabular-nums">
            {overview && overview.platforms.length > 0 ? (
              overview.platforms.map((row) => {
                const barWidth = Math.min(100, (row.avg_normalized_score / 3.0) * 100);
                return (
                  <tr key={row.platform} className="hover:bg-[var(--bg)]">
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center gap-2 font-medium text-[var(--ink)]">
                        <PlatformIcon platform={row.platform} colored className="h-4 w-4" />
                        {PLATFORM_LABELS[row.platform]}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-mono-metrics">{row.variants_measured}</td>
                    <td className="px-4 py-3 text-right font-mono-metrics">
                      {numberFmt.format(Math.max(row.total_impressions, row.total_views))}
                    </td>
                    <td className="px-4 py-3 text-right font-mono-metrics font-medium text-[var(--ink)]">
                      {numberFmt.format(row.total_shares_sends)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono-metrics">
                      {numberFmt.format(row.total_saves)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono-metrics">
                      {numberFmt.format(row.total_comments)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-2.5">
                        <span
                          aria-hidden="true"
                          className="relative hidden h-1.5 w-16 overflow-hidden rounded-full bg-[var(--surface-subtle)] sm:inline-block"
                        >
                          <span
                            className={`block h-full rounded-full ${
                              row.avg_normalized_score >= 1.5
                                ? "bg-[var(--ok)]"
                                : "bg-[var(--accent)]"
                            }`}
                            style={{ width: `${barWidth}%` }}
                          />
                        </span>
                        <span
                          className={`font-mono-metrics font-semibold ${
                            row.avg_normalized_score >= 1.5
                              ? "text-[var(--ok)]"
                              : "text-[var(--ink)]"
                          }`}
                        >
                          {row.avg_normalized_score.toFixed(2)}×
                        </span>
                      </div>
                    </td>
                  </tr>
                );
              })
            ) : (
              <tr>
                <td colSpan={7} className="px-4 py-10 text-center">
                  <p className="text-sm font-medium text-[var(--ink)]">
                    No post metrics recorded yet
                  </p>
                  <p className="mx-auto mt-1 max-w-md text-xs text-[var(--muted)]">
                    Once published posts record T+24h and T+72h snapshots, each network is ranked
                    relative to your rolling 30-day median (1.00× = baseline).
                  </p>
                  <button
                    type="button"
                    onClick={onGoCompose}
                    className="mt-4 inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    Compose Your First Post
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Bottom Analytical Grid */}
      <div className="grid gap-6 lg:grid-cols-3">
        <section className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5">
          <h3 className="text-sm font-semibold text-[var(--ink)]">Scoring Weight Model</h3>
          <p className="mt-1 text-xs text-[var(--muted)]">
            Distribution signals prioritized over passive likes.
          </p>
          <ul className="mt-4 space-y-2.5 text-xs">
            {SIGNAL_WEIGHTS.map((item) => (
              <li key={item.label} className="space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-[var(--ink)]">{item.label}</span>
                  <span className="font-mono-metrics font-medium text-[var(--muted)]">
                    {item.weight}
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-subtle)]">
                  <div className={`h-full rounded-full ${item.color}`} style={{ width: `${item.pct}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5">
          <h3 className="text-sm font-semibold text-[var(--ink)]">Winning Structure Patterns</h3>
          {overview && overview.top_patterns.length > 0 ? (
            <ul className="mt-3 divide-y divide-[var(--border)] text-sm tabular-nums">
              {overview.top_patterns.map((p) => (
                <li
                  key={`${p.platform}-${p.hook_type}-${p.post_format}`}
                  className="flex items-center justify-between gap-2 py-2.5"
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium text-[var(--ink)]">
                      {PLATFORM_LABELS[p.platform]} · {p.hook_type}
                    </p>
                    <p className="text-xs text-[var(--muted)]">
                      {p.post_format} (n={p.sample_count})
                    </p>
                  </div>
                  <span className="font-mono-metrics font-semibold text-[var(--ok)]">
                    {p.avg_normalized_score.toFixed(2)}×
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-xs leading-relaxed text-[var(--muted)]">
              After 15–20 posts, winning hook styles (question, contrarian, stat) and formats rank
              empirically here and automatically anchor future Optimize Mode drafts.
            </p>
          )}
        </section>

        <section className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5">
          <h3 className="text-sm font-semibold text-[var(--ink)]">Recent Trend Signals</h3>
          {trends.length > 0 ? (
            <ul className="mt-3 divide-y divide-[var(--border)] text-sm">
              {trends.map((t) => (
                <li key={t.id} className="py-2.5">
                  <p className="line-clamp-2 font-medium text-[var(--ink)]">{t.title_or_hook}</p>
                  <p className="mt-0.5 font-mono-metrics text-[11px] text-[var(--muted)]">
                    {t.source} · {t.hook_pattern ?? "statement"} · {t.outlier_score}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-xs leading-relaxed text-[var(--muted)]">
              Click “Ingest Free Trends” above to pull legal YouTube mostPopular hooks (1 quota unit
              per call) or public RSS feeds.
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
