export type UserMode = "EXACT" | "OPTIMIZE" | "GENERATE";

export type PlatformKind = "linkedin" | "instagram" | "facebook" | "youtube" | "tiktok" | "x";

export type PublishStatus =
  | "DRAFT"
  | "SCHEDULED"
  | "PENDING_MEDIA"
  | "READY_TO_PUBLISH"
  | "ARMING_FINALIZE"
  | "PUBLISHED"
  | "ASSISTED_READY"
  | "UNKNOWN_OUTCOME"
  | "FAILED";

export interface CompatibilityIssue {
  severity: "error" | "warning";
  code: string;
  message: string;
  suggested_action?: string | null;
}

export interface VariantCompatibility {
  errors: CompatibilityIssue[];
  warnings: CompatibilityIssue[];
}

export interface VariantResponse {
  id: string;
  platform: PlatformKind;
  social_account_id?: string | null;
  account_label?: string | null;
  is_enabled: boolean;
  adapted_text: string;
  title: string | null;
  seo_keywords: string[];
  alt_text: string | null;
  cover_asset_id?: string | null;
  thumb_offset_ms?: number | null;
  structure_tags: Record<string, string | number | boolean>;
  compatibility: VariantCompatibility;
  publish_status: PublishStatus;
  idempotency_key: string;
  scheduled_for: string | null;
  external_post_id: string | null;
  release_url: string | null;
  error_code: string | null;
  error_message: string | null;
  packaging_warnings?: string[];
  delivery_note?: string | null;
}

export interface PostReviewResponse {
  id: string;
  workspace_id: string;
  mode: UserMode;
  raw_text: string;
  source_url: string | null;
  made_with_ai: boolean;
  status: string;
  created_at?: string | null;
  variants: VariantResponse[];
}

export interface SocialAccountSummary {
  account_id: string;
  platform: PlatformKind;
  external_account_id: string;
  display_name: string;
  account_handle: string | null;
  status: string;
  token_expires_at: string | null;
}

export interface MetaCandidateInfo {
  external_account_id: string;
  display_name: string;
  account_handle: string | null;
  platform: PlatformKind;
}

export interface MetaDiscoveryResponse {
  status: "selection_required";
  platform: PlatformKind;
  selection_token: string;
  expires_in_seconds: number;
  candidates: MetaCandidateInfo[];
}

export interface WorkspaceSummaryResponse {
  workspace_id: string;
  name: string;
  accounts: SocialAccountSummary[];
  access_token?: string | null;
  auth_required?: boolean;
}

export interface ByokStatusResponse {
  plan_tier: string;
  has_gemini_key: boolean;
  has_groq_key: boolean;
}

export interface ByokUpdatePayload {
  gemini_api_key?: string | null;
  groq_api_key?: string | null;
}

export interface UploadedMediaSummary {
  asset_id: string;
  filename: string;
  mime_type: string;
  byte_size: number;
  public_url: string;
  preview_url?: string;
  width?: number | null;
  height?: number | null;
  duration_sec?: number | null;
  transcript_text?: string;
  srt_content?: string;
  subtitle_r2_key?: string;
}

export interface PlatformOverviewStat {
  platform: PlatformKind;
  variants_measured: number;
  total_impressions: number;
  total_views: number;
  total_likes: number;
  total_comments: number;
  total_shares_sends: number;
  total_saves: number;
  avg_normalized_score: number;
}

export interface StructurePatternStat {
  platform: PlatformKind;
  hook_type: string;
  post_format: string;
  sample_count: number;
  avg_normalized_score: number;
}

export interface AnalyticsOverviewResponse {
  window_days: number;
  platforms: PlatformOverviewStat[];
  top_patterns: StructurePatternStat[];
}

export interface TrendSignalItem {
  id: string;
  topic_cluster: string;
  platform: PlatformKind;
  source: string;
  title_or_hook: string;
  hook_pattern: string | null;
  outlier_score: number;
}

export type ApiKeyScope = "read" | "draft" | "publish";

export interface WorkspaceApiKeyItem {
  id: string;
  workspace_id: string;
  name: string;
  key_prefix: string;
  scopes: ApiKeyScope[];
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface CreateApiKeyPayload {
  name: string;
  scopes: ApiKeyScope[];
  expires_in_days?: number | null;
}

export interface CreateApiKeyResponse extends WorkspaceApiKeyItem {
  api_key: string;
}

export interface BatchScheduleItemPayload {
  post_id: string;
  scheduled_for: string;
}

export interface ListPostsOptions {
  limit?: number;
  scheduledFrom?: string;
  scheduledTo?: string;
}

export const PLATFORM_LABELS: Record<PlatformKind, string> = {
  linkedin: "LinkedIn",
  instagram: "Instagram",
  facebook: "Facebook",
  youtube: "YouTube",
  tiktok: "TikTok",
  x: "X (Assisted)",
};

export const PLATFORM_CHAR_LIMITS: Record<PlatformKind, number> = {
  linkedin: 3000,
  instagram: 2200,
  facebook: 63206,
  youtube: 5000,
  tiktok: 2200,
  x: 280,
};
