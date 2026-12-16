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
  DollarSign,
  FileText,
  FlaskConical,
  Link2,
  ShieldCheck,
} from "lucide-react";
import { MeetsLimitPill, MetricStatusPill } from "@/components/GuardrailBadges";
import type {
  CampaignPlan,
  CaseContextResponse,
  PlacementMetricModel,
} from "@/lib/api";

const SLICE_PALETTE = [
  "#6366f1",
  "#0ea5e9",
  "#10b981",
  "#8b5cf6",
  "#14b8a6",
  "#f59e0b",
];

function formatUsd(val: number): string {
  return `$${val.toLocaleString("en-US", {
    minimumFractionDigits: Number.isInteger(val) ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
}

interface AllocationChartProps {
  context: CaseContextResponse;
  plan: CampaignPlan | null;
  effectiveBudgetUsd: number;
}

export function AllocationChart({
  context,
  plan,
  effectiveBudgetUsd,
}: AllocationChartProps) {
  const [mounted, setMounted] = useState(false);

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

    const barRow: Record<string, string | number> = { name: "Rollout Budget" };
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

  return (
    <section
      aria-label="Budget allocation and guardrail visualizer"
      className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
    >
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <DollarSign className="h-4 w-4 text-emerald-500" />
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Budget Reconciliation &amp; Cap Ceilings
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono dark:border-slate-700 dark:bg-slate-950">
            Allocated: <strong>{formatUsd(allocatedTotal)}</strong>
          </span>
          <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono dark:border-slate-700 dark:bg-slate-950">
            Unallocated: <strong>{formatUsd(unallocatedTotal)}</strong>
          </span>
          {plan && (
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                reconciles
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300"
                  : "border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300"
              }`}
            >
              <CheckCircle2 className="h-3 w-3" />
              {reconciles
                ? `Reconciles to ${formatUsd(effectiveBudgetUsd)}`
                : `Mismatch vs ${formatUsd(effectiveBudgetUsd)}`}
            </span>
          )}
        </div>
      </div>

      {/* Stacked Budget Reconciliation Bar */}
      <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
        <p className="mb-2 text-xs font-medium text-slate-600 dark:text-slate-300">
          Funded Rollout Split vs. Unallocated Reserve (Total Pool:{" "}
          <span className="font-mono font-semibold">{formatUsd(effectiveBudgetUsd)}</span>)
        </p>
        <div className="h-28 w-full">
          {mounted ? (
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart
                data={stackedBarData}
                layout="vertical"
                margin={{ top: 8, right: 16, left: 8, bottom: 8 }}
              >
                <XAxis
                  type="number"
                  domain={[0, Math.max(effectiveBudgetUsd, 1)]}
                  tickFormatter={(v) => `$${v}`}
                  tick={{ fontSize: 11, fill: "#94a3b8" }}
                />
                <YAxis
                  type="category"
                  dataKey="name"
                  width={100}
                  tick={{ fontSize: 11, fill: "#94a3b8" }}
                />
                <Tooltip
                  formatter={(value, name) => [formatUsd(Number(value)), String(name)]}
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    borderRadius: "0.75rem",
                    fontSize: "12px",
                    color: "#f8fafc",
                  }}
                />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                {sliceKeys.map((slice) => (
                  <Bar
                    key={slice.key}
                    dataKey={slice.key}
                    stackId="budget"
                    fill={slice.color}
                    radius={[2, 2, 2, 2]}
                  />
                ))}
                <Bar
                  dataKey="Unallocated Reserve"
                  stackId="budget"
                  fill="#64748b"
                  radius={[0, 4, 4, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-full animate-pulse rounded-lg bg-slate-200/70 dark:bg-slate-800/60" />
          )}
        </div>
      </div>

      {/* Cap Ceiling Utilization per Eligible Placement */}
      {capChartData.length > 0 && (
        <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
          <div className="mb-3 flex items-center justify-between">
            <p className="text-xs font-medium text-slate-600 dark:text-slate-300">
              Placement Spend vs. Effective Cap Ceilings (<code className="font-mono">scope</code>{" "}
              &amp; <code className="font-mono">ad_limit</code>)
            </p>
          </div>
          <div style={{ height: Math.max(150, capChartData.length * 46) }} className="w-full">
            {mounted ? (
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <BarChart
                  data={capChartData}
                  layout="vertical"
                  margin={{ top: 4, right: 16, left: 8, bottom: 4 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                  <XAxis
                    type="number"
                    tickFormatter={(v) => `$${v}`}
                    tick={{ fontSize: 11, fill: "#94a3b8" }}
                  />
                  <YAxis
                    type="category"
                    dataKey="placement"
                    width={175}
                    tick={{ fontSize: 11, fill: "#94a3b8" }}
                  />
                  <Tooltip
                    formatter={(value, name) => [formatUsd(Number(value)), String(name)]}
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      borderRadius: "0.75rem",
                      fontSize: "12px",
                      color: "#f8fafc",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: "11px" }} />
                  <Bar
                    dataKey="allocated"
                    name="Allocated Spend"
                    stackId="cap"
                    fill="#6366f1"
                    radius={[2, 0, 0, 2]}
                  />
                  <Bar
                    dataKey="headroom"
                    name="Remaining Cap Headroom"
                    stackId="cap"
                    fill="#cbd5e1"
                    radius={[0, 4, 4, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full animate-pulse rounded-lg bg-slate-200/70 dark:bg-slate-800/60" />
            )}
          </div>
        </div>
      )}

      {/* Allocation Rows + Guardrails */}
      {plan && (
        <div className="space-y-4">
          {allocations.length > 0 && (
            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {allocations.map((alloc, idx) => {
                const pm = placementByKey.get(
                  `${alloc.ad_variant_id}::${alloc.scope.scope_id}`,
                );
                return (
                  <div
                    key={`${alloc.ad_variant_id}-${alloc.scope.scope_id}-${idx}`}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                        {alloc.ad_variant_id} · {alloc.scope.scope_id}
                      </span>
                      <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">
                        {formatUsd(alloc.allocation_usd)}
                      </span>
                    </div>
                    {pm && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          Cap: {formatUsd(pm.effective_max_spend_usd)}
                        </span>
                        <MetricStatusPill status={pm.primary.status} label={`Primary: ${pm.primary.status}`} />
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
          )}

          {/* Explicit Proposed A/B Test Feasibility Callout (separate from rollout reconciliation) */}
          {proposedComparisons.length > 0 && (
            <div className="rounded-xl border border-cyan-300/80 bg-cyan-50/70 p-4 text-xs dark:border-cyan-500/40 dark:bg-cyan-950/40">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold text-cyan-950 dark:text-cyan-200">
                  <FlaskConical className="h-4 w-4 text-cyan-600 dark:text-cyan-400" />
                  Proposed A/B Test Feasibility (Evaluated Outside Rollout Reconciliation)
                </span>
                <span className="rounded-full border border-cyan-300 bg-white/80 px-2 py-0.5 text-[10px] font-semibold text-cyan-900 dark:border-cyan-500/40 dark:bg-cyan-900/50 dark:text-cyan-200">
                  Does not alter rollout sum
                </span>
              </div>

              <div className="mt-3 space-y-2.5">
                {proposedComparisons.map((comp, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-cyan-200/80 bg-white/80 p-3 dark:border-cyan-500/30 dark:bg-slate-950/60"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-slate-900 dark:text-white">
                        Arms: {comp.arms.join(" vs ")}
                      </span>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {comp.estimated_cost_usd !== null &&
                          comp.estimated_cost_usd !== undefined && (
                            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                              Est. Cost: {formatUsd(comp.estimated_cost_usd)}
                            </span>
                          )}
                        {comp.available_for_test_usd !== null &&
                          comp.available_for_test_usd !== undefined && (
                            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                              Available for Test: {formatUsd(comp.available_for_test_usd)}
                            </span>
                          )}
                        {comp.fits_budget !== null && comp.fits_budget !== undefined && (
                          <span
                            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                              comp.fits_budget
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                : "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                            }`}
                          >
                            {comp.fits_budget ? "Fits Test Budget" : "Exceeds Test Budget"}
                          </span>
                        )}
                        {comp.fits_deadline !== null && comp.fits_deadline !== undefined && (
                          <span
                            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                              comp.fits_deadline
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                : "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                            }`}
                          >
                            {comp.fits_deadline ? "Fits Deadline" : "Misses Deadline"}
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-300">
                      <strong>Varied:</strong> {comp.varied.join(", ")} ·{" "}
                      <strong>Held fixed:</strong> {comp.held_fixed.join(", ")}
                    </p>
                    {comp.decision_rule && (
                      <p className="mt-1 text-slate-800 dark:text-slate-200">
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
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <div className="flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                <Beaker className="h-4 w-4 text-indigo-500" />
                <span>Analyzed A/B Test Findings ({analyzedComparisons.length})</span>
              </div>
              <div className="mt-2.5 space-y-2">
                {analyzedComparisons.map((comp, idx) => (
                  <div
                    key={comp.comparison_id ?? idx}
                    className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="font-mono text-[11px] font-semibold text-indigo-600 dark:text-indigo-400">
                      {comp.comparison_id} · Arms: {comp.arms.join(", ")}
                    </div>
                    {comp.finding && (
                      <p className="mt-1 leading-relaxed text-slate-700 dark:text-slate-300">
                        {comp.finding}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Rationale & Evidence Refs */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                <FileText className="h-3.5 w-3.5 text-indigo-500" />
                <span>Allocation Rationale</span>
              </div>
              <p className="leading-relaxed text-slate-700 dark:text-slate-300">
                {plan.rationale}
              </p>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                <Link2 className="h-3.5 w-3.5 text-emerald-500" />
                <span>
                  Verified Evidence Citations ({plan.evidence_refs_json?.length ?? 0})
                </span>
              </div>
              <ul className="max-h-44 space-y-1.5 overflow-y-auto pr-1">
                {(plan.evidence_refs_json ?? []).map((ev, idx) => (
                  <li key={`${ev.source_id}-${idx}`} className="flex items-start gap-2">
                    <span className="shrink-0 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                      {ev.source_id}
                    </span>
                    <span className="text-[11px] text-slate-600 dark:text-slate-300">
                      {ev.detail}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {(plan.decision_metrics_json ?? []).length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950/60">
              <div className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
                <ShieldCheck className="h-3.5 w-3.5 text-sky-500" />
                <span>Plan Decision Metrics ({plan.decision_metrics_json?.length ?? 0})</span>
              </div>
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-[11px] dark:divide-slate-800">
                  <thead>
                    <tr className="text-slate-500 dark:text-slate-400">
                      <th className="py-1.5 pr-3">Placement</th>
                      <th className="py-1.5 pr-3">Primary</th>
                      <th className="py-1.5 pr-3">Secondary</th>
                      <th className="py-1.5">Guardrail</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {(plan.decision_metrics_json ?? []).map((dm, idx) => (
                      <tr key={`${dm.ad_variant_id}-${dm.scope.scope_id}-${idx}`}>
                        <td className="py-2 pr-3 font-mono font-semibold text-slate-800 dark:text-slate-200">
                          {dm.ad_variant_id} · {dm.scope.scope_id}
                        </td>
                        <td className="py-2 pr-3">
                          <span className="mr-1.5 font-mono">
                            {dm.primary.value !== null && dm.primary.value !== undefined
                              ? `${dm.primary.value} ${dm.primary.unit}`
                              : "null"}
                          </span>
                          <MetricStatusPill status={dm.primary.status} />
                        </td>
                        <td className="py-2 pr-3">
                          <span className="mr-1.5 font-mono">
                            {dm.secondary.value !== null && dm.secondary.value !== undefined
                              ? `${dm.secondary.value}${dm.secondary.unit === "pct" ? "%" : ` ${dm.secondary.unit}`}`
                              : "null"}
                          </span>
                          <MetricStatusPill
                            status={dm.secondary.status}
                            meetsLimit={dm.secondary.meets_limit}
                          />
                        </td>
                        <td className="py-2">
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
            </div>
          )}
        </div>
      )}
    </section>
  );
}
