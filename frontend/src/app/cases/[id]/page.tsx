"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Info,
  Lock,
  ShieldAlert,
} from "lucide-react";
import { AllocationChart } from "@/components/AllocationChart";
import { ApprovalGateModal } from "@/components/ApprovalGateModal";
import { CreativeInspector } from "@/components/CreativeInspector";
import {
  formatMetricUnitSuffix,
  MeetsLimitPill,
  MetricStatusPill,
  StatusFlipBadge,
} from "@/components/GuardrailBadges";
import { LiveTraceStream } from "@/components/LiveTraceStream";
import { TimeTravelSlider } from "@/components/TimeTravelSlider";
import { useAllocateStream } from "@/hooks/useAllocateStream";
import {
  ApiError,
  fetchCaseContext,
  fetchTrace,
  type CaseContextResponse,
  type MetricStatus,
  type PlacementMetricModel,
  type TraceResponse,
} from "@/lib/api";
import {
  formatGuardrailRule,
  formatObjectiveLabel,
  formatUsd,
} from "@/lib/formatters";

interface PlacementStatusSnapshot {
  primary: MetricStatus;
  secondary: MetricStatus;
}

type WorkbenchTab = "guardrails" | "plan" | "trace" | "media";

function placementKey(pm: PlacementMetricModel): string {
  return `${pm.ad_variant_id}::${pm.scope.scope_id}`;
}

function collectPlacementSources(pm: PlacementMetricModel): string[] {
  const refs: string[] = [];
  if (pm.ad_limit_id) refs.push(pm.ad_limit_id);
  for (const id of pm.secondary_report_ids ?? []) refs.push(id);
  for (const id of pm.outcome_report_ids ?? []) refs.push(id);
  for (const id of pm.delivery_ids ?? []) refs.push(id);
  return [...new Set(refs)];
}

function snapshotStatuses(ctx: CaseContextResponse): Map<string, PlacementStatusSnapshot> {
  const map = new Map<string, PlacementStatusSnapshot>();
  for (const pm of [...(ctx.eligible_metrics ?? []), ...(ctx.ineligible_metrics ?? [])]) {
    map.set(placementKey(pm), {
      primary: pm.primary.status,
      secondary: pm.secondary.status,
    });
  }
  return map;
}

