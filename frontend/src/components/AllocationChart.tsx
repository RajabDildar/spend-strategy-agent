"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Beaker,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  DollarSign,
  FileText,
  FlaskConical,
  Link2,
  Play,
} from "lucide-react";
import {
  formatMetricUnitSuffix,
  MeetsLimitPill,
  MetricStatusPill,
} from "@/components/GuardrailBadges";
import type {
  CampaignPlan,
  CaseContextResponse,
  PlacementMetricModel,
} from "@/lib/api";
import { formatUsd } from "@/lib/formatters";

const SLICE_PALETTE = [
  "#1D4ED8",
  "#0F766E",
  "#047857",
  "#3B82F6",
  "#D97706",
  "#4F46E5",
];

const LIGHT_TOOLTIP_STYLE = {
  backgroundColor: "#FFFFFF",
  border: "1px solid #E5E5E0",
  borderRadius: "8px",
  fontSize: "12px",
  color: "#141619",
  boxShadow: "0 4px 12px rgba(20, 22, 25, 0.08)",
};

interface AllocationChartProps {
  context: CaseContextResponse;
  plan: CampaignPlan | null;
  effectiveBudgetUsd: number;
  onRunAgent?: () => void;
  isStreaming?: boolean;
}

export function AllocationChart({
  context,
  plan,
  effectiveBudgetUsd,
  onRunAgent,
  isStreaming = false,
}: AllocationChartProps) {
  const [mounted, setMounted] = useState(false);
  const [showPlanMetrics, setShowPlanMetrics] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const placementByKey = useMemo(() => {
    const map = new Map<string, PlacementMetricModel>();
    for (const pm of context.eligible_metrics ?? []) {
      map.set(`${pm.ad_variant_id}::${pm.scope.scope_id}`, pm);
    }
    return map;
  }, [context.eligible_metrics]);

  const allocations = useMemo(() => plan?.allocations_json ?? [], [plan]);

  const {
    allocatedTotal,
    unallocatedTotal,
    reconciles,
    stackedBarData,
    sliceKeys,
    capChartData,
  } = useMemo(() => {
    const allocSum = allocations.reduce((sum, item) => sum + item.allocation_usd, 0);
    const unalloc = plan ? plan.unallocated_budget_usd : effectiveBudgetUsd;
    const total = allocSum + unalloc;
    const ok = Math.abs(total - effectiveBudgetUsd) <= 0.05;

    const barRow: Record<string, string | number> = { name: "Budget Pool" };
    const keys: Array<{ key: string; label: string; color: string }> = [];

    allocations.forEach((item, idx) => {
      const sliceKey = `${item.ad_variant_id} (${item.scope.scope_id})`;
      barRow[sliceKey] = Number(item.allocation_usd.toFixed(2));
      keys.push({
        key: sliceKey,
        label: sliceKey,
        color: SLICE_PALETTE[idx % SLICE_PALETTE.length],
      });
    });

    barRow["Unallocated Reserve"] = Number(unalloc.toFixed(2));

    const allocMap = new Map<string, number>();
    for (const item of allocations) {
      const k = `${item.ad_variant_id}::${item.scope.scope_id}`;
      allocMap.set(k, (allocMap.get(k) ?? 0) + item.allocation_usd);
    }

    const caps = (context.eligible_metrics ?? []).map((pm) => {
      const k = `${pm.ad_variant_id}::${pm.scope.scope_id}`;
      const allocated = allocMap.get(k) ?? 0;
      const cap = pm.effective_max_spend_usd;
      const headroom = Math.max(0, cap - allocated);
      return {
        placement: `${pm.ad_variant_id} · ${pm.scope.scope_id}`,
        allocated: Number(allocated.toFixed(2)),
        headroom: Number(headroom.toFixed(2)),
        cap: Number(cap.toFixed(2)),
        metric: pm,
      };
    });

    return {
      allocatedTotal: allocSum,
      unallocatedTotal: unalloc,
      reconciles: ok,
      stackedBarData: [barRow],
      sliceKeys: keys,
      capChartData: caps,
    };
  }, [allocations, plan, effectiveBudgetUsd, context.eligible_metrics]);

  const proposedComparisons = (plan?.comparisons_json ?? []).filter(
    (c) => c.status === "proposed",
  );
  const analyzedComparisons = (plan?.comparisons_json ?? []).filter(
    (c) => c.status === "analyzed",
  );

  if (!plan) {
    return (
      <section
        aria-label="Allocation plan empty state"
        className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-6 py-12 text-center"
      >
        <div className="mx-auto max-w-md space-y-2.5">
          <DollarSign className="mx-auto h-6 w-6 text-[var(--ink-muted)]" />
          <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
            No allocation plan generated for this case yet
          </h2>
          <p className="text-xs leading-relaxed text-[var(--ink-secondary)]">
            Run the Spend Agent above to compute an exact budget split across eligible
            placements, verify cap headroom, and inspect every source citation.
          </p>
          {onRunAgent && (
            <div className="pt-2">
              <button
                type="button"
                onClick={onRunAgent}
                disabled={isStreaming}
                className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[var(--accent-primary-hover)] disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                Run Spend Agent
              </button>
            </div>
          )}
        </div>
      </section>
    );
  }

  return (
    <section
      aria-label="Budget allocation and guardrail visualizer"
      className="divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]"
    >
      {/* Top Reconciliation Summary */}
      <div className="flex flex-col gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
            Budget Reconciliation &amp; Cap Ceilings
          </h2>
          <p className="mt-0.5 text-xs text-[var(--ink-secondary)]">
            Total pool {formatUsd(effectiveBudgetUsd)} split across funded placements and
            held reserve.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1 font-mono tabular-nums">
            Allocated: <strong>{formatUsd(allocatedTotal)}</strong>
          </span>
          <span className="rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1 font-mono tabular-nums">
            Reserve: <strong>{formatUsd(unallocatedTotal)}</strong>
          </span>
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
              reconciles
                ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
            }`}
          >
            <CheckCircle2 className="h-3 w-3" />
            {reconciles
              ? `Reconciles to ${formatUsd(effectiveBudgetUsd)}`
              : `Mismatch vs ${formatUsd(effectiveBudgetUsd)}`}
          </span>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] lg:grid-cols-2 lg:divide-x lg:divide-y-0">
        {/* Stacked Budget Split */}
        <div className="p-5">
          <p className="mb-3 text-xs font-medium text-[var(--ink-secondary)]">
            Funded Rollout vs. Unallocated Reserve
          </p>
          <div className="h-32 w-full">
            {mounted ? (
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <BarChart
                  data={stackedBarData}
                  layout="vertical"
                  margin={{ top: 8, right: 16, left: 4, bottom: 8 }}
                >
                  <XAxis
                    type="number"
                    domain={[0, Math.max(effectiveBudgetUsd, 1)]}
                    tickFormatter={(v) => `$${v}`}
                    tick={{ fontSize: 11, fill: "#68707D" }}
                    axisLine={{ stroke: "#E5E5E0" }}
                    tickLine={{ stroke: "#E5E5E0" }}
                  />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={84}
                    tick={{ fontSize: 11, fill: "#4E5561" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(value, name) => [formatUsd(Number(value)), String(name)]}
                    contentStyle={LIGHT_TOOLTIP_STYLE}
                  />
                  <Legend wrapperStyle={{ fontSize: "11px" }} />
                  {sliceKeys.map((slice) => (
                    <Bar
                      key={slice.key}
                      dataKey={slice.key}
                      stackId="budget"
                      fill={slice.color}
                      isAnimationActive={false}
                      radius={[2, 2, 2, 2]}
                    />
                  ))}
                  <Bar
                    dataKey="Unallocated Reserve"
                    stackId="budget"
                    fill="#D6D5CE"
                    isAnimationActive={false}
                    radius={[0, 4, 4, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
            )}
          </div>
        </div>

        {/* Cap Headroom */}
        <div className="p-5">
          <p className="mb-3 text-xs font-medium text-[var(--ink-secondary)]">
            Placement Spend vs. Effective Cap Ceilings
          </p>
          {capChartData.length > 0 ? (
            <div style={{ height: Math.max(128, capChartData.length * 40) }} className="w-full">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                  <BarChart
                    data={capChartData}
                    layout="vertical"
                    margin={{ top: 4, right: 16, left: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5E5E0" />
                    <XAxis
                      type="number"
                      tickFormatter={(v) => `$${v}`}
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <YAxis
                      type="category"
                      dataKey="placement"
                      width={150}
                      tick={{ fontSize: 11, fill: "#4E5561" }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      formatter={(value, name) => [formatUsd(Number(value)), String(name)]}
                      contentStyle={LIGHT_TOOLTIP_STYLE}
                    />
                    <Legend wrapperStyle={{ fontSize: "11px" }} />
                    <Bar
                      dataKey="allocated"
                      name="Allocated Spend"
                      stackId="cap"
                      fill="#1D4ED8"
                      isAnimationActive={false}
                      radius={[2, 0, 0, 2]}
                    />
                    <Bar
                      dataKey="headroom"
                      name="Remaining Cap Headroom"
                      stackId="cap"
                      fill="#E5E5E0"
                      isAnimationActive={false}
                      radius={[0, 4, 4, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
              )}
            </div>
          ) : (
            <p className="py-8 text-center text-xs text-[var(--ink-muted)]">
              No eligible placement caps found for this cutoff date.
            </p>
          )}
        </div>
      </div>

      {/* Allocation Rows */}
      {allocations.length > 0 && (
        <div className="p-5">
          <h3 className="mb-3 text-xs font-semibold text-[var(--ink-primary)]">
            Funded Placements ({allocations.length})
          </h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {allocations.map((alloc, idx) => {
              const pm = placementByKey.get(
                `${alloc.ad_variant_id}::${alloc.scope.scope_id}`,
              );
              return (
                <div
                  key={`${alloc.ad_variant_id}-${alloc.scope.scope_id}-${idx}`}
                  className="flex flex-col justify-between gap-2 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-3.5 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-[var(--accent-primary)]">
                      {alloc.ad_variant_id} · {alloc.scope.scope_id}
                    </span>
                    <span className="font-mono text-sm font-semibold tabular-nums text-[var(--ink-primary)]">
                      {formatUsd(alloc.allocation_usd)}
                    </span>
                  </div>
                  {pm && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                        Cap {formatUsd(pm.effective_max_spend_usd)}
                      </span>
                      <MetricStatusPill status={pm.primary.status} />
                      <MeetsLimitPill
                        meetsLimit={pm.secondary.meets_limit}
                        operator={pm.secondary.operator}
                        limit={pm.secondary.limit}
                        unit={pm.secondary.unit}
                      />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Proposed A/B Test Feasibility */}
      {proposedComparisons.length > 0 && (
        <div className="bg-[var(--state-info-bg)]/50 p-5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--state-info-fg)]">
              <FlaskConical className="h-4 w-4" />
              Proposed A/B Test Feasibility
            </span>
            <span className="rounded-full border border-[var(--state-info-border)] bg-white px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-info-fg)]">
              Evaluated outside rollout sum
            </span>
          </div>

          <div className="mt-3 space-y-2.5">
            {proposedComparisons.map((comp, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-[var(--state-info-border)] bg-white p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-[var(--ink-primary)]">
                    Arms: {comp.arms.join(" vs ")}
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {comp.estimated_cost_usd !== null &&
                      comp.estimated_cost_usd !== undefined && (
                        <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[11px] tabular-nums">
                          Est. Cost: {formatUsd(comp.estimated_cost_usd)}
                        </span>
                      )}
                    {comp.available_for_test_usd !== null &&
                      comp.available_for_test_usd !== undefined && (
                        <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[11px] tabular-nums">
                          Available: {formatUsd(comp.available_for_test_usd)}
                        </span>
                      )}
                    {comp.fits_budget !== null && comp.fits_budget !== undefined && (
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          comp.fits_budget
                            ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                            : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
                        }`}
                      >
                        {comp.fits_budget ? "Fits Test Budget" : "Exceeds Test Budget"}
                      </span>
                    )}
                    {comp.fits_deadline !== null && comp.fits_deadline !== undefined && (
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          comp.fits_deadline
                            ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
                            : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
                        }`}
                      >
                        {comp.fits_deadline ? "Fits Deadline" : "Misses Deadline"}
                      </span>
                    )}
                  </div>
                </div>
                <p className="mt-1.5 text-[11px] text-[var(--ink-secondary)]">
                  <strong>Varied:</strong> {comp.varied.join(", ")} ·{" "}
                  <strong>Held fixed:</strong> {comp.held_fixed.join(", ")}
                </p>
                {comp.decision_rule && (
                  <p className="mt-1 text-[var(--ink-primary)]">
                    <strong>Decision rule:</strong> {comp.decision_rule}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Analyzed A/B Tests */}
      {analyzedComparisons.length > 0 && (
        <div className="p-5 text-xs">
          <div className="mb-3 flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
            <Beaker className="h-4 w-4 text-[var(--accent-primary)]" />
            <span>Analyzed A/B Test Findings ({analyzedComparisons.length})</span>
          </div>
          <div className="space-y-2">
            {analyzedComparisons.map((comp, idx) => (
              <div
                key={comp.comparison_id ?? idx}
                className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/40 p-3"
              >
                <div className="font-mono text-[11px] font-semibold text-[var(--accent-primary)]">
                  {comp.comparison_id} · Arms: {comp.arms.join(", ")}
                </div>
                {comp.finding && (
                  <p className="mt-1 leading-relaxed text-[var(--ink-secondary)]">
                    {comp.finding}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Rationale & Margin-Aligned Citations */}
      <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] lg:grid-cols-12 lg:divide-x lg:divide-y-0">
        <div className="p-5 text-xs lg:col-span-7">
          <div className="mb-2 flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
            <FileText className="h-4 w-4 text-[var(--accent-primary)]" />
            <span>Allocation Rationale</span>
          </div>
          <p className="max-w-[65ch] leading-relaxed text-[var(--ink-secondary)]">
            {plan.rationale}
          </p>
        </div>

        <div className="bg-[var(--bg-subtle)]/40 p-5 text-xs lg:col-span-5">
          <div className="mb-2.5 flex items-center gap-1.5 font-semibold text-[var(--ink-primary)]">
            <Link2 className="h-4 w-4 text-[var(--state-pass-fg)]" />
            <span>
              Verified Citations ({plan.evidence_refs_json?.length ?? 0})
            </span>
          </div>
          <ul className="max-h-56 space-y-2 overflow-y-auto pr-1">
            {(plan.evidence_refs_json ?? []).map((ev, idx) => (
              <li key={`${ev.source_id}-${idx}`} className="flex items-start gap-2">
                <span className="shrink-0 rounded border border-[var(--border-hairline)] bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--ink-primary)]">
                  {ev.source_id}
                </span>
                <span className="text-[11px] leading-relaxed text-[var(--ink-secondary)]">
                  {ev.detail}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {/* Collapsible Plan Decision Snapshot */}
      {(plan.decision_metrics_json ?? []).length > 0 && (
        <div className="p-4 text-xs">
          <button
            type="button"
            onClick={() => setShowPlanMetrics((v) => !v)}
            className="inline-flex items-center gap-1.5 font-medium text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink-primary)]"
          >
            {showPlanMetrics ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
            <span>
              {showPlanMetrics ? "Hide" : "Show"} serialized plan metrics snapshot (
              {plan.decision_metrics_json?.length ?? 0})
            </span>
          </button>

          {showPlanMetrics && (
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full divide-y divide-[var(--border-hairline)] text-left text-[11px]">
                <thead className="bg-[var(--bg-subtle)]/50 text-[var(--ink-muted)]">
                  <tr>
                    <th className="px-3 py-2 font-medium">Placement</th>
                    <th className="px-3 py-2 font-medium">Primary Metric</th>
                    <th className="px-3 py-2 font-medium">Safety Metric</th>
                    <th className="px-3 py-2 font-medium">Guardrail</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)]">
                  {(plan.decision_metrics_json ?? []).map((dm, idx) => (
                    <tr key={`${dm.ad_variant_id}-${dm.scope.scope_id}-${idx}`}>
                      <td className="px-3 py-2 font-mono font-semibold text-[var(--ink-primary)]">
                        {dm.ad_variant_id} · {dm.scope.scope_id}
                      </td>
                      <td className="px-3 py-2">
                        <span className="mr-1.5 font-mono tabular-nums">
                          {dm.primary.value !== null && dm.primary.value !== undefined
                            ? `${dm.primary.value} ${dm.primary.unit}`
                            : "—"}
                        </span>
                        <MetricStatusPill status={dm.primary.status} />
                      </td>
                      <td className="px-3 py-2">
                        <span className="mr-1.5 font-mono tabular-nums">
                          {dm.secondary.value !== null && dm.secondary.value !== undefined
                            ? `${dm.secondary.value}${formatMetricUnitSuffix(dm.secondary.unit)}`
                            : "—"}
                        </span>
                        <MetricStatusPill status={dm.secondary.status} />
                      </td>
                      <td className="px-3 py-2">
                        <MeetsLimitPill
                          meetsLimit={dm.secondary.meets_limit}
                          operator={dm.secondary.operator}
                          limit={dm.secondary.limit}
                          unit={dm.secondary.unit}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
