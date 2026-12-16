"use client";

import { Activity, AlertTriangle, CheckCircle2, Loader2, RefreshCw } from "lucide-react";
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
        className="inline-flex items-center gap-2 rounded-full border border-amber-300/70 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 shadow-xs dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-200"
      >
        <span className="relative flex h-2 w-2">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-500 opacity-75" />
          <span className="relative inline-flex h-2 w-2 rounded-full bg-amber-500" />
        </span>
        <span>Waking up backend service (free tier cold start, ~30–45s)…</span>
        <span className="tabular-nums opacity-75">{elapsedSeconds}s</span>
      </div>
    );
  }

  if (status === "healthy" && health) {
    const primaryModel = health.models.agent_models[0] ?? health.models.agent_provider;
    return (
      <div
        role="status"
        title={`Connected to ${apiUrl} (${health.models.agent_provider}: ${primaryModel})`}
        className="inline-flex flex-wrap items-center gap-2 rounded-full border border-emerald-300/70 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-950/50 dark:text-emerald-200"
      >
        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
        <span>Backend Healthy</span>
        <span className="text-emerald-700/80 dark:text-emerald-300/80">
          v{health.version} · {primaryModel}
        </span>
        {!health.dataset.available && (
          <span className="rounded-full bg-amber-200/80 px-2 py-0.5 text-[11px] font-semibold text-amber-900 dark:bg-amber-900/70 dark:text-amber-200">
            Dataset missing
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
        className="inline-flex items-center gap-2 rounded-full border border-rose-300/80 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-200"
      >
        <AlertTriangle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
        <span>Backend unreachable</span>
        <button
          type="button"
          onClick={refresh}
          className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2 py-0.5 text-[11px] font-semibold text-white transition hover:bg-rose-700"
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
      className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-300"
    >
      <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-500 dark:text-slate-400" />
      <Activity className="hidden h-3 w-3 sm:inline" />
      <span>Checking backend…</span>
    </div>
  );
}
