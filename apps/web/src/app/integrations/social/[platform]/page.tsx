import { Suspense } from "react";
import { OAuthCallbackHandler } from "@/components/OAuthCallbackHandler";
import type { PlatformKind } from "@/lib/types";

const OAUTH_PLATFORMS: PlatformKind[] = ["linkedin", "instagram", "facebook", "youtube", "tiktok"];

export function generateStaticParams() {
  return OAUTH_PLATFORMS.map((platform) => ({ platform }));
}

export default async function SocialOAuthCallbackPage({
  params,
}: {
  params: Promise<{ platform: string }>;
}) {
  const { platform } = await params;
  const resolvedPlatform: PlatformKind = OAUTH_PLATFORMS.includes(platform as PlatformKind)
    ? (platform as PlatformKind)
    : "linkedin";

  return (
    <Suspense
      fallback={
        <main className="mx-auto max-w-lg px-6 py-16 text-sm text-[var(--muted)]">
          Validating authorization callback…
        </main>
      }
    >
      <OAuthCallbackHandler platform={resolvedPlatform} />
    </Suspense>
  );
}
