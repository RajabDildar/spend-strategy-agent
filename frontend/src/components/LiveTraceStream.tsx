"use client";

import { useState } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  Database,
  Loader2,
  PlayCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
  Zap,
} from "lucide-react";
import type { StreamStatus, TimelineEntry } from "@/hooks/useAllocateStream";
import type {
  AllocateUsageSummary,
  TraceResponse,
  VerifierAuditModel,
} from "@/lib/api";

const BASE_PIPELINE_STAGES = [
  { id: "load_context", label: "load_context" },
  { id: "agent", label: "agent" },
  { id: "verify", label: "verify" },
  { id: "save_trace", label: "save_trace" },
] as const;

const HITL_PIPELINE_STAGES = [
  { id: "load_context", label: "load_context" },
  { id: "agent", label: "agent" },
  { id: "verify", label: "verify" },
  { id: "approval_gate", label: "approval_gate" },
  { id: "save_trace", label: "save_trace" },
] as const;

function RawJsonToggle({ payload }: { payload: unknown }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
      >
        {open ? (
          <ChevronDown className="h-3 w-3" />
        ) : (
          <ChevronRight className="h-3 w-3" />
        )}
        <span>{open ? "Hide Raw JSON" : "Raw JSON"}</span>
      </button>
      {open && (
        <pre className="mt-2 max-h-64 overflow-auto rounded-lg border border-slate-200 bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-100 dark:border-slate-800">
          {JSON.stringify(payload, null, 2)}
        </pre>
      )}
    </div>
  );
}

interface LiveTraceStreamProps {
  streamStatus: StreamStatus;
  timeline: TimelineEntry[];
  activeNode: string | null;
  usage: AllocateUsageSummary | null;
  verifierResult: VerifierAuditModel | null;
  fallbackUsed: boolean;
  retriesUsed: number;
  errorMessage: string | null;
  savedTrace: TraceResponse | null;
  onOpenApprovalModal?: () => void;
}

