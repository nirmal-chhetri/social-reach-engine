"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { BarChart3, KeyRound, Layers, Link2, ListChecks, LogOut, Terminal, X } from "lucide-react";
import { AnalyticsView } from "@/components/AnalyticsView";
import { ByokSettingsModal } from "@/components/ByokSettingsModal";
import { ComposeWorkbench } from "@/components/ComposeWorkbench";
import { McpKeysModal } from "@/components/McpKeysModal";
import { BrandMark, PlatformIcon } from "@/components/PlatformIcon";
import { PreFlightReviewCard } from "@/components/PreFlightReviewCard";
import { QueueView } from "@/components/QueueView";
import { ApiError, apiClient, getApiBaseUrl, getStoredAuthToken, setStoredAuthToken } from "@/lib/api";
import { parseUpgradeTierParam, type UpgradeTierId } from "@/lib/checkout";
import { probeVideoMetadata } from "@/lib/videoPackaging";
import {
  extractAuthHashResult,
  getSupabaseGoogleOAuthUrl,
  isSupabaseAuthConfigured,
  supabaseResetPasswordForEmail,
  supabaseSignInWithPassword,
  supabaseSignUpWithPassword,
  supabaseUpdatePassword,
} from "@/lib/supabaseAuth";
import {
  PLATFORM_LABELS,
  type AnalyticsOverviewResponse,
  type BatchScheduleItemPayload,
  type PlatformKind,
  type PostReviewResponse,
  type SocialAccountSummary,
  type TrendSignalItem,
  type UploadedMediaSummary,
  type UserMode,
} from "@/lib/types";

const CONNECTABLE_CHANNELS: PlatformKind[] = [
  "linkedin",
  "instagram",
  "facebook",
  "youtube",
  "tiktok",
];

function stripStudioQueryParams(keysToDelete: readonly string[]): void {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  let mutated = false;
  for (const key of keysToDelete) {
    if (params.has(key)) {
      params.delete(key);
      mutated = true;
    }
  }
  if (!mutated) return;
  const nextQuery = params.toString();
  const nextUrl = nextQuery ? `${window.location.pathname}?${nextQuery}` : window.location.pathname;
  window.history.replaceState(null, "", nextUrl);
}

