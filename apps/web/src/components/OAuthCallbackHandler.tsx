"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiClient } from "@/lib/api";
import { PLATFORM_LABELS, type PlatformKind } from "@/lib/types";

export function OAuthCallbackHandler({ platform }: { platform: PlatformKind }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusText, setStatusText] = useState<string>(
    `Completing ${PLATFORM_LABELS[platform]} connection…`
  );

  useEffect(() => {
    let active = true;
    const oauthError = searchParams.get("error_description") || searchParams.get("error");
    const code = searchParams.get("code");
    const state = searchParams.get("state");

    if (oauthError) {
      setErrorMsg(`Authorization declined: ${oauthError}`);
      return;
    }
    if (!code || !state) {
      setErrorMsg("Missing authorization code or security state parameter.");
      return;
    }

    (async () => {
      try {
        const ws = await apiClient.bootstrapWorkspace();
        await apiClient.completeOAuthCallback(ws.workspace_id, platform, code, state);
        if (!active) return;
        setStatusText(`Connected ${PLATFORM_LABELS[platform]}. Redirecting…`);
        router.replace(`/?connected=${platform}`);
      } catch (err: unknown) {
        if (!active) return;
        setErrorMsg(
          err instanceof Error ? err.message : "Could not complete OAuth token exchange."
        );
      }
    })();

    return () => {
      active = false;
    };
  }, [platform, router, searchParams]);

  return (
    <main className="mx-auto max-w-lg px-6 py-16">
      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xs">
        <h1 className="text-lg font-semibold text-[var(--ink)]">
          Channel Connection — {PLATFORM_LABELS[platform]}
        </h1>
        {errorMsg ? (
          <div className="mt-4 space-y-4">
            <p
              role="alert"
              className="rounded-md border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
            >
              {errorMsg}
            </p>
            <Link
              href="/"
              className="inline-flex rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              Return to Workbench
            </Link>
          </div>
        ) : (
          <p className="mt-3 text-sm text-[var(--muted)]" aria-live="polite">
            {statusText}
          </p>
        )}
      </div>
    </main>
  );
}
