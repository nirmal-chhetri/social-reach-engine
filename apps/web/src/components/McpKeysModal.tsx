"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  Plus,
  ShieldAlert,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { ApiError, apiClient, getApiBaseUrl } from "@/lib/api";
import {
  MCP_CLIENT_OPTIONS,
  buildMcpClientSnippet,
  type McpClientTarget,
  type McpTransportMode,
} from "@/lib/mcpConfig";
import type { ApiKeyScope, WorkspaceApiKeyItem } from "@/lib/types";

interface McpKeysModalProps {
  isOpen: boolean;
  workspaceId: string | null;
  workspaceName: string;
  onClose: () => void;
  onUpdated?: (message: string) => void;
}

interface NewlyMintedSecret {
  id: string;
  name: string;
  rawKey: string;
}

const EXPIRY_OPTIONS: Array<{ label: string; value: string; days: number | null }> = [
  { label: "Never expires", value: "never", days: null },
  { label: "30 days", value: "30", days: 30 },
  { label: "90 days", value: "90", days: 90 },
  { label: "365 days", value: "365", days: 365 },
];

type KeyStatusKind = "active" | "expired" | "revoked";

function resolveKeyStatus(item: WorkspaceApiKeyItem): KeyStatusKind {
  if (item.revoked_at) return "revoked";
  if (item.expires_at && new Date(item.expires_at).getTime() <= Date.now()) {
    return "expired";
  }
  return "active";
}

