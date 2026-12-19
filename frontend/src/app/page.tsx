"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { FeaturedScenarios } from "@/components/FeaturedScenarios";
import { OverviewExplainer } from "@/components/OverviewExplainer";
import {
  ApiError,
  fetchCampaigns,
  fetchCases,
  type CampaignSummary,
  type CaseListResponse,
  type CaseStatus,
  type CaseSummary,
} from "@/lib/api";
import {
  formatGuardrailRule,
  formatNumber,
  formatObjectiveLabel,
  formatUsd,
} from "@/lib/formatters";

type StatusTab = "all" | CaseStatus;

const PAGE_LIMIT = 25;

function CaseStatusBadge({ item }: { item: CaseSummary }) {
  if (item.status === "completed") {
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-pass-fg)]">
          <CheckCircle2 className="h-3 w-3" />
          Audited
        </span>
        {item.verifier_passed === true && (
          <span className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
            <ShieldCheck className="h-3 w-3" />
            Verified
          </span>
        )}
        {item.verifier_passed === false && (
          <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--state-fail-fg)]">
            <ShieldAlert className="h-3 w-3" />
            Needs Fix
          </span>
        )}
      </div>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
      <Clock className="h-3 w-3" />
      Ready to Run
    </span>
  );
}

export default function OverviewPage() {
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [casesData, setCasesData] = useState<CaseListResponse | null>(null);
  const [featuredPool, setFeaturedPool] = useState<CaseSummary[]>([]);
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
        if (!selectedCampaignId && statusTab === "all" && !debouncedSearch && offset === 0) {
          setFeaturedPool(casesResp.items);
        }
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

  const catalogTotals = useMemo(() => {
    const totalAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.total_cases, 0);
    const completedAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.completed_cases, 0);
    const unrunAcrossCampaigns = campaigns.reduce((acc, c) => acc + c.unrun_cases, 0);

    return {
      totalCases: campaigns.length > 0 ? totalAcrossCampaigns : (casesData?.total ?? 0),
      completedCases:
        campaigns.length > 0 ? completedAcrossCampaigns : (casesData?.completed_count ?? 0),
      unrunCases: campaigns.length > 0 ? unrunAcrossCampaigns : (casesData?.unrun_count ?? 0),
      activeCampaigns: campaigns.length,
    };
  }, [campaigns, casesData]);

  const totalFiltered = casesData?.total ?? 0;
  const currentStart = totalFiltered === 0 ? 0 : offset + 1;
  const currentEnd = Math.min(offset + PAGE_LIMIT, totalFiltered);
  const hasPrev = offset > 0;
  const hasNext = offset + PAGE_LIMIT < totalFiltered;
  const hasActiveFilters =
    selectedCampaignId !== "" || statusTab !== "all" || debouncedSearch !== "";

  return (
    <div className="space-y-8">
      <OverviewExplainer />

      <FeaturedScenarios cases={featuredPool} />

      {/* Case Directory */}
      <section
        aria-label="All campaign cases"
        className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]"
      >
        {/* Directory Heading & Catalog Summary Line */}
        <div className="flex flex-col gap-1 border-b border-[var(--border-hairline)] px-4 py-3.5 sm:flex-row sm:items-baseline sm:justify-between">
          <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
            Case Directory
          </h2>
          <p className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
            {formatNumber(catalogTotals.totalCases)} cases ·{" "}
            {formatNumber(catalogTotals.completedCases)} audited ·{" "}
            {formatNumber(catalogTotals.unrunCases)} ready ·{" "}
            {formatNumber(catalogTotals.activeCampaigns)} campaigns
          </p>
        </div>

        {/* Filter & Search Toolbar */}
        <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2.5">
            {/* Status Filter Tabs */}
            <div
              role="group"
              aria-label="Filter by status"
              className="inline-flex rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-0.5"
            >
              {(
                [
                  { id: "all", label: "All" },
                  { id: "unrun", label: "Ready to Run" },
                  { id: "completed", label: "Audited" },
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
                    className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                      active
                        ? "bg-[var(--accent-primary)] text-white"
                        : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {/* Campaign Select */}
            {campaigns.length > 0 && (
              <select
                aria-label="Filter by campaign"
                value={selectedCampaignId}
                onChange={(e) => {
                  setSelectedCampaignId(e.target.value);
                  setOffset(0);
                }}
                className="w-full min-w-0 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--ink-primary)] sm:w-auto sm:max-w-xs"
              >
                <option value="">All Campaigns ({campaigns.length})</option>
                {campaigns.map((camp) => (
                  <option key={camp.campaign_id} value={camp.campaign_id}>
                    {camp.campaign_id}
                    {camp.title ? ` — ${camp.title}` : ""} ({camp.completed_cases}/
                    {camp.total_cases})
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 sm:w-64 sm:flex-initial">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ink-muted)]" />
              <input
                type="search"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search case ID or question…"
                aria-label="Search cases"
                className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] py-1.5 pr-3 pl-8 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
              />
            </div>

            <button
              type="button"
              onClick={() => void loadOverview()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        {/* Error / Missing Dataset State */}
        {errorMessage && (
          <div className="p-6">
            <div
              role="alert"
              className="rounded-xl border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-4 text-xs text-[var(--state-fail-fg)]"
            >
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <div className="space-y-1.5">
                  <p className="font-semibold">
                    {isMissingDataset
                      ? "Demo dataset has not been seeded yet"
                      : "Unable to reach backend API"}
                  </p>
                  <p className="opacity-90">{errorMessage}</p>
                  {isMissingDataset && (
                    <p>
                      Run{" "}
                      <code className="rounded bg-white/80 px-1.5 py-0.5 font-mono">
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
          <div className="divide-y divide-[var(--border-hairline)] p-4">
            {[0, 1, 2, 3, 4].map((idx) => (
              <div key={idx} className="py-3.5">
                <div className="h-10 animate-pulse rounded-md bg-[var(--bg-subtle)]" />
              </div>
            ))}
          </div>
        )}

        {/* Cases List / Table */}
        {!errorMessage && casesData && (
          <>
            {casesData.items.length === 0 ? (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-medium text-[var(--ink-primary)]">
                  No matching cases found
                </p>
                <p className="mt-1 text-xs text-[var(--ink-muted)]">
                  Try clearing your campaign filter or search query.
                </p>
                {hasActiveFilters && (
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedCampaignId("");
                      setStatusTab("all");
                      setSearchInput("");
                      setDebouncedSearch("");
                      setOffset(0);
                    }}
                    className="mt-3 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
                  >
                    Clear All Filters
                  </button>
                )}
              </div>
            ) : (
              <>
                {/* Mobile Stacked Proof-Sheet Rows (< 768px) */}
                <div className="divide-y divide-[var(--border-hairline)] md:hidden">
                  {casesData.items.map((item) => {
                    const caseHref = `/cases/${encodeURIComponent(item.case_id)}`;
                    return (
                      <div key={item.case_id} className="space-y-2.5 p-4 text-xs">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <Link
                              href={caseHref}
                              className="font-mono text-xs font-semibold text-[var(--accent-primary)] hover:underline"
                            >
                              {item.case_id}
                            </Link>
                            <p className="mt-0.5 truncate text-[11px] text-[var(--ink-muted)]">
                              {item.campaign_title ?? item.campaign_id}
                            </p>
                          </div>
                          <Link
                            href={caseHref}
                            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:border-[var(--accent-primary)] hover:bg-[var(--accent-tint)] hover:text-[var(--accent-primary)]"
                          >
                            Inspect
                            <ArrowRight className="h-3 w-3" />
                          </Link>
                        </div>

                        <Link
                          href={caseHref}
                          className="block leading-relaxed text-[var(--ink-primary)] hover:text-[var(--accent-primary)]"
                        >
                          {item.question}
                        </Link>

                        <div className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-[var(--border-hairline)] pt-2.5 text-[11px]">
                          <div>
                            <span className="block text-[var(--ink-muted)]">Goal &amp; Safety</span>
                            <span className="font-medium text-[var(--ink-primary)]">
                              {formatObjectiveLabel(item.objective)}
                            </span>
                            <span className="block text-[var(--ink-muted)]">
                              {formatGuardrailRule(
                                item.secondary_metric,
                                item.secondary_operator,
                                item.secondary_limit_pct,
                              )}
                            </span>
                          </div>
                          <div className="text-right">
                            <span className="block text-[var(--ink-muted)]">Budget &amp; Cutoff</span>
                            <span className="font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                              {formatUsd(item.budget_usd)}
                            </span>
                            <span className="block font-mono text-[var(--ink-muted)] tabular-nums">
                              {item.as_of}
                            </span>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                          <CaseStatusBadge item={item} />
                          {typeof item.retries_used === "number" && item.retries_used > 0 && (
                            <span className="text-[11px] text-[var(--ink-muted)]">
                              {item.retries_used} verifier retr
                              {item.retries_used === 1 ? "y" : "ies"}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* Desktop Table (>= 768px) */}
                <div className="hidden overflow-x-auto md:block">
                  <table className="min-w-full divide-y divide-[var(--border-hairline)] text-left text-xs">
                    <thead className="bg-[var(--bg-subtle)]/50 text-[11px] font-medium tracking-wide text-[var(--ink-muted)] uppercase">
                      <tr>
                        <th className="px-4 py-3">Case</th>
                        <th className="px-4 py-3">Decision Question</th>
                        <th className="px-4 py-3">Goal &amp; Safety Limit</th>
                        <th className="px-4 py-3 text-right">Budget</th>
                        <th className="px-4 py-3">Cutoff (as_of)</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3 text-right">Workbench</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {casesData.items.map((item) => {
                        const caseHref = `/cases/${encodeURIComponent(item.case_id)}`;
                        return (
                          <tr
                            key={item.case_id}
                            className="transition-colors hover:bg-[var(--bg-subtle)]/50"
                          >
                            <td className="px-4 py-3.5 align-top whitespace-nowrap">
                              <Link
                                href={caseHref}
                                className="font-mono text-xs font-semibold text-[var(--accent-primary)] hover:underline"
                              >
                                {item.case_id}
                              </Link>
                              <div className="mt-0.5 max-w-[170px] truncate text-[11px] text-[var(--ink-muted)]">
                                {item.campaign_title ?? item.campaign_id}
                              </div>
                            </td>

                            <td className="max-w-md px-4 py-3.5 align-top">
                              <Link
                                href={caseHref}
                                className="line-clamp-2 text-xs leading-relaxed text-[var(--ink-primary)] hover:text-[var(--accent-primary)]"
                              >
                                {item.question}
                              </Link>
                            </td>

                            <td className="px-4 py-3.5 align-top whitespace-nowrap">
                              <div className="font-medium text-[var(--ink-primary)]">
                                {formatObjectiveLabel(item.objective)}
                              </div>
                              <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                                {formatGuardrailRule(
                                  item.secondary_metric,
                                  item.secondary_operator,
                                  item.secondary_limit_pct,
                                )}
                              </div>
                            </td>

                            <td className="px-4 py-3.5 text-right align-top font-mono font-semibold whitespace-nowrap tabular-nums text-[var(--ink-primary)]">
                              {formatUsd(item.budget_usd)}
                            </td>

                            <td className="px-4 py-3.5 align-top whitespace-nowrap">
                              <div className="font-mono text-[var(--ink-primary)] tabular-nums">
                                {item.as_of}
                              </div>
                              <div className="mt-0.5 font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                                due {item.decision_deadline}
                              </div>
                            </td>

                            <td className="px-4 py-3.5 align-top whitespace-nowrap">
                              <CaseStatusBadge item={item} />
                              {typeof item.retries_used === "number" && item.retries_used > 0 && (
                                <div className="mt-1 text-[11px] text-[var(--ink-muted)]">
                                  {item.retries_used} verifier retr
                                  {item.retries_used === 1 ? "y" : "ies"}
                                </div>
                              )}
                            </td>

                            <td className="px-4 py-3.5 text-right align-top whitespace-nowrap">
                              <Link
                                href={caseHref}
                                className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:border-[var(--accent-primary)] hover:bg-[var(--accent-tint)] hover:text-[var(--accent-primary)]"
                              >
                                Inspect
                                <ArrowRight className="h-3 w-3" />
                              </Link>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {/* Pagination */}
            <div className="flex flex-col gap-3 border-t border-[var(--border-hairline)] px-4 py-3 text-xs text-[var(--ink-secondary)] sm:flex-row sm:items-center sm:justify-between">
              <span className="tabular-nums">
                Showing <strong className="text-[var(--ink-primary)]">{currentStart}</strong>–
                <strong className="text-[var(--ink-primary)]">{currentEnd}</strong> of{" "}
                <strong className="text-[var(--ink-primary)]">{totalFiltered}</strong> cases
              </span>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!hasPrev || loading}
                  onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Previous
                </button>
                <button
                  type="button"
                  disabled={!hasNext || loading}
                  onClick={() => setOffset((prev) => prev + PAGE_LIMIT)}
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-40"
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
