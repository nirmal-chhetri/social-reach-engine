"use client";

import { RefreshCw, TrendingUp } from "lucide-react";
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
  onIngestTrends: () => Promise<void>;
}

const numberFmt = new Intl.NumberFormat("en-US");

export function AnalyticsView({
  overview,
  trends,
  isLoading,
  onRefresh,
  onIngestTrends,
}: AnalyticsViewProps) {
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xs">
        <div>
          <h2 className="text-balance text-lg font-semibold text-[var(--ink)]">
            Closed-Loop Reach Performance
          </h2>
          <p className="mt-0.5 text-sm text-[var(--muted)]">
            Weighted by shares, saves, comments, and watch retention normalized against each
            platform baseline.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isLoading}
            onClick={onIngestTrends}
            className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <TrendingUp className="h-4 w-4" aria-hidden="true" />
            Ingest Free Trends
          </button>
          <button
            type="button"
            disabled={isLoading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] px-3.5 py-2 text-sm font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            {isLoading ? "Refreshing…" : "Refresh Metrics"}
          </button>
        </div>
      </div>

      {/* Platform Table */}
      <div className="overflow-x-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-xs">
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
              overview.platforms.map((row) => (
                <tr key={row.platform} className="hover:bg-[var(--bg)]">
                  <td className="px-4 py-3 font-medium text-[var(--ink)]">
                    {PLATFORM_LABELS[row.platform]}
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
                  <td className="px-4 py-3 text-right font-mono-metrics font-semibold">
                    <span
                      className={
                        row.avg_normalized_score >= 1.5
                          ? "text-[var(--ok)]"
                          : "text-[var(--ink)]"
                      }
                    >
                      {row.avg_normalized_score.toFixed(2)}×
                    </span>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-sm text-[var(--muted)]">
                  No metrics captured yet. Publish posts and record T+24h or T+72h snapshots to
                  surface empirical baseline multipliers.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Structural Winners Leaderboard */}
      <div className="grid gap-6 md:grid-cols-2">
        <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xs">
          <h3 className="text-base font-semibold text-[var(--ink)]">Winning Structure Patterns</h3>
          {overview && overview.top_patterns.length > 0 ? (
            <ul className="mt-3 divide-y divide-[var(--border)] text-sm tabular-nums">
              {overview.top_patterns.map((p) => (
                <li
                  key={`${p.platform}-${p.hook_type}-${p.post_format}`}
                  className="flex items-center justify-between py-2.5"
                >
                  <div>
                    <span className="font-medium text-[var(--ink)]">
                      {PLATFORM_LABELS[p.platform]} · {p.hook_type}
                    </span>
                    <span className="ml-2 text-xs text-[var(--muted)]">
                      ({p.post_format}, n={p.sample_count})
                    </span>
                  </div>
                  <span className="font-mono-metrics font-semibold text-[var(--ok)]">
                    {p.avg_normalized_score.toFixed(2)}×
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-[var(--muted)]">
              Patterns will rank automatically once posts log reach snapshots.
            </p>
          )}
        </section>

        <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-xs">
          <h3 className="text-base font-semibold text-[var(--ink)]">Recent Trend Signals</h3>
          {trends.length > 0 ? (
            <ul className="mt-3 divide-y divide-[var(--border)] text-sm">
              {trends.map((t) => (
                <li key={t.id} className="py-2.5">
                  <p className="font-medium text-[var(--ink)]">{t.title_or_hook}</p>
                  <p className="mt-0.5 font-mono-metrics text-xs text-[var(--muted)]">
                    {t.source} · hook={t.hook_pattern ?? "statement"} · outlier={t.outlier_score}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-[var(--muted)]">
              Click “Ingest Free Trends” to fetch fresh YouTube mostPopular hooks (1 quota unit).
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
