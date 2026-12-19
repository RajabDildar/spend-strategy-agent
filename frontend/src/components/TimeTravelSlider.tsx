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

const DOT_COLORS: Record<MilestoneCategory, string> = {
  delivery: "bg-sky-600",
  outcome: "bg-emerald-600",
  secondary: "bg-amber-600",
  limit: "bg-violet-600",
  ab_test: "bg-teal-600",
  default_as_of: "bg-[var(--accent-primary)]",
  deadline: "bg-rose-600",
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
    push(ctx.default_as_of, "default_as_of", "Default Cutoff", "Request baseline as_of date");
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
            ? "Safety Metric Pending"
            : "Safety Metric Reported",
          `${sec.report_id} (${sec.metric})`,
        );
        if (sec.settles_on) {
          push(
            sec.settles_on,
            "secondary",
            "Safety Window Closes",
            `${sec.report_id} settles`,
          );
        }
      }
    }

    for (const lim of ctx.ad_limits?.all_visible ?? []) {
      push(
        lim.effective_on,
        "limit",
        "Spend Cap Effective",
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
  const progressPct = Math.min(100, Math.max(0, (currentSliderValue / totalDays) * 100));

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
      aria-label="Decision cutoff time-travel and run controls"
      className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5"
    >
      {/* Top Row: Explanation & Exact Date Picker */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <CalendarClock className="h-4 w-4 text-[var(--accent-primary)]" />
            <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
              Decision Cutoff Ruler (<code className="font-mono text-xs">as_of</code>)
            </h2>
            {isOverridden && (
              <span className="rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
                Simulated Date
              </span>
            )}
            {flippedCount > 0 && (
              <span className="rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-warn-fg)]">
                {flippedCount} metric{flippedCount === 1 ? "" : "s"} changed state
              </span>
            )}
          </div>
          <p className="max-w-[68ch] text-xs leading-relaxed text-[var(--ink-secondary)]">
            Evidence reported after <span className="font-mono font-medium text-[var(--ink-primary)]">{draftDate}</span> is excluded. Drag the playhead or click any milestone date to test metric settlement.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-xs font-medium text-[var(--ink-secondary)]">
            <span>Cutoff:</span>
            <input
              type="date"
              value={draftDate}
              min={minDate}
              max={maxDate}
              onChange={(e) => commitDateImmediate(e.target.value)}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 font-mono text-xs text-[var(--ink-primary)] tabular-nums"
            />
          </label>

          {isOverridden && (
            <button
              type="button"
              onClick={() => commitDateImmediate(context.default_as_of)}
              className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
            >
              <RotateCcw className="h-3 w-3" />
              Reset ({context.default_as_of})
            </button>
          )}

          {isContextLoading && (
            <span className="inline-flex items-center gap-1 text-xs text-[var(--accent-primary)]">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Updating…
            </span>
          )}
        </div>
      </div>

      {/* Horizontal Cutoff Ruler */}
      <div className="mt-5 space-y-3">
        <div className="relative pt-1">
          {/* Two-zone calibrated background track */}
          <div className="relative flex h-6 items-center">
            <div className="pointer-events-none absolute inset-x-0 h-1.5 overflow-hidden rounded-full bg-[var(--bg-muted)]">
              <div
                className="h-full bg-[var(--accent-primary)] transition-[width] duration-75"
                style={{ width: `${progressPct}%` }}
              />
            </div>

            <input
              type="range"
              aria-label="as_of date slider"
              min={0}
              max={totalDays}
              step={1}
              value={currentSliderValue}
              onChange={(e) => handleRangeChange(e.target.value)}
              className="cutoff-slider relative z-10 w-full cursor-pointer"
            />
          </div>

          {/* Milestone Marker Dots */}
          <div className="relative mt-1 h-4 w-full">
            {Array.from(groupedByDate.entries()).map(([dateStr, items]) => {
              const posPct = (dayDiff(minDate, dateStr) / totalDays) * 100;
              const primary = items[0];
              const dotClass = DOT_COLORS[primary.category];
              const isSelected = dateStr === draftDate;
              return (
                <button
                  key={dateStr}
                  type="button"
                  onClick={() => commitDateImmediate(dateStr)}
                  style={{ left: `${Math.min(98, Math.max(2, posPct))}%` }}
                  title={`${dateStr}: ${items.map((i) => `${i.label} (${i.detail})`).join(" · ")}`}
                  className="group absolute -translate-x-1/2 p-0.5 focus:outline-none"
                >
                  <span
                    className={`block h-2.5 w-2.5 rounded-full ring-2 transition-transform group-hover:scale-125 ${dotClass} ${
                      isSelected ? "scale-125 ring-[var(--accent-primary)]" : "ring-white"
                    }`}
                  />
                </button>
              );
            })}
          </div>

          <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
            <span className="font-mono tabular-nums">{minDate} (Included)</span>
            <span className="font-mono font-semibold text-[var(--accent-primary)] tabular-nums">
              Active Cutoff: {draftDate}
            </span>
            <span className="font-mono tabular-nums">{maxDate} (Excluded)</span>
          </div>
        </div>

        {/* Clean Milestone Jump Chips */}
        {milestones.length > 0 && (
          <div className="flex max-w-full flex-wrap items-center gap-1.5 pt-1">
            <span className="mr-1 text-[11px] font-medium text-[var(--ink-muted)]">
              Key dates:
            </span>
            {Array.from(groupedByDate.entries()).map(([dateStr, items]) => {
              const primary = items[0];
              const dotClass = DOT_COLORS[primary.category];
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
                  className={`inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                    active
                      ? "border-[var(--accent-primary)] bg-[var(--accent-primary)] text-white"
                      : "border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 text-[var(--ink-secondary)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      active ? "bg-white" : dotClass
                    }`}
                  />
                  <span className="font-mono tabular-nums">{dateStr}</span>
                  <span>· {labelSummary}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Execution & What-If Control Bar */}
      <div className="mt-5 flex flex-col gap-3 border-t border-[var(--border-hairline)] pt-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs font-medium text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1">
              <DollarSign className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
              What-If Budget:
            </span>
            <input
              type="number"
              min={0}
              step="10"
              value={budgetOverrideInput}
              onChange={(e) => onBudgetOverrideChange(e.target.value)}
              disabled={isStreaming}
              className="w-24 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 font-mono text-xs text-[var(--ink-primary)] tabular-nums disabled:opacity-50"
            />
          </label>
          {budgetOverridden && (
            <button
              type="button"
              onClick={() => onBudgetOverrideChange(String(context.request.budget_usd))}
              disabled={isStreaming}
              className="text-xs font-medium text-[var(--accent-primary)] hover:underline"
            >
              Reset (${context.request.budget_usd})
            </button>
          )}

          <div className="flex items-center gap-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 px-2.5 py-1">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-[var(--ink-secondary)]">
              <input
                type="checkbox"
                checked={hitlEnabled}
                onChange={(e) => onHitlEnabledChange(e.target.checked)}
                disabled={isStreaming}
                className="h-3.5 w-3.5 rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
              />
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--state-warn-fg)]" />
              <span>Human approval above $</span>
            </label>
            <input
              type="number"
              aria-label="HITL approval threshold in USD"
              min={0}
              step="10"
              value={approvalThresholdInput}
              onChange={(e) => onApprovalThresholdChange(e.target.value)}
              disabled={isStreaming || !hitlEnabled}
              className="w-20 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-xs text-[var(--ink-primary)] tabular-nums disabled:opacity-45"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isStreaming ? (
            <button
              type="button"
              onClick={onCancelStream}
              className="inline-flex items-center gap-2 rounded-lg bg-[var(--state-fail-fg)] px-4 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-90"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Cancel Run
            </button>
          ) : (
            <button
              type="button"
              onClick={onRunAgent}
              disabled={budgetInvalid || thresholdInvalid || isContextLoading}
              className="inline-flex items-center gap-2 rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[var(--accent-primary-hover)] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              Run Spend Agent
            </button>
          )}
        </div>
      </div>

      {/* HTTP 429 Rate Limit Notice */}
      {streamStatus === "rate_limited" && rateLimitInfo && (
        <div
          role="alert"
          className="mt-4 flex flex-col gap-2 rounded-lg border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-3 text-xs text-[var(--state-warn-fg)] sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <p className="font-semibold">Public Demo Rate Limit Reached</p>
              <p className="mt-0.5 opacity-90">{rateLimitInfo.message}</p>
            </div>
          </div>
          {retryCountdownSeconds !== null && (
            <div className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-[var(--state-warn-border)] bg-white px-2.5 py-1 font-mono text-[11px] font-semibold tabular-nums">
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
