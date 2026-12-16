"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowUpRight,
  Calendar,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  DollarSign,
  FolderKanban,
  Layers,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  fetchCampaigns,
  fetchCases,
  type CampaignSummary,
  type CaseListResponse,
  type CaseStatus,
  type CaseSummary,
} from "@/lib/api";

type StatusTab = "all" | CaseStatus;

const PAGE_LIMIT = 25;

function formatUsd(amount: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(amount);
}

function CaseStatusBadge({ item }: { item: CaseSummary }) {
  if (item.status === "completed") {
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          Completed
        </span>
        {item.verifier_passed === true && (
          <span className="inline-flex items-center gap-1 rounded-full border border-sky-300/80 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800 dark:border-sky-500/40 dark:bg-sky-950/60 dark:text-sky-300">
            <ShieldCheck className="h-3 w-3" />
            Verified
          </span>
        )}
        {item.verifier_passed === false && (
          <span className="inline-flex items-center gap-1 rounded-full border border-rose-300/80 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300">
            <ShieldAlert className="h-3 w-3" />
            Verify Failed
          </span>
        )}
      </div>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-300 bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
      <Clock className="h-3 w-3" />
      Unrun
    </span>
  );
}

export default function OverviewPage() {
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [casesData, setCasesData] = useState<CaseListResponse | null>(null);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>("");
  const [statusTab, setStatusTab] = useState<StatusTab>("all");
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isMissingDataset, setIsMissingDataset] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadOverview = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setErrorMessage(null);
      setIsMissingDataset(false);

      try {
        const [campaignsResp, casesResp] = await Promise.all([
          fetchCampaigns(signal),
          fetchCases(
            {
              campaignId: selectedCampaignId || undefined,
              status: statusTab === "all" ? undefined : statusTab,
              search: debouncedSearch || undefined,
              limit: PAGE_LIMIT,
              offset,
            },
            signal,
          ),
        ]);

        if (signal?.aborted) return;
        setCampaigns(campaignsResp.items);
        setCasesData(casesResp);
      } catch (err) {
        if (signal?.aborted) return;
        if (err instanceof ApiError) {
          setErrorMessage(err.detail);
          setIsMissingDataset(err.status === 503);
        } else {
          setErrorMessage(
            err instanceof Error ? err.message : "Failed to load campaigns and cases",
          );
        }
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [selectedCampaignId, statusTab, debouncedSearch, offset],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadOverview(controller.signal);
    return () => controller.abort();
  }, [loadOverview]);

  const kpis = useMemo(() => {
    const totalAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.total_cases, 0);
    const completedAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.completed_cases, 0);
    const unrunAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.unrun_cases, 0);
    const visibleBudget = (casesData?.items ?? []).reduce((acc, item) => acc + item.budget_usd, 0);

    return {
      totalCases: campaigns.length > 0 ? totalAcrossCampaigns : (casesData?.total ?? 0),
      completedCases:
        campaigns.length > 0 ? completedAcrossCampaigns : (casesData?.completed_count ?? 0),
      unrunCases: campaigns.length > 0 ? unrunAcrossCampaigns : (casesData?.unrun_count ?? 0),
      activeCampaigns: campaigns.length,
      visibleBudget,
    };
  }, [campaigns, casesData]);

  const totalFiltered = casesData?.total ?? 0;
  const currentStart = totalFiltered === 0 ? 0 : offset + 1;
  const currentEnd = Math.min(offset + PAGE_LIMIT, totalFiltered);
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_LIMIT < totalFiltered;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">
            Campaigns &amp; Allocation Cases
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Browse marketing spend requests, secondary guardrail thresholds, and completed trace
            status directly from the FastAPI backend.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadOverview()}
          disabled={loading}
          className="inline-flex items-center gap-2 self-start rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-xs transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* KPI Summary */}
      <section aria-label="KPI summary" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Total Cases</span>
            <Layers className="h-4 w-4 text-indigo-500" />
          </div>
          <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-900 dark:text-white">
            {kpis.totalCases}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Across {kpis.activeCampaigns} campaign{kpis.activeCampaigns === 1 ? "" : "s"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Completed Traces</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
          <p className="mt-2 text-2xl font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
            {kpis.completedCases}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Persisted in backend trace store
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Unrun Cases</span>
            <Clock className="h-4 w-4 text-amber-500" />
          </div>
          <p className="mt-2 text-2xl font-semibold tabular-nums text-amber-600 dark:text-amber-400">
            {kpis.unrunCases}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Ready for cutoff evaluation
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Page Budget Pool</span>
            <DollarSign className="h-4 w-4 text-sky-500" />
          </div>
          <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-900 dark:text-white">
            {formatUsd(kpis.visibleBudget)}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Sum across {casesData?.items.length ?? 0} visible cases
          </p>
        </div>
      </section>

      {/* Campaign Filter Pills */}
      {campaigns.length > 0 && (
        <section
          aria-label="Campaigns"
          className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
        >
          <div className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            <FolderKanban className="h-3.5 w-3.5" />
            <span>Campaigns ({campaigns.length})</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                setSelectedCampaignId("");
                setOffset(0);
              }}
              className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                selectedCampaignId === ""
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              All Campaigns
            </button>
            {campaigns.map((camp) => {
              const active = selectedCampaignId === camp.campaign_id;
              return (
                <button
                  key={camp.campaign_id}
                  type="button"
                  onClick={() => {
                    setSelectedCampaignId(active ? "" : camp.campaign_id);
                    setOffset(0);
                  }}
                  className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                >
                  <span>{camp.campaign_id}</span>
                  {camp.title && (
                    <span className="max-w-[180px] truncate opacity-80">· {camp.title}</span>
                  )}
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] tabular-nums ${
                      active
                        ? "bg-white/20 text-white"
                        : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                    }`}
                  >
                    {camp.completed_cases}/{camp.total_cases}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Filter Tabs + Search */}
      <section className="rounded-xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-1 dark:border-slate-700 dark:bg-slate-800">
            {(
              [
                { id: "all", label: "All Cases" },
                { id: "completed", label: "Completed" },
                { id: "unrun", label: "Unrun" },
              ] as const
            ).map((tab) => {
              const active = statusTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => {
                    setStatusTab(tab.id);
                    setOffset(0);
                  }}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "bg-white text-slate-900 shadow-xs dark:bg-slate-900 dark:text-white"
                      : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:max-w-xs">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search case_id or question…"
              aria-label="Search cases"
              className="w-full rounded-lg border border-slate-300 bg-white py-1.5 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </div>
        </div>

        {/* Error / Missing Dataset State */}
        {errorMessage && (
          <div className="p-6">
            <div className="rounded-xl border border-rose-300/70 bg-rose-50 p-4 text-sm text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200">
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600 dark:text-rose-400" />
                <div className="space-y-1.5">
                  <p className="font-semibold">
                    {isMissingDataset
                      ? "Backend dataset is not seeded yet"
                      : "Unable to load cases from backend"}
                  </p>
                  <p className="text-xs opacity-90">{errorMessage}</p>
                  {isMissingDataset && (
                    <p className="text-xs">
                      Run{" "}
                      <code className="rounded bg-rose-200/70 px-1.5 py-0.5 font-mono dark:bg-rose-900/70">
                        python3 scripts/seed_demo_data.py
                      </code>{" "}
                      in the repository root, then click Refresh.
                    </p>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Loading Skeleton */}
        {!errorMessage && loading && !casesData && (
          <div className="space-y-3 p-6">
            {[0, 1, 2, 3].map((idx) => (
              <div
                key={idx}
                className="h-16 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800/70"
              />
            ))}
          </div>
        )}

        {/* Cases Table */}
        {!errorMessage && casesData && (
          <>
            {casesData.items.length === 0 ? (
              <div className="px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
                No cases match the current filters.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-sm dark:divide-slate-800">
                  <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-3">Case / Campaign</th>
                      <th className="px-4 py-3">Question</th>
                      <th className="px-4 py-3">Objective &amp; Guardrail</th>
                      <th className="px-4 py-3">Budget</th>
                      <th className="px-4 py-3">Cutoff (as_of)</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Workbench</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {casesData.items.map((item) => {
                      const caseHref = `/cases/${encodeURIComponent(item.case_id)}`;
                      return (
                        <tr
                          key={item.case_id}
                          className="transition hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                        >
                          <td className="px-4 py-3.5 align-top whitespace-nowrap">
                            <Link
                              href={caseHref}
                              className="font-mono text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                            >
                              {item.case_id}
                            </Link>
                            <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                              {item.campaign_id}
                              {item.campaign_title ? ` · ${item.campaign_title}` : ""}
                            </div>
                          </td>

                          <td className="max-w-md px-4 py-3.5 align-top">
                            <Link
                              href={caseHref}
                              className="line-clamp-2 text-xs leading-relaxed text-slate-800 hover:text-indigo-600 dark:text-slate-200 dark:hover:text-indigo-400"
                            >
                              {item.question}
                            </Link>
                          </td>

                          <td className="px-4 py-3.5 align-top whitespace-nowrap">
                            <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                              {item.objective}
                            </span>
                            <div className="mt-1 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                              {item.secondary_metric} {item.secondary_operator}{" "}
                              {item.secondary_limit_pct}%
                            </div>
                          </td>

                          <td className="px-4 py-3.5 align-top font-mono text-xs font-semibold whitespace-nowrap text-slate-900 dark:text-slate-100">
                            {formatUsd(item.budget_usd)}
                          </td>

                          <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-600 dark:text-slate-300">
                            <div className="inline-flex items-center gap-1 font-mono">
                              <Calendar className="h-3 w-3 text-slate-400" />
                              {item.as_of}
                            </div>
                            <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                              due {item.decision_deadline}
                            </div>
                          </td>

                          <td className="px-4 py-3.5 align-top whitespace-nowrap">
                            <CaseStatusBadge item={item} />
                            {typeof item.retries_used === "number" && item.retries_used > 0 && (
                              <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                                {item.retries_used} verifier retr
                                {item.retries_used === 1 ? "y" : "ies"}
                              </div>
                            )}
                          </td>

                          <td className="px-4 py-3.5 align-top text-right whitespace-nowrap">
                            <Link
                              href={caseHref}
                              className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-900/60"
                            >
                              Open
                              <ArrowUpRight className="h-3.5 w-3.5" />
                            </Link>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {/* Pagination */}
            <div className="flex flex-col gap-3 border-t border-slate-200 px-4 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800 dark:text-slate-400">
              <span>
                Showing <strong className="text-slate-900 dark:text-white">{currentStart}</strong>–
                <strong className="text-slate-900 dark:text-white">{currentEnd}</strong> of{" "}
                <strong className="text-slate-900 dark:text-white">{totalFiltered}</strong> cases
              </span>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!hasPrev || loading}
                  onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!hasNext || loading}
                  onClick={() => setOffset((prev) => prev + PAGE_LIMIT)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
