"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  FileAudio,
  Film,
  ImagePlus,
  Info,
  Trash2,
} from "lucide-react";
import {
  assessShortFormReadiness,
  captureVideoFrameAsJpeg,
  formatAspectRatio,
  formatDurationClock,
} from "@/lib/videoPackaging";
import type { UploadedMediaSummary, VariantResponse } from "@/lib/types";

interface ShortFormVideoReadoutProps {
  media: UploadedMediaSummary;
  isTranscribing: boolean;
  onTranscribe: (assetId: string) => Promise<void>;
}

/**
 * Compact Compose readout shown progressively only when a video asset is attached.
 */
export function ShortFormVideoReadout({
  media,
  isTranscribing,
  onTranscribe,
}: ShortFormVideoReadoutProps) {
  const badges = assessShortFormReadiness({
    width: media.width,
    height: media.height,
    duration_sec: media.duration_sec,
  });

  const resolutionLabel =
    media.width && media.height ? `${media.width}×${media.height}` : "Resolution pending";
  const aspectLabel = formatAspectRatio(media.width, media.height);
  const durationLabel = formatDurationClock(media.duration_sec);

  return (
    <div
      data-testid="short-form-packaging-panel"
      className="mt-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink)]">
            <Film className="h-3.5 w-3.5 text-[var(--accent)]" aria-hidden="true" />
            Short-Form Video Packaging
          </span>
          <span className="font-mono-metrics tabular-nums rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 text-[11px] text-[var(--ink)]">
            {resolutionLabel}
          </span>
          <span className="font-mono-metrics tabular-nums rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 text-[11px] text-[var(--muted)]">
            {aspectLabel}
          </span>
          <span className="font-mono-metrics tabular-nums rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 text-[11px] text-[var(--muted)]">
            {durationLabel}
          </span>
        </div>

        <button
          type="button"
          disabled={isTranscribing}
          onClick={() => onTranscribe(media.asset_id)}
          className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
        >
          {media.subtitle_r2_key ? (
            <>
              <CheckCircle2 className="h-3.5 w-3.5 text-[var(--ok)]" aria-hidden="true" />
              Captions (.srt) attached
            </>
          ) : (
            <>
              <FileAudio className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
              {isTranscribing ? "Generating .srt…" : "Generate .srt captions"}
            </>
          )}
        </button>
      </div>

      <div className="mt-2.5 flex flex-wrap gap-2">
        {badges.map((badge) => (
          <span
            key={badge.platform}
            className={`font-mono-metrics inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] ${
              badge.tone === "ok"
                ? "border-emerald-200 bg-[var(--ok-bg)] text-[var(--ok)]"
                : badge.tone === "warn"
                  ? "border-amber-200 bg-[var(--warn-bg)] text-[var(--warn)]"
                  : "border-red-200 bg-[var(--danger-bg)] text-[var(--danger)]"
            }`}
          >
            <strong className="font-semibold">{badge.label}</strong>
            <span>· {badge.detail}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

interface VariantPackagingControlsProps {
  variant: VariantResponse;
  videoMedia: UploadedMediaSummary | null;
  localVideoFile: File | null;
  isBusy: boolean;
  onUploadCoverImage: (file: File) => Promise<string | null>;
  onUpdateVariant: (
    variantId: string,
    patch: {
      cover_asset_id?: string | null;
      clear_cover?: boolean;
      thumb_offset_ms?: number | null;
      clear_thumb_offset?: boolean;
    }
  ) => Promise<boolean>;
}

/**
 * Per-variant short-form cover/thumbnail offset & delivery notes rendered inside PreFlightReviewCard.
 */
export function VariantPackagingControls({
  variant,
  videoMedia,
  localVideoFile,
  isBusy,
  onUploadCoverImage,
  onUpdateVariant,
}: VariantPackagingControlsProps) {
  const [offsetSeconds, setOffsetSeconds] = useState<string>(
    variant.thumb_offset_ms != null ? String(variant.thumb_offset_ms / 1000) : ""
  );
  const [isWorkingCover, setIsWorkingCover] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    setOffsetSeconds(
      variant.thumb_offset_ms != null ? String(variant.thumb_offset_ms / 1000) : ""
    );
    setLocalError(null);
  }, [variant.id, variant.thumb_offset_ms]);

  const supportsCover =
    Boolean(videoMedia) && (variant.platform === "instagram" || variant.platform === "youtube");
  const supportsOffset = Boolean(videoMedia) && variant.platform === "instagram";
  const warnings = variant.packaging_warnings ?? [];
  const deliveryNote = variant.delivery_note ?? null;

  if (!supportsCover && warnings.length === 0 && !deliveryNote) {
    return null;
  }

  async function handleSaveOffset() {
    setLocalError(null);
    const trimmed = offsetSeconds.trim();
    if (!trimmed) {
      await onUpdateVariant(variant.id, { clear_thumb_offset: true });
      return;
    }
    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed) || parsed < 0) {
      setLocalError("Frame offset must be a non-negative number of seconds.");
      return;
    }
    const ms = Math.round(parsed * 1000);
    await onUpdateVariant(variant.id, { thumb_offset_ms: ms });
  }

  async function handleCoverUpload(file: File) {
    setLocalError(null);
    setIsWorkingCover(true);
    try {
      const assetId = await onUploadCoverImage(file);
      if (assetId) {
        await onUpdateVariant(variant.id, { cover_asset_id: assetId });
      }
    } catch (err: unknown) {
      setLocalError(err instanceof Error ? err.message : "Could not upload cover image.");
    } finally {
      setIsWorkingCover(false);
    }
  }

  async function handleCaptureFrame() {
    if (!localVideoFile) return;
    setLocalError(null);
    setIsWorkingCover(true);
    try {
      const parsed = Number(offsetSeconds.trim());
      const ms = Number.isFinite(parsed) && parsed >= 0 ? Math.round(parsed * 1000) : 0;
      const jpegFile = await captureVideoFrameAsJpeg(localVideoFile, ms);
      const assetId = await onUploadCoverImage(jpegFile);
      if (assetId) {
        await onUpdateVariant(variant.id, { cover_asset_id: assetId });
      }
    } catch (err: unknown) {
      setLocalError(err instanceof Error ? err.message : "Could not capture frame from video.");
    } finally {
      setIsWorkingCover(false);
    }
  }

  return (
    <div
      data-testid="variant-packaging-controls"
      className="space-y-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3.5"
    >
      {deliveryNote ? (
        <div className="flex items-start gap-2 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-[var(--accent)]">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{deliveryNote}</span>
        </div>
      ) : null}

      {warnings.length > 0 ? (
        <div
          role="status"
          className="space-y-1 rounded-md border border-amber-200 bg-[var(--warn-bg)] px-3 py-2 text-xs text-[var(--warn)]"
        >
          <p className="inline-flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            Non-fatal packaging notices (video published cleanly)
          </p>
          <ul className="list-disc pl-5 text-[11px] text-[var(--ink)]">
            {warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {supportsCover ? (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[var(--ink)]">
              {variant.platform === "youtube"
                ? "YouTube Shorts Cover & Captions"
                : "Instagram Reels Cover Frame"}
            </span>
            {variant.cover_asset_id ? (
              <span className="font-mono-metrics inline-flex items-center gap-1 rounded bg-[var(--ok-bg)] px-2 py-0.5 text-[11px] text-[var(--ok)]">
                Custom cover attached
              </span>
            ) : variant.thumb_offset_ms != null ? (
              <span className="font-mono-metrics tabular-nums rounded bg-[var(--surface)] px-2 py-0.5 text-[11px] text-[var(--muted)]">
                Offset {(variant.thumb_offset_ms / 1000).toFixed(1)}s
              </span>
            ) : null}
          </div>

          {localError ? (
            <p role="alert" className="text-xs text-[var(--danger)]">
              {localError}
            </p>
          ) : null}

          <div className="flex flex-wrap items-end gap-2.5">
            {supportsOffset ? (
              <div className="flex items-end gap-2">
                <div>
                  <label
                    htmlFor={`thumb-offset-${variant.id}`}
                    className="block text-[11px] font-medium text-[var(--muted)]"
                  >
                    Frame Offset (sec)
                  </label>
                  <input
                    id={`thumb-offset-${variant.id}`}
                    type="number"
                    min={0}
                    step="0.5"
                    value={offsetSeconds}
                    onChange={(e) => setOffsetSeconds(e.target.value)}
                    placeholder="e.g. 2.5"
                    disabled={isBusy || isWorkingCover}
                    className="font-mono-metrics mt-1 w-24 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
                  />
                </div>
                <button
                  type="button"
                  disabled={isBusy || isWorkingCover}
                  onClick={() => void handleSaveOffset()}
                  className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] disabled:opacity-50"
                >
                  Save Offset
                </button>
              </div>
            ) : null}

            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)]">
              <ImagePlus className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
              {isWorkingCover
                ? "Uploading cover…"
                : variant.platform === "instagram"
                  ? "Upload JPEG Cover"
                  : "Upload Cover (JPEG/PNG)"}
              <input
                type="file"
                accept={variant.platform === "instagram" ? "image/jpeg" : "image/jpeg,image/png"}
                disabled={isBusy || isWorkingCover}
                className="sr-only"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (f) {
                    await handleCoverUpload(f);
                    e.target.value = "";
                  }
                }}
              />
            </label>

            {localVideoFile ? (
              <button
                type="button"
                disabled={isBusy || isWorkingCover}
                onClick={() => void handleCaptureFrame()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] disabled:opacity-50"
              >
                <Camera className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
                Capture Frame as Cover
              </button>
            ) : null}

            {variant.cover_asset_id ? (
              <button
                type="button"
                disabled={isBusy || isWorkingCover}
                onClick={() => void onUpdateVariant(variant.id, { clear_cover: true })}
                className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--danger)] hover:bg-[var(--danger-bg)] disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Remove Cover
              </button>
            ) : null}
          </div>

          <p className="text-[11px] text-[var(--muted)]">
            {variant.platform === "youtube"
              ? "YouTube custom thumbnails must be JPEG or PNG (<= 2 MB). Whisper .srt captions attach automatically on publish."
              : "Instagram Reels custom covers must be JPEG (<= 8 MB) and override Frame Offset when both are set."}
          </p>
        </div>
      ) : null}
    </div>
  );
}
