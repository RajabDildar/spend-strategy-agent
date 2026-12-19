"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import type { CaseSummary } from "@/lib/api";
import { formatObjectiveLabel, formatUsd } from "@/lib/formatters";

interface ShowcasePick {
  item: CaseSummary;
  focusLabel: string;
}

const DEMO_LABELS: Record<string, string> = {
  demo_01: "Guardrail Rejection",
  demo_02: "Pending Window Time-Travel",
  demo_03: "Pooled A/B & Creative",
  demo_04: "Future Spend Cap",
};

function selectFeaturedCases(cases: CaseSummary[]): ShowcasePick[] {
  if (cases.length === 0) return [];

  // Prefer synthetic demo scenarios when present (fresh Docker/Render demo mode)
  const demoMatches = ["demo_01", "demo_02", "demo_03", "demo_04"]
    .map((id) => cases.find((c) => c.case_id === id))
    .filter((c): c is CaseSummary => Boolean(c));

  if (demoMatches.length > 0) {
    return demoMatches.map((item) => ({
      item,
      focusLabel: DEMO_LABELS[item.case_id] ?? formatObjectiveLabel(item.objective),
    }));
  }

  // Otherwise pick up to 4 diverse cases from the active catalog
  const picks: ShowcasePick[] = [];
  const usedIds = new Set<string>();

  const tryPick = (predicate: (c: CaseSummary) => boolean, focusLabel: string) => {
    const match = cases.find((c) => !usedIds.has(c.case_id) && predicate(c));
    if (match) {
      usedIds.add(match.case_id);
      picks.push({ item: match, focusLabel });
    }
  };

  tryPick((c) => c.objective === "net_value", "Net Value Optimization");
  tryPick(
    (c) => /test|ab|arm|quote/i.test(c.question),
    "A/B Test Feasibility",
  );
  tryPick(
    (c) => /creative|video|visual|edit|headline/i.test(c.question),
    "Creative Grounding",
  );
  tryPick((c) => c.status === "completed", "Audited Reference Plan");

  for (const c of cases) {
    if (picks.length >= 4) break;
    if (!usedIds.has(c.case_id)) {
      usedIds.add(c.case_id);
      picks.push({
        item: c,
        focusLabel: formatObjectiveLabel(c.objective),
      });
    }
  }

  return picks.slice(0, 4);
}

export function FeaturedScenarios({ cases }: { cases: CaseSummary[] }) {
  const featured = selectFeaturedCases(cases);
  if (featured.length === 0) return null;

  return (
    <section aria-label="Recommended starting cases" className="space-y-2.5">
      <div className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-2">
        <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
          Start with a Representative Scenario
        </h2>
        <span className="text-xs text-[var(--ink-muted)]">
          Click any case to open its interactive workbench
        </span>
      </div>

      <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] sm:grid-cols-2 sm:divide-x lg:grid-cols-4 lg:divide-y-0">
        {featured.map(({ item, focusLabel }, idx) => {
          const href = `/cases/${encodeURIComponent(item.case_id)}`;
          return (
            <Link
              key={item.case_id}
              href={href}
              data-primary-action={idx === 0 ? "true" : undefined}
              className="group flex flex-col justify-between gap-3 p-3.5 transition-colors hover:bg-[var(--bg-subtle)]/70 sm:p-4"
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-[var(--accent-primary)]">
                    {item.case_id}
                  </span>
                  <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                    {focusLabel}
                  </span>
                </div>
                <p className="line-clamp-2 text-xs leading-relaxed text-[var(--ink-primary)]">
                  {item.question}
                </p>
              </div>

              <div className="flex items-center justify-between border-t border-[var(--border-hairline)] pt-2.5 text-[11px] text-[var(--ink-muted)]">
                <span className="font-mono tabular-nums">
                  {formatUsd(item.budget_usd)} · {item.as_of}
                </span>
                <span className="inline-flex items-center gap-1 font-medium text-[var(--accent-primary)] transition-transform group-hover:translate-x-0.5">
                  Open
                  <ArrowRight className="h-3 w-3" />
                </span>
              </div>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
