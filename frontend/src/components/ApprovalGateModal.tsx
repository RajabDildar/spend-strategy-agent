"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import { MeetsLimitPill, MetricStatusPill } from "@/components/GuardrailBadges";
import type { ResumeErrorInfo } from "@/hooks/useAllocateStream";
import type {
  CaseContextResponse,
  PlacementMetricModel,
  SSEApprovalRequiredPayload,
} from "@/lib/api";

function formatUsd(val: number): string {
  return `$${val.toLocaleString("en-US", {
    minimumFractionDigits: Number.isInteger(val) ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
}

const QUICK_FEEDBACK_CHIPS = [
  "Cap single-ad spend at $80 to limit rollout risk.",
  "Hold all spend unallocated until secondary metrics improve.",
  "Diversify budget across eligible placements within caps.",
];

interface ApprovalGateModalProps {
  approval: SSEApprovalRequiredPayload | null;
  open: boolean;
  context: CaseContextResponse;
  isResuming: boolean;
  resumeError: ResumeErrorInfo | null;
  onApprove: (threadId: string, feedback?: string) => void;
  onReject: (threadId: string, feedback: string) => void;
  onRerunCase: () => void;
  onClose: () => void;
}

export function ApprovalGateModal({
  approval,
  open,
  context,
  isResuming,
  resumeError,
  onApprove,
  onReject,
  onRerunCase,
  onClose,
}: ApprovalGateModalProps) {
  const [feedback, setFeedback] = useState("");
  const [feedbackWarning, setFeedbackWarning] = useState<string | null>(null);

  useEffect(() => {
    if (approval?.thread_id) {
      setFeedback("");
      setFeedbackWarning(null);
    }
  }, [approval?.thread_id, approval?.run_id]);

  useEffect(() => {
    if (!open || isResuming) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, isResuming, onClose]);

  const metricsByPlacement = useMemo(() => {
    const map = new Map<string, PlacementMetricModel>();
    for (const pm of context.eligible_metrics ?? []) {
      map.set(`${pm.ad_variant_id}::${pm.scope.scope_id}`, pm);
    }
    return map;
  }, [context.eligible_metrics]);

  if (!open || !approval) {
    return null;
  }

  const allocations = approval.plan.allocations_json ?? [];
  const verifier = approval.verifier_result;
  const thresholdLabel =
    approval.require_approval_above_usd !== null &&
    approval.require_approval_above_usd !== undefined
      ? formatUsd(approval.require_approval_above_usd)
      : "Enabled";

  const handleRejectClick = () => {
    const trimmed = feedback.trim();
    if (!trimmed) {
      setFeedbackWarning("Please provide revision feedback so the agent knows how to adjust the plan.");
      return;
    }
    setFeedbackWarning(null);
    onReject(approval.thread_id, trimmed);
  };

  const handleApproveClick = () => {
    setFeedbackWarning(null);
    onApprove(approval.thread_id, feedback.trim() || undefined);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs"
      role="presentation"
      onClick={() => {
        if (!isResuming) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="hitl-modal-title"
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 bg-amber-50/70 px-6 py-4 dark:border-slate-800 dark:bg-amber-950/30">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-600 dark:bg-amber-500/20 dark:text-amber-400">
              <ShieldAlert className="h-5 w-5" />
            </span>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  id="hitl-modal-title"
                  className="text-base font-semibold text-slate-900 dark:text-white"
                >
                  Human Approval Required
                </h2>
                <span className="rounded-md bg-slate-900 px-2 py-0.5 font-mono text-[11px] font-semibold text-white dark:bg-slate-800">
                  {approval.case_id}
                </span>
                <span className="rounded-md border border-slate-300 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300">
                  {approval.thread_id}
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
                LangGraph paused at <code className="font-mono">approval_gate_node</code> before
                saving the trace (<code className="font-mono">as_of={approval.as_of}</code>).
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            disabled={isResuming}
            aria-label="Minimize approval modal"
            className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-200/70 hover:text-slate-800 disabled:opacity-40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5 text-xs">
          {/* Trigger Reasons */}
          {approval.trigger_reasons.length > 0 && (
            <div className="rounded-xl border border-amber-300/80 bg-amber-50 p-3.5 text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200">
              <p className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                Gate Triggered
              </p>
              <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
                {approval.trigger_reasons.map((reason, idx) => (
                  <li key={idx}>{reason}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Render Ephemeral Disk Session Expired Recovery Banner */}
          {resumeError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-300 bg-rose-50 p-4 text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/50 dark:text-rose-200"
            >
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-2.5">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
                  <div>
                    <p className="font-semibold">
                      {resumeError.isSessionExpired
                        ? "Session Expired (404 / SESSION_EXPIRED)"
                        : "Unable to Resume Approval Session"}
                    </p>
                    <p className="mt-0.5 opacity-90">{resumeError.message}</p>
                  </div>
                </div>
                {resumeError.isSessionExpired && (
                  <button
                    type="button"
                    onClick={onRerunCase}
                    disabled={isResuming}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-rose-700 disabled:opacity-50"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Re-run Case
                  </button>
                )}
              </div>
            </div>
          )}

          {/* KPI Strip */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
              <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Proposed Spend
              </span>
              <span className="mt-1 block font-mono text-sm font-semibold text-slate-900 dark:text-white">
                {formatUsd(approval.total_allocated_usd)}
              </span>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
              <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Unallocated Reserve
              </span>
              <span className="mt-1 block font-mono text-sm font-semibold text-slate-900 dark:text-white">
                {formatUsd(approval.plan.unallocated_budget_usd)}
              </span>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
              <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Approval Threshold
              </span>
              <span className="mt-1 block font-mono text-sm font-semibold text-amber-600 dark:text-amber-400">
                {thresholdLabel}
              </span>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
              <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Verifier Audit
              </span>
              <span
                className={`mt-1 inline-flex items-center gap-1 font-mono text-sm font-semibold ${
                  verifier?.passed
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-rose-600 dark:text-rose-400"
                }`}
              >
                {verifier?.passed ? (
                  <ShieldCheck className="h-4 w-4" />
                ) : (
                  <ShieldAlert className="h-4 w-4" />
                )}
                {verifier?.passed ? "PASSED" : "FAILED"}
              </span>
            </div>
          </div>

          {/* Proposed Allocations & Guardrails */}
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Proposed Rollout Allocations ({allocations.length})
            </h3>
            {allocations.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
                No rollout spend allocated; full {formatUsd(approval.plan.unallocated_budget_usd)}{" "}
                held in reserve.
              </div>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                <table className="min-w-full divide-y divide-slate-200 text-left dark:divide-slate-800">
                  <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:bg-slate-950 dark:text-slate-400">
                    <tr>
                      <th className="px-3 py-2">Ad / Scope</th>
                      <th className="px-3 py-2">Proposed Spend</th>
                      <th className="px-3 py-2">Effective Cap</th>
                      <th className="px-3 py-2">Secondary Guardrail</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {allocations.map((item, idx) => {
                      const pm = metricsByPlacement.get(
                        `${item.ad_variant_id}::${item.scope.scope_id}`,
                      );
                      return (
                        <tr key={`${item.ad_variant_id}-${item.scope.scope_id}-${idx}`}>
                          <td className="px-3 py-2.5">
                            <span className="font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                              {item.ad_variant_id}
                            </span>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              {item.scope.scope_id}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 font-mono font-semibold text-slate-900 dark:text-white">
                            {formatUsd(item.allocation_usd)}
                          </td>
                          <td className="px-3 py-2.5 font-mono text-slate-600 dark:text-slate-300">
                            {pm ? formatUsd(pm.effective_max_spend_usd) : "—"}
                          </td>
                          <td className="px-3 py-2.5">
                            {pm ? (
                              <div className="flex flex-wrap items-center gap-1.5">
                                <MetricStatusPill
                                  status={pm.secondary.status}
                                  meetsLimit={pm.secondary.meets_limit}
                                />
                                <MeetsLimitPill
                                  meetsLimit={pm.secondary.meets_limit}
                                  operator={pm.secondary.operator}
                                  limit={pm.secondary.limit}
                                  unit={pm.secondary.unit}
                                />
                              </div>
                            ) : (
                              <span className="text-slate-500">No historical row</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Verifier Checks */}
          {verifier && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(verifier.checks ?? {}).map(([chk, ok]) => (
                  <span
                    key={chk}
                    className={`rounded-md px-2 py-0.5 font-mono text-[10px] font-medium ${
                      ok
                        ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-200"
                        : "bg-rose-100 text-rose-900 dark:bg-rose-900/50 dark:text-rose-200"
                    }`}
                  >
                    {ok ? "✓" : "✕"} {chk}
                  </span>
                ))}
              </div>
              {verifier.warnings && verifier.warnings.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-[11px] text-amber-800 dark:text-amber-300">
                  {verifier.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* Rationale */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Agent Rationale
            </p>
            <p className="mt-1 leading-relaxed text-slate-700 dark:text-slate-200">
              {approval.plan.rationale}
            </p>
          </div>

          {/* Reviewer Feedback Input */}
          <div className="space-y-2">
            <label
              htmlFor="hitl-feedback-input"
              className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
            >
              Reviewer Feedback (optional on Approve, required on Reject)
            </label>
            <textarea
              id="hitl-feedback-input"
              rows={3}
              value={feedback}
              disabled={isResuming}
              onChange={(e) => {
                setFeedback(e.target.value);
                if (feedbackWarning) setFeedbackWarning(null);
              }}
              placeholder="e.g., Cap single-ad spend at $80 or shift remaining budget to reserve..."
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
            <div className="flex flex-wrap gap-1.5">
              {QUICK_FEEDBACK_CHIPS.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  disabled={isResuming}
                  onClick={() => {
                    setFeedback(chip);
                    setFeedbackWarning(null);
                  }}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-600 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-300 dark:hover:border-indigo-500/50 dark:hover:bg-indigo-950/60 dark:hover:text-indigo-300"
                >
                  {chip}
                </button>
              ))}
            </div>
            {feedbackWarning && (
              <p className="text-[11px] font-medium text-rose-600 dark:text-rose-400">
                {feedbackWarning}
              </p>
            )}
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex flex-col-reverse gap-2.5 border-t border-slate-200 bg-slate-50/80 px-6 py-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800 dark:bg-slate-950/70">
          <button
            type="button"
            onClick={onClose}
            disabled={isResuming}
            className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            Inspect Workbench Behind
          </button>

          <div className="flex flex-wrap items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={handleRejectClick}
              disabled={isResuming}
              className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-4 py-2 text-xs font-semibold text-amber-900 transition hover:bg-amber-100 disabled:opacity-50 dark:border-amber-500/50 dark:bg-amber-950/60 dark:text-amber-200 dark:hover:bg-amber-900/60"
            >
              {isResuming ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <XCircle className="h-3.5 w-3.5" />
              )}
              Reject with Feedback
            </button>

            <button
              type="button"
              onClick={handleApproveClick}
              disabled={isResuming}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {isResuming ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              Approve &amp; Save Trace
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
