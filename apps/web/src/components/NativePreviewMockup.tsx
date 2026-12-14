"use client";

import { Heart, MessageCircle, Repeat2, Send, Share2, Bookmark } from "lucide-react";
import { PlatformIcon } from "@/components/PlatformIcon";
import {
  PLATFORM_CHAR_LIMITS,
  PLATFORM_LABELS,
  type PlatformKind,
  type UploadedMediaSummary,
  type VariantResponse,
} from "@/lib/types";

interface NativePreviewMockupProps {
  variant: VariantResponse;
  workspaceName: string;
  media: UploadedMediaSummary[];
  overrideText?: string;
  overrideTitle?: string;
}

const LINKEDIN_FOLD_CHARS = 210;

function CharBudgetRing({ length, limit }: { length: number; limit: number }) {
  const ratio = Math.min(1, length / Math.max(limit, 1));
  const r = 8;
  const circumference = 2 * Math.PI * r;
  const dashOffset = circumference * (1 - ratio);
  const stroke =
    length > limit ? "#B91C1C" : ratio > 0.85 ? "#B45309" : "#1D4ED8";

  return (
    <span className="inline-flex items-center gap-1.5 font-mono-metrics text-xs text-[var(--muted)]">
      <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true" className="-rotate-90">
        <circle cx="10" cy="10" r={r} fill="none" stroke="#E2E6EC" strokeWidth="2.2" />
        <circle
          cx="10"
          cy="10"
          r={r}
          fill="none"
          stroke={stroke}
          strokeWidth="2.2"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          strokeLinecap="round"
        />
      </svg>
      <span className={length > limit ? "font-semibold text-[var(--danger)]" : ""}>
        {length} / {limit}
      </span>
    </span>
  );
}

function MediaPreviewStrip({ media, platform }: { media: UploadedMediaSummary[]; platform: PlatformKind }) {
  if (media.length === 0) return null;
  const first = media[0];
  if (!first) return null;

  return (
    <div
      className={`mt-3 overflow-hidden rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] ${
        platform === "instagram" ? "aspect-[4/3] max-h-56" : "max-h-48"
      }`}
    >
      {first.preview_url && first.mime_type.startsWith("image/") ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={first.preview_url}
          alt={first.filename}
          width={640}
          height={360}
          className="h-full w-full object-cover"
        />
      ) : (
        <div className="flex h-32 flex-col items-center justify-center px-4 text-center">
          <span className="text-xs font-medium text-[var(--ink)]">{first.filename}</span>
          <span className="mt-1 font-mono-metrics text-[11px] text-[var(--muted)]">
            {first.mime_type}
            {media.length > 1 ? ` · +${media.length - 1} more` : ""}
            {first.subtitle_r2_key ? " · .srt ready" : ""}
          </span>
        </div>
      )}
    </div>
  );
}

export function NativePreviewMockup({
  variant,
  workspaceName,
  media,
  overrideText,
  overrideTitle,
}: NativePreviewMockupProps) {
  const displayText = overrideText ?? variant.adapted_text;
  const displayTitle = overrideTitle ?? variant.title ?? "";
  const limit = PLATFORM_CHAR_LIMITS[variant.platform];
  const needsLinkedInFold =
    variant.platform === "linkedin" && displayText.length > LINKEDIN_FOLD_CHARS;
  const previewBody = needsLinkedInFold
    ? displayText.slice(0, LINKEDIN_FOLD_CHARS).trimEnd()
    : displayText;

  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      {/* Native Feed Chrome Header */}
      <div className="flex items-center justify-between gap-3 border-b border-[var(--border)] px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded-full bg-[var(--surface-subtle)] text-xs font-semibold text-[var(--ink)]"
          >
            {workspaceName.slice(0, 1).toUpperCase()}
          </span>
          <div className="leading-tight">
            <p className="text-xs font-semibold text-[var(--ink)]">{workspaceName}</p>
            <p className="inline-flex items-center gap-1 text-[11px] text-[var(--muted)]">
              <PlatformIcon platform={variant.platform} colored className="h-3 w-3" />
              <span>{PLATFORM_LABELS[variant.platform]} preview</span>
              {variant.platform === "youtube" ? (
                <span className="ml-1 rounded bg-[var(--warn-bg)] px-1.5 py-0.5 font-medium text-[var(--warn)]">
                  Private draft
                </span>
              ) : null}
            </p>
          </div>
        </div>

        <CharBudgetRing length={displayText.length} limit={limit} />
      </div>

      {/* Feed Body */}
      <div className="px-4 py-3.5">
        {variant.platform === "youtube" && displayTitle ? (
          <p className="mb-1.5 text-sm font-semibold text-[var(--ink)]">{displayTitle}</p>
        ) : null}

        <p className="whitespace-pre-wrap break-words text-[13.5px] leading-relaxed text-[var(--ink)]">
          {previewBody || "Media-only post (no caption text)."}
          {needsLinkedInFold ? (
            <span className="ml-1 font-medium text-[var(--muted)]">…see more</span>
          ) : null}
        </p>

        <MediaPreviewStrip media={media} platform={variant.platform} />

        {variant.seo_keywords.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {variant.seo_keywords.map((kw) => (
              <span
                key={kw}
                className="rounded-md bg-[var(--surface-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--muted)]"
              >
                {kw}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      {/* Native-Style Quiet Action Footer */}
      <div className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2 text-[var(--muted)]">
        <div className="flex items-center gap-4 text-[11px]" aria-hidden="true">
          <span className="inline-flex items-center gap-1">
            <Heart className="h-3.5 w-3.5" /> Like
          </span>
          <span className="inline-flex items-center gap-1">
            <MessageCircle className="h-3.5 w-3.5" /> Comment
          </span>
          {variant.platform === "x" ? (
            <span className="inline-flex items-center gap-1">
              <Repeat2 className="h-3.5 w-3.5" /> Repost
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              {variant.platform === "instagram" ? (
                <Send className="h-3.5 w-3.5" />
              ) : (
                <Share2 className="h-3.5 w-3.5" />
              )}{" "}
              {variant.platform === "instagram" ? "Send" : "Share"}
            </span>
          )}
        </div>
        <span className="inline-flex items-center gap-1 text-[11px]" aria-hidden="true">
          <Bookmark className="h-3.5 w-3.5" /> Save
        </span>
      </div>
    </div>
  );
}
