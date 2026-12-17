export type PlanTierId = "free" | "pro" | "agency";
export type UpgradeTierId = "pro" | "agency";

export interface PricingTierSpec {
  id: PlanTierId;
  name: string;
  priceMonthly: string;
  cadence: string;
  badge?: string;
  tagline: string;
  accountsLimit: string;
  aiRunsLimit: string;
  byokNote: string;
  highlights: readonly string[];
  ctaLabel: string;
  studioHref: string;
}

/**
 * Single source of truth for plan limits and launch pricing.
 * Kept aligned verbatim with backend `PLAN_TIER_LIMITS` in `apps/api/src/sre/services/byok.py`.
 */
export const PRICING_TIERS: readonly PricingTierSpec[] = [
  {
    id: "free",
    name: "Free",
    priceMonthly: "$0",
    cadence: "/mo",
    tagline: "Start publishing solo or plug in your own Gemini & Groq keys for unlimited AI runs.",
    accountsLimit: "3 connected accounts",
    aiRunsLimit: "20 managed AI runs/day (unlimited with BYOK)",
    byokNote: "Adding your own Gemini or Groq key bypasses the shared Free daily AI prepare cap.",
    highlights: [
      "Exact, Optimize & Generate publishing modes",
      "Visual Schedule Calendar & Atomic Batch Queue",
      "Short-Form Video Packaging (Shorts, Reels, TikTok Draft Inbox)",
      "Streamable HTTP /mcp & local stdio Server with scoped API keys",
      "Encrypted BYOK vault (Gemini & Groq)",
    ],
    ctaLabel: "Start Free in Studio",
    studioHref: "/studio?mode=signup",
  },
  {
    id: "pro",
    name: "Pro",
    priceMonthly: "$12",
    cadence: "/mo",
    badge: "Most Popular",
    tagline: "Built for active creators and AI-video brands shipping daily across every channel.",
    accountsLimit: "25 connected accounts",
    aiRunsLimit: "500 managed AI runs/day",
    byokNote: "Optionally override workspace inference with your own encrypted provider keys.",
    highlights: [
      "Everything in Free",
      "Up to 25 connected social channels",
      "500 managed AI optimization & Whisper .srt runs/day",
      "Optional BYOK key override anytime",
      "Multi-account scheduling & closed-loop analytics",
    ],
    ctaLabel: "Upgrade to Pro",
    studioHref: "/studio?upgrade=pro",
  },
  {
    id: "agency",
    name: "Agency",
    priceMonthly: "$39",
    cadence: "/mo",
    tagline: "High-volume multi-brand publishing and automated MCP pipelines for teams.",
    accountsLimit: "100 connected accounts",
    aiRunsLimit: "5,000 managed AI runs/day",
    byokNote: "Optionally route workspace generation and transcription through dedicated keys.",
    highlights: [
      "Everything in Pro",
      "Up to 100 connected channels across client brands",
      "5,000 managed AI runs/day",
      "High-volume batch cadence & MCP agent pipelines",
      "Workspace-isolated AES-256-GCM vault",
    ],
    ctaLabel: "Upgrade to Agency",
    studioHref: "/studio?upgrade=agency",
  },
] as const;

export function getPricingTierSpec(tierId: string | undefined): PricingTierSpec | undefined {
  if (!tierId) return undefined;
  const normalized = tierId.trim().toLowerCase();
  return PRICING_TIERS.find((tier) => tier.id === normalized);
}

export function parseUpgradeTierParam(raw: string | null): UpgradeTierId | null {
  if (!raw) return null;
  const normalized = raw.trim().toLowerCase();
  if (normalized === "pro" || normalized === "agency") {
    return normalized;
  }
  return null;
}

export function getConfiguredCheckoutBaseUrl(tier: UpgradeTierId): string | null {
  const raw =
    tier === "pro"
      ? process.env.NEXT_PUBLIC_PRO_CHECKOUT_URL?.trim() ||
        process.env.NEXT_PUBLIC_CHECKOUT_URL?.trim() ||
        ""
      : process.env.NEXT_PUBLIC_AGENCY_CHECKOUT_URL?.trim() || "";
  return raw || null;
}

export interface BuildCheckoutUrlOptions {
  tier: UpgradeTierId;
  workspaceId: string;
  email?: string | null;
  baseUrlOverride?: string | null;
}

/**
 * Build a validated HTTPS workspace-attributed checkout URL.
 * Returns null if unconfigured or if the configured URL is not a valid HTTPS URL.
 */
export function buildCheckoutUrl({
  tier,
  workspaceId,
  email,
  baseUrlOverride,
}: BuildCheckoutUrlOptions): string | null {
  const rawBase = (baseUrlOverride ?? getConfiguredCheckoutBaseUrl(tier) ?? "").trim();
  const trimmedWorkspaceId = workspaceId.trim();
  if (!rawBase || !trimmedWorkspaceId) {
    return null;
  }

  let url: URL;
  try {
    url = new URL(rawBase);
  } catch {
    return null;
  }

  if (url.protocol !== "https:") {
    return null;
  }

  const trimmedEmail = email?.trim() ?? "";
  if (url.hostname.toLowerCase().includes("lemonsqueezy")) {
    url.searchParams.set("checkout[custom][workspace_id]", trimmedWorkspaceId);
    url.searchParams.set("checkout[custom][plan_tier]", tier);
    if (trimmedEmail) {
      url.searchParams.set("checkout[email]", trimmedEmail);
    }
  } else {
    url.searchParams.set("workspace_id", trimmedWorkspaceId);
    url.searchParams.set("plan_tier", tier);
  }

  return url.toString();
}