export function LiveTraceStream({
  streamStatus,
  timeline,
  activeNode,
  usage,
  verifierResult,
  fallbackUsed,
  retriesUsed,
  errorMessage,
  savedTrace,
  onOpenApprovalModal,
}: LiveTraceStreamProps) {
  const showingSavedTrace = streamStatus === "idle" && timeline.length === 0 && savedTrace !== null;
  const hasHitlEvents =
    streamStatus === "approval_required" ||
    activeNode === "approval_gate" ||
    timeline.some(
      (entry) =>
        entry.kind === "approval_required" ||
        (entry.kind === "node_completed" && entry.payload.node === "approval_gate"),
    );
  const pipelineStages = hasHitlEvents ? HITL_PIPELINE_STAGES : BASE_PIPELINE_STAGES;

  const completedNodes = new Set<string>();
  for (const entry of timeline) {
    if (entry.kind === "node_completed") {
      completedNodes.add(entry.payload.node);
    }
  }
  if (showingSavedTrace) {
    for (const s of BASE_PIPELINE_STAGES) {
      completedNodes.add(s.id);
    }
  }

  const effectiveRetries = showingSavedTrace ? savedTrace.retries_used : retriesUsed;
  const effectiveVerifier = showingSavedTrace
    ? savedTrace.verifier_result ?? null
    : verifierResult;

  // Build retry diff if verify failed on an earlier attempt and later succeeded
  const verifierEntries = timeline.filter(
    (entry): entry is Extract<TimelineEntry, { kind: "verifier_result" }> =>
      entry.kind === "verifier_result",
  );
  const firstFailedErrors =
    verifierEntries.find((e) => !e.payload.passed)?.payload.errors ?? [];
  const lastPassed =
    verifierEntries.length > 1 && verifierEntries[verifierEntries.length - 1].payload.passed;

  return (
    <section
      aria-label="LangGraph execution timeline"
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-indigo-500" />
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Live LangGraph Execution Timeline
          </h2>
          {streamStatus === "streaming" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-950/70 dark:text-indigo-300">
              <Loader2 className="h-3 w-3 animate-spin" />
              Streaming SSE
            </span>
          )}
          {streamStatus === "approval_required" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/70 dark:text-amber-200">
              <ShieldAlert className="h-3 w-3" />
              Awaiting Approval
            </span>
          )}
          {streamStatus === "completed" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300">
              <CheckCircle2 className="h-3 w-3" />
              Run Completed
            </span>
          )}
          {streamStatus === "cancelled" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-300 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
              Cancelled
            </span>
          )}
          {showingSavedTrace && (
            <span className="inline-flex items-center gap-1 rounded-full border border-sky-300 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800 dark:border-sky-500/40 dark:bg-sky-950/60 dark:text-sky-300">
              Saved Trace ({savedTrace.as_of})
            </span>
          )}
        </div>

        {(usage || showingSavedTrace) && (
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
            <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-mono dark:border-slate-700 dark:bg-slate-950">
              <Cpu className="h-3 w-3 text-slate-400" />
              {showingSavedTrace
                ? `${savedTrace.token_usage.total_tokens.toLocaleString()} tokens ($${savedTrace.token_usage.estimated_cost_usd.toFixed(4)})`
                : `${usage?.total_tokens.toLocaleString() ?? 0} tokens ($${(usage?.estimated_cost_usd ?? 0).toFixed(4)})`}
            </span>
            {fallbackUsed && (
              <span className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 font-medium text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-200">
                Deterministic Fallback
              </span>
            )}
          </div>
        )}
      </div>

      {/* Stage Stepper */}
      <div
        className={`mt-4 grid grid-cols-2 gap-2 ${
          pipelineStages.length === 5 ? "sm:grid-cols-5" : "sm:grid-cols-4"
        }`}
      >
        {pipelineStages.map((stage) => {
          const isPausedAtGate =
            streamStatus === "approval_required" && stage.id === "approval_gate";
          const isActive =
            (streamStatus === "streaming" && activeNode === stage.id) || isPausedAtGate;
          const isDone = !isPausedAtGate && completedNodes.has(stage.id);
          return (
            <div
              key={stage.id}
              className={`flex items-center justify-between rounded-xl border px-3 py-2 text-xs font-medium transition ${
                isPausedAtGate
                  ? "border-amber-500 bg-amber-50 text-amber-900 shadow-xs dark:border-amber-400 dark:bg-amber-950/60 dark:text-amber-200"
                  : isActive
                    ? "border-indigo-500 bg-indigo-50 text-indigo-900 shadow-xs dark:border-indigo-400 dark:bg-indigo-950/70 dark:text-indigo-200"
                    : isDone
                      ? "border-emerald-300/80 bg-emerald-50/80 text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-200"
                      : "border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400"
              }`}
            >
              <span className="font-mono">{stage.label}</span>
              {isPausedAtGate ? (
                <ShieldAlert className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
              ) : isActive ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600 dark:text-indigo-400" />
              ) : isDone ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <span className="h-2 w-2 rounded-full bg-slate-300 dark:bg-slate-700" />
              )}
            </div>
          );
        })}
      </div>

      {/* Retry Resolution Diff */}
      {lastPassed && firstFailedErrors.length > 0 && (
        <div className="mt-3 rounded-xl border border-amber-300/80 bg-amber-50/70 p-3 text-xs dark:border-amber-500/40 dark:bg-amber-950/40">
          <div className="flex items-center gap-1.5 font-semibold text-amber-900 dark:text-amber-200">
            <RefreshCw className="h-3.5 w-3.5" />
            <span>
              Verifier Self-Repair Succeeded ({effectiveRetries} retr
              {effectiveRetries === 1 ? "y" : "ies"})
            </span>
          </div>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[11px] text-amber-800 dark:text-amber-300">
            {firstFailedErrors.map((err, idx) => (
              <li key={idx}>
                <span className="line-through opacity-75">{err}</span>{" "}
                <span className="font-semibold text-emerald-700 dark:text-emerald-300">
                  → resolved on retry
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Error Message */}
      {errorMessage && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2.5 rounded-xl border border-rose-300 bg-rose-50 p-3.5 text-xs text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/50 dark:text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
          <div>
            <p className="font-semibold">Execution Error</p>
            <p className="mt-0.5 font-mono text-[11px]">{errorMessage}</p>
          </div>
        </div>
      )}

      {/* Idle Empty State */}
      {streamStatus === "idle" && timeline.length === 0 && !showingSavedTrace && (
        <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-4 py-8 text-center text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-400">
          Click <strong className="text-slate-700 dark:text-slate-200">Run Spend Agent</strong>{" "}
          above to open a direct <code className="font-mono">POST /api/v1/allocate/stream</code>{" "}
          SSE stream and watch nodes, tools, and verifier checks in real time.
        </div>
      )}

      {/* Live SSE Event Feed */}
      {timeline.length > 0 && (
        <ol className="mt-4 space-y-2.5">
          {timeline.map((entry) => {
            if (entry.kind === "run_started") {
              return (
                <li
                  key={entry.id}
                  className="rounded-xl border border-indigo-200 bg-indigo-50/60 p-3 text-xs dark:border-indigo-500/30 dark:bg-indigo-950/30"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-indigo-900 dark:text-indigo-200">
                      <PlayCircle className="h-3.5 w-3.5 text-indigo-500" />
                      run_started · <code className="font-mono">{entry.payload.run_id}</code>
                    </span>
                    <span className="font-mono text-[11px] text-indigo-700 dark:text-indigo-300">
                      as_of={entry.payload.as_of} · budget=${entry.payload.budget_usd}
                    </span>
                  </div>
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "node_completed") {
              const message =
                typeof entry.payload.summary?.message === "string"
                  ? entry.payload.summary.message
                  : `Completed ${entry.payload.node}`;
              return (
                <li
                  key={entry.id}
                  className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                      <Database className="h-3.5 w-3.5 text-emerald-500" />
                      node_completed:{" "}
                      <code className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                        {entry.payload.node}
                      </code>
                    </span>
                    <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                      {entry.payload.duration_ms.toFixed(1)} ms
                    </span>
                  </div>
                  <p className="mt-1.5 text-slate-700 dark:text-slate-300">{message}</p>
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "tool_called") {
              return (
                <li
                  key={entry.id}
                  className="ml-4 rounded-xl border border-cyan-200/90 bg-cyan-50/60 p-3 text-xs dark:border-cyan-500/30 dark:bg-cyan-950/30"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-cyan-950 dark:text-cyan-200">
                      <Wrench className="h-3.5 w-3.5 text-cyan-600 dark:text-cyan-400" />
                      tool_called:{" "}
                      <code className="font-mono">{entry.payload.tool_name}</code>
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                        entry.payload.cache_hit
                          ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300"
                      }`}
                    >
                      <Zap className="h-2.5 w-2.5" />
                      {entry.payload.cache_hit ? "cache_hit" : "live_call"}
                    </span>
                  </div>
                  {entry.payload.result_preview && (
                    <p className="mt-1.5 text-slate-700 dark:text-slate-300">
                      {entry.payload.result_preview}
                    </p>
                  )}
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "verifier_result") {
              const passed = entry.payload.passed;
              return (
                <li
                  key={entry.id}
                  className={`rounded-xl border p-3 text-xs ${
                    passed
                      ? "border-emerald-300/80 bg-emerald-50/70 dark:border-emerald-500/40 dark:bg-emerald-950/30"
                      : "border-rose-300/80 bg-rose-50/70 dark:border-rose-500/40 dark:bg-rose-950/30"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      {passed ? (
                        <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                      ) : (
                        <ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" />
                      )}
                      <span>
                        verifier_result: {passed ? "PASSED" : "FAILED"} (attempt{" "}
                        {entry.payload.retry_count + 1})
                      </span>
                    </span>
                    <div className="flex flex-wrap gap-1">
                      {Object.entries(entry.payload.checks).map(([chk, ok]) => (
                        <span
                          key={chk}
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                            ok
                              ? "bg-emerald-200/70 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-200"
                              : "bg-rose-200/70 text-rose-900 dark:bg-rose-900/60 dark:text-rose-200"
                          }`}
                        >
                          {ok ? "✓" : "✕"} {chk}
                        </span>
                      ))}
                    </div>
                  </div>
                  {entry.payload.errors.length > 0 && (
                    <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11px] text-rose-800 dark:text-rose-200">
                      {entry.payload.errors.map((err, idx) => (
                        <li key={idx}>{err}</li>
                      ))}
                    </ul>
                  )}
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "approval_required") {
              return (
                <li
                  key={entry.id}
                  className="rounded-xl border border-amber-300 bg-amber-50/80 p-3 text-xs dark:border-amber-500/40 dark:bg-amber-950/40"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-amber-900 dark:text-amber-200">
                      <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                      approval_required ·{" "}
                      <code className="font-mono">{entry.payload.thread_id}</code>
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-amber-800 dark:text-amber-300">
                        allocated=${entry.payload.total_allocated_usd}
                        {entry.payload.require_approval_above_usd !== null &&
                        entry.payload.require_approval_above_usd !== undefined
                          ? ` > $${entry.payload.require_approval_above_usd}`
                          : ""}
                      </span>
                      {streamStatus === "approval_required" && onOpenApprovalModal && (
                        <button
                          type="button"
                          onClick={onOpenApprovalModal}
                          className="rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-amber-700"
                        >
                          Review &amp; Decide
                        </button>
                      )}
                    </div>
                  </div>
                  {entry.payload.trigger_reasons.length > 0 && (
                    <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[11px] text-amber-900 dark:text-amber-200">
                      {entry.payload.trigger_reasons.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  )}
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "run_completed") {
              return (
                <li
                  key={entry.id}
                  className="rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-xs dark:border-emerald-500/40 dark:bg-emerald-950/40"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-900 dark:text-emerald-200">
                      <Sparkles className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                      run_completed · model={entry.payload.usage.model ?? "n/a"}
                    </span>
                    <span className="font-mono text-[11px] text-emerald-800 dark:text-emerald-300">
                      {entry.payload.plan.allocations_json?.length ?? 0} allocation(s) · $
                      {entry.payload.plan.unallocated_budget_usd} unallocated
                    </span>
                  </div>
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            return (
              <li
                key={entry.id}
                className="rounded-xl border border-rose-300 bg-rose-50 p-3 text-xs dark:border-rose-500/40 dark:bg-rose-950/50"
              >
                <div className="font-semibold text-rose-900 dark:text-rose-200">
                  run_error: {entry.payload.error_code} — {entry.payload.message}
                </div>
                <RawJsonToggle payload={entry.payload} />
              </li>
            );
          })}
        </ol>
      )}

      {/* Pre-existing Saved Trace Audit Summary */}
      {showingSavedTrace && (
        <div className="mt-4 space-y-3">
          {effectiveVerifier && (
            <div
              className={`rounded-xl border p-3 text-xs ${
                effectiveVerifier.passed
                  ? "border-emerald-300/80 bg-emerald-50/70 dark:border-emerald-500/40 dark:bg-emerald-950/30"
                  : "border-rose-300/80 bg-rose-50/70 dark:border-rose-500/40 dark:bg-rose-950/30"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold">
                  {effectiveVerifier.passed ? (
                    <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                  ) : (
                    <ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" />
                  )}
                  Saved Verifier Audit ({effectiveVerifier.passed ? "PASSED" : "FAILED"}, retries:{" "}
                  {savedTrace.retries_used})
                </span>
                <span className="font-mono text-[11px] opacity-80">
                  saved {savedTrace.saved_at}
                </span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {Object.entries(effectiveVerifier.checks ?? {}).map(([chk, ok]) => (
                  <span
                    key={chk}
                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                      ok
                        ? "bg-emerald-200/70 text-emerald-900 dark:bg-emerald-900/60 dark:text-emerald-200"
                        : "bg-rose-200/70 text-rose-900 dark:bg-rose-900/60 dark:text-rose-200"
                    }`}
                  >
                    {ok ? "✓" : "✕"} {chk}
                  </span>
                ))}
              </div>
              <RawJsonToggle payload={savedTrace} />
            </div>
          )}

          {(savedTrace.tool_calls ?? []).length > 0 && (
            <div className="space-y-2">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Recorded Tool Calls ({savedTrace.tool_calls?.length ?? 0})
              </p>
              {(savedTrace.tool_calls ?? []).map((tc, idx) => {
                const toolName = String(tc.tool ?? "tool");
                const isCacheHit = Boolean(tc.cache_hit);
                return (
                  <div
                    key={idx}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-slate-800 dark:text-slate-200">
                        <Wrench className="h-3.5 w-3.5 text-cyan-500" />
                        {toolName}({JSON.stringify(tc.args ?? {})})
                      </span>
                      {"cache_hit" in tc && (
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            isCacheHit
                              ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300"
                              : "border-indigo-300 bg-indigo-50 text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300"
                          }`}
                        >
                          {isCacheHit ? "cache_hit" : "live_call"}
                        </span>
                      )}
                    </div>
                    <RawJsonToggle payload={tc} />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
