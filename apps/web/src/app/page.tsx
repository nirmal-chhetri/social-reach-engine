"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { BarChart3, Layers, Link2 } from "lucide-react";
import { AnalyticsView } from "@/components/AnalyticsView";
import { ComposeWorkbench } from "@/components/ComposeWorkbench";
import { BrandMark, PlatformIcon } from "@/components/PlatformIcon";
import { PreFlightReviewCard } from "@/components/PreFlightReviewCard";
import { ApiError, apiClient } from "@/lib/api";
import {
  PLATFORM_LABELS,
  type AnalyticsOverviewResponse,
  type PlatformKind,
  type PostReviewResponse,
  type SocialAccountSummary,
  type TrendSignalItem,
  type UploadedMediaSummary,
  type UserMode,
} from "@/lib/types";

const CONNECTABLE_CHANNELS: PlatformKind[] = ["linkedin", "instagram", "facebook", "youtube"];

function StudioApp() {
  const searchParams = useSearchParams();
  const initialTab = searchParams.get("tab") === "analytics" ? "analytics" : "compose";
  const connectedChannel = searchParams.get("connected");

  const [activeTab, setActiveTab] = useState<"compose" | "analytics">(initialTab);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [workspaceName, setWorkspaceName] = useState<string>("Primary Studio");
  const [accounts, setAccounts] = useState<SocialAccountSummary[]>([]);
  const [uploadedMedia, setUploadedMedia] = useState<UploadedMediaSummary[]>([]);
  const [activePost, setActivePost] = useState<PostReviewResponse | null>(null);
  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [trends, setTrends] = useState<TrendSignalItem[]>([]);

  const [isUploading, setIsUploading] = useState(false);
  const [isTranscribingId, setIsTranscribingId] = useState<string | null>(null);
  const [isPreparing, setIsPreparing] = useState(false);
  const [isPublishing, setIsPublishing] = useState(false);
  const [isAnalyticsLoading, setIsAnalyticsLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(
    connectedChannel ? `Connected ${connectedChannel} channel cleanly.` : null
  );
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const objectUrlsRef = useRef<string[]>([]);

  useEffect(() => {
    const urls = objectUrlsRef.current;
    return () => {
      for (const u of urls) {
        URL.revokeObjectURL(u);
      }
    };
  }, []);

  useEffect(() => {
    let active = true;
    apiClient
      .bootstrapWorkspace()
      .then((ws) => {
        if (!active) return;
        setWorkspaceId(ws.workspace_id);
        setWorkspaceName(ws.name);
        setAccounts(ws.accounts);
      })
      .catch((err: unknown) => {
        if (!active) return;
        const msg = err instanceof Error ? err.message : "Could not reach backend API.";
        setErrorBanner(msg);
      });
    return () => {
      active = false;
    };
  }, []);

  const switchTab = useCallback((nextTab: "compose" | "analytics") => {
    setActiveTab(nextTab);
    setStatusMessage(null);
    setErrorBanner(null);
    const params = new URLSearchParams(window.location.search);
    params.set("tab", nextTab);
    params.delete("connected");
    window.history.replaceState(null, "", `?${params.toString()}`);
  }, []);

  const loadAnalytics = useCallback(async () => {
    if (!workspaceId) return;
    setIsAnalyticsLoading(true);
    setErrorBanner(null);
    try {
      const data = await apiClient.getAnalyticsOverview(workspaceId);
      setOverview(data);
    } catch (err: unknown) {
      setErrorBanner(err instanceof ApiError ? err.message : "Failed loading analytics.");
    } finally {
      setIsAnalyticsLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (activeTab === "analytics" && workspaceId) {
      void loadAnalytics();
    }
  }, [activeTab, workspaceId, loadAnalytics]);

  async function handleUploadFile(file: File) {
    if (!workspaceId) return;
    setIsUploading(true);
    setErrorBanner(null);
    setStatusMessage(`Uploading ${file.name}…`);
    try {
      const res = await apiClient.uploadMediaDirect(workspaceId, file);
      const localPreviewUrl = file.type.startsWith("image/")
        ? URL.createObjectURL(file)
        : undefined;
      if (localPreviewUrl) {
        objectUrlsRef.current.push(localPreviewUrl);
      }
      setUploadedMedia((prev) => [
        ...prev,
        {
          asset_id: res.asset_id,
          filename: file.name,
          mime_type: res.mime_type,
          byte_size: res.byte_size,
          public_url: res.public_url,
          preview_url: localPreviewUrl,
        },
      ]);
      setStatusMessage(`Uploaded ${file.name} to R2.`);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setIsUploading(false);
    }
  }

  async function handleTranscribe(assetId: string) {
    if (!workspaceId) return;
    setIsTranscribingId(assetId);
    setErrorBanner(null);
    try {
      const res = await apiClient.transcribeMedia(workspaceId, assetId);
      setUploadedMedia((prev) =>
        prev.map((m) =>
          m.asset_id === assetId
            ? {
                ...m,
                transcript_text: res.transcript_text,
                srt_content: res.srt_content,
                subtitle_r2_key: res.subtitle_r2_key,
              }
            : m
        )
      );
      setStatusMessage("Generated .srt captions via Groq Whisper.");
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Transcription failed.");
    } finally {
      setIsTranscribingId(null);
    }
  }

  async function handlePreparePost(payload: {
    mode: UserMode;
    rawText: string;
    sourceUrl: string | null;
    targetPlatforms: PlatformKind[];
    madeWithAi: boolean;
    youtubeTitle: string;
  }) {
    if (!workspaceId) return;
    setIsPreparing(true);
    setErrorBanner(null);
    setStatusMessage("Preparing Pre-Flight Review Card…");
    try {
      const post = await apiClient.preparePost(workspaceId, {
        mode: payload.mode,
        raw_text: payload.rawText,
        source_url: payload.sourceUrl,
        media_asset_ids: uploadedMedia.map((m) => m.asset_id),
        target_platforms: payload.targetPlatforms,
        made_with_ai: payload.madeWithAi,
        platform_titles: payload.youtubeTitle ? { youtube: payload.youtubeTitle } : {},
      });
      setActivePost(post);
      setStatusMessage("Pre-Flight Review Card ready.");
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Preparation failed.");
    } finally {
      setIsPreparing(false);
    }
  }

  async function handleUpdateVariant(
    platform: PlatformKind,
    patch: {
      is_enabled?: boolean;
      adapted_text?: string;
      title?: string;
      seo_keywords?: string[];
      alt_text?: string;
    }
  ) {
    if (!workspaceId || !activePost) return;
    const previousPost = activePost;
    if (patch.is_enabled !== undefined) {
      const enabledFlag = patch.is_enabled;
      setActivePost((prev) =>
        prev
          ? {
              ...prev,
              variants: prev.variants.map((v) =>
                v.platform === platform ? { ...v, is_enabled: enabledFlag } : v
              ),
            }
          : prev
      );
    }
    setIsPublishing(true);
    setErrorBanner(null);
    try {
      const updated = await apiClient.updateVariant(workspaceId, activePost.id, platform, patch);
      setActivePost((prev) =>
        prev
          ? {
              ...prev,
              variants: prev.variants.map((v) => (v.platform === platform ? updated : v)),
            }
          : prev
      );
      setStatusMessage(`Updated ${PLATFORM_LABELS[platform]} override.`);
    } catch (err: unknown) {
      setActivePost(previousPost);
      setErrorBanner(err instanceof Error ? err.message : "Update rejected.");
    } finally {
      setIsPublishing(false);
    }
  }

  async function handlePublish(options: { scheduledFor?: string; executeNow: boolean }) {
    if (!workspaceId || !activePost) return;
    setIsPublishing(true);
    setErrorBanner(null);
    try {
      const result = await apiClient.publishPost(workspaceId, activePost.id, {
        scheduled_for: options.scheduledFor,
        execute_now: options.executeNow,
      });
      setActivePost(result);
      setStatusMessage(
        options.scheduledFor ? "Scheduled across selected platforms." : "Publish execution complete."
      );
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Publish failed compatibility gate.");
    } finally {
      setIsPublishing(false);
    }
  }

  async function handleConnectChannel(platform: PlatformKind) {
    if (!workspaceId) return;
    setErrorBanner(null);
    try {
      const res = await apiClient.startOAuth(workspaceId, platform);
      window.location.assign(res.authorize_url);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "OAuth start failed.");
    }
  }

  async function handleIngestTrends() {
    if (!workspaceId) return;
    setIsAnalyticsLoading(true);
    setErrorBanner(null);
    try {
      const ingested = await apiClient.ingestTrends(workspaceId);
      setTrends(ingested);
      setStatusMessage(`Ingested ${ingested.length} fresh trend signals.`);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Trend ingestion failed.");
    } finally {
      setIsAnalyticsLoading(false);
    }
  }

  return (
    <div className="min-h-screen">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-[var(--ink)] focus:px-3 py-2 focus:text-sm focus:text-white"
      >
        Skip to main content
      </a>

      {/* Top Studio Header */}
      <header className="border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <BrandMark className="h-8 w-8 shrink-0" />
            <div className="leading-tight">
              <h1 className="text-[15px] font-semibold tracking-tight text-[var(--ink)]" translate="no">
                Social Reach Engine
              </h1>
              <p className="text-xs text-[var(--muted)]">{workspaceName}</p>
            </div>
          </div>

          <nav aria-label="Primary sections" className="flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-1">
            <button
              type="button"
              onClick={() => switchTab("compose")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                activeTab === "compose"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <Layers className="h-3.5 w-3.5" aria-hidden="true" />
              Compose
            </button>
            <button
              type="button"
              onClick={() => switchTab("analytics")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                activeTab === "analytics"
                  ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                  : "text-[var(--muted)] hover:text-[var(--ink)]"
              }`}
            >
              <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
              Analytics
            </button>
          </nav>
        </div>
      </header>

      {/* Main Workspace */}
      <main id="main-content" className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
        {/* Connected Channels Strip */}
        <section
          aria-label="Channel connections"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-sm"
        >
          <span className="text-[13px] font-medium text-[var(--ink)]">Connected Channels</span>
          <div className="flex flex-wrap items-center gap-2">
            {CONNECTABLE_CHANNELS.map((plat) => {
              const linked = accounts.find((a) => a.platform === plat && a.status === "active");
              return linked ? (
                <span
                  key={plat}
                  className="inline-flex items-center gap-1.5 rounded-md border border-emerald-200 bg-[var(--ok-bg)] px-2.5 py-1 text-xs font-medium text-[var(--ok)]"
                >
                  <PlatformIcon platform={plat} colored className="h-3 w-3" />
                  {linked.display_name}
                </span>
              ) : (
                <button
                  key={plat}
                  type="button"
                  onClick={() => handleConnectChannel(plat)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  <PlatformIcon platform={plat} colored className="h-3 w-3" />
                  Connect {PLATFORM_LABELS[plat]}
                  <Link2 className="h-3 w-3 text-[var(--muted)]" aria-hidden="true" />
                </button>
              );
            })}
            <span className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--muted)]">
              <PlatformIcon platform="x" className="h-3 w-3 text-[var(--ink)]" />
              Assisted Web Intent ($0)
            </span>
          </div>
        </section>

        {/* Live Status & Errors */}
        {errorBanner ? (
          <div
            role="alert"
            className="rounded-lg border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
          >
            {errorBanner}
          </div>
        ) : null}

        {statusMessage ? (
          <div
            aria-live="polite"
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-[13px] text-[var(--muted)]"
          >
            {statusMessage}
          </div>
        ) : null}

        {activeTab === "compose" ? (
          <>
            <ComposeWorkbench
              uploadedMedia={uploadedMedia}
              isUploading={isUploading}
              isTranscribingId={isTranscribingId}
              isPreparing={isPreparing}
              onUploadFile={handleUploadFile}
              onTranscribeAsset={handleTranscribe}
              onPreparePost={handlePreparePost}
            />

            {activePost ? (
              <PreFlightReviewCard
                key={activePost.id}
                post={activePost}
                workspaceName={workspaceName}
                uploadedMedia={uploadedMedia}
                isBusy={isPublishing || isPreparing}
                onUpdateVariant={handleUpdateVariant}
                onPublish={handlePublish}
              />
            ) : null}
          </>
        ) : (
          <AnalyticsView
            overview={overview}
            trends={trends}
            isLoading={isAnalyticsLoading}
            onRefresh={loadAnalytics}
            onIngestTrends={handleIngestTrends}
            onGoCompose={() => switchTab("compose")}
          />
        )}
      </main>
    </div>
  );
}

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-5xl px-6 py-10 text-sm text-[var(--muted)]">
          Loading Social Reach Engine…
        </div>
      }
    >
      <StudioApp />
    </Suspense>
  );
}
