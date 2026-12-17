export interface ProbedVideoMetadata {
  width: number | null;
  height: number | null;
  durationSec: number | null;
}

export interface ShortFormReadinessBadge {
  platform: "tiktok" | "youtube" | "instagram";
  label: string;
  tone: "ok" | "warn" | "error";
  detail: string;
}

function gcd(a: number, b: number): number {
  let x = Math.abs(Math.round(a));
  let y = Math.abs(Math.round(b));
  while (y !== 0) {
    const t = y;
    y = x % y;
    x = t;
  }
  return x || 1;
}

export function formatAspectRatio(width: number | null | undefined, height: number | null | undefined): string {
  if (!width || !height || width <= 0 || height <= 0) return "Unknown ratio";
  const ratio = width / height;
  if (Math.abs(ratio - 9 / 16) < 0.04) return "9:16";
  if (Math.abs(ratio - 16 / 9) < 0.04) return "16:9";
  if (Math.abs(ratio - 1) < 0.03) return "1:1";
  if (Math.abs(ratio - 4 / 5) < 0.04) return "4:5";
  const div = gcd(width, height);
  return `${Math.round(width / div)}:${Math.round(height / div)}`;
}

export function formatDurationClock(durationSec: number | null | undefined): string {
  if (durationSec == null || !Number.isFinite(durationSec) || durationSec <= 0) {
    return "--:--";
  }
  const rounded = Math.round(durationSec);
  const mins = Math.floor(rounded / 60);
  const secs = rounded % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function assessShortFormReadiness(meta: {
  width?: number | null;
  height?: number | null;
  duration_sec?: number | null;
}): ShortFormReadinessBadge[] {
  const width = meta.width ?? null;
  const height = meta.height ?? null;
  const dur = meta.duration_sec ?? null;
  const isVerticalOrSquare = width && height ? height >= width : null;
  const isLandscape = width && height ? width > height : false;

  const tiktok: ShortFormReadinessBadge =
    dur !== null && dur > 600
      ? { platform: "tiktok", label: "TikTok", tone: "error", detail: "> 10m limit" }
      : isLandscape
        ? { platform: "tiktok", label: "TikTok", tone: "warn", detail: "Landscape (prefer 9:16)" }
        : { platform: "tiktok", label: "TikTok", tone: "ok", detail: "Draft Inbox ready" };

  const youtube: ShortFormReadinessBadge =
    isVerticalOrSquare && dur !== null && dur > 180
      ? { platform: "youtube", label: "YT Shorts", tone: "warn", detail: "> 3m (standard video)" }
      : isLandscape
        ? { platform: "youtube", label: "YouTube", tone: "ok", detail: "Standard 16:9 video" }
        : { platform: "youtube", label: "YT Shorts", tone: "ok", detail: "Shorts eligible (<=3m)" };

  const instagram: ShortFormReadinessBadge =
    dur !== null && (dur < 3 || dur > 900)
      ? { platform: "instagram", label: "IG Reels", tone: "error", detail: "Requires 3s–15m" }
      : dur !== null && dur > 90
        ? { platform: "instagram", label: "IG Reels", tone: "warn", detail: "> 90s (lower reach)" }
        : isLandscape
          ? { platform: "instagram", label: "IG Reels", tone: "warn", detail: "Landscape (prefer 9:16)" }
          : { platform: "instagram", label: "IG Reels", tone: "ok", detail: "Reels ready" };

  return [tiktok, youtube, instagram];
}

export async function probeVideoMetadata(file: File): Promise<ProbedVideoMetadata> {
  if (typeof window === "undefined" || !file.type.startsWith("video/")) {
    return { width: null, height: null, durationSec: null };
  }

  return new Promise<ProbedVideoMetadata>((resolve) => {
    const objectUrl = URL.createObjectURL(file);
    const video = document.createElement("video");
    video.preload = "metadata";
    video.muted = true;
    video.playsInline = true;

    let settled = false;
    const finish = (result: ProbedVideoMetadata) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      video.removeAttribute("src");
      video.load();
      URL.revokeObjectURL(objectUrl);
      resolve(result);
    };

    const timer = window.setTimeout(() => {
      finish({ width: null, height: null, durationSec: null });
    }, 4000);

    video.onloadedmetadata = () => {
      const width = video.videoWidth > 0 ? Math.round(video.videoWidth) : null;
      const height = video.videoHeight > 0 ? Math.round(video.videoHeight) : null;
      const durationSec =
        Number.isFinite(video.duration) && video.duration > 0
          ? Number(video.duration.toFixed(2))
          : null;
      finish({ width, height, durationSec });
    };

    video.onerror = () => {
      finish({ width: null, height: null, durationSec: null });
    };

    video.src = objectUrl;
  });
}

export async function captureVideoFrameAsJpeg(
  file: File,
  offsetMs: number
): Promise<File> {
  if (typeof window === "undefined" || !file.type.startsWith("video/")) {
    throw new Error("Local video file is required to capture a cover frame.");
  }

  const maxEdge = 1280;
  const maxBytes = Math.floor(1.8 * 1024 * 1024);

  return new Promise<File>((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const video = document.createElement("video");
    video.preload = "auto";
    video.muted = true;
    video.playsInline = true;

    let settled = false;
    const cleanup = () => {
      window.clearTimeout(timer);
      video.removeAttribute("src");
      video.load();
      URL.revokeObjectURL(objectUrl);
    };

    const fail = (err: Error) => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(err);
    };

    const timer = window.setTimeout(() => {
      fail(new Error("Timed out decoding video frame in browser."));
    }, 6000);

    video.onerror = () => {
      fail(new Error("Browser could not decode this video to capture a frame."));
    };

    video.onloadeddata = () => {
      const targetSec = Math.max(
        0,
        Math.min(offsetMs / 1000, Number.isFinite(video.duration) ? Math.max(0, video.duration - 0.05) : 0)
      );
      try {
        video.currentTime = targetSec;
      } catch {
        fail(new Error("Could not seek video to the requested frame offset."));
      }
    };

    video.onseeked = async () => {
      if (settled) return;
      const vw = video.videoWidth;
      const vh = video.videoHeight;
      if (!vw || !vh) {
        fail(new Error("Video frame dimensions unavailable."));
        return;
      }
      const scale = Math.min(1, maxEdge / Math.max(vw, vh));
      const cw = Math.max(1, Math.round(vw * scale));
      const ch = Math.max(1, Math.round(vh * scale));
      const canvas = document.createElement("canvas");
      canvas.width = cw;
      canvas.height = ch;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        fail(new Error("Canvas 2D context unavailable."));
        return;
      }
      ctx.drawImage(video, 0, 0, cw, ch);

      const encodeBlob = (quality: number) =>
        new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", quality));

      try {
        let blob: Blob | null = null;
        for (const quality of [0.88, 0.76, 0.62, 0.48]) {
          const candidate = await encodeBlob(quality);
          if (candidate) {
            blob = candidate;
            if (candidate.size <= maxBytes) break;
          }
        }
        if (!blob) {
          fail(new Error("Failed to encode JPEG cover frame."));
          return;
        }
        settled = true;
        cleanup();
        const baseName = file.name.replace(/\.[^.]+$/, "") || "video";
        resolve(new File([blob], `${baseName}-cover.jpg`, { type: "image/jpeg" }));
      } catch {
        fail(new Error("Failed to export cover image from canvas."));
      }
    };

    video.src = objectUrl;
  });
}
