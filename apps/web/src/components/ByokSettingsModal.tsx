"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ExternalLink, KeyRound, Lock, ShieldCheck, Trash2, X } from "lucide-react";
import { ApiError, apiClient } from "@/lib/api";
import type { ByokStatusResponse, ByokUpdatePayload } from "@/lib/types";

interface ByokSettingsModalProps {
  isOpen: boolean;
  workspaceId: string | null;
  workspaceName: string;
  onClose: () => void;
  onUpdated?: (message: string) => void;
}

const PLAN_TIER_META: Record<
  string,
  { label: string; accountsLimit: string; aiLimit: string; note: string }
> = {
  free: {
    label: "Free Plan",
    accountsLimit: "3 accounts",
    aiLimit: "20 AI runs/day",
    note: "Adding your own Gemini or Groq key bypasses the shared Free daily AI prepare cap.",
  },
  pro: {
    label: "Pro Plan",
    accountsLimit: "25 accounts",
    aiLimit: "500 AI runs/day",
    note: "Optionally override workspace inference with your own encrypted provider keys.",
  },
  agency: {
    label: "Agency Plan",
    accountsLimit: "100 accounts",
    aiLimit: "5,000 AI runs/day",
    note: "Optionally route workspace generation and transcription through dedicated keys.",
  },
};

const CHECKOUT_BASE_URL = process.env.NEXT_PUBLIC_CHECKOUT_URL?.trim() || "";

function buildProCheckoutUrl(baseUrl: string, workspaceId: string): string {
  const paramKey = baseUrl.toLowerCase().includes("lemonsqueezy")
    ? "checkout[custom][workspace_id]"
    : "workspace_id";
  try {
    const url = new URL(baseUrl);
    url.searchParams.set(paramKey, workspaceId);
    return url.toString();
  } catch {
    const sep = baseUrl.includes("?") ? "&" : "?";
    return `${baseUrl}${sep}${encodeURIComponent(paramKey)}=${encodeURIComponent(workspaceId)}`;
  }
}

function getPlanTierMeta(planTier: string | undefined) {
  const normalized = (planTier ?? "free").toLowerCase();
  const known = PLAN_TIER_META[normalized];
  if (known) return known;
  const formatted = normalized.charAt(0).toUpperCase() + normalized.slice(1);
  return {
    label: `${formatted} Plan`,
    accountsLimit: "Workspace quota",
    aiLimit: "Managed AI quota",
    note: "Optionally supply personal Gemini or Groq API keys encrypted in your workspace vault.",
  };
}

