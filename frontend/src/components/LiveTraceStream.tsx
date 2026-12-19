"use client";

import { useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  Check,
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
  X,
  Zap,
} from "lucide-react";
import type { StreamStatus, TimelineEntry } from "@/hooks/useAllocateStream";
import type {
  AllocateUsageSummary,
  TraceResponse,
  VerifierAuditModel,
} from "@/lib/api";
import { formatUsd } from "@/lib/formatters";

const BASE_PIPELINE_STAGES = [
  { id: "load_context", title: "1. Load Evidence", code: "load_context" },
  { id: "agent", title: "2. Analyze & Tools", code: "agent" },
  { id: "verify", title: "3. Verify Rules", code: "verify" },
  { id: "save_trace", title: "4. Save Plan", code: "save_trace" },
] as const;

const HITL_PIPELINE_STAGES = [
  { id: "load_context", title: "1. Load Evidence", code: "load_context" },
  { id: "agent", title: "2. Analyze & Tools", code: "agent" },
  { id: "verify", title: "3. Verify Rules", code: "verify" },
  { id: "approval_gate", title: "4. Human Approval", code: "approval_gate" },
  { id: "save_trace", title: "5. Save Plan", code: "save_trace" },
] as const;

function RawJsonToggle({ payload }: { payload: unknown }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 rounded border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]"
      >
        {open ? (
          <ChevronDown className="h-3 w-3" />
        ) : (
          <ChevronRight className="h-3 w-3" />
        )}
        <span>{open ? "Hide payload" : "Inspect payload"}</span>
      </button>
      {open && (
        <pre className="mt-2 max-h-64 overflow-auto rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-3 font-mono text-[11px] leading-relaxed text-[var(--ink-primary)]">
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
  onOpenPlanTab?: () => void;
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
  onOpenPlanTab,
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
      aria-label="Agent execution log"
      className="space-y-5 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5"
    >
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <Activity className="h-4 w-4 text-[var(--accent-primary)]" />
          <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
            Agent Execution &amp; Verification Log
          </h2>
          {streamStatus === "streaming" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
              <Loader2 className="h-3 w-3 animate-spin" />
              Running live
            </span>
          )}
          {streamStatus === "approval_required" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-warn-fg)]">
              <ShieldAlert className="h-3 w-3" />
              Awaiting Approval
            </span>
          )}
          {streamStatus === "completed" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-pass-fg)]">
              <CheckCircle2 className="h-3 w-3" />
              Completed
            </span>
          )}
          {streamStatus === "cancelled" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
              Cancelled
            </span>
          )}
          {showingSavedTrace && (
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
              Saved Trace ({savedTrace.as_of})
            </span>
          )}
        </div>

        {(usage || showingSavedTrace) && (
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1 font-mono tabular-nums">
              <Cpu className="h-3 w-3 text-[var(--ink-muted)]" />
              {showingSavedTrace
                ? `${savedTrace.token_usage.total_tokens.toLocaleString()} tokens (${formatUsd(savedTrace.token_usage.estimated_cost_usd, { precision: "cost" })})`
                : `${usage?.total_tokens.toLocaleString() ?? 0} tokens (${formatUsd(usage?.estimated_cost_usd ?? 0, { precision: "cost" })})`}
            </span>
            {fallbackUsed && (
              <span className="rounded-md border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2 py-1 font-medium text-[var(--state-warn-fg)]">
                Deterministic Fallback
              </span>
            )}
          </div>
        )}
      </div>

      {/* Stage Stepper */}
      <div
        className={`grid grid-cols-2 gap-2 ${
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
              className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2.5 text-xs transition-colors ${
                isPausedAtGate
                  ? "border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] text-[var(--state-warn-fg)]"
                  : isActive
                    ? "border-[var(--accent-primary)] bg-[var(--accent-tint)] text-[var(--accent-primary)]"
                    : isDone
                      ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                      : "border-[var(--border-hairline)] bg-[var(--bg-subtle)]/60 text-[var(--ink-muted)]"
              }`}
            >
              <div>
                <div className="font-medium leading-tight">{stage.title}</div>
                <div className="mt-0.5 font-mono text-[10px] opacity-75">{stage.code}</div>
              </div>
              {isPausedAtGate ? (
                <ShieldAlert className="h-4 w-4 shrink-0" />
              ) : isActive ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
              ) : isDone ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--border-strong)]" />
              )}
            </div>
          );
        })}
      </div>

      {/* Retry Resolution Diff */}
      {lastPassed && firstFailedErrors.length > 0 && (
        <div className="rounded-lg border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-3.5 text-xs text-[var(--state-warn-fg)]">
          <div className="flex items-center gap-1.5 font-semibold">
            <RefreshCw className="h-3.5 w-3.5" />
            <span>
              Verifier Auto-Repair Succeeded ({effectiveRetries} retr
              {effectiveRetries === 1 ? "y" : "ies"})
            </span>
          </div>
          <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[11px]">
            {firstFailedErrors.map((err, idx) => (
              <li key={idx}>
                <span className="line-through opacity-75">{err}</span>{" "}
                <span className="font-semibold text-[var(--state-pass-fg)]">
                  — resolved on retry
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
          className="flex items-start gap-2.5 rounded-lg border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-3.5 text-xs text-[var(--state-fail-fg)]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Run Failed</p>
            <p className="mt-0.5 font-mono text-[11px]">{errorMessage}</p>
          </div>
        </div>
      )}

      {/* Idle Empty State */}
      {streamStatus === "idle" && timeline.length === 0 && !showingSavedTrace && (
        <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-subtle)]/40 px-4 py-8 text-center text-xs text-[var(--ink-secondary)]">
          Click <strong className="text-[var(--ink-primary)]">Run Spend Agent</strong> above to
          stream every reasoning step, tool check, and guardrail verification live.
        </div>
      )}

      {/* Live SSE Event Feed (vertical hairline rail) */}
      {timeline.length > 0 && (
        <ol className="space-y-3 border-l-2 border-[var(--border-hairline)] pl-4">
          {timeline.map((entry) => {
            if (entry.kind === "run_started") {
              return (
                <li key={entry.id} className="text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-primary)]">
                      <PlayCircle className="h-3.5 w-3.5" />
                      Started Run · <code className="font-mono">{entry.payload.run_id}</code>
                    </span>
                    <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                      as_of={entry.payload.as_of} · budget={formatUsd(entry.payload.budget_usd)}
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
                  className="border-t border-[var(--border-hairline)] pt-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
                      <Database className="h-3.5 w-3.5 text-[var(--state-pass-fg)]" />
                      Stage finished:
                      <code className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[11px]">
                        {entry.payload.node}
                      </code>
                    </span>
                    <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                      {entry.payload.duration_ms.toFixed(1)} ms
                    </span>
                  </div>
                  <p className="mt-1 text-[var(--ink-secondary)]">{message}</p>
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            if (entry.kind === "tool_called") {
              return (
                <li
                  key={entry.id}
                  className="ml-3 rounded-lg border border-[var(--state-info-border)] bg-[var(--state-info-bg)]/60 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--state-info-fg)]">
                      <Wrench className="h-3.5 w-3.5" />
                      Tool check: <code className="font-mono">{entry.payload.tool_name}</code>
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        entry.payload.cache_hit
                          ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                          : "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--accent-primary)]"
                      }`}
                    >
                      <Zap className="h-2.5 w-2.5" />
                      {entry.payload.cache_hit ? "Cached" : "Live check"}
                    </span>
                  </div>
                  {entry.payload.result_preview && (
                    <p className="mt-1 text-[var(--ink-secondary)]">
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
                  className={`rounded-lg border p-3 text-xs ${
                    passed
                      ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)]/70"
                      : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)]/70"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span
                      className={`inline-flex items-center gap-1.5 font-semibold ${
                        passed ? "text-[var(--state-pass-fg)]" : "text-[var(--state-fail-fg)]"
                      }`}
                    >
                      {passed ? (
                        <ShieldCheck className="h-4 w-4" />
                      ) : (
                        <ShieldAlert className="h-4 w-4" />
                      )}
                      <span>
                        Verifier {passed ? "Passed" : "Failed"} (attempt{" "}
                        {entry.payload.retry_count + 1})
                      </span>
                    </span>
                    <div className="flex flex-wrap gap-1">
                      {Object.entries(entry.payload.checks).map(([chk, ok]) => (
                        <span
                          key={chk}
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                            ok
                              ? "bg-white/80 text-[var(--state-pass-fg)]"
                              : "bg-white/80 text-[var(--state-fail-fg)]"
                          }`}
                        >
                          {ok ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                          {chk}
                        </span>
                      ))}
                    </div>
                  </div>
                  {entry.payload.errors.length > 0 && (
                    <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11px] text-[var(--state-fail-fg)]">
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
                  className="rounded-lg border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-3 text-xs text-[var(--state-warn-fg)]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <ShieldAlert className="h-4 w-4" />
                      Approval Gate Paused ·{" "}
                      <code className="font-mono">{entry.payload.thread_id}</code>
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] tabular-nums">
                        {formatUsd(entry.payload.total_allocated_usd)}
                        {entry.payload.require_approval_above_usd !== null &&
                        entry.payload.require_approval_above_usd !== undefined
                          ? ` > ${formatUsd(entry.payload.require_approval_above_usd)}`
                          : ""}
                      </span>
                      {streamStatus === "approval_required" && onOpenApprovalModal && (
                        <button
                          type="button"
                          onClick={onOpenApprovalModal}
                          className="rounded-md bg-[var(--state-warn-fg)] px-2.5 py-1 text-[11px] font-semibold text-white transition-opacity hover:opacity-90"
                        >
                          Review &amp; Decide
                        </button>
                      )}
                    </div>
                  </div>
                  {entry.payload.trigger_reasons.length > 0 && (
                    <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[11px]">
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
                  className="rounded-lg border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] p-3.5 text-xs text-[var(--state-pass-fg)]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <Sparkles className="h-3.5 w-3.5" />
                      Plan Verified &amp; Saved ({entry.payload.usage.model ?? "deterministic"})
                    </span>
                    <div className="flex items-center gap-2.5">
                      <span className="font-mono text-[11px] tabular-nums">
                        {entry.payload.plan.allocations_json?.length ?? 0} allocation(s) ·{" "}
                        {formatUsd(entry.payload.plan.unallocated_budget_usd)} reserve
                      </span>
                      {onOpenPlanTab && (
                        <button
                          type="button"
                          onClick={onOpenPlanTab}
                          className="inline-flex items-center gap-1 rounded-md bg-[var(--state-pass-fg)] px-2.5 py-1 text-[11px] font-semibold text-white transition-opacity hover:opacity-90"
                        >
                          View Plan
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>
                  <RawJsonToggle payload={entry.payload} />
                </li>
              );
            }

            return (
              <li
                key={entry.id}
                className="rounded-lg border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-3 text-xs text-[var(--state-fail-fg)]"
              >
                <div className="font-semibold">
                  {entry.payload.error_code} — {entry.payload.message}
                </div>
                <RawJsonToggle payload={entry.payload} />
              </li>
            );
          })}
        </ol>
      )}

      {/* Pre-existing Saved Trace Audit Summary */}
      {showingSavedTrace && (
        <div className="space-y-4">
          {effectiveVerifier && (
            <div
              className={`rounded-lg border p-3.5 text-xs ${
                effectiveVerifier.passed
                  ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)]/70"
                  : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)]/70"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 font-semibold ${
                    effectiveVerifier.passed
                      ? "text-[var(--state-pass-fg)]"
                      : "text-[var(--state-fail-fg)]"
                  }`}
                >
                  {effectiveVerifier.passed ? (
                    <ShieldCheck className="h-4 w-4" />
                  ) : (
                    <ShieldAlert className="h-4 w-4" />
                  )}
                  Saved Verifier Audit ({effectiveVerifier.passed ? "PASSED" : "FAILED"}, retries:{" "}
                  {savedTrace.retries_used})
                </span>
                <span className="font-mono text-[11px] text-[var(--ink-secondary)]">
                  saved {savedTrace.saved_at}
                </span>
              </div>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {Object.entries(effectiveVerifier.checks ?? {}).map(([chk, ok]) => (
                  <span
                    key={chk}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] ${
                      ok
                        ? "bg-white text-[var(--state-pass-fg)]"
                        : "bg-white text-[var(--state-fail-fg)]"
                    }`}
                  >
                    {ok ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                    {chk}
                  </span>
                ))}
              </div>
              <RawJsonToggle payload={savedTrace} />
            </div>
          )}

          {(savedTrace.tool_calls ?? []).length > 0 && (
            <div className="space-y-2">
              <p className="text-[11px] font-semibold tracking-wide text-[var(--ink-muted)] uppercase">
                Recorded Tool Checks ({savedTrace.tool_calls?.length ?? 0})
              </p>
              <div className="divide-y divide-[var(--border-hairline)] rounded-lg border border-[var(--border-hairline)]">
                {(savedTrace.tool_calls ?? []).map((tc, idx) => {
                  const toolName = String(tc.tool ?? "tool");
                  const isCacheHit = Boolean(tc.cache_hit);
                  return (
                    <div key={idx} className="p-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-[var(--ink-primary)]">
                          <Wrench className="h-3.5 w-3.5 text-[var(--state-info-fg)]" />
                          {toolName}({JSON.stringify(tc.args ?? {})})
                        </span>
                        {"cache_hit" in tc && (
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                              isCacheHit
                                ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                                : "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--accent-primary)]"
                            }`}
                          >
                            {isCacheHit ? "Cached" : "Live check"}
                          </span>
                        )}
                      </div>
                      <RawJsonToggle payload={tc} />
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
