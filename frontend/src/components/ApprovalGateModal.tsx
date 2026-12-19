"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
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
import { formatUsd } from "@/lib/formatters";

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
      setFeedbackWarning(
        "Please add revision guidance so the agent knows how to adjust the spend plan.",
      );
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/35 p-4 backdrop-blur-[2px]"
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
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] shadow-xl"
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border-hairline)] bg-[var(--state-warn-bg)]/70 px-6 py-4">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[var(--state-warn-border)] bg-white text-[var(--state-warn-fg)]">
              <ShieldAlert className="h-5 w-5" />
            </span>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  id="hitl-modal-title"
                  className="text-base font-semibold text-[var(--ink-primary)]"
                >
                  Human Approval Required
                </h2>
                <span className="rounded bg-[var(--ink-primary)] px-2 py-0.5 font-mono text-[11px] font-semibold text-white">
                  {approval.case_id}
                </span>
                <span className="rounded border border-[var(--border-hairline)] bg-white px-2 py-0.5 font-mono text-[11px] text-[var(--ink-secondary)]">
                  {approval.thread_id}
                </span>
              </div>
              <p className="mt-1 text-xs text-[var(--ink-secondary)]">
                Execution paused prior to saving (<code className="font-mono">as_of={approval.as_of}</code>). Review the proposed spend and approve or send revision notes.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            disabled={isResuming}
            aria-label="Minimize approval modal"
            className="rounded-md p-1.5 text-[var(--ink-muted)] transition-colors hover:bg-white hover:text-[var(--ink-primary)] disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5 text-xs">
          {approval.trigger_reasons.length > 0 && (
            <div className="rounded-lg border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-3.5 text-[var(--state-warn-fg)]">
              <p className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-4 w-4" />
                Approval Triggered
              </p>
              <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
                {approval.trigger_reasons.map((reason, idx) => (
                  <li key={idx}>{reason}</li>
                ))}
              </ul>
            </div>
          )}

          {resumeError && (
            <div
              role="alert"
              className="rounded-lg border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-4 text-[var(--state-fail-fg)]"
            >
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-2.5">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    <p className="font-semibold">
                      {resumeError.isSessionExpired
                        ? "Approval Session Expired"
                        : "Unable to Resume Session"}
                    </p>
                    <p className="mt-0.5 opacity-90">{resumeError.message}</p>
                  </div>
                </div>
                {resumeError.isSessionExpired && (
                  <button
                    type="button"
                    onClick={onRerunCase}
                    disabled={isResuming}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[var(--state-fail-fg)] px-3.5 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    Re-run Case
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Summary Strip */}
          <div className="grid grid-cols-2 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-lg border border-[var(--border-hairline)] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
            <div className="p-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Proposed Spend</span>
              <span className="mt-1 block font-mono text-sm font-semibold tabular-nums text-[var(--ink-primary)]">
                {formatUsd(approval.total_allocated_usd)}
              </span>
            </div>
            <div className="p-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Reserve Held</span>
              <span className="mt-1 block font-mono text-sm font-semibold tabular-nums text-[var(--ink-primary)]">
                {formatUsd(approval.plan.unallocated_budget_usd)}
              </span>
            </div>
            <div className="p-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Gate Threshold</span>
              <span className="mt-1 block font-mono text-sm font-semibold tabular-nums text-[var(--state-warn-fg)]">
                {thresholdLabel}
              </span>
            </div>
            <div className="p-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Verifier Audit</span>
              <span
                className={`mt-1 inline-flex items-center gap-1 font-mono text-sm font-semibold ${
                  verifier?.passed
                    ? "text-[var(--state-pass-fg)]"
                    : "text-[var(--state-fail-fg)]"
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

          {/* Proposed Allocations */}
          <div>
            <h3 className="mb-2 text-xs font-semibold text-[var(--ink-primary)]">
              Proposed Rollout Allocations ({allocations.length})
            </h3>
            {allocations.length === 0 ? (
              <div className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 px-4 py-3 text-[var(--ink-secondary)]">
                No rollout spend allocated; full {formatUsd(approval.plan.unallocated_budget_usd)}{" "}
                held in reserve.
              </div>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-[var(--border-hairline)]">
                <table className="min-w-full divide-y divide-[var(--border-hairline)] text-left">
                  <thead className="bg-[var(--bg-subtle)]/60 text-[11px] font-medium text-[var(--ink-muted)]">
                    <tr>
                      <th className="px-3 py-2">Ad / Scope</th>
                      <th className="px-3 py-2">Proposed Spend</th>
                      <th className="px-3 py-2">Effective Cap</th>
                      <th className="px-3 py-2">Safety Guardrail</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-hairline)]">
                    {allocations.map((item, idx) => {
                      const pm = metricsByPlacement.get(
                        `${item.ad_variant_id}::${item.scope.scope_id}`,
                      );
                      return (
                        <tr key={`${item.ad_variant_id}-${item.scope.scope_id}-${idx}`}>
                          <td className="px-3 py-2.5">
                            <span className="font-mono font-semibold text-[var(--accent-primary)]">
                              {item.ad_variant_id}
                            </span>
                            <div className="text-[11px] text-[var(--ink-muted)]">
                              {item.scope.scope_id}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                            {formatUsd(item.allocation_usd)}
                          </td>
                          <td className="px-3 py-2.5 font-mono tabular-nums text-[var(--ink-secondary)]">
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
                              <span className="text-[var(--ink-muted)]">No historical row</span>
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

          {verifier && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(verifier.checks ?? {}).map(([chk, ok]) => (
                  <span
                    key={chk}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-medium ${
                      ok
                        ? "bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                        : "bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
                    }`}
                  >
                    {ok ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                    {chk}
                  </span>
                ))}
              </div>
              {verifier.warnings && verifier.warnings.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-5 text-[11px] text-[var(--state-warn-fg)]">
                  {verifier.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* Rationale */}
          <div className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-3.5">
            <p className="text-[11px] font-semibold text-[var(--ink-primary)]">
              Agent Rationale
            </p>
            <p className="mt-1 leading-relaxed text-[var(--ink-secondary)]">
              {approval.plan.rationale}
            </p>
          </div>

          {/* Reviewer Feedback Input */}
          <div className="space-y-2">
            <label
              htmlFor="hitl-feedback-input"
              className="block text-[11px] font-semibold text-[var(--ink-primary)]"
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
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] disabled:opacity-50"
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
                  className="rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1 text-[11px] text-[var(--ink-secondary)] transition-colors hover:border-[var(--accent-primary)] hover:bg-[var(--accent-tint)] hover:text-[var(--accent-primary)] disabled:opacity-50"
                >
                  {chip}
                </button>
              ))}
            </div>
            {feedbackWarning && (
              <p className="text-[11px] font-medium text-[var(--state-fail-fg)]">
                {feedbackWarning}
              </p>
            )}
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex flex-col-reverse gap-2.5 border-t border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 px-6 py-4 sm:flex-row sm:items-center sm:justify-between">
          <button
            type="button"
            onClick={onClose}
            disabled={isResuming}
            className="rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:opacity-50"
          >
            Inspect Case Behind
          </button>

          <div className="flex flex-wrap items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={handleRejectClick}
              disabled={isResuming}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-4 py-2 text-xs font-semibold text-[var(--state-warn-fg)] transition-opacity hover:opacity-90 disabled:opacity-50"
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
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--state-pass-fg)] px-4 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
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