export function ByokSettingsModal({
  isOpen,
  workspaceId,
  workspaceName,
  onClose,
  onUpdated,
}: ByokSettingsModalProps) {
  const [status, setStatus] = useState<ByokStatusResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isClearingAll, setIsClearingAll] = useState(false);
  const [clearingProvider, setClearingProvider] = useState<"gemini" | "groq" | null>(null);
  const [geminiInput, setGeminiInput] = useState("");
  const [groqInput, setGroqInput] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [feedbackMessage, setFeedbackMessage] = useState<string | null>(null);

  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  const isBusy = isLoading || isSaving || isClearingAll || clearingProvider !== null;

  const handleClose = useCallback(() => {
    if (isSaving || isClearingAll || clearingProvider !== null) return;
    setStatus(null);
    setGeminiInput("");
    setGroqInput("");
    setErrorMessage(null);
    setFeedbackMessage(null);
    onClose();
  }, [clearingProvider, isClearingAll, isSaving, onClose]);

  useEffect(() => {
    if (!isOpen || !workspaceId) {
      setStatus(null);
      setIsLoading(false);
      setGeminiInput("");
      setGroqInput("");
      setErrorMessage(null);
      setFeedbackMessage(null);
      return;
    }
    let active = true;
    setStatus(null);
    setIsLoading(true);
    setErrorMessage(null);
    setFeedbackMessage(null);

    apiClient
      .getByokSettings(workspaceId)
      .then((res) => {
        if (!active) return;
        setStatus(res);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setErrorMessage(
          err instanceof ApiError ? err.message : "Could not load workspace AI key settings."
        );
      })
      .finally(() => {
        if (active) {
          setIsLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [isOpen, workspaceId]);

  useEffect(() => {
    if (!isOpen) return;
    closeBtnRef.current?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        handleClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [isOpen, handleClose]);

  if (!isOpen) return null;

  const planMeta = getPlanTierMeta(status?.plan_tier);
  const isFreePlan = (status?.plan_tier ?? "").toLowerCase() === "free";
  const proCheckoutUrl =
    isFreePlan && CHECKOUT_BASE_URL && workspaceId
      ? buildProCheckoutUrl(CHECKOUT_BASE_URL, workspaceId)
      : null;
  const hasAnyConfiguredKey = Boolean(status?.has_gemini_key || status?.has_groq_key);
  const hasPendingInput = geminiInput.trim().length > 0 || groqInput.trim().length > 0;

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId || !hasPendingInput || isBusy) return;

    const payload: ByokUpdatePayload = {};
    if (geminiInput.trim()) {
      payload.gemini_api_key = geminiInput.trim();
    }
    if (groqInput.trim()) {
      payload.groq_api_key = groqInput.trim();
    }

    setIsSaving(true);
    setErrorMessage(null);
    setFeedbackMessage(null);
    try {
      const updated = await apiClient.updateByokSettings(workspaceId, payload);
      setStatus(updated);
      setGeminiInput("");
      setGroqInput("");
      const msg = "Encrypted BYOK API keys saved to workspace vault.";
      setFeedbackMessage(msg);
      onUpdated?.(msg);
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : "Failed to save AI keys.");
    } finally {
      setIsSaving(false);
    }
  }

  async function handleClearSingleKey(provider: "gemini" | "groq") {
    if (!workspaceId || isBusy) return;
    setClearingProvider(provider);
    setErrorMessage(null);
    setFeedbackMessage(null);
    try {
      const payload: ByokUpdatePayload =
        provider === "gemini" ? { gemini_api_key: "" } : { groq_api_key: "" };
      const updated = await apiClient.updateByokSettings(workspaceId, payload);
      setStatus(updated);
      if (provider === "gemini") {
        setGeminiInput("");
      } else {
        setGroqInput("");
      }
      const label = provider === "gemini" ? "Gemini" : "Groq";
      const msg = `Cleared stored ${label} API key.`;
      setFeedbackMessage(msg);
      onUpdated?.(msg);
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : "Could not clear stored key.");
    } finally {
      setClearingProvider(null);
    }
  }

  async function handleClearAll() {
    if (!workspaceId || !hasAnyConfiguredKey || isBusy) return;
    setIsClearingAll(true);
    setErrorMessage(null);
    setFeedbackMessage(null);
    try {
      const res = await apiClient.clearByokSettings(workspaceId);
      if (res && typeof res === "object" && "has_gemini_key" in res) {
        setStatus(res);
      } else {
        const refreshed = await apiClient.getByokSettings(workspaceId);
        setStatus(refreshed);
      }
      setGeminiInput("");
      setGroqInput("");
      const msg = "Purged all workspace BYOK keys.";
      setFeedbackMessage(msg);
      onUpdated?.(msg);
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : "Failed to purge AI keys.");
    } finally {
      setIsClearingAll(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          handleClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="byok-modal-title"
        className="w-full max-w-lg rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_12px_32px_rgba(15,23,42,0.16)]"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border)] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <h2 id="byok-modal-title" className="text-base font-semibold text-[var(--ink)]">
                AI Keys (BYOK) &amp; Plan
              </h2>
            </div>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {workspaceName} · bring personal provider keys without sharing plaintext back to the
              browser.
            </p>
          </div>

          <button
            ref={closeBtnRef}
            type="button"
            aria-label="Close AI Keys settings"
            onClick={handleClose}
            className="rounded-md p-1.5 text-[var(--muted)] transition-[color,background-color] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-4 px-5 py-4">
          {/* Plan Tier Summary */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-[var(--muted)]">Workspace tier</span>
                <span className="inline-flex items-center rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-0.5 text-xs font-semibold text-[var(--ink)]">
                  {isLoading && !status ? "Loading…" : planMeta.label}
                </span>
              </div>
              <span className="font-mono-metrics tabular-nums text-xs text-[var(--muted)]">
                {isLoading && !status
                  ? "Checking limits…"
                  : `${planMeta.accountsLimit} · ${planMeta.aiLimit}`}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-[var(--muted)]">{planMeta.note}</p>
            {proCheckoutUrl ? (
              <div className="mt-2.5 flex items-center justify-between gap-3 border-t border-[var(--border)] pt-2.5">
                <span className="text-xs text-[var(--muted)]">
                  Need 25 connected channels and 500 AI runs/day?
                </span>
                <a
                  href={proCheckoutUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex shrink-0 items-center gap-1 rounded-md bg-[var(--accent)] px-2.5 py-1 text-xs font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Upgrade to Pro
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              </div>
            ) : null}
          </div>

          {errorMessage ? (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-[var(--danger-bg)] px-3.5 py-2.5 text-xs text-[var(--danger)]"
            >
              {errorMessage}
            </div>
          ) : null}

          {feedbackMessage ? (
            <div
              aria-live="polite"
              className="rounded-lg border border-emerald-200 bg-[var(--ok-bg)] px-3.5 py-2.5 text-xs text-[var(--ok)]"
            >
              {feedbackMessage}
            </div>
          ) : null}

          {/* Gemini Key Row */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="byok-gemini-key"
                className="text-[13px] font-medium text-[var(--ink)]"
              >
                Google Gemini API Key
              </label>

              <div className="flex items-center gap-2">
                {status?.has_gemini_key ? (
                  <>
                    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-[var(--ok-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--ok)]">
                      <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                      <span>Configured</span>
                      <span className="font-mono-metrics tabular-nums tracking-wider">
                        ••••••••
                      </span>
                    </span>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleClearSingleKey("gemini")}
                      className="rounded border border-[var(--border)] px-2 py-0.5 text-[11px] font-medium text-[var(--muted)] transition-[color,background-color] hover:bg-[var(--surface-subtle)] hover:text-[var(--danger)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      {clearingProvider === "gemini" ? "Clearing…" : "Clear"}
                    </button>
                  </>
                ) : (
                  <span className="rounded-md bg-[var(--surface-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--muted)]">
                    Not configured
                  </span>
                )}
              </div>
            </div>

            <p className="mt-1 text-xs text-[var(--muted)]">
              Used for Reach Optimization, platform-native drafts, and style memory embeddings.
            </p>

            <input
              id="byok-gemini-key"
              name="geminiApiKey"
              type="password"
              autoComplete="off"
              spellCheck={false}
              disabled={isBusy}
              value={geminiInput}
              onChange={(e) => setGeminiInput(e.target.value)}
              placeholder={
                status?.has_gemini_key
                  ? "Paste a new key to rotate (leave blank to keep stored)"
                  : "AIza..."
              }
              className="mt-2 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 font-mono-metrics text-xs text-[var(--ink)] transition-[border-color] focus:border-[var(--accent)] disabled:bg-[var(--bg)] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            />
          </div>

          {/* Groq Key Row */}
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="byok-groq-key" className="text-[13px] font-medium text-[var(--ink)]">
                Groq API Key
              </label>

              <div className="flex items-center gap-2">
                {status?.has_groq_key ? (
                  <>
                    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-[var(--ok-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--ok)]">
                      <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                      <span>Configured</span>
                      <span className="font-mono-metrics tabular-nums tracking-wider">
                        ••••••••
                      </span>
                    </span>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleClearSingleKey("groq")}
                      className="rounded border border-[var(--border)] px-2 py-0.5 text-[11px] font-medium text-[var(--muted)] transition-[color,background-color] hover:bg-[var(--surface-subtle)] hover:text-[var(--danger)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    >
                      {clearingProvider === "groq" ? "Clearing…" : "Clear"}
                    </button>
                  </>
                ) : (
                  <span className="rounded-md bg-[var(--surface-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--muted)]">
                    Not configured
                  </span>
                )}
              </div>
            </div>

            <p className="mt-1 text-xs text-[var(--muted)]">
              Used for Whisper .srt subtitle generation and low-latency structured fallback.
            </p>

            <input
              id="byok-groq-key"
              name="groqApiKey"
              type="password"
              autoComplete="off"
              spellCheck={false}
              disabled={isBusy}
              value={groqInput}
              onChange={(e) => setGroqInput(e.target.value)}
              placeholder={
                status?.has_groq_key
                  ? "Paste a new key to rotate (leave blank to keep stored)"
                  : "gsk_..."
              }
              className="mt-2 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 font-mono-metrics text-xs text-[var(--ink)] transition-[border-color] focus:border-[var(--accent)] disabled:bg-[var(--bg)] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            />
          </div>

          {/* Security Notice */}
          <div className="flex items-start gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg)]/60 px-3.5 py-2.5 text-xs text-[var(--muted)]">
            <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--muted)]" aria-hidden="true" />
            <p>
              Keys are encrypted at rest with workspace-bound AES-256-GCM. Stored values are never
              returned to the browser after saving.
            </p>
          </div>

          {/* Footer Actions */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-4">
            <button
              type="button"
              disabled={isBusy || !hasAnyConfiguredKey}
              onClick={handleClearAll}
              className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-[var(--surface)] px-3 py-2 text-xs font-medium text-[var(--danger)] transition-[background-color,opacity] hover:bg-[var(--danger-bg)] disabled:cursor-not-allowed disabled:opacity-45 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              {isClearingAll ? "Clearing…" : "Clear All Keys"}
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={isSaving || isClearingAll || clearingProvider !== null}
                onClick={handleClose}
                className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2 text-sm font-medium text-[var(--ink)] transition-[background-color] hover:bg-[var(--surface-subtle)] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                Close
              </button>
              <button
                type="submit"
                disabled={isBusy || !hasPendingInput}
                className="rounded-lg bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white transition-[background-color,opacity] hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
              >
                {isSaving ? "Saving…" : "Save Keys"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
