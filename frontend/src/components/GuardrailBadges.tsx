"use client";

import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  HelpCircle,
  MinusCircle,
  Sparkles,
} from "lucide-react";
import type { MetricStatus } from "@/lib/api";

const STATUS_SHORT_LABEL: Record<MetricStatus, string> = {
  confirmed: "Settled",
  pending: "Pending",
  partial_window: "Partial Window",
  projected: "Projected",
  unavailable: "No Data",
};

export function formatMetricStatusLabel(status: MetricStatus): string {
  return STATUS_SHORT_LABEL[status] ?? status;
}

export function formatMetricUnitSuffix(unit?: string): string {
  if (!unit || unit === "pct" || unit === "%" || unit === "percent") {
    return "%";
  }
  return ` ${unit}`;
}

interface MetricStatusPillProps {
  status: MetricStatus;
  meetsLimit?: boolean | null;
  label?: string;
}

export function MetricStatusPill({
  status,
  label,
}: MetricStatusPillProps) {
  const displayLabel = label ?? formatMetricStatusLabel(status);

  if (status === "confirmed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--state-pass-fg)]">
        <CheckCircle2 className="h-3 w-3" />
        <span>{displayLabel}</span>
      </span>
    );
  }

  if (status === "pending" || status === "partial_window") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--state-warn-fg)]">
        <Clock className="h-3 w-3" />
        <span>{displayLabel}</span>
      </span>
    );
  }

  if (status === "projected") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
        <Sparkles className="h-3 w-3" />
        <span>{displayLabel}</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
      <MinusCircle className="h-3 w-3" />
      <span>{displayLabel}</span>
    </span>
  );
}

interface MeetsLimitPillProps {
  meetsLimit?: boolean | null;
  operator: "<=" | ">=";
  limit: number;
  unit?: string;
}

export function MeetsLimitPill({
  meetsLimit,
  operator,
  limit,
  unit = "%",
}: MeetsLimitPillProps) {
  const unitSuffix = formatMetricUnitSuffix(unit);

  if (meetsLimit === true) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-pass-fg)]">
        <CheckCircle2 className="h-3 w-3" />
        <span className="tabular-nums">
          Pass ({operator} {limit}
          {unitSuffix})
        </span>
      </span>
    );
  }

  if (meetsLimit === false) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-fail-fg)]">
        <AlertTriangle className="h-3 w-3" />
        <span className="tabular-nums">
          Fail ({operator} {limit}
          {unitSuffix})
        </span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-warn-fg)]">
      <HelpCircle className="h-3 w-3" />
      <span className="tabular-nums">
        Unsettled ({operator} {limit}
        {unitSuffix})
      </span>
    </span>
  );
}

export function StatusFlipBadge({
  fromStatus,
  toStatus,
}: {
  fromStatus: MetricStatus;
  toStatus: MetricStatus;
}) {
  if (fromStatus === toStatus) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-[var(--accent-border)] bg-[var(--accent-tint)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--accent-primary)]">
      <span>{formatMetricStatusLabel(fromStatus)}</span>
      <ArrowRight className="h-2.5 w-2.5" />
      <span>{formatMetricStatusLabel(toStatus)}</span>
    </span>
  );
}
