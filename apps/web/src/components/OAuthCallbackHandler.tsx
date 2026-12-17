"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiClient } from "@/lib/api";
import {
  PLATFORM_LABELS,
  type MetaCandidateInfo,
  type PlatformKind,
} from "@/lib/types";

interface PendingMetaSelection {
  workspaceId: string;
  selectionToken: string;
  candidates: MetaCandidateInfo[];
}

export function OAuthCallbackHandler({ platform }: { platform: PlatformKind }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusText, setStatusText] = useState<string>(
    `Completing ${PLATFORM_LABELS[platform]} connection…`
  );
  const [pendingMeta, setPendingMeta] = useState<PendingMetaSelection | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);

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
        if (platform === "facebook" || platform === "instagram") {
          setStatusText(`Discovering your ${PLATFORM_LABELS[platform]} channels…`);
          const discovery = await apiClient.discoverMetaOAuth(
            ws.workspace_id,
            platform,
            code,
            state
          );
          if (!active) return;

          const firstCandidate = discovery.candidates[0];
          if (!firstCandidate) {
            setErrorMsg(
              `No eligible ${PLATFORM_LABELS[platform]} channels were returned for this account.`
            );
            return;
          }

          if (discovery.candidates.length === 1) {
            setStatusText(`Connecting ${firstCandidate.display_name}…`);
            await apiClient.selectMetaAccounts(ws.workspace_id, discovery.selection_token, [
              firstCandidate.external_account_id,
            ]);
            if (!active) return;
            setStatusText(`Connected ${PLATFORM_LABELS[platform]}. Redirecting…`);
            router.replace(`/studio?connected=${platform}`);
            return;
          }

          setPendingMeta({
            workspaceId: ws.workspace_id,
            selectionToken: discovery.selection_token,
            candidates: discovery.candidates,
          });
          setSelectedIds(
            discovery.candidates.length <= 3
              ? discovery.candidates.map((cand) => cand.external_account_id)
              : [firstCandidate.external_account_id]
          );
          return;
        }

        await apiClient.completeOAuthCallback(ws.workspace_id, platform, code, state);
        if (!active) return;
        setStatusText(`Connected ${PLATFORM_LABELS[platform]}. Redirecting…`);
        router.replace(`/studio?connected=${platform}`);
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

  function toggleCandidate(externalAccountId: string) {
    setSelectedIds((prev) =>
      prev.includes(externalAccountId)
        ? prev.filter((id) => id !== externalAccountId)
        : [...prev, externalAccountId]
    );
  }

  async function handleConfirmSelection() {
    if (!pendingMeta || selectedIds.length === 0 || submitting) return;
    setErrorMsg(null);
    setSubmitting(true);
    try {
      await apiClient.selectMetaAccounts(
        pendingMeta.workspaceId,
        pendingMeta.selectionToken,
        selectedIds
      );
      setStatusText(`Connected ${selectedIds.length} ${PLATFORM_LABELS[platform]} channels. Redirecting…`);
      router.replace(`/studio?connected=${platform}`);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not connect selected channels."
      );
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto max-w-lg px-6 py-16">
      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-6 shadow-xs">
        <h1 className="text-lg font-semibold text-[var(--ink)]">
          Channel Connection — {PLATFORM_LABELS[platform]}
        </h1>

        {pendingMeta ? (
          <div className="mt-4 space-y-4">
            <p className="text-sm text-[var(--muted)]">
              Choose which {PLATFORM_LABELS[platform]} channels to connect to this workspace.
            </p>

            {errorMsg && (
              <p
                role="alert"
                className="rounded-md border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
              >
                {errorMsg}
              </p>
            )}

            <div className="flex items-center justify-between text-xs text-[var(--muted)]">
              <span className="tabular-nums">
                {selectedIds.length} of {pendingMeta.candidates.length} selected
              </span>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() =>
                    setSelectedIds(pendingMeta.candidates.map((c) => c.external_account_id))
                  }
                  className="font-medium text-[var(--ink)] underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Select all
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedIds([])}
                  className="font-medium text-[var(--muted)] underline-offset-2 hover:text-[var(--ink)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Clear
                </button>
              </div>
            </div>

            <ul className="divide-y divide-[var(--border)] rounded-md border border-[var(--border)] bg-[var(--bg)]">
              {pendingMeta.candidates.map((candidate) => {
                const checked = selectedIds.includes(candidate.external_account_id);
                return (
                  <li key={candidate.external_account_id}>
                    <label className="flex cursor-pointer items-center gap-3 px-4 py-3 hover:bg-[var(--surface)]">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={submitting}
                        onChange={() => toggleCandidate(candidate.external_account_id)}
                        className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium text-[var(--ink)]">
                          {candidate.display_name}
                        </span>
                        {candidate.account_handle && (
                          <span className="block truncate text-xs text-[var(--muted)]">
                            @{candidate.account_handle.replace(/^@/, "")}
                          </span>
                        )}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                disabled={selectedIds.length === 0 || submitting}
                onClick={() => void handleConfirmSelection()}
                className="inline-flex items-center justify-center rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                {submitting ? "Connecting…" : "Connect Selected Channels"}
              </button>
              <Link
                href="/studio"
                className="inline-flex items-center justify-center rounded-md border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm font-medium text-[var(--ink)] hover:bg-[var(--bg)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Cancel
              </Link>
            </div>
          </div>
        ) : errorMsg ? (
          <div className="mt-4 space-y-4">
            <p
              role="alert"
              className="rounded-md border border-red-200 bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
            >
              {errorMsg}
            </p>
            <Link
              href="/studio"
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