function formatDateCompact(iso: string | null): string {
  if (!iso) return "Never";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "Unknown";
  return parsed.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

async function copyTextSafe(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to legacy selection copy fallback.
    }
  }
  if (typeof document === "undefined") return false;
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function McpKeysModal({
  isOpen,
  workspaceId,
  workspaceName,
  onClose,
  onUpdated,
}: McpKeysModalProps) {
  const [keys, setKeys] = useState<WorkspaceApiKeyItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [revokingKeyId, setRevokingKeyId] = useState<string | null>(null);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);

  const [keyName, setKeyName] = useState("");
  const [expiryValue, setExpiryValue] = useState<string>("never");
  const [draftEnabled, setDraftEnabled] = useState(true);
  const [publishEnabled, setPublishEnabled] = useState(false);

  // Ephemeral memory only: never written to localStorage/sessionStorage/cookies/console.
  const [newlyMintedKey, setNewlyMintedKey] = useState<NewlyMintedSecret | null>(null);
  const [embedMintedKey, setEmbedMintedKey] = useState(false);

  const [selectedClient, setSelectedClient] = useState<McpClientTarget>("antigravity");
  const [transportMode, setTransportMode] = useState<McpTransportMode>("remote");

  const [copiedTarget, setCopiedTarget] = useState<"key" | "snippet" | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [feedbackMessage, setFeedbackMessage] = useState<string | null>(null);

  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const copyResetTimerRef = useRef<number | null>(null);

  const isMutating = isCreating || revokingKeyId !== null;

  const resetEphemeralState = useCallback(() => {
    setNewlyMintedKey(null);
    setEmbedMintedKey(false);
    setConfirmRevokeId(null);
    setCopiedTarget(null);
    setErrorMessage(null);
    setFeedbackMessage(null);
    setKeyName("");
    setExpiryValue("never");
    setDraftEnabled(true);
    setPublishEnabled(false);
  }, []);

  const handleClose = useCallback(() => {
    if (isMutating) return;
    resetEphemeralState();
    onClose();
  }, [isMutating, onClose, resetEphemeralState]);

  useEffect(() => {
    return () => {
      if (copyResetTimerRef.current !== null) {
        window.clearTimeout(copyResetTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!isOpen || !workspaceId) {
      setKeys([]);
      setIsLoading(false);
      resetEphemeralState();
      return;
    }

    let active = true;
    setIsLoading(true);
    setErrorMessage(null);
    setFeedbackMessage(null);
    setNewlyMintedKey(null);
    setEmbedMintedKey(false);
    setConfirmRevokeId(null);

    apiClient
      .listApiKeys(workspaceId)
      .then((items) => {
        if (!active) return;
        setKeys(items);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setErrorMessage(
          err instanceof ApiError ? err.message : "Could not load workspace MCP API keys."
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
  }, [isOpen, workspaceId, resetEphemeralState]);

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

  const supportsLocalStdio = useMemo(
    () =>
      MCP_CLIENT_OPTIONS.find((opt) => opt.id === selectedClient)?.supportsLocalStdio ?? false,
    [selectedClient]
  );

  const snippet = useMemo(
    () =>
      buildMcpClientSnippet({
        client: selectedClient,
        transport: supportsLocalStdio ? transportMode : "remote",
        apiBaseUrl: getApiBaseUrl(),
        embeddedKey: embedMintedKey && newlyMintedKey ? newlyMintedKey.rawKey : null,
      }),
    [selectedClient, supportsLocalStdio, transportMode, embedMintedKey, newlyMintedKey]
  );

  const sortedKeys = useMemo(() => {
    const rank: Record<KeyStatusKind, number> = { active: 0, expired: 1, revoked: 2 };
    return [...keys].sort((a, b) => {
      const diff = rank[resolveKeyStatus(a)] - rank[resolveKeyStatus(b)];
      if (diff !== 0) return diff;
      return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
    });
  }, [keys]);

  const activeKeyCount = useMemo(
    () => keys.filter((item) => resolveKeyStatus(item) === "active").length,
    [keys]
  );

  if (!isOpen) return null;

  function markCopied(target: "key" | "snippet") {
    setCopiedTarget(target);
    if (copyResetTimerRef.current !== null) {
      window.clearTimeout(copyResetTimerRef.current);
    }
    copyResetTimerRef.current = window.setTimeout(() => {
      setCopiedTarget((curr) => (curr === target ? null : curr));
    }, 2000);
  }

  async function handleCopy(text: string, target: "key" | "snippet") {
    const ok = await copyTextSafe(text);
    if (ok) {
      markCopied(target);
      setErrorMessage(null);
    } else {
      setErrorMessage("Clipboard write was blocked by the browser. Select and copy manually.");
    }
  }

  async function handleCreateKey(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId || isMutating) return;

    const trimmedName = keyName.trim();
    if (!trimmedName) {
      setErrorMessage("Enter a name for this API key (for example, AI Video Pipeline).");
      return;
    }

    const scopes: ApiKeyScope[] = ["read"];
    if (draftEnabled) scopes.push("draft");
    if (publishEnabled) scopes.push("publish");

    const selectedExpiry = EXPIRY_OPTIONS.find((opt) => opt.value === expiryValue);
    const expiresInDays = selectedExpiry ? selectedExpiry.days : null;

    setIsCreating(true);
    setErrorMessage(null);
    setFeedbackMessage(null);
    try {
      const created = await apiClient.createApiKey(workspaceId, {
        name: trimmedName,
        scopes,
        expires_in_days: expiresInDays,
      });
      const { api_key: rawKey, ...metadata } = created;
      setKeys((prev) => [metadata, ...prev]);
      setNewlyMintedKey({ id: metadata.id, name: metadata.name, rawKey });
      setEmbedMintedKey(false);
      setKeyName("");
      setExpiryValue("never");
      setDraftEnabled(true);
      setPublishEnabled(false);
      const msg = `Created MCP API key "${metadata.name}" (${metadata.scopes.join(", ")}).`;
      setFeedbackMessage(msg);
      onUpdated?.(msg);
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError ? err.message : "Could not create workspace API key."
      );
    } finally {
      setIsCreating(false);
    }
  }

  async function handleConfirmRevoke(keyItem: WorkspaceApiKeyItem) {
    if (!workspaceId || isMutating) return;
    setRevokingKeyId(keyItem.id);
    setErrorMessage(null);
    setFeedbackMessage(null);
    try {
      const updated = await apiClient.revokeApiKey(workspaceId, keyItem.id);
      setKeys((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      setConfirmRevokeId(null);
      if (newlyMintedKey?.id === updated.id) {
        setNewlyMintedKey(null);
        setEmbedMintedKey(false);
      }
      const msg = `Revoked MCP API key "${updated.name}".`;
      setFeedbackMessage(msg);
      onUpdated?.(msg);
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError ? err.message : "Could not revoke workspace API key."
      );
    } finally {
      setRevokingKeyId(null);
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
        aria-labelledby="mcp-keys-modal-title"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--surface)] shadow-[0_12px_32px_rgba(15,23,42,0.16)]"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border)] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              <h2 id="mcp-keys-modal-title" className="text-base font-semibold text-[var(--ink)]">
                MCP Server &amp; API Keys
              </h2>
            </div>
            <p className="mt-1 text-xs text-[var(--muted)]">
              {workspaceName} · connect Antigravity, Cursor, Claude Desktop, or AI-video pipelines
              via scoped workspace Bearer keys.
            </p>
          </div>

          <button
            ref={closeBtnRef}
            type="button"
            aria-label="Close MCP and API keys"
            disabled={isMutating}
            onClick={handleClose}
            className="rounded-md p-1.5 text-[var(--muted)] transition-[color,background-color] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {errorMessage ? (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-[var(--danger-bg)] px-3.5 py-2.5 text-xs text-[var(--danger)]"
            >
              {errorMessage}
            </div>
          ) : null}

          {feedbackMessage && !newlyMintedKey ? (
            <div
              role="status"
              aria-live="polite"
              className="rounded-lg border border-emerald-200 bg-[var(--ok-bg)] px-3.5 py-2.5 text-xs text-[var(--ok)]"
            >
              {feedbackMessage}
            </div>
          ) : null}

          {/* One-Time Ephemeral Secret Banner */}
          {newlyMintedKey ? (
            <section
              role="status"
              aria-live="polite"
              aria-label="Newly created API key"
              className="rounded-lg border border-emerald-300 bg-[var(--ok-bg)] p-4"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold text-[var(--ok)]">
                    Copy your API key now — shown once for &ldquo;{newlyMintedKey.name}&rdquo;
                  </p>
                  <p className="mt-0.5 text-[11px] text-[var(--ink)]">
                    Stored only as an HMAC-SHA256 hash on the server. Closing this dialog clears it
                    permanently.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setNewlyMintedKey(null);
                    setEmbedMintedKey(false);
                  }}
                  className="rounded-md border border-emerald-300 bg-[var(--surface)] px-2 py-1 text-[11px] font-medium text-[var(--ink)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  Dismiss
                </button>
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-2">
                <code
                  data-testid="newly-minted-api-key"
                  className="font-mono-metrics min-w-0 flex-1 overflow-x-auto rounded-md border border-emerald-200 bg-[var(--surface)] px-3 py-2 text-xs text-[var(--ink)] select-all"
                >
                  {newlyMintedKey.rawKey}
                </code>
                <button
                  type="button"
                  onClick={() => handleCopy(newlyMintedKey.rawKey, "key")}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-[var(--accent)] px-3 py-2 text-xs font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  {copiedTarget === "key" ? (
                    <>
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      Copy key
                    </>
                  )}
                </button>
              </div>
            </section>
          ) : null}

          {/* Section 1: Create Scoped API Key */}
          <section className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                Create Scoped Key
              </h3>
              <span className="font-mono-metrics text-[11px] text-[var(--muted)]">
                Default: read + draft
              </span>
            </div>

            <form onSubmit={handleCreateKey} className="mt-3 space-y-3">
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label
                    htmlFor="mcp-key-name-input"
                    className="block text-xs font-medium text-[var(--ink)]"
                  >
                    Key name
                  </label>
                  <input
                    id="mcp-key-name-input"
                    type="text"
                    maxLength={80}
                    autoComplete="off"
                    value={keyName}
                    onChange={(e) => setKeyName(e.target.value)}
                    placeholder="e.g. AI Video Pipeline or Cursor Local"
                    disabled={isMutating}
                    className="mt-1 w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--ink)] placeholder:text-[var(--muted)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-60"
                  />
                </div>

                <div>
                  <label
                    htmlFor="mcp-key-expiry-select"
                    className="block text-xs font-medium text-[var(--ink)]"
                  >
                    Expiration
                  </label>
                  <select
                    id="mcp-key-expiry-select"
                    value={expiryValue}
                    onChange={(e) => setExpiryValue(e.target.value)}
                    disabled={isMutating}
                    className="mt-1 w-full rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-2 text-xs text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-60"
                  >
                    {EXPIRY_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <fieldset className="space-y-2">
                <legend className="text-xs font-medium text-[var(--ink)]">Permissions</legend>
                <div className="flex flex-wrap gap-2">
                  <label className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)]">
                    <input
                      type="checkbox"
                      checked
                      disabled
                      className="h-3.5 w-3.5 accent-[var(--accent)]"
                    />
                    <span className="font-mono-metrics font-medium">read</span>{" "}
                    <span className="text-[11px] text-[var(--muted)]">accounts, analytics</span>
                  </label>

                  <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)] hover:border-[var(--border-strong)]">
                    <input
                      type="checkbox"
                      checked={draftEnabled}
                      onChange={(e) => setDraftEnabled(e.target.checked)}
                      disabled={isMutating}
                      className="h-3.5 w-3.5 accent-[var(--accent)]"
                    />
                    <span className="font-mono-metrics font-medium">draft</span>{" "}
                    <span className="text-[11px] text-[var(--muted)]">prepare &amp; media</span>
                  </label>

                  <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs text-[var(--ink)] hover:border-[var(--border-strong)]">
                    <input
                      type="checkbox"
                      checked={publishEnabled}
                      onChange={(e) => setPublishEnabled(e.target.checked)}
                      disabled={isMutating}
                      className="h-3.5 w-3.5 accent-[var(--warn)]"
                    />
                    <span className="font-mono-metrics font-medium">publish</span>{" "}
                    <span className="text-[11px] text-[var(--muted)]">schedule &amp; live post</span>
                  </label>
                </div>
              </fieldset>

              {publishEnabled ? (
                <div
                  role="alert"
                  className="flex items-start gap-2.5 rounded-md border border-amber-300 bg-[var(--warn-bg)] px-3 py-2.5 text-xs text-[var(--warn)]"
                >
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <div>
                    <p className="font-semibold">Elevated live publishing permission</p>
                    <p className="mt-0.5 text-[11px] text-[var(--ink)]">
                      Agents using this key can schedule or publish posts to connected social
                      accounts. Keep keys draft-only unless automation needs direct publishing
                      (still gated by <span className="font-mono-metrics">confirm_publish=true</span>{" "}
                      and Exact Mode locks).
                    </p>
                  </div>
                </div>
              ) : null}

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={isMutating || !keyName.trim()}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[var(--accent)] px-3.5 py-2 text-xs font-medium text-white transition-[background-color] hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  {isCreating ? "Creating…" : "Create API Key"}
                </button>
              </div>
            </form>
          </section>

          {/* Section 2: Client Setup Snippets */}
          <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  Client Setup Snippets
                </h3>
                <p className="mt-0.5 text-xs text-[var(--muted)]">
                  Endpoint:{" "}
                  <span className="font-mono-metrics text-[var(--ink)]">{snippet.endpointUrl}</span>
                </p>
              </div>

              {supportsLocalStdio ? (
                <div
                  role="group"
                  aria-label="MCP transport mode"
                  className="inline-flex rounded-md border border-[var(--border)] bg-[var(--bg)] p-0.5 text-[11px]"
                >
                  <button
                    type="button"
                    onClick={() => setTransportMode("remote")}
                    className={`rounded px-2.5 py-1 font-medium transition-[color,background-color] ${
                      transportMode === "remote"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Remote HTTP
                  </button>
                  <button
                    type="button"
                    onClick={() => setTransportMode("local")}
                    className={`rounded px-2.5 py-1 font-medium transition-[color,background-color] ${
                      transportMode === "local"
                        ? "bg-[var(--surface)] text-[var(--ink)] shadow-[0_1px_2px_rgba(15,23,42,0.06)]"
                        : "text-[var(--muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Local stdio
                  </button>
                </div>
              ) : null}
            </div>

            <div
              role="tablist"
              aria-label="MCP client targets"
              className="mt-3 flex flex-wrap gap-1.5 border-b border-[var(--border)] pb-3"
            >
              {MCP_CLIENT_OPTIONS.map((opt) => {
                const isSelected = selectedClient === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    onClick={() => setSelectedClient(opt.id)}
                    className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-[color,background-color,border-color] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)] ${
                      isSelected
                        ? "border-[var(--ink)] bg-[var(--ink)] text-white"
                        : "border-[var(--border)] bg-[var(--bg)] text-[var(--muted)] hover:border-[var(--border-strong)] hover:text-[var(--ink)]"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono-metrics text-[11px] text-[var(--muted)]">
                {snippet.filePath}
              </span>

              <div className="flex flex-wrap items-center gap-3">
                {newlyMintedKey ? (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-[var(--ink)]">
                    <input
                      type="checkbox"
                      checked={embedMintedKey}
                      onChange={(e) => setEmbedMintedKey(e.target.checked)}
                      className="h-3.5 w-3.5 accent-[var(--accent)]"
                    />
                    Include newly created key
                  </label>
                ) : null}

                <button
                  type="button"
                  onClick={() => handleCopy(snippet.code, "snippet")}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] transition-[background-color,border-color] hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                >
                  {copiedTarget === "snippet" ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-[var(--ok)]" aria-hidden="true" />
                      Copied snippet
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
                      Copy snippet
                    </>
                  )}
                </button>
              </div>
            </div>

            <pre
              data-testid="mcp-snippet-code"
              className="font-mono-metrics mt-2 max-h-56 overflow-auto rounded-md border border-[var(--border)] bg-[var(--bg)] p-3 text-[11px] leading-relaxed text-[var(--ink)]"
            >
              <code>{snippet.code}</code>
            </pre>

            <p className="mt-2 text-[11px] text-[var(--muted)]">{snippet.note}</p>
          </section>

          {/* Section 3: Workspace API Keys Ledger */}
          <section className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <KeyRound className="h-3.5 w-3.5 text-[var(--muted)]" aria-hidden="true" />
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--muted)]">
                  Workspace Keys
                </h3>
              </div>
              <span className="font-mono-metrics tabular-nums text-xs text-[var(--muted)]">
                {isLoading ? "Loading…" : `${activeKeyCount} active · ${keys.length} total`}
              </span>
            </div>

            {isLoading && keys.length === 0 ? (
              <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] px-4 py-6 text-center text-xs text-[var(--muted)]">
                Loading workspace API keys…
              </div>
            ) : sortedKeys.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[var(--border)] bg-[var(--bg)] px-4 py-6 text-center text-xs text-[var(--muted)]">
                No MCP API keys yet. Mint a draft-only key above to connect an agent or video
                pipeline.
              </div>
            ) : (
              <ul className="space-y-2">
                {sortedKeys.map((item) => {
                  const status = resolveKeyStatus(item);
                  const isConfirming = confirmRevokeId === item.id;
                  const isRevokingThis = revokingKeyId === item.id;

                  return (
                    <li
                      key={item.id}
                      data-testid="mcp-api-key-row"
                      className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3.5 py-3"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-semibold text-[var(--ink)]">
                              {item.name}
                            </span>
                            <span
                              className={`font-mono-metrics inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${
                                status === "active"
                                  ? "bg-[var(--ok-bg)] text-[var(--ok)]"
                                  : status === "expired"
                                    ? "bg-[var(--warn-bg)] text-[var(--warn)]"
                                    : "bg-[var(--surface-subtle)] text-[var(--muted)]"
                              }`}
                            >
                              {status}
                            </span>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <code className="font-mono-metrics rounded bg-[var(--bg)] px-1.5 py-0.5 text-[11px] text-[var(--ink)]">
                              {item.key_prefix}…
                            </code>
                            {item.scopes.map((scope) => (
                              <span
                                key={scope}
                                className={`font-mono-metrics inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] ${
                                  scope === "publish"
                                    ? "border-amber-300 bg-[var(--warn-bg)] text-[var(--warn)]"
                                    : "border-[var(--border)] bg-[var(--bg)] text-[var(--muted)]"
                                }`}
                              >
                                {scope}
                              </span>
                            ))}
                          </div>

                          <div className="font-mono-metrics tabular-nums flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-[var(--muted)]">
                            <span>Created {formatDateCompact(item.created_at)}</span>
                            <span>Last used {formatDateCompact(item.last_used_at)}</span>
                            <span>Expires {formatDateCompact(item.expires_at)}</span>
                          </div>
                        </div>

                        {status !== "revoked" ? (
                          <div className="flex shrink-0 items-center gap-1.5">
                            {isConfirming ? (
                              <>
                                <button
                                  type="button"
                                  disabled={isMutating}
                                  onClick={() => handleConfirmRevoke(item)}
                                  className="inline-flex items-center gap-1 rounded-md bg-[var(--danger)] px-2.5 py-1 text-xs font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--danger)]"
                                >
                                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                                  {isRevokingThis ? "Revoking…" : "Confirm revoke"}
                                </button>
                                <button
                                  type="button"
                                  disabled={isMutating}
                                  onClick={() => setConfirmRevokeId(null)}
                                  className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-xs font-medium text-[var(--muted)] hover:text-[var(--ink)]"
                                >
                                  Cancel
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                disabled={isMutating}
                                onClick={() => setConfirmRevokeId(item.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--danger)] transition-[background-color,border-color] hover:border-red-300 hover:bg-[var(--danger-bg)] disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--danger)]"
                              >
                                <Trash2 className="h-3 w-3" aria-hidden="true" />
                                Revoke
                              </button>
                            )}
                          </div>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
