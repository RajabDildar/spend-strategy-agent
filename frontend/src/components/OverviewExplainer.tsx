"use client";

import { CalendarClock, CheckSquare, PlayCircle } from "lucide-react";

const WORKFLOW_STEPS = [
  {
    icon: CalendarClock,
    title: "1. Simulate Cutoff Date (as_of)",
    description:
      "Slide the decision date backward or forward to exclude post-cutoff rows and future caps.",
  },
  {
    icon: CheckSquare,
    title: "2. Inspect Settled Guardrails",
    description:
      "See which placements pass pooled safety limits and which remain unsettled or blocked.",
  },
  {
    icon: PlayCircle,
    title: "3. Stream & Approve Plan",
    description:
      "Watch the agent check caps, A/B tests, and creative media before committing spend.",
  },
] as const;

export function OverviewExplainer() {
  return (
    <section
      aria-label="How Spend Strategy Agent works"
      className="space-y-4"
    >
      <div className="max-w-[68ch] space-y-1.5">
        <h1 className="text-[1.375rem] leading-tight font-semibold tracking-tight text-[var(--ink-primary)] sm:text-[1.75rem]">
          Allocate campaign budgets using only settled, verified evidence.
        </h1>
        <p className="text-xs leading-relaxed text-[var(--ink-secondary)] sm:text-sm">
          Pick a campaign case below to test how its decision cutoff date changes metric
          eligibility, run a live rule-checked spending plan, and review every citation.
        </p>
      </div>

      <div className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] md:grid-cols-3 md:divide-x md:divide-y-0">
        {WORKFLOW_STEPS.map((step) => {
          const Icon = step.icon;
          return (
            <div key={step.title} className="px-3.5 py-2.5 sm:px-4 sm:py-3.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--ink-primary)]">
                <Icon className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
                <span>{step.title}</span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[var(--ink-secondary)]">
                {step.description}
              </p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
