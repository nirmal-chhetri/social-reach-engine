"use client";

import { useState } from "react";
import { FileAudio, Sparkles, Upload } from "lucide-react";
import {
  PLATFORM_LABELS,
  type PlatformKind,
  type UploadedMediaSummary,
  type UserMode,
} from "@/lib/types";

const AVAILABLE_PLATFORMS: PlatformKind[] = [
  "linkedin",
  "instagram",
  "facebook",
  "youtube",
  "x",
];

const MODE_OPTIONS: { id: UserMode; label: string; hint: string }[] = [
  {
    id: "OPTIMIZE",
    label: "Optimize for Reach",
    hint: "Data-backed hook & SEO tuning anchored to your past winners",
  },
  {
    id: "EXACT",
    label: "Post Exact",
    hint: "Zero AI changes — verbatim text with compatibility checks only",
  },
  {
    id: "GENERATE",
    label: "Draft with AI",
    hint: "Expand brief bullets or a link into platform-native drafts",
  },
];

interface ComposeWorkbenchProps {
  uploadedMedia: UploadedMediaSummary[];
  isUploading: boolean;
  isTranscribingId: string | null;
  isPreparing: boolean;
  onUploadFile: (file: File) => Promise<void>;
  onTranscribeAsset: (assetId: string) => Promise<void>;
  onPreparePost: (payload: {
    mode: UserMode;
    rawText: string;
    sourceUrl: string | null;
    targetPlatforms: PlatformKind[];
    madeWithAi: boolean;
    youtubeTitle: string;
  }) => Promise<void>;
}

