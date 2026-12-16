"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  DollarSign,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  Square,
  Timer,
} from "lucide-react";
import type { RateLimitInfo, StreamStatus } from "@/hooks/useAllocateStream";
import type { CaseContextResponse } from "@/lib/api";

export type MilestoneCategory =
  | "delivery"
  | "outcome"
  | "secondary"
  | "limit"
  | "ab_test"
  | "default_as_of"
  | "deadline";

export interface TimelineMilestone {
  date: string;
  category: MilestoneCategory;
  label: string;
  detail: string;
}

const MS_PER_DAY = 86_400_000;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function parseUtcDayMs(isoDate: string): number | null {
  if (!ISO_DATE_RE.test(isoDate)) return null;
  const [y, m, d] = isoDate.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
}

function formatUtcDayIso(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

function addDays(isoDate: string, days: number): string {
  const ms = parseUtcDayMs(isoDate);
  if (ms === null) return isoDate;
  return formatUtcDayIso(ms + days * MS_PER_DAY);
}

function dayDiff(startIso: string, endIso: string): number {
  const a = parseUtcDayMs(startIso);
  const b = parseUtcDayMs(endIso);
  if (a === null || b === null) return 0;
  return Math.round((b - a) / MS_PER_DAY);
}

const CATEGORY_STYLE: Record<
  MilestoneCategory,
  { dot: string; badge: string; shortLabel: string }
> = {
  delivery: {
    dot: "bg-sky-500",
    badge:
      "border-sky-300/80 bg-sky-50 text-sky-800 dark:border-sky-500/40 dark:bg-sky-950/60 dark:text-sky-300",
    shortLabel: "Delivery",
  },
  outcome: {
    dot: "bg-emerald-500",
    badge:
      "border-emerald-300/80 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300",
    shortLabel: "Outcome",
  },
  secondary: {
    dot: "bg-amber-500",
    badge:
      "border-amber-300/80 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-300",
    shortLabel: "Secondary",
  },
  limit: {
    dot: "bg-purple-500",
    badge:
      "border-purple-300/80 bg-purple-50 text-purple-800 dark:border-purple-500/40 dark:bg-purple-950/60 dark:text-purple-300",
    shortLabel: "Ad Limit",
  },
  ab_test: {
    dot: "bg-cyan-500",
    badge:
      "border-cyan-300/80 bg-cyan-50 text-cyan-800 dark:border-cyan-500/40 dark:bg-cyan-950/60 dark:text-cyan-300",
    shortLabel: "A/B Test",
  },
  default_as_of: {
    dot: "bg-indigo-600",
    badge:
      "border-indigo-400 bg-indigo-50 text-indigo-900 dark:border-indigo-400/60 dark:bg-indigo-950/70 dark:text-indigo-200",
    shortLabel: "Default as_of",
  },
  deadline: {
    dot: "bg-rose-500",
    badge:
      "border-rose-300/80 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300",
    shortLabel: "Deadline",
  },
};

export function extractTimelineMilestones(
  contexts: CaseContextResponse[],
): TimelineMilestone[] {
  const seen = new Set<string>();
  const milestones: TimelineMilestone[] = [];

  const push = (
    date: string | null | undefined,
    category: MilestoneCategory,
    label: string,
    detail: string,
  ) => {
    if (!date || !ISO_DATE_RE.test(date)) return;
    const key = `${date}|${category}|${label}`;
    if (seen.has(key)) return;
    seen.add(key);
    milestones.push({ date, category, label, detail });
  };

  for (const ctx of contexts) {
    push(ctx.default_as_of, "default_as_of", "Default as_of", "CSV baseline cutoff");
    push(
      ctx.request.decision_deadline,
      "deadline",
      "Decision Deadline",
      "Campaign decision deadline",
    );

    for (const deliv of ctx.client_deliveries ?? []) {
      push(
        deliv.delivery_date,
        "delivery",
        "Ad Delivery",
        `${deliv.ad_id} (${deliv.delivery_id})`,
      );
      for (const out of deliv.outcome_reports ?? []) {
        push(
          out.reported_on,
          "outcome",
          "Outcome Reported",
          `${out.report_id} (${out.event})`,
        );
        if (out.settles_on) {
          push(
            out.settles_on,
            "outcome",
            "Outcome Settles",
            `${out.report_id} settlement`,
          );
        }
      }
      for (const sec of deliv.secondary_reports ?? []) {
        push(
          sec.reported_on,
          "secondary",
          sec.numerator === null || sec.numerator === undefined
            ? "Secondary Pending"
            : "Secondary Reported",
          `${sec.report_id} (${sec.metric})`,
        );
        if (sec.settles_on) {
          push(
            sec.settles_on,
            "secondary",
            "Secondary Settles",
            `${sec.report_id} window closes`,
          );
        }
      }
    }

    for (const lim of ctx.ad_limits?.all_visible ?? []) {
      push(
        lim.effective_on,
        "limit",
        "Ad Limit Effective",
        `${lim.limit_id} (${lim.ad_id})`,
      );
    }

    for (const ab of ctx.ab_tests ?? []) {
      push(ab.reported_on, "ab_test", "A/B Test Reported", ab.comparison_id);
    }
  }

  return milestones.sort((a, b) => a.date.localeCompare(b.date));
}

interface TimeTravelSliderProps {
  context: CaseContextResponse;
  discoveredContexts: CaseContextResponse[];
  selectedAsOf: string;
  isContextLoading: boolean;
  flippedCount: number;
  budgetOverrideInput: string;
  onBudgetOverrideChange: (value: string) => void;
  hitlEnabled: boolean;
  onHitlEnabledChange: (enabled: boolean) => void;
  approvalThresholdInput: string;
  onApprovalThresholdChange: (value: string) => void;
  onAsOfChange: (nextAsOf: string) => void;
  onRunAgent: () => void;
  onCancelStream: () => void;
  streamStatus: StreamStatus;
  rateLimitInfo: RateLimitInfo | null;
  retryCountdownSeconds: number | null;
}

export function TimeTravelSlider({
  context,
  discoveredContexts,
  selectedAsOf,
  isContextLoading,
  flippedCount,
  budgetOverrideInput,
  onBudgetOverrideChange,
  hitlEnabled,
  onHitlEnabledChange,
  approvalThresholdInput,
  onApprovalThresholdChange,
  onAsOfChange,
  onRunAgent,
  onCancelStream,
  streamStatus,
  rateLimitInfo,
  retryCountdownSeconds,
}: TimeTravelSliderProps) {
  const [draftDate, setDraftDate] = useState(selectedAsOf);
  const debounceRef = useRef<number | null>(null);

  useEffect(() => {
    setDraftDate(selectedAsOf);
  }, [selectedAsOf]);

  useEffect(() => {
    return () => {
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
    };
  }, []);

  const milestones = useMemo(
    () => extractTimelineMilestones(discoveredContexts),
    [discoveredContexts],
  );

  const { minDate, maxDate, totalDays, groupedByDate } = useMemo(() => {
    const allDates = [
      ...milestones.map((m) => m.date),
      context.default_as_of,
      selectedAsOf,
    ].filter((d) => ISO_DATE_RE.test(d));

    const sorted = [...new Set(allDates)].sort();
    const earliest = sorted[0] ?? context.default_as_of;
    const latest = sorted[sorted.length - 1] ?? context.default_as_of;

    const minD = addDays(earliest, -1);
    const maxD = addDays(latest, 1);
    const span = Math.max(1, dayDiff(minD, maxD));

    const grouped = new Map<string, TimelineMilestone[]>();
    for (const m of milestones) {
      const existing = grouped.get(m.date);
      if (existing) {
        existing.push(m);
      } else {
        grouped.set(m.date, [m]);
      }
    }

    return {
      minDate: minD,
      maxDate: maxD,
      totalDays: span,
      groupedByDate: grouped,
    };
  }, [milestones, context.default_as_of, selectedAsOf]);

  const currentSliderValue = Math.min(
    totalDays,
    Math.max(0, dayDiff(minDate, draftDate)),
  );

  const commitDateImmediate = (nextDate: string) => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    setDraftDate(nextDate);
    if (ISO_DATE_RE.test(nextDate)) {
      onAsOfChange(nextDate);
    }
  };

  const handleRangeChange = (rawDayIndex: string) => {
    const offset = Number(rawDayIndex);
    const nextDate = addDays(minDate, offset);
    setDraftDate(nextDate);

    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
    }
    debounceRef.current = window.setTimeout(() => {
      onAsOfChange(nextDate);
    }, 140);
  };

  const isStreaming = streamStatus === "streaming";
  const isOverridden = selectedAsOf !== context.default_as_of;
  const parsedBudget = Number(budgetOverrideInput);
  const budgetInvalid =
    budgetOverrideInput.trim() === "" ||
    !Number.isFinite(parsedBudget) ||
    parsedBudget < 0;
  const budgetOverridden =
    !budgetInvalid &&
    Math.round(parsedBudget * 100) !== Math.round(context.request.budget_usd * 100);
  const parsedThreshold = Number(approvalThresholdInput);
  const thresholdInvalid =
    hitlEnabled &&
    (approvalThresholdInput.trim() === "" ||
      !Number.isFinite(parsedThreshold) ||
      parsedThreshold < 0);

  return (
    <section
      aria-label="Time travel and execution controls"
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80"
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <CalendarClock className="h-4 w-4 text-indigo-500" />
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Temporal Cutoff Time-Travel (<code className="font-mono">as_of</code>)
            </h2>
            {isOverridden && (
              <span className="rounded-full border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300">
                Time-Travel Override Active
              </span>
            )}
            {flippedCount > 0 && (
              <span className="rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-300">
                {flippedCount} metric{flippedCount === 1 ? "" : "s"} flipped status
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Slide across delivery, outcome publication, and secondary review settlement dates to
            inspect metric state transitions before running the spend agent.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Cutoff:</span>
            <input
              type="date"
              value={draftDate}
              min={minDate}
              max={maxDate}
              onChange={(e) => commitDateImmediate(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </label>

          {isOverridden && (
            <button
              type="button"
              onClick={() => commitDateImmediate(context.default_as_of)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset ({context.default_as_of})
            </button>
          )}

          {isContextLoading && (
            <span className="inline-flex items-center gap-1 text-xs text-indigo-600 dark:text-indigo-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Updating…
            </span>
          )}
        </div>
      </div>

      {/* Horizontal Slider + Marker Dots */}
      <div className="mt-5 space-y-3">
        <div className="relative pt-2 pb-1">
          <input
            type="range"
            aria-label="as_of date slider"
            min={0}
            max={totalDays}
            step={1}
            value={currentSliderValue}
            onChange={(e) => handleRangeChange(e.target.value)}
            className="h-2 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600 dark:bg-slate-800"
          />

          {/* Milestone markers positioned along slider track */}
          <div className="relative mt-2 h-4 w-full">
            {Array.from(groupedByDate.entries()).map(([dateStr, items]) => {
              const posPct = (dayDiff(minDate, dateStr) / totalDays) * 100;
              const primary = items[0];
              const style = CATEGORY_STYLE[primary.category];
              const isSelected = dateStr === draftDate;
              return (
                <button
                  key={dateStr}
                  type="button"
                  onClick={() => commitDateImmediate(dateStr)}
                  style={{ left: `${Math.min(98, Math.max(2, posPct))}%` }}
                  title={`${dateStr}: ${items.map((i) => `${i.label} (${i.detail})`).join(" | ")}`}
                  className="group absolute -translate-x-1/2 focus:outline-none"
                >
                  <span
                    className={`block h-2.5 w-2.5 rounded-full ring-2 transition-transform group-hover:scale-125 ${
                      style.dot
                    } ${
                      isSelected
                        ? "scale-125 ring-indigo-500 dark:ring-white"
                        : "ring-white dark:ring-slate-900"
                    }`}
                  />
                </button>
              );
            })}
          </div>

          <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-slate-500 dark:text-slate-400">
            <span>{minDate}</span>
            <span className="font-semibold text-indigo-600 dark:text-indigo-400">
              Active as_of: {draftDate}
            </span>
            <span>{maxDate}</span>
          </div>
        </div>

        {/* Clickable Milestone Timeline Pills */}
        {milestones.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="mr-1 text-[11px] font-medium text-slate-500 dark:text-slate-400">
              Timeline events:
            </span>
            {Array.from(groupedByDate.entries()).map(([dateStr, items]) => {
              const primary = items[0];
              const style = CATEGORY_STYLE[primary.category];
              const active = dateStr === draftDate;
              const labelSummary =
                items.length === 1
                  ? primary.label
                  : `${primary.label} +${items.length - 1}`;
              return (
                <button
                  key={dateStr}
                  type="button"
                  onClick={() => commitDateImmediate(dateStr)}
                  title={items.map((i) => `${i.label}: ${i.detail}`).join("\n")}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                    active
                      ? "border-indigo-600 bg-indigo-600 text-white shadow-xs"
                      : `${style.badge} hover:opacity-90`
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      active ? "bg-white" : style.dot
                    }`}
                  />
                  <span className="font-mono">{dateStr}</span>
                  <span>· {labelSummary}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Budget What-If + Run Spend Agent Controls */}
      <div className="mt-5 flex flex-col gap-3 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
            <span className="inline-flex items-center gap-1">
              <DollarSign className="h-3.5 w-3.5 text-slate-400" />
              Budget What-If (USD):
            </span>
            <input
              type="number"
              min={0}
              step="10"
              value={budgetOverrideInput}
              onChange={(e) => onBudgetOverrideChange(e.target.value)}
              disabled={isStreaming}
              className="w-28 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:outline-none disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </label>
          {budgetOverridden && (
            <button
              type="button"
              onClick={() => onBudgetOverrideChange(String(context.request.budget_usd))}
              disabled={isStreaming}
              className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Reset (${context.request.budget_usd})
            </button>
          )}

          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1 dark:border-slate-800 dark:bg-slate-950">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={hitlEnabled}
                onChange={(e) => onHitlEnabledChange(e.target.checked)}
                disabled={isStreaming}
                className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              <ShieldCheck className="h-3.5 w-3.5 text-amber-500" />
              <span>Approval Gate &gt; $</span>
            </label>
            <input
              type="number"
              aria-label="HITL approval threshold in USD"
              min={0}
              step="10"
              value={approvalThresholdInput}
              onChange={(e) => onApprovalThresholdChange(e.target.value)}
              disabled={isStreaming || !hitlEnabled}
              className="w-20 rounded-lg border border-slate-300 bg-white px-2 py-1 font-mono text-xs text-slate-900 focus:border-indigo-500 focus:outline-none disabled:opacity-45 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {isStreaming ? (
            <button
              type="button"
              onClick={onCancelStream}
              className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-rose-700"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Cancel Stream
            </button>
          ) : (
            <button
              type="button"
              onClick={onRunAgent}
              disabled={budgetInvalid || thresholdInvalid || isContextLoading}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              Run Spend Agent
            </button>
          )}
        </div>
      </div>

      {/* HTTP 429 Friendly Rate Limit Banner */}
      {streamStatus === "rate_limited" && rateLimitInfo && (
        <div
          role="alert"
          className="mt-4 flex flex-col gap-2 rounded-xl border border-amber-300/80 bg-amber-50 p-3.5 text-xs text-amber-900 sm:flex-row sm:items-center sm:justify-between dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-200"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <div>
              <p className="font-semibold">Demo Rate Limit Reached (HTTP 429)</p>
              <p className="mt-0.5 opacity-90">{rateLimitInfo.message}</p>
            </div>
          </div>
          {retryCountdownSeconds !== null && (
            <div className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-amber-300 bg-white/80 px-2.5 py-1 font-mono text-[11px] font-semibold dark:border-amber-500/40 dark:bg-amber-900/50">
              <Timer className="h-3.5 w-3.5" />
              {retryCountdownSeconds > 0
                ? `Retry in ${retryCountdownSeconds}s`
                : "Ready to retry"}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
