"use client";

import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import { useBackendHealth } from "@/hooks/useBackendHealth";
import { getApiBaseUrl } from "@/lib/api";

export function BackendStatusBanner() {
  const { status, health, elapsedSeconds, error, refresh } = useBackendHealth();
  const apiUrl = getApiBaseUrl();

  if (status === "waking") {
    return (
      <div
        role="status"
        aria-live="polite"
        title={`Connecting to ${apiUrl}`}
        className="inline-flex items-center gap-2 rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-3 py-1 text-xs font-medium text-[var(--state-warn-fg)]"
      >
        <span className="relative flex h-2 w-2">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-500 opacity-75" />
          <span className="relative inline-flex h-2 w-2 rounded-full bg-amber-600" />
        </span>
        <span>Waking backend service (~30–45s)…</span>
        <span className="font-mono tabular-nums opacity-80">{elapsedSeconds}s</span>
      </div>
    );
  }

  if (status === "healthy" && health) {
    const primaryModel = health.models.agent_models[0] ?? health.models.agent_provider;
    return (
      <div className="flex items-center gap-2">
        <div
          role="status"
          title={`Connected to ${apiUrl} (${health.models.agent_provider}: ${primaryModel})`}
          className="inline-flex items-center gap-2 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 py-1 text-xs text-[var(--ink-secondary)]"
        >
          <span
            aria-hidden="true"
            className="h-2 w-2 rounded-full bg-[var(--state-pass-fg)]"
          />
          <span className="font-medium text-[var(--ink-primary)]">API Ready</span>
          <span className="hidden font-mono text-[11px] text-[var(--ink-muted)] sm:inline">
            · {primaryModel}
          </span>
        </div>

        {!health.dataset.available && (
          <span className="rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2.5 py-1 text-[11px] font-medium text-[var(--state-warn-fg)]">
            Dataset not seeded
          </span>
        )}
      </div>
    );
  }

  if (status === "error") {
    return (
      <div
        role="status"
        title={error ?? `Unable to reach ${apiUrl}`}
        className="inline-flex items-center gap-2 rounded-full border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-3 py-1 text-xs font-medium text-[var(--state-fail-fg)]"
      >
        <AlertTriangle className="h-3.5 w-3.5" />
        <span>API Offline</span>
        <button
          type="button"
          onClick={refresh}
          className="inline-flex items-center gap-1 rounded-full bg-[var(--state-fail-fg)] px-2 py-0.5 text-[11px] font-medium text-white transition-opacity hover:opacity-90"
        >
          <RefreshCw className="h-3 w-3" />
          Retry
        </button>
      </div>
    );
  }

  return (
    <div
      role="status"
      title={`Pinging ${apiUrl}/api/v1/health`}
      className="inline-flex items-center gap-2 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1 text-xs text-[var(--ink-muted)]"
    >
      <Loader2 className="h-3.5 w-3.5 animate-spin" />
      <span>Connecting…</span>
    </div>
  );
}
