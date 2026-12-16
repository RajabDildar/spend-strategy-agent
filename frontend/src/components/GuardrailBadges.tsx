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

interface MetricStatusPillProps {
  status: MetricStatus;
  meetsLimit?: boolean | null;
  label?: string;
}

export function MetricStatusPill({
  status,
  meetsLimit,
  label,
}: MetricStatusPillProps) {
  if (status === "confirmed") {
    const failed = meetsLimit === false;
    return (
      <span
        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
          failed
            ? "border-rose-300/80 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300"
            : "border-emerald-300/80 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300"
        }`}
      >
        {failed ? (
          <AlertTriangle className="h-3 w-3" />
        ) : (
          <CheckCircle2 className="h-3 w-3" />
        )}
        <span>{label ?? "confirmed"}</span>
      </span>
    );
  }

  if (status === "pending") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/80 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-300">
        <Clock className="h-3 w-3" />
        <span>{label ?? "pending"}</span>
      </span>
    );
  }

  if (status === "partial_window") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-orange-300/80 bg-orange-50 px-2 py-0.5 text-[11px] font-medium text-orange-800 dark:border-orange-500/40 dark:bg-orange-950/60 dark:text-orange-300">
        <Clock className="h-3 w-3" />
        <span>{label ?? "partial_window"}</span>
      </span>
    );
  }

  if (status === "projected") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-indigo-300/80 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-800 dark:border-indigo-500/40 dark:bg-indigo-950/60 dark:text-indigo-300">
        <Sparkles className="h-3 w-3" />
        <span>{label ?? "projected"}</span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-300 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
      <MinusCircle className="h-3 w-3" />
      <span>{label ?? "unavailable"}</span>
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
  const unitSuffix = unit === "pct" || unit === "%" ? "%" : ` ${unit}`;

  if (meetsLimit === true) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300">
        <CheckCircle2 className="h-3 w-3" />
        <span>
          Pass ({operator} {limit}
          {unitSuffix})
        </span>
      </span>
    );
  }

  if (meetsLimit === false) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-300/80 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300">
        <AlertTriangle className="h-3 w-3" />
        <span>
          Fail ({operator} {limit}
          {unitSuffix})
        </span>
      </span>
    );
  }

  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/80 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-300">
      <HelpCircle className="h-3 w-3" />
      <span>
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
    <span className="inline-flex items-center gap-1 rounded-md border border-indigo-300 bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800 shadow-2xs dark:border-indigo-500/50 dark:bg-indigo-950/70 dark:text-indigo-200">
      <span>{fromStatus}</span>
      <ArrowRight className="h-2.5 w-2.5" />
      <span>{toStatus}</span>
    </span>
  );
}
