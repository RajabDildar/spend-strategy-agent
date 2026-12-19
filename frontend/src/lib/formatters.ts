export function formatUsd(
  val: number,
  options: { decimals?: number; precision?: "standard" | "cost" } = {},
): string {
  if (!Number.isFinite(val)) return "$0";
  if (options.precision === "cost") {
    if (val === 0) return "$0.00";
    if (Math.abs(val) < 0.01) return `$${val.toFixed(6)}`;
    return `$${val.toFixed(4)}`;
  }

  const maxFractionDigits =
    options.decimals ?? (Number.isInteger(val) ? 0 : 2);
  const minFractionDigits =
    options.decimals ?? (Number.isInteger(val) ? 0 : 2);

  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: minFractionDigits,
    maximumFractionDigits: maxFractionDigits,
  }).format(val);
}

export function formatNumber(val: number): string {
  if (!Number.isFinite(val)) return "0";
  return val.toLocaleString("en-US");
}

const OBJECTIVE_LABELS: Record<string, string> = {
  cost_per_outcome: "Lowest Cost per Outcome",
  max_confirmed_outcomes: "Max Confirmed Outcomes",
  net_value: "Maximize Net Value",
};

export function formatObjectiveLabel(objective: string): string {
  if (OBJECTIVE_LABELS[objective]) {
    return OBJECTIVE_LABELS[objective];
  }
  return humanizeIdentifier(objective);
}

export function humanizeIdentifier(raw: string): string {
  if (!raw) return "";
  return raw
    .split("_")
    .filter(Boolean)
    .map((part) => {
      if (part === "7d" || part === "14d" || part === "30d") return `(${part})`;
      if (part === "pct") return "%";
      if (part === "usd") return "USD";
      if (part === "ab") return "A/B";
      if (part === "cta") return "CTA";
      return part.charAt(0).toUpperCase() + part.slice(1);
    })
    .join(" ");
}

export function formatGuardrailRule(
  metric: string,
  operator: string,
  limitPct: number,
): string {
  return `${humanizeIdentifier(metric)} ${operator} ${limitPct}%`;
}
