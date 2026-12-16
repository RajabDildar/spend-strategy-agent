"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  BookOpen,
  Calendar,
  ChevronDown,
  ChevronRight,
  Clock,
  DollarSign,
  Lock,
  ShieldAlert,
  Target,
} from "lucide-react";
import { AllocationChart } from "@/components/AllocationChart";
import { ApprovalGateModal } from "@/components/ApprovalGateModal";
import { CreativeInspector } from "@/components/CreativeInspector";
import {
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

interface PlacementStatusSnapshot {
  primary: MetricStatus;
  secondary: MetricStatus;
}

function placementKey(pm: PlacementMetricModel): string {
  return `${pm.ad_variant_id}::${pm.scope.scope_id}`;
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

function formatUsd(val: number): string {
  return `$${val.toLocaleString("en-US", {
    minimumFractionDigits: Number.isInteger(val) ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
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

  // Initial load of baseline CaseContext + optional persisted Trace
  useEffect(() => {
    if (!caseId) return;
    const controller = new AbortController();

    setInitialLoading(true);
    setLoadError(null);
    setPrevStatuses(new Map());
    setDiscoveredContexts([]);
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

        // If decision_deadline is after default_as_of, probe deadline read-only once so
        // future settlement/limit dates appear on the horizontal timeline immediately.
        if (ctxResp.request.decision_deadline > ctxResp.default_as_of) {
          fetchCaseContext(caseId, ctxResp.request.decision_deadline, controller.signal)
            .then((deadlineCtx) => {
              if (!controller.signal.aborted) {
                setDiscoveredContexts((prev) => [...prev, deadlineCtx]);
              }
            })
            .catch(() => {
              // Ignore optional timeline discovery errors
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
          className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Cases
        </Link>
        <div className="h-32 animate-pulse rounded-2xl bg-slate-200/70 dark:bg-slate-800/70" />
        <div className="h-56 animate-pulse rounded-2xl bg-slate-200/70 dark:bg-slate-800/70" />
      </div>
    );
  }

  if (loadError || !context) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Cases
        </Link>
        <div
          role="alert"
          className="rounded-2xl border border-rose-300 bg-rose-50 p-5 text-sm text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200"
        >
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600 dark:text-rose-400" />
            <div>
              <p className="font-semibold">Failed to load Case Workbench ({caseId})</p>
              <p className="mt-1 text-xs opacity-90">{loadError ?? "Unknown error"}</p>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const upcomingLimits = context.ad_limits?.upcoming ?? [];
  const eligibleMetrics = context.eligible_metrics ?? [];
  const ineligibleMetrics = context.ineligible_metrics ?? [];

  return (
    <div className="space-y-6">
      {/* Breadcrumb & Case Header */}
      <div className="space-y-3">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Campaigns &amp; Cases
        </Link>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-lg bg-indigo-600 px-2.5 py-1 font-mono text-xs font-semibold text-white">
                  {context.request.case_id}
                </span>
                <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300">
                  {context.campaign_brief.campaign_id} · {context.campaign_brief.title}
                </span>
                <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300">
                  <Target className="h-3.5 w-3.5 text-indigo-500" />
                  {context.request.objective} ({context.request.success_event})
                </span>
              </div>

              <h1 className="text-base leading-relaxed font-semibold text-slate-900 sm:text-lg dark:text-white">
                {context.request.question}
              </h1>
            </div>

            <div className="flex shrink-0 flex-wrap gap-2 text-xs">
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950">
                <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Budget
                </span>
                <span className="inline-flex items-center gap-1 font-mono text-sm font-semibold text-slate-900 dark:text-white">
                  <DollarSign className="h-3.5 w-3.5 text-emerald-500" />
                  {formatUsd(context.request.budget_usd)}
                </span>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950">
                <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Guardrail
                </span>
                <span className="font-mono text-xs font-semibold text-slate-900 dark:text-white">
                  {context.request.secondary_metric} {context.request.secondary_operator}{" "}
                  {context.request.secondary_limit_pct}%
                </span>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950">
                <span className="block text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Cutoff / Deadline
                </span>
                <span className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-slate-900 dark:text-white">
                  <Calendar className="h-3.5 w-3.5 text-indigo-500" />
                  {context.effective_as_of} → {context.request.decision_deadline}
                </span>
              </div>
            </div>
          </div>

          {/* Collapsible Campaign Brief */}
          <div className="mt-3 border-t border-slate-200 pt-3 dark:border-slate-800">
            <button
              type="button"
              onClick={() => setBriefOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 transition hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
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
              <pre className="mt-2.5 max-h-60 overflow-auto rounded-xl border border-slate-200 bg-slate-50 p-3.5 font-sans text-xs leading-relaxed whitespace-pre-wrap text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
                {context.campaign_brief.content}
              </pre>
            )}
          </div>
        </div>
      </div>

      {/* Hero Feature 1: Time-Travel Slider & Run Controls */}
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
          className="flex flex-col gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-950 sm:flex-row sm:items-center sm:justify-between dark:border-amber-500/40 dark:bg-amber-950/50 dark:text-amber-200"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <div>
              <p className="font-semibold">
                Human Approval Gate Paused ({stream.pendingApproval.thread_id})
              </p>
              <p className="mt-0.5 opacity-90">
                Proposed spend ${stream.pendingApproval.total_allocated_usd} requires review before
                saving the trace.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setApprovalModalOpen(true)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-amber-700"
          >
            Review &amp; Approve
          </button>
        </div>
      )}

      {/* Live Cutoff Metrics & Guardrail State Table */}
      <section
        aria-label="Placement guardrail metrics at active as_of"
        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Cutoff-Enforced Placement Metrics (as of{" "}
              <code className="font-mono text-indigo-600 dark:text-indigo-400">
                {context.effective_as_of}
              </code>
              )
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              {eligibleMetrics.length} eligible placement(s) · {ineligibleMetrics.length}{" "}
              ineligible · {context.settled_metrics?.length ?? 0} settled ·{" "}
              {context.pending_or_unsettled_metrics?.length ?? 0} pending/unsettled
            </p>
          </div>

          {ineligibleMetrics.length > 0 && (
            <button
              type="button"
              onClick={() => setShowIneligible((v) => !v)}
              className="inline-flex items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Lock className="h-3.5 w-3.5 text-slate-400" />
              {showIneligible ? "Hide" : "Show"} {ineligibleMetrics.length} Ineligible
            </button>
          )}
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs dark:divide-slate-800">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
              <tr>
                <th className="px-3 py-2.5">Ad / Scope</th>
                <th className="px-3 py-2.5">Spend &amp; Outcomes</th>
                <th className="px-3 py-2.5">Primary Metric</th>
                <th className="px-3 py-2.5">Secondary Metric</th>
                <th className="px-3 py-2.5">Guardrail Check</th>
                <th className="px-3 py-2.5">Effective Cap</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {[...eligibleMetrics, ...(showIneligible ? ineligibleMetrics : [])].map((pm) => {
                const k = placementKey(pm);
                const flip = flippedPlacements.get(k);
                const secCounts =
                  pm.secondary_counts?.numerator !== null &&
                  pm.secondary_counts?.numerator !== undefined &&
                  pm.secondary_counts?.denominator !== null &&
                  pm.secondary_counts?.denominator !== undefined
                    ? `${pm.secondary_counts.numerator}/${pm.secondary_counts.denominator}`
                    : null;

                return (
                  <tr
                    key={k}
                    className={`transition ${
                      flip
                        ? "bg-indigo-50/70 dark:bg-indigo-950/30"
                        : !pm.scope_eligible
                          ? "bg-slate-100/60 opacity-75 dark:bg-slate-950/40"
                          : "hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                    }`}
                  >
                    <td className="px-3 py-3 align-top whitespace-nowrap">
                      <div className="flex items-center gap-1.5 font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                        <span>{pm.ad_variant_id}</span>
                        {!pm.scope_eligible && (
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            ineligible
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                        {pm.scope.scope_id} · {[pm.region, pm.platform, pm.channel].filter(Boolean).join(" / ")}
                      </div>
                    </td>

                    <td className="px-3 py-3 align-top font-mono whitespace-nowrap">
                      <div>{formatUsd(pm.spend_usd)}</div>
                      <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                        {pm.qualifying_outcomes !== null && pm.qualifying_outcomes !== undefined
                          ? `${pm.qualifying_outcomes} outcomes`
                          : "outcomes pending"}
                      </div>
                    </td>

                    <td className="px-3 py-3 align-top whitespace-nowrap">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono font-semibold">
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

                    <td className="px-3 py-3 align-top whitespace-nowrap">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono font-semibold">
                          {pm.secondary.value !== null && pm.secondary.value !== undefined
                            ? `${pm.secondary.value}${pm.secondary.unit === "pct" ? "%" : ` ${pm.secondary.unit}`}`
                            : "—"}
                        </span>
                        <MetricStatusPill
                          status={pm.secondary.status}
                          meetsLimit={pm.secondary.meets_limit}
                        />
                        {flip?.secondaryFrom && (
                          <StatusFlipBadge
                            fromStatus={flip.secondaryFrom}
                            toStatus={pm.secondary.status}
                          />
                        )}
                      </div>
                      {secCounts && (
                        <div className="mt-0.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          pooled: {secCounts}
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-3 align-top whitespace-nowrap">
                      <MeetsLimitPill
                        meetsLimit={pm.secondary.meets_limit}
                        operator={pm.secondary.operator}
                        limit={pm.secondary.limit}
                        unit={pm.secondary.unit}
                      />
                    </td>

                    <td className="px-3 py-3 align-top font-mono whitespace-nowrap">
                      <div>{formatUsd(pm.effective_max_spend_usd)}</div>
                      {pm.ad_limit_id && (
                        <div className="mt-0.5 text-[11px] text-purple-600 dark:text-purple-400">
                          {pm.ad_limit_id}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Upcoming (inactive) Ad Limits Notice */}
        {upcomingLimits.length > 0 && (
          <div className="mt-4 rounded-xl border border-purple-200 bg-purple-50/60 p-3 text-xs text-purple-900 dark:border-purple-500/30 dark:bg-purple-950/30 dark:text-purple-200">
            <div className="flex items-center gap-1.5 font-semibold">
              <Clock className="h-3.5 w-3.5 text-purple-600 dark:text-purple-400" />
              <span>
                Scheduled Future Ad Limits Ignored at {context.effective_as_of} (
                {upcomingLimits.length})
              </span>
            </div>
            <ul className="mt-1.5 space-y-1 text-[11px]">
              {upcomingLimits.map((lim) => (
                <li key={lim.limit_id} className="font-mono">
                  {lim.limit_id} ({lim.ad_id} / {lim.scope_id}): effective_on={lim.effective_on}{" "}
                  → {lim.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* Hero Feature 2: Live LangGraph Execution Timeline */}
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
      />

      {/* Hero Feature 3: Budget & Guardrail Visualizer */}
      <AllocationChart
        context={context}
        plan={activePlan}
        effectiveBudgetUsd={effectiveBudgetUsd}
      />

      {/* Hero Feature 4: Multimodal Creative Inspector */}
      <CreativeInspector
        context={context}
        trace={savedTrace}
        recommendations={activePlan?.creative_recommendations_json ?? []}
      />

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