export function StudioWorkspace() {
  const searchParams = useSearchParams();
  const initialTabParam = searchParams.get("tab");
  const initialTab: "compose" | "queue" | "analytics" =
    initialTabParam === "analytics"
      ? "analytics"
      : initialTabParam === "queue"
        ? "queue"
        : "compose";
  const connectedChannel = searchParams.get("connected");
  const requestedMode = searchParams.get("mode");
  const upgradeParam = parseUpgradeTierParam(searchParams.get("upgrade"));
  const billingResult = searchParams.get("billing");

  const [activeTab, setActiveTab] = useState<"compose" | "queue" | "analytics">(initialTab);
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [workspaceName, setWorkspaceName] = useState<string>("Primary Studio");
  const [accounts, setAccounts] = useState<SocialAccountSummary[]>([]);
  const [authRequired, setAuthRequired] = useState(false);
  const [isBootstrapping, setIsBootstrapping] = useState(true);
  const [authMode, setAuthMode] = useState<"signin" | "signup" | "forgot" | "update-password">(
    requestedMode === "signup" || upgradeParam !== null ? "signup" : "signin"
  );
  const [pendingUpgradeTier, setPendingUpgradeTier] = useState<UpgradeTierId | null>(upgradeParam);
  const supabaseAuthEnabled = isSupabaseAuthConfigured();
  const [loginEmail, setLoginEmail] = useState(supabaseAuthEnabled ? "" : "founder@local.dev");
  const [loginPasscode, setLoginPasscode] = useState("");
  const [isSigningIn, setIsSigningIn] = useState(false);
  const [uploadedMedia, setUploadedMedia] = useState<UploadedMediaSummary[]>([]);
  const [activePost, setActivePost] = useState<PostReviewResponse | null>(null);
  const [queuePosts, setQueuePosts] = useState<PostReviewResponse[]>([]);
  const [isQueueLoading, setIsQueueLoading] = useState(false);
  const [retryingVariantId, setRetryingVariantId] = useState<string | null>(null);
  const [isMutatingSchedule, setIsMutatingSchedule] = useState(false);
  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [trends, setTrends] = useState<TrendSignalItem[]>([]);

  const [isUploading, setIsUploading] = useState(false);
  const [isTranscribingId, setIsTranscribingId] = useState<string | null>(null);
  const [isPreparing, setIsPreparing] = useState(false);
  const [isPublishing, setIsPublishing] = useState(false);
  const [isAnalyticsLoading, setIsAnalyticsLoading] = useState(false);
  const [isByokOpen, setIsByokOpen] = useState(false);
  const [isMcpKeysOpen, setIsMcpKeysOpen] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(
    connectedChannel ? `Connected ${connectedChannel} channel cleanly.` : null
  );
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const objectUrlsRef = useRef<string[]>([]);
  const mediaFilesByAssetIdRef = useRef<Map<string, File>>(new Map());
  const handledUpgradeRef = useRef(false);
  const handledBillingRef = useRef(false);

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
    const hashResult = extractAuthHashResult();
    if (hashResult.errorDescription) {
      setErrorBanner(hashResult.errorDescription);
      setAuthMode("signin");
      setAuthRequired(true);
      setWorkspaceId(null);
      setIsBootstrapping(false);
      return () => {
        active = false;
      };
    }

    if (hashResult.accessToken) {
      setStoredAuthToken(hashResult.accessToken);
      if (hashResult.type === "recovery") {
        setAuthMode("update-password");
        setAuthRequired(true);
        setWorkspaceId(null);
        setIsBootstrapping(false);
        return () => {
          active = false;
        };
      }
    }

    if (supabaseAuthEnabled && !getStoredAuthToken()) {
      setAuthRequired(true);
      setWorkspaceId(null);
      setIsBootstrapping(false);
      // Warm up free-tier backend in the background while the user signs in
      void fetch(`${getApiBaseUrl()}/healthz`, { mode: "no-cors" }).catch(() => {});
      return () => {
        active = false;
      };
    }

    setIsBootstrapping(true);
    apiClient
      .bootstrapWorkspace()
      .then((ws) => {
        if (!active) return;
        setWorkspaceId(ws.workspace_id);
        setWorkspaceName(ws.name);
        setAccounts(ws.accounts);
        setAuthRequired(Boolean(ws.auth_required));
        setIsBootstrapping(false);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setIsBootstrapping(false);
        if (err instanceof ApiError && err.status === 401) {
          setStoredAuthToken(null);
          setAuthRequired(true);
          setWorkspaceId(null);
          return;
        }
        const msg = err instanceof Error ? err.message : "Could not reach backend API.";
        setErrorBanner(msg);
      });
    return () => {
      active = false;
    };
  }, [supabaseAuthEnabled]);

  // Auto-open Plan & BYOK modal once workspaceId resolves for /studio?upgrade=pro|agency
  useEffect(() => {
    if (!workspaceId || !pendingUpgradeTier || handledUpgradeRef.current) return;
    handledUpgradeRef.current = true;
    setIsByokOpen(true);
    stripStudioQueryParams(["upgrade", "mode"]);
  }, [workspaceId, pendingUpgradeTier]);

  // Poll backend plan status after returning from hosted billing checkout (?billing=success).
  // Never mutate plan_tier client-side from URL params; rely strictly on signed webhook reconciliation.
  useEffect(() => {
    if (!workspaceId || billingResult !== "success" || handledBillingRef.current) return;
    handledBillingRef.current = true;
    stripStudioQueryParams(["billing"]);

    let cancelled = false;
    let timerId: number | null = null;
    setStatusMessage("Confirming plan update with billing provider…");

    const maxAttempts = 3;
    const poll = async (attempt: number) => {
      if (cancelled) return;
      try {
        const settings = await apiClient.getByokSettings(workspaceId);
        if (cancelled) return;
        const normalizedTier = (settings.plan_tier ?? "free").toLowerCase();
        if (normalizedTier !== "free") {
          setStatusMessage(`Plan active: ${normalizedTier.toUpperCase()} workspace unlocked.`);
          return;
        }
      } catch {
        // Retry cleanly on transient network issues
      }

      if (cancelled) return;
      if (attempt < maxAttempts) {
        timerId = window.setTimeout(() => {
          void poll(attempt + 1);
        }, 2000);
      } else {
        setStatusMessage(
          "Payment submitted — your plan updates automatically once the billing webhook completes."
        );
      }
    };

    void poll(1);

    return () => {
      cancelled = true;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
    };
  }, [workspaceId, billingResult]);

  const switchTab = useCallback((nextTab: "compose" | "queue" | "analytics") => {
    setActiveTab(nextTab);
    setStatusMessage(null);
    setErrorBanner(null);
    const params = new URLSearchParams(window.location.search);
    params.set("tab", nextTab);
    params.delete("connected");
    params.delete("upgrade");
    params.delete("mode");
    params.delete("billing");
    window.history.replaceState(null, "", `?${params.toString()}`);
  }, []);

  const loadQueue = useCallback(async () => {
    if (!workspaceId) return;
    setIsQueueLoading(true);
    try {
      const items = await apiClient.listPosts(workspaceId, { limit: 100 });
      setQueuePosts(items);
    } catch (err: unknown) {
      setErrorBanner(err instanceof ApiError ? err.message : "Failed loading queue.");
    } finally {
      setIsQueueLoading(false);
    }
  }, [workspaceId]);

  const loadAnalytics = useCallback(async () => {
    if (!workspaceId) return;
    setIsAnalyticsLoading(true);
    setErrorBanner(null);
    try {
      const [data, recentTrends] = await Promise.all([
        apiClient.getAnalyticsOverview(workspaceId),
        apiClient.listTrends(workspaceId),
      ]);
      setOverview(data);
      setTrends(recentTrends);
    } catch (err: unknown) {
      setErrorBanner(err instanceof ApiError ? err.message : "Failed loading analytics.");
    } finally {
      setIsAnalyticsLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (activeTab === "analytics" && workspaceId) {
      void loadAnalytics();
    } else if (activeTab === "queue" && workspaceId) {
      void loadQueue();
    }
  }, [activeTab, workspaceId, loadAnalytics, loadQueue]);

  async function handleUploadFile(file: File) {
    if (!workspaceId) return;
    setActivePost(null);
    setIsUploading(true);
    setErrorBanner(null);
    setStatusMessage(`Uploading ${file.name}…`);
    try {
      const probed = file.type.startsWith("video/")
        ? await probeVideoMetadata(file)
        : { width: null, height: null, durationSec: null };
      const res = await apiClient.uploadMediaDirect(workspaceId, file, {
        width: probed.width,
        height: probed.height,
        duration_sec: probed.durationSec,
      });
      mediaFilesByAssetIdRef.current.set(res.asset_id, file);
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
          width: res.width ?? probed.width,
          height: res.height ?? probed.height,
          duration_sec: res.duration_sec ?? probed.durationSec,
        },
      ]);
      setStatusMessage(`Uploaded ${file.name} cleanly.`);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setIsUploading(false);
    }
  }

  function handleRemoveMedia(media: UploadedMediaSummary) {
    mediaFilesByAssetIdRef.current.delete(media.asset_id);
    if (media.preview_url) {
      URL.revokeObjectURL(media.preview_url);
      const index = objectUrlsRef.current.indexOf(media.preview_url);
      if (index >= 0) objectUrlsRef.current.splice(index, 1);
    }
    setUploadedMedia((prev) => prev.filter((item) => item.asset_id !== media.asset_id));
    setActivePost(null);
    setErrorBanner(null);
    setStatusMessage(`Removed ${media.filename} from the composer. Saved posts are unchanged.`);
  }

  async function handleUploadCoverImage(file: File): Promise<string | null> {
    if (!workspaceId) return null;
    setErrorBanner(null);
    const res = await apiClient.uploadMediaDirect(workspaceId, file);
    setStatusMessage(`Uploaded custom cover ${file.name}.`);
    return res.asset_id;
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
    targetAccountIds: string[];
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
        target_account_ids: payload.targetAccountIds,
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
    variantId: string,
    patch: {
      is_enabled?: boolean;
      adapted_text?: string;
      title?: string;
      seo_keywords?: string[];
      alt_text?: string;
      cover_asset_id?: string | null;
      clear_cover?: boolean;
      thumb_offset_ms?: number | null;
      clear_thumb_offset?: boolean;
    }
  ): Promise<boolean> {
    if (!workspaceId || !activePost) return false;
    const previousPost = activePost;
    if (patch.is_enabled !== undefined) {
      const enabledFlag = patch.is_enabled;
      setActivePost((prev) =>
        prev
          ? {
              ...prev,
              variants: prev.variants.map((v) =>
                v.id === variantId ? { ...v, is_enabled: enabledFlag } : v
              ),
            }
          : prev
      );
    }
    setIsPublishing(true);
    setErrorBanner(null);
    try {
      const updated = await apiClient.updateVariantById(
        workspaceId,
        activePost.id,
        variantId,
        patch
      );
      setActivePost((prev) =>
        prev
          ? {
              ...prev,
              variants: prev.variants.map((v) => (v.id === variantId ? updated : v)),
            }
          : prev
      );
      const samePlatformCount = previousPost.variants.filter(
        (v) => v.platform === updated.platform
      ).length;
      const matchedAccount = updated.social_account_id
        ? accounts.find((a) => a.account_id === updated.social_account_id)
        : undefined;
      const accountName = updated.account_label ?? matchedAccount?.display_name ?? null;
      const overrideLabel =
        samePlatformCount > 1 && accountName
          ? `${PLATFORM_LABELS[updated.platform]} (${accountName})`
          : PLATFORM_LABELS[updated.platform];
      setStatusMessage(`Updated ${overrideLabel} override.`);
      return true;
    } catch (err: unknown) {
      setActivePost(previousPost);
      setErrorBanner(err instanceof Error ? err.message : "Update rejected.");
      return false;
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

  async function handleSyncMetrics() {
    if (!workspaceId) return;
    setIsAnalyticsLoading(true);
    setErrorBanner(null);
    try {
      const res = await apiClient.syncMetrics(workspaceId);
      const data = await apiClient.getAnalyticsOverview(workspaceId);
      setOverview(data);
      setStatusMessage(`Synced insights (${res.synced} updated, ${res.scanned} checked).`);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Live insights sync failed.");
    } finally {
      setIsAnalyticsLoading(false);
    }
  }

  async function handleDisconnectAccount(accountId: string, label: string) {
    if (!workspaceId) return;
    setErrorBanner(null);
    try {
      await apiClient.disconnectAccount(workspaceId, accountId);
      setAccounts((prev) => prev.filter((a) => a.account_id !== accountId));
      setStatusMessage(`Disconnected ${label}.`);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Could not disconnect channel.");
    }
  }

  async function handleRetryVariant(variantId: string) {
    if (!workspaceId) return;
    setRetryingVariantId(variantId);
    setErrorBanner(null);
    try {
      await apiClient.retryVariant(workspaceId, variantId);
      await loadQueue();
      setStatusMessage("Retried failed channel delivery.");
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Retry failed.");
    } finally {
      setRetryingVariantId(null);
    }
  }

  async function handleReschedulePost(postId: string, scheduledForIso: string) {
    if (!workspaceId) return;
    setIsMutatingSchedule(true);
    setErrorBanner(null);
    try {
      const updated = await apiClient.reschedulePost(workspaceId, postId, scheduledForIso);
      setQueuePosts((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setActivePost((prev) => (prev && prev.id === updated.id ? updated : prev));
      setStatusMessage("Updated scheduled slot cleanly.");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not reschedule post.";
      setErrorBanner(msg);
      throw err;
    } finally {
      setIsMutatingSchedule(false);
    }
  }

  async function handleUnschedulePost(postId: string) {
    if (!workspaceId) return;
    setIsMutatingSchedule(true);
    setErrorBanner(null);
    try {
      const updated = await apiClient.unschedulePost(workspaceId, postId);
      setQueuePosts((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setActivePost((prev) => (prev && prev.id === updated.id ? updated : prev));
      setStatusMessage("Moved post back to Drafts.");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not move post to draft.";
      setErrorBanner(msg);
      throw err;
    } finally {
      setIsMutatingSchedule(false);
    }
  }

  async function handleBatchSchedulePosts(items: BatchScheduleItemPayload[]) {
    if (!workspaceId) return;
    setIsMutatingSchedule(true);
    setErrorBanner(null);
    try {
      const updatedList = await apiClient.batchSchedulePosts(workspaceId, items);
      const updatedMap = new Map(updatedList.map((p) => [p.id, p]));
      setQueuePosts((prev) => prev.map((p) => updatedMap.get(p.id) ?? p));
      setActivePost((prev) => (prev ? updatedMap.get(prev.id) ?? prev : prev));
      setStatusMessage(`Batch scheduled ${updatedList.length} post(s) cleanly.`);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Batch scheduling failed.";
      setErrorBanner(msg);
      throw err;
    } finally {
      setIsMutatingSchedule(false);
    }
  }

  async function handleSignIn(e: React.FormEvent) {
    e.preventDefault();
    setIsSigningIn(true);
    setErrorBanner(null);
    setStatusMessage(null);
    try {
      if (supabaseAuthEnabled) {
        if (authMode === "forgot") {
          const redirectTo =
            typeof window !== "undefined" ? `${window.location.origin}/studio` : "/studio";
          await supabaseResetPasswordForEmail(loginEmail, redirectTo);
          setStatusMessage(
            "Password reset link sent. Check your inbox (and spam folder) to set a new password."
          );
          setAuthMode("signin");
          return;
        }

        if (authMode === "update-password") {
          const token = getStoredAuthToken();
          if (!token) {
            throw new Error("Recovery session expired. Please request a new password reset link.");
          }
          await supabaseUpdatePassword(token, loginPasscode);
          const ws = await apiClient.bootstrapWorkspace();
          setWorkspaceId(ws.workspace_id);
          setWorkspaceName(ws.name);
          setAccounts(ws.accounts);
          setAuthRequired(Boolean(ws.auth_required));
          setAuthMode("signin");
          setLoginPasscode("");
          setStatusMessage("Password updated and signed in to studio workspace.");
          return;
        }

        const result =
          authMode === "signup"
            ? await supabaseSignUpWithPassword(loginEmail, loginPasscode)
            : await supabaseSignInWithPassword(loginEmail, loginPasscode);

        if (result.needsEmailConfirmation) {
          setStatusMessage("Account created. Check your email to confirm, then sign in.");
          setAuthMode("signin");
          setLoginPasscode("");
          return;
        }
        if (!result.accessToken) {
          throw new Error("Authentication succeeded without an access token.");
        }
        setStoredAuthToken(result.accessToken);
        const ws = await apiClient.bootstrapWorkspace();
        setWorkspaceId(ws.workspace_id);
        setWorkspaceName(ws.name);
        setAccounts(ws.accounts);
        setAuthRequired(Boolean(ws.auth_required));
        setLoginPasscode("");
        setStatusMessage("Signed in to studio workspace.");
        return;
      }

      const ws = await apiClient.createSession({
        email: loginEmail.trim() || "founder@local.dev",
        passcode: loginPasscode,
      });
      setWorkspaceId(ws.workspace_id);
      setWorkspaceName(ws.name);
      setAccounts(ws.accounts);
      setAuthRequired(Boolean(ws.auth_required));
      setStatusMessage("Signed in to studio workspace.");
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setIsSigningIn(false);
    }
  }

  function handleGoogleSignIn() {
    if (typeof window === "undefined") return;
    const target = new URL("/studio", window.location.origin);
    if (pendingUpgradeTier) {
      target.searchParams.set("upgrade", pendingUpgradeTier);
    }
    window.location.assign(getSupabaseGoogleOAuthUrl(target.toString()));
  }

  function handleSignOut() {
    setStoredAuthToken(null);
    setWorkspaceId(null);
    setActivePost(null);
    setQueuePosts([]);
    setIsByokOpen(false);
    setIsMcpKeysOpen(false);
    setStatusMessage("Signed out of studio.");
  }

  const isStudioLocked = isBootstrapping || (authRequired && !workspaceId);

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
          <Link
            href="/"
            className="flex items-center gap-3 rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <BrandMark className="h-8 w-8 shrink-0" />
            <div className="leading-tight">
              <h1 className="text-[15px] font-semibold tracking-tight text-[var(--ink)]" translate="no">
                Social Reach Engine
              </h1>
              <p className="text-xs text-[var(--muted)]">{workspaceName}</p>
            </div>
          </Link>

          <div className="flex flex-wrap items-center gap-2">
            {!isStudioLocked ? (
              <>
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
                    onClick={() => switchTab("queue")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                      activeTab === "queue"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    <ListChecks className="h-3.5 w-3.5" aria-hidden="true" />
                    Queue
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

                <button
                  type="button"
                  disabled={!workspaceId}
                  onClick={() => setIsByokOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink)] transition-[color,background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  <KeyRound className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
                  AI Keys (BYOK)
                </button>
                <button
                  type="button"
                  disabled={!workspaceId}
                  onClick={() => setIsMcpKeysOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink)] transition-[color,background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  <Terminal className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
                  MCP &amp; Keys
                </button>
              </>
            ) : (
              <Link
                href="/"
                className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Back to Home
              </Link>
            )}

            {authRequired && workspaceId ? (
              <button
                type="button"
                onClick={handleSignOut}
                title="Sign out"
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                Sign out
              </button>
            ) : null}
          </div>
        </div>
      </header>

      {/* Main Workspace */}
      <main id="main-content" className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
        {/* Connected Channels Strip — shown only when workspace is unlocked */}
        {!isStudioLocked ? (
          <section
            aria-label="Channel connections"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-sm"
          >
            <span className="text-[13px] font-medium text-[var(--ink)]">Connected Channels</span>
            <div className="flex flex-wrap items-center gap-2">
              {accounts
                .filter((a) => a.status === "active")
                .map((linked) => (
                  <span
                    key={linked.account_id}
                    className="inline-flex items-center gap-1.5 rounded-md border border-emerald-200 bg-[var(--ok-bg)] px-2.5 py-1 text-xs font-medium text-[var(--ok)]"
                  >
                    <PlatformIcon platform={linked.platform} colored className="h-3 w-3" />
                    <span>{linked.display_name}</span>
                    <button
                      type="button"
                      aria-label={`Disconnect ${linked.display_name}`}
                      onClick={() => handleDisconnectAccount(linked.account_id, linked.display_name)}
                      className="ml-0.5 rounded p-0.5 text-[var(--ok)] hover:bg-emerald-200/60 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--accent)]"
                    >
                      <X className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </span>
                ))}
              {CONNECTABLE_CHANNELS.map((plat) => (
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
              ))}
              <span className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-xs font-medium text-[var(--muted)]">
                <PlatformIcon platform="x" className="h-3 w-3 text-[var(--ink)]" />
                Assisted Web Intent ($0)
              </span>
            </div>
          </section>
        ) : null}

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

        {isBootstrapping ? (
          <div
            role="status"
            aria-live="polite"
            className="mx-auto max-w-md rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 text-center shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
          >
            <div className="mx-auto mb-3 h-2.5 w-2.5 animate-pulse rounded-full bg-[var(--accent)]" />
            <h2 className="text-sm font-semibold text-[var(--ink)]">
              Connecting to your studio workspace…
            </h2>
            <p className="mt-1 text-xs text-[var(--muted)]">
              First load after inactivity can take ~20–30 seconds while the server wakes up.
            </p>
          </div>
        ) : authRequired && !workspaceId ? (
          <form
            onSubmit={handleSignIn}
            className="mx-auto max-w-md space-y-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
          >
            {pendingUpgradeTier ? (
              <div className="rounded-lg border border-blue-200 bg-blue-50/70 px-3.5 py-2.5 text-xs text-[var(--ink)]">
                Sign in or create your workspace to continue to{" "}
                <strong className="font-semibold">
                  {pendingUpgradeTier === "agency" ? "Agency" : "Pro"}
                </strong>{" "}
                checkout.
              </div>
            ) : null}

            {supabaseAuthEnabled ? (
              <>
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base font-semibold text-[var(--ink)]">
                      {authMode === "signup"
                        ? "Create Studio Account"
                        : authMode === "forgot"
                          ? "Reset Your Password"
                          : authMode === "update-password"
                            ? "Set a New Password"
                            : "Sign in to Studio"}
                    </h2>
                    <p className="mt-1 text-xs text-[var(--muted)]">
                      {authMode === "signup"
                        ? "Start a dedicated workspace with encrypted OAuth and BYOK storage."
                        : authMode === "forgot"
                          ? "Enter your account email and we will send a secure recovery link."
                          : authMode === "update-password"
                            ? "Choose a new password (6+ characters) to unlock your workspace."
                            : "Sign in to access your workspace channels, queue, and analytics."}
                    </p>
                  </div>
                </div>

                {authMode === "signin" || authMode === "signup" ? (
                  <>
                    <button
                      type="button"
                      onClick={handleGoogleSignIn}
                      className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg)] px-4 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color,border-color] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      Continue with Google
                    </button>

                    <div className="relative py-0.5">
                      <div className="absolute inset-0 flex items-center" aria-hidden="true">
                        <div className="w-full border-t border-[var(--border)]" />
                      </div>
                      <div className="relative flex justify-center text-xs">
                        <span className="bg-[var(--surface)] px-2 text-[var(--muted)]">
                          or with email
                        </span>
                      </div>
                    </div>

                    <div
                      role="tablist"
                      aria-label="Authentication mode"
                      className="grid grid-cols-2 gap-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-1"
                    >
                      <button
                        type="button"
                        role="tab"
                        aria-selected={authMode === "signin"}
                        onClick={() => {
                          setAuthMode("signin");
                          setErrorBanner(null);
                        }}
                        className={`rounded-md px-3 py-1.5 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                          authMode === "signin"
                            ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                            : "text-[var(--muted)] hover:text-[var(--ink)]"
                        }`}
                      >
                        Sign In
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={authMode === "signup"}
                        onClick={() => {
                          setAuthMode("signup");
                          setErrorBanner(null);
                        }}
                        className={`rounded-md px-3 py-1.5 text-xs font-medium transition-[color,background-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                          authMode === "signup"
                            ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs"
                            : "text-[var(--muted)] hover:text-[var(--ink)]"
                        }`}
                      >
                        Create Account
                      </button>
                    </div>
                  </>
                ) : null}

                {authMode !== "update-password" ? (
                  <div>
                    <label htmlFor="login-email" className="block text-xs font-medium text-[var(--ink)]">
                      Email
                    </label>
                    <input
                      id="login-email"
                      type="email"
                      required
                      autoComplete="email"
                      placeholder="you@studio.com"
                      value={loginEmail}
                      onChange={(e) => setLoginEmail(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    />
                  </div>
                ) : null}

                {authMode !== "forgot" ? (
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <label htmlFor="login-passcode" className="block text-xs font-medium text-[var(--ink)]">
                        {authMode === "update-password" ? "New Password" : "Password"}
                      </label>
                      {authMode === "signin" ? (
                        <button
                          type="button"
                          onClick={() => {
                            setAuthMode("forgot");
                            setErrorBanner(null);
                            setStatusMessage(null);
                          }}
                          className="text-xs font-medium text-[var(--accent)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                        >
                          Forgot password?
                        </button>
                      ) : null}
                    </div>
                    <input
                      id="login-passcode"
                      type="password"
                      required
                      minLength={6}
                      autoComplete={
                        authMode === "signup" || authMode === "update-password"
                          ? "new-password"
                          : "current-password"
                      }
                      value={loginPasscode}
                      onChange={(e) => setLoginPasscode(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    />
                  </div>
                ) : null}

                <button
                  type="submit"
                  disabled={isSigningIn}
                  className="w-full rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  {isSigningIn
                    ? authMode === "signup"
                      ? "Creating account…"
                      : authMode === "forgot"
                        ? "Sending reset link…"
                        : authMode === "update-password"
                          ? "Updating password…"
                          : "Signing in… (server may take ~20s on cold start)"
                    : authMode === "signup"
                      ? "Create Account"
                      : authMode === "forgot"
                        ? "Send Reset Link"
                        : authMode === "update-password"
                          ? "Update Password & Enter Studio"
                          : "Sign In"}
                </button>

                {authMode === "forgot" || authMode === "update-password" ? (
                  <button
                    type="button"
                    onClick={() => {
                      setAuthMode("signin");
                      setErrorBanner(null);
                    }}
                    className="w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-4 py-2 text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  >
                    Back to Sign In
                  </button>
                ) : null}
              </>
            ) : (
              <>
                <div>
                  <h2 className="text-base font-semibold text-[var(--ink)]">Sign in to Studio</h2>
                  <p className="mt-1 text-xs text-[var(--muted)]">
                    Enter your workspace email and studio passcode to unlock encrypted publishing.
                  </p>
                </div>
                <div>
                  <label htmlFor="login-email" className="block text-xs font-medium text-[var(--ink)]">
                    Workspace Email
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    required
                    value={loginEmail}
                    onChange={(e) => setLoginEmail(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  />
                </div>
                <div>
                  <label htmlFor="login-passcode" className="block text-xs font-medium text-[var(--ink)]">
                    Studio Passcode
                  </label>
                  <input
                    id="login-passcode"
                    type="password"
                    required
                    value={loginPasscode}
                    onChange={(e) => setLoginPasscode(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={isSigningIn}
                  className="w-full rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  {isSigningIn ? "Signing in…" : "Unlock Studio"}
                </button>
              </>
            )}
          </form>
        ) : activeTab === "compose" ? (
          <>
            <ComposeWorkbench
              accounts={accounts}
              uploadedMedia={uploadedMedia}
              isUploading={isUploading}
              isTranscribingId={isTranscribingId}
              isPreparing={isPreparing}
              isPublishing={isPublishing}
              onUploadFile={handleUploadFile}
              onRemoveMedia={handleRemoveMedia}
              onTranscribeAsset={handleTranscribe}
              onPreparePost={handlePreparePost}
            />

            {activePost ? (
              <PreFlightReviewCard
                key={activePost.id}
                post={activePost}
                workspaceName={workspaceName}
                accounts={accounts}
                uploadedMedia={uploadedMedia}
                localVideoFile={(() => {
                  const firstVideo = uploadedMedia.find((m) => m.mime_type.startsWith("video/"));
                  return firstVideo ? (mediaFilesByAssetIdRef.current.get(firstVideo.asset_id) ?? null) : null;
                })()}
                isBusy={isPublishing || isPreparing}
                onUploadCoverImage={handleUploadCoverImage}
                onUpdateVariant={handleUpdateVariant}
                onPublish={handlePublish}
              />
            ) : null}
          </>
        ) : activeTab === "queue" ? (
          <QueueView
            posts={queuePosts}
            isLoading={isQueueLoading}
            retryingVariantId={retryingVariantId}
            isMutatingSchedule={isMutatingSchedule}
            onRefresh={loadQueue}
            onOpenInReview={(post) => {
              setActivePost(post);
              switchTab("compose");
            }}
            onRetryVariant={handleRetryVariant}
            onReschedulePost={handleReschedulePost}
            onUnschedulePost={handleUnschedulePost}
            onBatchSchedulePosts={handleBatchSchedulePosts}
            onGoCompose={() => switchTab("compose")}
          />
        ) : (
          <AnalyticsView
            overview={overview}
            trends={trends}
            isLoading={isAnalyticsLoading}
            onRefresh={loadAnalytics}
            onSyncMetrics={handleSyncMetrics}
            onIngestTrends={handleIngestTrends}
            onGoCompose={() => switchTab("compose")}
          />
        )}
      </main>

      <footer className="mx-auto max-w-5xl px-4 pb-8 pt-2 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border)] pt-4 text-xs text-[var(--muted)]">
          <div className="flex items-center gap-3">
            <span>Social Reach Engine</span>
            <Link
              href="/"
              className="hover:text-[var(--ink)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Home
            </Link>
          </div>
          <nav aria-label="Legal" className="flex items-center gap-4">
            <Link
              href="/privacy"
              className="hover:text-[var(--ink)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Privacy Policy
            </Link>
            <Link
              href="/terms"
              className="hover:text-[var(--ink)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Terms of Service
            </Link>
            <Link
              href="/data-deletion"
              className="hover:text-[var(--ink)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Data Deletion
            </Link>
          </nav>
        </div>
      </footer>

      <ByokSettingsModal
        isOpen={isByokOpen}
        workspaceId={workspaceId}
        workspaceName={workspaceName}
        initialUpgradeTier={pendingUpgradeTier}
        userEmail={loginEmail || null}
        onClose={() => {
          setIsByokOpen(false);
          setPendingUpgradeTier(null);
        }}
        onUpdated={(message) => setStatusMessage(message)}
      />

      <McpKeysModal
        isOpen={isMcpKeysOpen}
        workspaceId={workspaceId}
        workspaceName={workspaceName}
        onClose={() => setIsMcpKeysOpen(false)}
        onUpdated={(message) => setStatusMessage(message)}
      />
    </div>
  );
}
