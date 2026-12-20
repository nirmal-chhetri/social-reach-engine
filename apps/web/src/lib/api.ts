import type {
  AnalyticsOverviewResponse,
  BatchScheduleItemPayload,
  ByokStatusResponse,
  ByokUpdatePayload,
  CreateApiKeyPayload,
  CreateApiKeyResponse,
  ListPostsOptions,
  MetaDiscoveryResponse,
  PlatformKind,
  PostReviewResponse,
  SocialAccountSummary,
  TrendSignalItem,
  UserMode,
  VariantResponse,
  WorkspaceApiKeyItem,
  WorkspaceSummaryResponse,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  return API_BASE;
}

const AUTH_TOKEN_KEY = "sre_auth_token";

export function getStoredAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(AUTH_TOKEN_KEY);
}

export function setStoredAuthToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(AUTH_TOKEN_KEY, token);
  } else {
    window.localStorage.removeItem(AUTH_TOKEN_KEY);
  }
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit & { workspaceId?: string } = {}
): Promise<T> {
  const { workspaceId, headers, ...rest } = options;
  const mergedHeaders = new Headers(headers);
  if (!mergedHeaders.has("Content-Type") && rest.body) {
    mergedHeaders.set("Content-Type", "application/json");
  }
  const token = getStoredAuthToken();
  if (token && !mergedHeaders.has("Authorization")) {
    mergedHeaders.set("Authorization", `Bearer ${token}`);
  }
  if (workspaceId) {
    mergedHeaders.set("X-Workspace-Id", workspaceId);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: mergedHeaders,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: unknown };
      if (typeof errBody.detail === "string") {
        detail = errBody.detail;
      }
    } catch {
      // Keep status message if response is non-JSON
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const apiClient = {
  async bootstrapWorkspace(): Promise<WorkspaceSummaryResponse> {
    const res = await requestJson<WorkspaceSummaryResponse>("/v1/workspaces/bootstrap", {
      method: "POST",
      body: JSON.stringify({}),
    });
    if (res.access_token) {
      setStoredAuthToken(res.access_token);
    }
    return res;
  },

  async createSession(payload: {
    email: string;
    passcode: string;
    display_name?: string;
  }): Promise<WorkspaceSummaryResponse> {
    const res = await requestJson<WorkspaceSummaryResponse>("/v1/workspaces/session", {
      method: "POST",
      body: JSON.stringify({
        email: payload.email,
        passcode: payload.passcode,
        display_name: payload.display_name || "Creator",
      }),
    });
    if (res.access_token) {
      setStoredAuthToken(res.access_token);
    }
    return res;
  },

  disconnectAccount(workspaceId: string, accountId: string): Promise<void> {
    return requestJson<void>(`/v1/workspaces/accounts/${accountId}`, {
      method: "DELETE",
      workspaceId,
    });
  },

  getByokSettings(workspaceId: string): Promise<ByokStatusResponse> {
    return requestJson<ByokStatusResponse>("/v1/workspaces/byok", {
      workspaceId,
    });
  },

  updateByokSettings(
    workspaceId: string,
    payload: ByokUpdatePayload
  ): Promise<ByokStatusResponse> {
    return requestJson<ByokStatusResponse>("/v1/workspaces/byok", {
      method: "PUT",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  clearByokSettings(workspaceId: string): Promise<ByokStatusResponse | void> {
    return requestJson<ByokStatusResponse | void>("/v1/workspaces/byok", {
      method: "DELETE",
      workspaceId,
    });
  },

  startOAuth(
    workspaceId: string,
    platform: PlatformKind
  ): Promise<{ platform: PlatformKind; authorize_url: string; state: string }> {
    return requestJson(`/v1/oauth/${platform}/start`, { workspaceId });
  },

  completeOAuthCallback(
    workspaceId: string,
    platform: PlatformKind,
    code: string,
    state: string
  ): Promise<{ account_id: string; platform: PlatformKind; display_name: string }> {
    const qs = new URLSearchParams({ code, state });
    return requestJson(`/v1/oauth/${platform}/callback?${qs.toString()}`, { workspaceId });
  },

  discoverMetaOAuth(
    workspaceId: string,
    platform: PlatformKind,
    code: string,
    state: string
  ): Promise<MetaDiscoveryResponse> {
    const qs = new URLSearchParams({ platform, code, state });
    return requestJson<MetaDiscoveryResponse>(`/v1/oauth/meta/discover?${qs.toString()}`, {
      workspaceId,
    });
  },

  selectMetaAccounts(
    workspaceId: string,
    selectionToken: string,
    externalAccountIds: string[]
  ): Promise<SocialAccountSummary[]> {
    return requestJson<SocialAccountSummary[]>("/v1/oauth/meta/select", {
      method: "POST",
      workspaceId,
      body: JSON.stringify({
        selection_token: selectionToken,
        external_account_ids: externalAccountIds,
      }),
    });
  },

  async uploadMediaDirect(
    workspaceId: string,
    file: File,
    metadata?: { width?: number | null; height?: number | null; duration_sec?: number | null }
  ): Promise<{
    asset_id: string;
    r2_key: string;
    byte_size: number;
    mime_type: string;
    public_url: string;
    width?: number | null;
    height?: number | null;
    duration_sec?: number | null;
  }> {
    const presign = await requestJson<{
      asset_id: string;
      r2_key: string;
      upload_url: string;
      expires_in_sec: number;
    }>("/v1/media/presign", {
      method: "POST",
      workspaceId,
      body: JSON.stringify({
        filename: file.name,
        mime_type: file.type || "application/octet-stream",
        byte_size: file.size,
      }),
    });

    const putRes = await fetch(presign.upload_url, {
      method: "PUT",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    });
    if (!putRes.ok) {
      throw new ApiError(putRes.status, "Direct upload to cloud storage failed.");
    }

    const completeBody: Record<string, number> = {};
    if (metadata?.width && metadata.width > 0) completeBody.width = Math.round(metadata.width);
    if (metadata?.height && metadata.height > 0) completeBody.height = Math.round(metadata.height);
    if (metadata?.duration_sec && metadata.duration_sec > 0) {
      completeBody.duration_sec = metadata.duration_sec;
    }

    return requestJson(`/v1/media/${presign.asset_id}/complete`, {
      method: "POST",
      workspaceId,
      ...(Object.keys(completeBody).length > 0 ? { body: JSON.stringify(completeBody) } : {}),
    });
  },

  transcribeMedia(
    workspaceId: string,
    assetId: string
  ): Promise<{
    asset_id: string;
    transcript_text: string;
    subtitle_r2_key: string;
    srt_content: string;
    duration_sec: number | null;
  }> {
    return requestJson(`/v1/media/${assetId}/transcribe`, {
      method: "POST",
      workspaceId,
      body: JSON.stringify({}),
    });
  },

  preparePost(
    workspaceId: string,
    payload: {
      mode: UserMode;
      raw_text: string;
      source_url: string | null;
      media_asset_ids: string[];
      target_platforms: PlatformKind[];
      target_account_ids?: string[];
      made_with_ai: boolean;
      platform_titles?: Partial<Record<PlatformKind, string>>;
    }
  ): Promise<PostReviewResponse> {
    return requestJson<PostReviewResponse>("/v1/posts/prepare", {
      method: "POST",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  updateVariant(
    workspaceId: string,
    postId: string,
    platform: PlatformKind,
    payload: {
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
  ): Promise<VariantResponse> {
    return requestJson<VariantResponse>(`/v1/posts/${postId}/variants/${platform}`, {
      method: "PATCH",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  updateVariantById(
    workspaceId: string,
    postId: string,
    variantId: string,
    payload: {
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
  ): Promise<VariantResponse> {
    return requestJson<VariantResponse>(`/v1/posts/${postId}/variants/id/${variantId}`, {
      method: "PATCH",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  publishPost(
    workspaceId: string,
    postId: string,
    payload: { scheduled_for?: string; execute_now: boolean }
  ): Promise<PostReviewResponse> {
    return requestJson<PostReviewResponse>(`/v1/posts/${postId}/publish`, {
      method: "POST",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  getAnalyticsOverview(
    workspaceId: string,
    windowDays = 30
  ): Promise<AnalyticsOverviewResponse> {
    return requestJson<AnalyticsOverviewResponse>(
      `/v1/analytics/overview?window_days=${windowDays}`,
      { workspaceId }
    );
  },

  listTrends(workspaceId: string, limit = 10): Promise<TrendSignalItem[]> {
    return requestJson<TrendSignalItem[]>(`/v1/analytics/trends?limit=${limit}`, {
      workspaceId,
    });
  },

  ingestTrends(workspaceId: string): Promise<TrendSignalItem[]> {
    return requestJson<TrendSignalItem[]>("/v1/analytics/trends/ingest", {
      method: "POST",
      workspaceId,
      body: JSON.stringify({ topic_cluster: "tech_ai" }),
    });
  },

  syncMetrics(
    workspaceId: string
  ): Promise<{ scanned: number; synced: number; skipped: number }> {
    return requestJson("/v1/analytics/sync", {
      method: "POST",
      workspaceId,
    });
  },

  listPosts(
    workspaceId: string,
    limitOrOptions: number | ListPostsOptions = 25
  ): Promise<PostReviewResponse[]> {
    const opts: ListPostsOptions =
      typeof limitOrOptions === "number" ? { limit: limitOrOptions } : limitOrOptions;
    const params = new URLSearchParams();
    params.set("limit", String(opts.limit ?? 25));
    if (opts.scheduledFrom) params.set("scheduled_from", opts.scheduledFrom);
    if (opts.scheduledTo) params.set("scheduled_to", opts.scheduledTo);
    return requestJson<PostReviewResponse[]>(`/v1/posts?${params.toString()}`, {
      workspaceId,
    });
  },

  reschedulePost(
    workspaceId: string,
    postId: string,
    scheduledForIso: string
  ): Promise<PostReviewResponse> {
    return requestJson<PostReviewResponse>(`/v1/posts/${postId}/schedule`, {
      method: "PATCH",
      workspaceId,
      body: JSON.stringify({ scheduled_for: scheduledForIso }),
    });
  },

  unschedulePost(workspaceId: string, postId: string): Promise<PostReviewResponse> {
    return requestJson<PostReviewResponse>(`/v1/posts/${postId}/schedule`, {
      method: "DELETE",
      workspaceId,
    });
  },

  batchSchedulePosts(
    workspaceId: string,
    items: BatchScheduleItemPayload[]
  ): Promise<PostReviewResponse[]> {
    return requestJson<PostReviewResponse[]>("/v1/posts/batch-schedule", {
      method: "POST",
      workspaceId,
      body: JSON.stringify({ items }),
    });
  },

  retryVariant(
    workspaceId: string,
    variantId: string,
    allowUnknownOverride = false
  ): Promise<VariantResponse> {
    return requestJson<VariantResponse>(`/v1/posts/variants/${variantId}/retry`, {
      method: "POST",
      workspaceId,
      body: JSON.stringify({ allow_unknown_override: allowUnknownOverride }),
    });
  },

  listApiKeys(workspaceId: string): Promise<WorkspaceApiKeyItem[]> {
    return requestJson<WorkspaceApiKeyItem[]>("/v1/workspaces/api-keys", {
      workspaceId,
    });
  },

  createApiKey(
    workspaceId: string,
    payload: CreateApiKeyPayload
  ): Promise<CreateApiKeyResponse> {
    return requestJson<CreateApiKeyResponse>("/v1/workspaces/api-keys", {
      method: "POST",
      workspaceId,
      body: JSON.stringify(payload),
    });
  },

  revokeApiKey(workspaceId: string, keyId: string): Promise<WorkspaceApiKeyItem> {
    return requestJson<WorkspaceApiKeyItem>(`/v1/workspaces/api-keys/${keyId}`, {
      method: "DELETE",
      workspaceId,
    });
  },
};