export default function CaseWorkbenchPage() {
  const params = useParams<{ id: string }>();
  const caseId = useMemo(() => decodeURIComponent(params.id ?? ""), [params.id]);

  const [context, setContext] = useState<CaseContextResponse | null>(null);
  const [discoveredContexts, setDiscoveredContexts] = useState<CaseContextResponse[]>([]);
  const [savedTrace, setSavedTrace] = useState<TraceResponse | null>(null);
  const [selectedAsOf, setSelectedAsOf] = useState<string>("");
  const [budgetOverrideInput, setBudgetOverrideInput] = useState<string>("");
  const [hitlEnabled, setHitlEnabled] = useState(false);
  const [approvalThresholdInput, setApprovalThresholdInput] = useState<string>("100");
  const [approvalModalOpen, setApprovalModalOpen] = useState(false);
  const [prevStatuses, setPrevStatuses] = useState<Map<string, PlacementStatusSnapshot>>(
    new Map(),
  );

  const [activeTab, setActiveTab] = useState<WorkbenchTab>("guardrails");
  const [initialLoading, setInitialLoading] = useState(true);
  const [contextLoading, setContextLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [briefOpen, setBriefOpen] = useState(false);
  const [showIneligible, setShowIneligible] = useState(false);

  const contextAbortRef = useRef<AbortController | null>(null);
  const latestContextRef = useRef<CaseContextResponse | null>(null);
  latestContextRef.current = context;

  const refreshSavedTrace = useCallback(async () => {
    if (!caseId) return;
    try {
      const latest = await fetchTrace(caseId);
      setSavedTrace(latest);
    } catch {
      // Non-fatal; SSE payload already holds final plan
    }
  }, [caseId]);

  const stream = useAllocateStream(() => {
    void refreshSavedTrace();
  });

  useEffect(() => {
    if (stream.pendingApproval) {
      setApprovalModalOpen(true);
    } else {
      setApprovalModalOpen(false);
    }
  }, [stream.pendingApproval]);

  useEffect(() => {
    if (!caseId) return;
    const controller = new AbortController();

    setInitialLoading(true);
    setLoadError(null);
    setPrevStatuses(new Map());
    setDiscoveredContexts([]);
    setActiveTab("guardrails");
    stream.reset();

    async function init() {
      try {
        const [ctxResp, traceResp] = await Promise.all([
          fetchCaseContext(caseId, undefined, controller.signal),
          fetchTrace(caseId, controller.signal),
        ]);
        if (controller.signal.aborted) return;

        setContext(ctxResp);
        setDiscoveredContexts([ctxResp]);
        setSelectedAsOf(ctxResp.effective_as_of);
        setBudgetOverrideInput(String(ctxResp.request.budget_usd));
        setSavedTrace(traceResp);

        if (ctxResp.request.decision_deadline > ctxResp.default_as_of) {
          fetchCaseContext(caseId, ctxResp.request.decision_deadline, controller.signal)
            .then((deadlineCtx) => {
              if (!controller.signal.aborted) {
                setDiscoveredContexts((prev) => [...prev, deadlineCtx]);
              }
            })
            .catch(() => {
              // Optional timeline discovery
            });
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError) {
          setLoadError(`HTTP ${err.status}: ${err.detail}`);
        } else {
          setLoadError(
            err instanceof Error ? err.message : "Failed to load case context.",
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setInitialLoading(false);
        }
      }
    }

    void init();

    return () => {
      controller.abort();
      contextAbortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  const handleAsOfChange = useCallback(
    async (nextAsOf: string) => {
      if (!caseId) return;
      setSelectedAsOf(nextAsOf);
      contextAbortRef.current?.abort();

      const controller = new AbortController();
      contextAbortRef.current = controller;
      setContextLoading(true);

      const snapshotBefore = latestContextRef.current
        ? snapshotStatuses(latestContextRef.current)
        : new Map<string, PlacementStatusSnapshot>();

      try {
        const nextCtx = await fetchCaseContext(caseId, nextAsOf, controller.signal);
        if (controller.signal.aborted) return;
        setPrevStatuses(snapshotBefore);
        setContext(nextCtx);
        setDiscoveredContexts((prev) => {
          if (prev.some((c) => c.effective_as_of === nextCtx.effective_as_of)) {
            return prev;
          }
          return [...prev, nextCtx];
        });
      } catch (err) {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError) {
          setLoadError(`HTTP ${err.status}: ${err.detail}`);
        }
      } finally {
        if (!controller.signal.aborted) {
          setContextLoading(false);
        }
      }
    },
    [caseId],
  );

  const handleRunAgent = useCallback(() => {
    if (!context) return;
    const parsedBudget = Number(budgetOverrideInput);
    const hasBudgetOverride =
      Number.isFinite(parsedBudget) &&
      parsedBudget >= 0 &&
      Math.round(parsedBudget * 100) !== Math.round(context.request.budget_usd * 100);
    const hasAsOfOverride =
      Boolean(selectedAsOf) && selectedAsOf !== context.default_as_of;
    const parsedThreshold = Number(approvalThresholdInput);
    const thresholdValue =
      hitlEnabled && Number.isFinite(parsedThreshold) && parsedThreshold >= 0
        ? parsedThreshold
        : null;

    setActiveTab("trace");
    void stream.startStream({
      case_id: caseId,
      as_of_override: hasAsOfOverride ? selectedAsOf : null,
      budget_override_usd: hasBudgetOverride ? parsedBudget : null,
      require_approval_above_usd: thresholdValue,
    });
  }, [
    caseId,
    context,
    selectedAsOf,
    budgetOverrideInput,
    hitlEnabled,
    approvalThresholdInput,
    stream,
  ]);

  const flippedPlacements = useMemo(() => {
    const flips = new Map<
      string,
      { primaryFrom?: MetricStatus; secondaryFrom?: MetricStatus }
    >();
    if (!context || prevStatuses.size === 0) return flips;

    for (const pm of [
      ...(context.eligible_metrics ?? []),
      ...(context.ineligible_metrics ?? []),
    ]) {
      const k = placementKey(pm);
      const old = prevStatuses.get(k);
      if (!old) continue;
      const pChanged = old.primary !== pm.primary.status;
      const sChanged = old.secondary !== pm.secondary.status;
      if (pChanged || sChanged) {
        flips.set(k, {
          primaryFrom: pChanged ? old.primary : undefined,
          secondaryFrom: sChanged ? old.secondary : undefined,
        });
      }
    }
    return flips;
  }, [context, prevStatuses]);

  const activePlan = stream.finalPlan ?? savedTrace?.final_plan ?? null;

  const effectiveBudgetUsd = useMemo(() => {
    const parsed = Number(budgetOverrideInput);
    if (Number.isFinite(parsed) && parsed >= 0) {
      return parsed;
    }
    return context?.request.budget_usd ?? 0;
  }, [budgetOverrideInput, context]);

  if (initialLoading) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-primary)] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Campaign Cases
        </Link>
        <div className="h-36 animate-pulse rounded-xl bg-[var(--bg-subtle)]" />
        <div className="h-64 animate-pulse rounded-xl bg-[var(--bg-subtle)]" />
      </div>
    );
  }

  if (loadError || !context) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-primary)] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Campaign Cases
        </Link>
        <div
          role="alert"
          className="rounded-xl border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-5 text-xs text-[var(--state-fail-fg)]"
        >
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" />
            <div>
              <p className="font-semibold">Unable to load Case Workbench ({caseId})</p>
              <p className="mt-1 opacity-90">{loadError ?? "Unknown error"}</p>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const upcomingLimits = context.ad_limits?.upcoming ?? [];
  const eligibleMetrics = context.eligible_metrics ?? [];
  const ineligibleMetrics = context.ineligible_metrics ?? [];
  const pendingCount = context.pending_or_unsettled_metrics?.length ?? 0;
  const mediaCount = (context.client_ads?.length ?? 0) + (context.peer_ads?.length ?? 0);
  const visiblePlacements = [
    ...eligibleMetrics,
    ...(showIneligible ? ineligibleMetrics : []),
  ];

  return (
    <div className="space-y-6">
      {/* Breadcrumb & Flattened Case Brief Sheet */}
      <div className="space-y-3">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-primary)] hover:underline"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Campaign Cases
        </Link>

        <div className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]">
          <div className="space-y-2.5 p-5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-[var(--ink-primary)] px-2 py-0.5 font-mono text-xs font-semibold text-white">
                {context.request.case_id}
              </span>
              <span className="text-xs font-medium text-[var(--ink-secondary)]">
                {context.campaign_brief.title}
                <span className="ml-1 font-mono text-[11px] text-[var(--ink-muted)]">
                  ({context.campaign_brief.campaign_id})
                </span>
              </span>
              <span className="rounded-md bg-[var(--bg-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                Goal: {formatObjectiveLabel(context.request.objective)}
              </span>
            </div>

            <h1 className="max-w-[75ch] text-base leading-relaxed font-semibold text-[var(--ink-primary)] [text-wrap:pretty] sm:text-lg">
              {context.request.question}
            </h1>
          </div>

          {/* Flush Hairline Summary Strip (no nested rounded box) */}
          <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] border-t border-[var(--border-hairline)] bg-[var(--bg-subtle)]/35 text-xs sm:grid-cols-3 sm:divide-x sm:divide-y-0">
            <div className="px-5 py-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Budget</span>
              <span className="mt-0.5 block font-mono text-sm font-semibold tabular-nums text-[var(--ink-primary)]">
                {formatUsd(context.request.budget_usd)}
              </span>
            </div>
            <div className="px-5 py-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Safety Limit</span>
              <span className="mt-0.5 block font-medium text-[var(--ink-primary)]">
                {formatGuardrailRule(
                  context.request.secondary_metric,
                  context.request.secondary_operator,
                  context.request.secondary_limit_pct,
                )}
              </span>
            </div>
            <div className="px-5 py-3">
              <span className="block text-[11px] text-[var(--ink-muted)]">Cutoff → Due</span>
              <span className="mt-0.5 block font-mono text-xs font-medium tabular-nums text-[var(--ink-primary)]">
                {context.effective_as_of} → {context.request.decision_deadline}
              </span>
            </div>
          </div>

          <div className="border-t border-[var(--border-hairline)] px-5 py-3">
            <button
              type="button"
              onClick={() => setBriefOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink-primary)]"
            >
              {briefOpen ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
              <BookOpen className="h-3.5 w-3.5" />
              <span>Campaign Brief ({context.campaign_brief.brief_file})</span>
            </button>
            {briefOpen && (
              <div className="mt-3 max-h-64 overflow-auto border-t border-[var(--border-hairline)] pt-3 text-xs leading-relaxed whitespace-pre-wrap text-[var(--ink-secondary)]">
                {context.campaign_brief.content}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Temporal Cutoff Ruler & Execution Bar */}
      <TimeTravelSlider
        context={context}
        discoveredContexts={discoveredContexts}
        selectedAsOf={selectedAsOf}
        isContextLoading={contextLoading}
        flippedCount={flippedPlacements.size}
        budgetOverrideInput={budgetOverrideInput}
        onBudgetOverrideChange={setBudgetOverrideInput}
        hitlEnabled={hitlEnabled}
        onHitlEnabledChange={setHitlEnabled}
        approvalThresholdInput={approvalThresholdInput}
        onApprovalThresholdChange={setApprovalThresholdInput}
        onAsOfChange={(nextDate) => void handleAsOfChange(nextDate)}
        onRunAgent={handleRunAgent}
        onCancelStream={stream.cancelStream}
        streamStatus={stream.status}
        rateLimitInfo={stream.rateLimitInfo}
        retryCountdownSeconds={stream.retryCountdownSeconds}
      />

      {/* Persistent Pending Approval Banner when Modal is Minimized */}
      {stream.status === "approval_required" && stream.pendingApproval && !approvalModalOpen && (
        <div
          role="status"
          className="flex flex-col gap-3 rounded-xl border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-4 text-xs text-[var(--state-warn-fg)] sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <p className="font-semibold">
                Human Approval Gate Paused ({stream.pendingApproval.thread_id})
              </p>
              <p className="mt-0.5 opacity-90">
                Proposed spend {formatUsd(stream.pendingApproval.total_allocated_usd)} requires
                review before saving the final allocation plan.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setApprovalModalOpen(true)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[var(--state-warn-fg)] px-3.5 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-90"
          >
            Review &amp; Approve
          </button>
        </div>
      )}

      {/* Completion jump notice */}
      {stream.status === "completed" && activeTab !== "plan" && (
        <div
          role="status"
          className="flex flex-col gap-2 rounded-xl border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-4 py-3 text-xs text-[var(--state-pass-fg)] sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-center gap-2 font-medium">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>
              Allocation plan verified and saved ({activePlan?.allocations_json?.length ?? 0}{" "}
              funded placement(s)).
            </span>
          </div>
          <button
            type="button"
            onClick={() => setActiveTab("plan")}
            className="inline-flex items-center gap-1 self-start rounded-md bg-[var(--state-pass-fg)] px-3 py-1 text-[11px] font-semibold text-white transition-opacity hover:opacity-90 sm:self-auto"
          >
            Open Allocation Plan
            <ArrowRight className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* Focused 4-Tab Workspace Navigation */}
      <div className="space-y-4">
        <div
          role="tablist"
          aria-label="Case workbench views"
          className="flex flex-wrap gap-1 border-b border-[var(--border-hairline)]"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "guardrails"}
            onClick={() => setActiveTab("guardrails")}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition-colors ${
              activeTab === "guardrails"
                ? "border-[var(--accent-primary)] text-[var(--accent-primary)]"
                : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            <span>Guardrails &amp; Placements</span>
            <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)] tabular-nums">
              {eligibleMetrics.length}
            </span>
            {flippedPlacements.size > 0 && (
              <span className="rounded-full bg-[var(--accent-tint)] px-2 py-0.5 text-[10px] font-semibold text-[var(--accent-primary)]">
                {flippedPlacements.size} flipped
              </span>
            )}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "plan"}
            onClick={() => setActiveTab("plan")}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition-colors ${
              activeTab === "plan"
                ? "border-[var(--accent-primary)] text-[var(--accent-primary)]"
                : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            <span>Allocation Plan &amp; Budget</span>
            {activePlan && (
              <span className="rounded-full bg-[var(--state-pass-bg)] px-2 py-0.5 text-[10px] font-medium text-[var(--state-pass-fg)]">
                Ready
              </span>
            )}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "trace"}
            onClick={() => setActiveTab("trace")}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition-colors ${
              activeTab === "trace"
                ? "border-[var(--accent-primary)] text-[var(--accent-primary)]"
                : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            <span>Agent Run Log</span>
            {stream.status === "streaming" && (
              <span className="h-2 w-2 animate-pulse rounded-full bg-[var(--accent-primary)]" />
            )}
            {stream.status === "approval_required" && (
              <span className="rounded-full bg-[var(--state-warn-bg)] px-2 py-0.5 text-[10px] font-medium text-[var(--state-warn-fg)]">
                Paused
              </span>
            )}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "media"}
            onClick={() => setActiveTab("media")}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-xs font-medium transition-colors ${
              activeTab === "media"
                ? "border-[var(--accent-primary)] text-[var(--accent-primary)]"
                : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            <span>Creative Media</span>
            <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)] tabular-nums">
              {mediaCount}
            </span>
          </button>
        </div>

        {/* Tab 1: Guardrails & Placements */}
        {activeTab === "guardrails" && (
          <section
            role="tabpanel"
            aria-label="Placement guardrail metrics at active cutoff"
            className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]"
          >
            <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] p-5 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
                  Placement Evidence as of{" "}
                  <code className="font-mono text-[var(--accent-primary)]">
                    {context.effective_as_of}
                  </code>
                </h2>
                <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
                  {eligibleMetrics.length} eligible · {ineligibleMetrics.length} ineligible ·{" "}
                  {context.settled_metrics?.length ?? 0} settled · {pendingCount} pending/unsettled
                </p>
              </div>

              {ineligibleMetrics.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowIneligible((v) => !v)}
                  className="inline-flex items-center gap-1.5 self-start rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
                >
                  <Lock className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
                  {showIneligible ? "Hide" : "Show"} {ineligibleMetrics.length} Ineligible
                </button>
              )}
            </div>

            {pendingCount > 0 && (
              <div className="flex items-start gap-2 border-b border-[var(--border-hairline)] bg-[var(--state-warn-bg)]/60 px-5 py-2.5 text-xs text-[var(--state-warn-fg)]">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  Placements marked <strong>Pending</strong> have safety observation windows still
                  open at {context.effective_as_of}. Slide the cutoff date forward above to see when
                  they settle.
                </span>
              </div>
            )}

            {/* Mobile Stacked Proof-Sheet Rows (< 768px) */}
            <div className="divide-y divide-[var(--border-hairline)] md:hidden">
              {visiblePlacements.map((pm) => {
                const k = placementKey(pm);
                const flip = flippedPlacements.get(k);
                const secCounts =
                  pm.secondary_counts?.numerator !== null &&
                  pm.secondary_counts?.numerator !== undefined &&
                  pm.secondary_counts?.denominator !== null &&
                  pm.secondary_counts?.denominator !== undefined
                    ? `${pm.secondary_counts.numerator}/${pm.secondary_counts.denominator}`
                    : null;
                const sourceRefs = collectPlacementSources(pm);

                return (
                  <div
                    key={k}
                    className={`space-y-3 p-4 text-xs ${
                      flip
                        ? "bg-[var(--accent-tint)]/60"
                        : !pm.scope_eligible
                          ? "bg-[var(--bg-subtle)]/70 opacity-85"
                          : ""
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-1.5 font-mono font-semibold text-[var(--accent-primary)]">
                          <span>{pm.ad_variant_id}</span>
                          {!pm.scope_eligible && (
                            <span className="border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider text-[var(--state-fail-fg)] uppercase">
                              INELIGIBLE
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                          {pm.scope.scope_id} ·{" "}
                          {[pm.region, pm.platform, pm.channel].filter(Boolean).join(" / ")}
                        </p>
                      </div>
                      <div className="text-right font-mono tabular-nums">
                        <span className="block text-[11px] font-sans text-[var(--ink-muted)]">
                          Spend Cap
                        </span>
                        <span className="font-semibold text-[var(--ink-primary)]">
                          {formatUsd(pm.effective_max_spend_usd)}
                        </span>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3 border-t border-[var(--border-hairline)] pt-2.5 text-[11px]">
                      <div>
                        <span className="block text-[var(--ink-muted)]">Historical Spend</span>
                        <span className="font-mono font-medium text-[var(--ink-primary)] tabular-nums">
                          {formatUsd(pm.spend_usd)}
                        </span>
                        <span className="block text-[var(--ink-muted)]">
                          {pm.qualifying_outcomes !== null &&
                          pm.qualifying_outcomes !== undefined
                            ? `${pm.qualifying_outcomes} outcomes`
                            : "outcomes pending"}
                        </span>
                      </div>
                      <div>
                        <span className="block text-[var(--ink-muted)]">Primary Metric</span>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1">
                          <span className="font-mono font-semibold text-[var(--ink-primary)] tabular-nums">
                            {pm.primary.value !== null && pm.primary.value !== undefined
                              ? `${pm.primary.value} ${pm.primary.unit}`
                              : "—"}
                          </span>
                          <MetricStatusPill status={pm.primary.status} />
                          {flip?.primaryFrom && (
                            <StatusFlipBadge
                              fromStatus={flip.primaryFrom}
                              toStatus={pm.primary.status}
                            />
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-hairline)] pt-2.5">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono font-semibold text-[var(--ink-primary)] tabular-nums">
                            {pm.secondary.value !== null && pm.secondary.value !== undefined
                              ? `${pm.secondary.value}${formatMetricUnitSuffix(pm.secondary.unit)}`
                              : "—"}
                          </span>
                          <MetricStatusPill status={pm.secondary.status} />
                          {flip?.secondaryFrom && (
                            <StatusFlipBadge
                              fromStatus={flip.secondaryFrom}
                              toStatus={pm.secondary.status}
                            />
                          )}
                        </div>
                        {secCounts && (
                          <div className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                            pooled: {secCounts}
                          </div>
                        )}
                      </div>

                      <MeetsLimitPill
                        meetsLimit={pm.secondary.meets_limit}
                        operator={pm.secondary.operator}
                        limit={pm.secondary.limit}
                        unit={pm.secondary.unit}
                      />
                    </div>

                    {sourceRefs.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1 border-t border-[var(--border-hairline)] pt-2">
                        <span className="mr-1 text-[10px] font-medium text-[var(--ink-muted)] uppercase">
                          Sources:
                        </span>
                        {sourceRefs.slice(0, 3).map((refId) => (
                          <span
                            key={refId}
                            className="border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]"
                          >
                            {refId}
                          </span>
                        ))}
                        {sourceRefs.length > 3 && (
                          <span className="font-mono text-[10px] text-[var(--ink-muted)]">
                            +{sourceRefs.length - 3}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Desktop Table (>= 768px) */}
            <div className="hidden overflow-x-auto md:block">
              <table className="min-w-full divide-y divide-[var(--border-hairline)] text-left text-xs">
                <thead className="bg-[var(--bg-subtle)]/50 text-[11px] font-medium tracking-wide text-[var(--ink-muted)] uppercase">
                  <tr>
                    <th className="px-4 py-3">Ad &amp; Placement</th>
                    <th className="px-4 py-3">Historical Spend</th>
                    <th className="px-4 py-3">Primary Metric</th>
                    <th className="px-4 py-3">Safety Metric (Pooled)</th>
                    <th className="px-4 py-3">Guardrail</th>
                    <th className="px-4 py-3 text-right">Spend Cap</th>
                    <th className="px-4 py-3 text-right">Source Refs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)]">
                  {visiblePlacements.map((pm) => {
                    const k = placementKey(pm);
                    const flip = flippedPlacements.get(k);
                    const secCounts =
                      pm.secondary_counts?.numerator !== null &&
                      pm.secondary_counts?.numerator !== undefined &&
                      pm.secondary_counts?.denominator !== null &&
                      pm.secondary_counts?.denominator !== undefined
                        ? `${pm.secondary_counts.numerator}/${pm.secondary_counts.denominator}`
                        : null;
                    const sourceRefs = collectPlacementSources(pm);

                    return (
                      <tr
                        key={k}
                        className={`transition-colors ${
                          flip
                            ? "bg-[var(--accent-tint)]/60"
                            : !pm.scope_eligible
                              ? "bg-[var(--bg-subtle)]/70 opacity-80"
                              : "hover:bg-[var(--bg-subtle)]/40"
                        }`}
                      >
                        <td className="px-4 py-3.5 align-top whitespace-nowrap">
                          <div className="flex items-center gap-1.5 font-mono font-semibold text-[var(--accent-primary)]">
                            <span>{pm.ad_variant_id}</span>
                            {!pm.scope_eligible && (
                              <span className="border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider text-[var(--state-fail-fg)] uppercase">
                                INELIGIBLE
                              </span>
                            )}
                          </div>
                          <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                            {pm.scope.scope_id} ·{" "}
                            {[pm.region, pm.platform, pm.channel].filter(Boolean).join(" / ")}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top font-mono whitespace-nowrap tabular-nums">
                          <div className="font-medium text-[var(--ink-primary)]">
                            {formatUsd(pm.spend_usd)}
                          </div>
                          <div className="mt-0.5 font-sans text-[11px] text-[var(--ink-muted)]">
                            {pm.qualifying_outcomes !== null &&
                            pm.qualifying_outcomes !== undefined
                              ? `${pm.qualifying_outcomes} outcomes`
                              : "outcomes pending"}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top whitespace-nowrap">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                              {pm.primary.value !== null && pm.primary.value !== undefined
                                ? `${pm.primary.value} ${pm.primary.unit}`
                                : "—"}
                            </span>
                            <MetricStatusPill status={pm.primary.status} />
                            {flip?.primaryFrom && (
                              <StatusFlipBadge
                                fromStatus={flip.primaryFrom}
                                toStatus={pm.primary.status}
                              />
                            )}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top whitespace-nowrap">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                              {pm.secondary.value !== null && pm.secondary.value !== undefined
                                ? `${pm.secondary.value}${formatMetricUnitSuffix(pm.secondary.unit)}`
                                : "—"}
                            </span>
                            <MetricStatusPill status={pm.secondary.status} />
                            {flip?.secondaryFrom && (
                              <StatusFlipBadge
                                fromStatus={flip.secondaryFrom}
                                toStatus={pm.secondary.status}
                              />
                            )}
                          </div>
                          {secCounts && (
                            <div className="mt-0.5 font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                              pooled: {secCounts}
                            </div>
                          )}
                        </td>

                        <td className="px-4 py-3.5 align-top whitespace-nowrap">
                          <MeetsLimitPill
                            meetsLimit={pm.secondary.meets_limit}
                            operator={pm.secondary.operator}
                            limit={pm.secondary.limit}
                            unit={pm.secondary.unit}
                          />
                        </td>

                        <td className="px-4 py-3.5 text-right align-top font-mono whitespace-nowrap tabular-nums">
                          <div className="font-semibold text-[var(--ink-primary)]">
                            {formatUsd(pm.effective_max_spend_usd)}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 text-right align-top">
                          <div className="flex flex-wrap justify-end gap-1">
                            {sourceRefs.slice(0, 2).map((refId) => (
                              <span
                                key={refId}
                                className="border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]"
                              >
                                {refId}
                              </span>
                            ))}
                            {sourceRefs.length > 2 && (
                              <span
                                title={sourceRefs.join(", ")}
                                className="border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-muted)]"
                              >
                                +{sourceRefs.length - 2}
                              </span>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {upcomingLimits.length > 0 && (
              <div className="border-t border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-4 text-xs text-[var(--ink-secondary)]">
                <div className="flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
                  <Clock className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                  <span>
                    Future Spend Caps Ignored at {context.effective_as_of} ({upcomingLimits.length})
                  </span>
                </div>
                <ul className="mt-1.5 space-y-1 text-[11px]">
                  {upcomingLimits.map((lim) => (
                    <li key={lim.limit_id} className="font-mono">
                      {lim.limit_id} ({lim.ad_id} / {lim.scope_id}) · active from {lim.effective_on}
                      {" — "}
                      <span className="font-sans text-[var(--ink-secondary)]">{lim.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        )}

        {/* Tab 2: Allocation Plan & Budget */}
        {activeTab === "plan" && (
          <div role="tabpanel" aria-label="Allocation plan and budget">
            <AllocationChart
              context={context}
              plan={activePlan}
              effectiveBudgetUsd={effectiveBudgetUsd}
              onRunAgent={handleRunAgent}
              isStreaming={stream.status === "streaming"}
            />
          </div>
        )}

        {/* Tab 3: Agent Run Log */}
        {activeTab === "trace" && (
          <div role="tabpanel" aria-label="Live agent run log">
            <LiveTraceStream
              streamStatus={stream.status}
              timeline={stream.timeline}
              activeNode={stream.activeNode}
              usage={stream.usage}
              verifierResult={stream.verifierResult}
              fallbackUsed={stream.fallbackUsed}
              retriesUsed={stream.retriesUsed}
              errorMessage={stream.errorMessage}
              savedTrace={savedTrace}
              onOpenApprovalModal={() => setApprovalModalOpen(true)}
              onOpenPlanTab={() => setActiveTab("plan")}
            />
          </div>
        )}

        {/* Tab 4: Creative Media */}
        {activeTab === "media" && (
          <div role="tabpanel" aria-label="Creative media inspector">
            <CreativeInspector
              context={context}
              trace={savedTrace}
              recommendations={activePlan?.creative_recommendations_json ?? []}
            />
          </div>
        )}
      </div>

      {/* HITL Approval Gate Modal */}
      <ApprovalGateModal
        approval={stream.pendingApproval}
        open={approvalModalOpen}
        context={context}
        isResuming={stream.isResuming}
        resumeError={stream.resumeError}
        onApprove={(threadId, feedback) =>
          void stream.resumeStream(threadId, { approved: true, feedback })
        }
        onReject={(threadId, feedback) =>
          void stream.resumeStream(threadId, { approved: false, feedback })
        }
        onRerunCase={() => void stream.rerunLastRequest()}
        onClose={() => setApprovalModalOpen(false)}
      />
    </div>
  );
}
