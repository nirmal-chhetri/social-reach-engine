import type {
  AnalyticsOverviewResponse,
  PlatformKind,
  PostReviewResponse,
  TrendSignalItem,
  UserMode,
  VariantResponse,
  WorkspaceSummaryResponse,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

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

  return (await res.json()) as T;
}

export const apiClient = {
  bootstrapWorkspace(): Promise<WorkspaceSummaryResponse> {
    return requestJson<WorkspaceSummaryResponse>("/v1/workspaces/bootstrap", {
      method: "POST",
      body: JSON.stringify({}),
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

  async uploadMediaDirect(
    workspaceId: string,
    file: File
  ): Promise<{
    asset_id: string;
    r2_key: string;
    byte_size: number;
    mime_type: string;
    public_url: string;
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
      throw new ApiError(putRes.status, "Direct upload to Cloudflare R2 failed.");
    }

    return requestJson(`/v1/media/${presign.asset_id}/complete`, {
      method: "POST",
      workspaceId,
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
    }
  ): Promise<VariantResponse> {
    return requestJson<VariantResponse>(`/v1/posts/${postId}/variants/${platform}`, {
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

  ingestTrends(workspaceId: string): Promise<TrendSignalItem[]> {
    return requestJson<TrendSignalItem[]>("/v1/analytics/trends/ingest", {
      method: "POST",
      workspaceId,
      body: JSON.stringify({ topic_cluster: "tech_ai" }),
    });
  },
};