export function ComposeWorkbench({
  uploadedMedia,
  isUploading,
  isTranscribingId,
  isPreparing,
  onUploadFile,
  onTranscribeAsset,
  onPreparePost,
}: ComposeWorkbenchProps) {
  const [mode, setMode] = useState<UserMode>("OPTIMIZE");
  const [rawText, setRawText] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [youtubeTitle, setYoutubeTitle] = useState("");
  const [madeWithAi, setMadeWithAi] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [selectedPlatforms, setSelectedPlatforms] = useState<PlatformKind[]>([
    "linkedin",
    "instagram",
    "x",
  ]);

  function togglePlatform(platform: PlatformKind) {
    setSelectedPlatforms((prev) =>
      prev.includes(platform) ? prev.filter((p) => p !== platform) : [...prev, platform]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    await onPreparePost({
      mode,
      rawText,
      sourceUrl: sourceUrl.trim() || null,
      targetPlatforms: selectedPlatforms,
      madeWithAi,
      youtubeTitle: youtubeTitle.trim(),
    });
  }

  const activeModeMeta = MODE_OPTIONS.find((m) => m.id === mode) ?? MODE_OPTIONS[0];

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xs"
    >
      {/* Mode Selector */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border)] pb-4">
        <div
          role="radiogroup"
          aria-label="Content processing mode"
          className="inline-flex rounded-md border border-[var(--border)] bg-[var(--bg)] p-1"
        >
          {MODE_OPTIONS.map((option) => {
            const active = mode === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setMode(option.id)}
                className={`rounded px-3 py-1.5 text-sm font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                  active
                    ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                    : "text-[var(--muted)] hover:text-[var(--ink)]"
                }`}
              >
                {option.label}
              </button>
            );
          })}
        </div>

        <p className="text-xs text-[var(--muted)]">{activeModeMeta?.hint}</p>
      </div>

      {/* Drop Zone */}
      <div className="mt-5">
        <label
          htmlFor="media-file-input"
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={async (e) => {
            e.preventDefault();
            setIsDragging(false);
            const file = e.dataTransfer.files?.[0];
            if (file) {
              await onUploadFile(file);
            }
          }}
          className={`flex cursor-pointer flex-col items-center justify-center rounded-md border border-dashed px-4 py-5 text-center transition-[border-color,background-color] ${
            isDragging
              ? "border-[var(--accent)] bg-blue-50/50"
              : "border-[var(--border)] bg-[var(--bg)] hover:border-[var(--muted)]"
          }`}
        >
          <Upload className="h-5 w-5 text-[var(--muted)]" aria-hidden="true" />
          <span className="mt-2 text-sm font-medium text-[var(--ink)]">
            {isUploading ? "Uploading direct to Cloudflare R2…" : "Drop video or image, or browse"}
          </span>
          <span className="mt-0.5 text-xs text-[var(--muted)]">
            MP4, MOV, PNG, JPEG, WebP up to 100&nbsp;MB — bypasses API RAM
          </span>
          <input
            id="media-file-input"
            type="file"
            accept="video/mp4,video/quicktime,image/png,image/jpeg,image/webp"
            className="sr-only"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) {
                await onUploadFile(file);
                e.target.value = "";
              }
            }}
          />
        </label>

        {uploadedMedia.length > 0 ? (
          <ul className="mt-3 space-y-2">
            {uploadedMedia.map((media) => (
              <li
                key={media.asset_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm"
              >
                <div className="min-w-0">
                  <p className="truncate font-medium text-[var(--ink)]">{media.filename}</p>
                  <p className="font-mono-metrics text-xs text-[var(--muted)]">
                    {media.mime_type} · {(media.byte_size / 1024).toFixed(1)}&nbsp;KB
                    {media.subtitle_r2_key ? " · .srt captions attached" : ""}
                  </p>
                </div>

                {media.mime_type.startsWith("video/") ? (
                  <button
                    type="button"
                    disabled={isTranscribingId === media.asset_id}
                    onClick={() => onTranscribeAsset(media.asset_id)}
                    className="inline-flex items-center gap-1.5 rounded border border-[var(--border)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    <FileAudio className="h-3.5 w-3.5" aria-hidden="true" />
                    {isTranscribingId === media.asset_id
                      ? "Generating .srt…"
                      : media.subtitle_r2_key
                        ? "Regenerate .srt"
                        : "Generate .srt"}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      {/* Main Content Input */}
      <div className="mt-5 space-y-4">
        <div>
          <label htmlFor="post-raw-text" className="mb-1.5 block text-sm font-medium text-[var(--ink)]">
            {mode === "GENERATE" ? "Topic, Notes, or Bullet Points" : "Post Copy"}
          </label>
          <textarea
            id="post-raw-text"
            name="rawText"
            rows={5}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            placeholder={
              mode === "EXACT"
                ? "Paste exact copy to publish untouched across selected networks…"
                : "Drop your draft, insights, or video notes…"
            }
            className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2.5 text-sm leading-relaxed text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="post-source-url" className="mb-1 block text-sm font-medium text-[var(--ink)]">
              Reference Link (Optional)
            </label>
            <input
              id="post-source-url"
              name="sourceUrl"
              type="url"
              value={sourceUrl}
              onChange={(e) => setSourceUrl(e.target.value)}
              placeholder="https://example.com/post…"
              className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            />
          </div>

          {selectedPlatforms.includes("youtube") ? (
            <div>
              <label
                htmlFor="post-yt-title"
                className="mb-1 block text-sm font-medium text-[var(--ink)]"
              >
                YouTube Video Title
              </label>
              <input
                id="post-yt-title"
                name="youtubeTitle"
                type="text"
                maxLength={100}
                value={youtubeTitle}
                onChange={(e) => setYoutubeTitle(e.target.value)}
                placeholder="How we eliminated duplicate posts…"
                className="w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              />
            </div>
          ) : null}
        </div>
      </div>

      {/* Platform Selection & Submit Bar */}
      <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-[var(--border)] pt-4">
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Target channels">
          {AVAILABLE_PLATFORMS.map((platform) => {
            const active = selectedPlatforms.includes(platform);
            return (
              <button
                key={platform}
                type="button"
                aria-pressed={active}
                onClick={() => togglePlatform(platform)}
                className={`rounded-md border px-3 py-1.5 text-sm font-medium transition-[color,background-color,border-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                  active
                    ? "border-[var(--accent)] bg-blue-50 text-[var(--accent)]"
                    : "border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:text-[var(--ink)]"
                }`}
              >
                {PLATFORM_LABELS[platform]}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-[var(--muted)]">
            <input
              type="checkbox"
              checked={madeWithAi}
              onChange={(e) => setMadeWithAi(e.target.checked)}
              className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
            />
            Label AI-generated media
          </label>

          <button
            type="submit"
            disabled={isPreparing || selectedPlatforms.length === 0}
            className="inline-flex items-center gap-2 rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white transition-[opacity,background-color] hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            {isPreparing ? "Preparing…" : "Prepare Review Card"}
          </button>
        </div>
      </div>
    </form>
  );
}
