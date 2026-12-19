"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Filter,
  Loader2,
  Play,
  RefreshCw,
  Scale,
  Sparkles,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ApiError,
  fetchHealth,
  runEvaluation,
  type EvaluateCaseVerdict,
  type EvaluateResponse,
  type HealthResponse,
} from "@/lib/api";
import { formatNumber, formatUsd } from "@/lib/formatters";

type VerdictFilter = "ALL" | "PASS" | "PASS_WITH_WARNINGS" | "FAIL";
type JudgeProviderChoice = "default" | "gemini" | "openai";

const LIGHT_TOOLTIP_STYLE = {
  backgroundColor: "#FFFFFF",
  border: "1px solid #E5E5E0",
  borderRadius: "8px",
  fontSize: "12px",
  color: "#141619",
  boxShadow: "0 4px 12px rgba(20, 22, 25, 0.08)",
};

function pctLabel(passed: number, total: number): string {
  if (total <= 0) return "—";
  return `${((passed / total) * 100).toFixed(1)}%`;
}

function VerdictPill({ verdict }: { verdict: EvaluateCaseVerdict["final_verdict"] }) {
  if (verdict === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-pass-fg)]">
        <CheckCircle2 className="h-3 w-3" />
        Pass
      </span>
    );
  }
  if (verdict === "PASS_WITH_WARNINGS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-warn-fg)]">
        <AlertTriangle className="h-3 w-3" />
        Warning
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--state-fail-fg)]">
      <XCircle className="h-3 w-3" />
      Fail
    </span>
  );
}

function CheckPill({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      title={`${label}: ${ok ? "Pass" : "Fail"}`}
      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-medium ${
        ok
          ? "border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] text-[var(--state-pass-fg)]"
          : "border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] text-[var(--state-fail-fg)]"
      }`}
    >
      {ok ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
      {label}
    </span>
  );
}

export default function EvaluateDashboardPage() {
  const [mounted, setMounted] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [runningJudge, setRunningJudge] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [evalProvider, setEvalProvider] = useState<JudgeProviderChoice>("default");
  const [evalModel, setEvalModel] = useState("");
  const [limitInput, setLimitInput] = useState("20");
  const [verdictFilter, setVerdictFilter] = useState<VerdictFilter>("ALL");
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    setMounted(true);
  }, []);

  const loadDashboard = useCallback(
    async (
      options: {
        runLlmJudge: boolean;
        signal?: AbortSignal;
      } = { runLlmJudge: false },
    ) => {
      if (options.runLlmJudge) {
        setRunningJudge(true);
      } else {
        setLoading(true);
      }
      setErrorMessage(null);

      const parsedLimit = Number(limitInput);
      const validLimit =
        Number.isFinite(parsedLimit) && parsedLimit >= 1 && parsedLimit <= 500
          ? Math.floor(parsedLimit)
          : undefined;

      try {
        const [healthResp, evalResp] = await Promise.all([
          fetchHealth(options.signal),
          runEvaluation(
            {
              run_llm_judge: options.runLlmJudge,
              eval_provider:
                options.runLlmJudge && evalProvider !== "default" ? evalProvider : undefined,
              eval_model:
                options.runLlmJudge && evalModel.trim() ? evalModel.trim() : undefined,
              limit: validLimit,
            },
            options.signal,
          ),
        ]);

        if (options.signal?.aborted) return;
        setHealth(healthResp);
        setEvaluation(evalResp);
      } catch (err) {
        if (options.signal?.aborted) return;
        if (err instanceof ApiError) {
          setErrorMessage(`HTTP ${err.status}: ${err.detail}`);
        } else {
          setErrorMessage(
            err instanceof Error ? err.message : "Failed to load evaluation dashboard.",
          );
        }
      } finally {
        if (!options.signal?.aborted) {
          setLoading(false);
          setRunningJudge(false);
        }
      }
    },
    [evalModel, evalProvider, limitInput],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadDashboard({ runLlmJudge: false, signal: controller.signal });
    return () => controller.abort();
    // Initial deterministic load on mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const summary = evaluation?.summary ?? null;
  const cache = health?.cache ?? null;
  const usageByModel = useMemo(() => cache?.usage_by_model ?? [], [cache]);

  const retryHistogramData = useMemo(() => {
    const dist = summary?.retry_distribution ?? {};
    const entries = Object.entries(dist).sort((a, b) => Number(a[0]) - Number(b[0]));
    if (entries.length === 0) {
      return [];
    }
    return entries.map(([retryStr, count]) => {
      const n = Number(retryStr);
      return {
        retries: n === 1 ? "1 retry" : `${retryStr} retries`,
        count,
      };
    });
  }, [summary]);

  const hasJudgeScores = Boolean(
    summary &&
      (evaluation?.run_llm_judge ||
        summary.judge_pass_count > 0 ||
        summary.judge_warn_count > 0 ||
        summary.judge_fail_count > 0),
  );

  const judgeBreakdownData = useMemo(() => {
    if (!evaluation || !summary) return [];
    const verdicts = evaluation.verdicts ?? [];
    const detOnlyCount = verdicts.filter((v) => v.judge_status === "DET_ONLY").length;
    const skippedCount = verdicts.filter((v) => v.judge_status === "SKIPPED").length;
    return [
      { label: "Pass", count: summary.judge_pass_count, color: "#047857" },
      { label: "Warn", count: summary.judge_warn_count, color: "#B45309" },
      { label: "Fail", count: summary.judge_fail_count, color: "#B91C1C" },
      {
        label: "Det Only",
        count: detOnlyCount + skippedCount,
        color: "#68707D",
      },
    ];
  }, [evaluation, summary]);

  const modelChartData = useMemo(
    () =>
      usageByModel.map((m) => ({
        model: m.model,
        inputTokens: m.input_tokens,
        outputTokens: m.output_tokens,
        cachedTokens: m.cached_tokens,
        totalTokens: m.total_tokens,
        costUsd: m.estimated_cost_usd,
        calls: m.calls,
      })),
    [usageByModel],
  );

  const filteredVerdicts = useMemo(() => {
    const list = evaluation?.verdicts ?? [];
    const q = searchQuery.trim().toLowerCase();
    return list.filter((item) => {
      if (verdictFilter !== "ALL" && item.final_verdict !== verdictFilter) {
        return false;
      }
      if (!q) return true;
      return (
        item.case_id.toLowerCase().includes(q) ||
        item.campaign_id.toLowerCase().includes(q) ||
        item.note.toLowerCase().includes(q)
      );
    });
  }, [evaluation, searchQuery, verdictFilter]);

  return (
    <div className="space-y-8">
      {/* Page Header & Judge Configuration */}
      <section className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]">
        <div className="flex flex-col gap-4 p-5 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-[68ch] space-y-1">
            <div className="flex items-center gap-2">
              <Scale className="h-4 w-4 text-[var(--accent-primary)]" />
              <h1 className="text-xl font-semibold tracking-tight text-[var(--ink-primary)]">
                Plan Verification &amp; Token Costs
              </h1>
            </div>
            <p className="text-xs leading-relaxed text-[var(--ink-secondary)]">
              Audit saved allocation plans against deterministic cutoff, pooled-math, and cap rules,
              or run an independent cross-provider LLM judge across completed traces.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadDashboard({ runLlmJudge: false })}
              disabled={loading || runningJudge}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh Audit
            </button>

            <button
              type="button"
              onClick={() => void loadDashboard({ runLlmJudge: true })}
              disabled={loading || runningJudge || (summary?.total_cases ?? 0) === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[var(--accent-primary-hover)] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {runningJudge ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5 fill-current" />
              )}
              {runningJudge ? "Running LLM Judge…" : "Run LLM Judge Audit"}
            </button>
          </div>
        </div>

        {/* Cross-Provider Judge Options */}
        <div className="grid grid-cols-1 gap-3 border-t border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-4 sm:grid-cols-4">
          <label className="block text-xs">
            <span className="mb-1 block font-medium text-[var(--ink-secondary)]">
              Judge Provider
            </span>
            <select
              value={evalProvider}
              onChange={(e) => setEvalProvider(e.target.value as JudgeProviderChoice)}
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-[var(--ink-primary)]"
            >
              <option value="default">
                Server Default ({health?.models.eval_provider ?? "gemini"})
              </option>
              <option value="gemini">Gemini (google-genai)</option>
              <option value="openai">OpenAI-Compatible</option>
            </select>
          </label>

          <label className="block text-xs sm:col-span-2">
            <span className="mb-1 block font-medium text-[var(--ink-secondary)]">
              Judge Model Override (optional)
            </span>
            <input
              type="text"
              value={evalModel}
              onChange={(e) => setEvalModel(e.target.value)}
              placeholder={
                health?.models.eval_models.join(", ") || "e.g. gemini-2.5-flash or gpt-4o-mini"
              }
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-medium text-[var(--ink-secondary)]">
              Max Traces to Audit
            </span>
            <input
              type="number"
              min={1}
              max={500}
              value={limitInput}
              onChange={(e) => setLimitInput(e.target.value)}
              className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-xs text-[var(--ink-primary)] tabular-nums"
            />
          </label>
        </div>

        {evaluation && (
          <div className="flex flex-wrap items-center gap-3 border-t border-[var(--border-hairline)] px-4 py-2.5 text-[11px] text-[var(--ink-muted)]">
            <span className="inline-flex items-center gap-1 font-mono">
              <Cpu className="h-3 w-3" />
              Agent: {evaluation.agent_provider}
            </span>
            <span>·</span>
            <span className="inline-flex items-center gap-1 font-mono">
              <Sparkles className="h-3 w-3" />
              Judge: {evaluation.eval_provider} (
              {(evaluation.eval_models ?? []).join(", ") || "default"})
            </span>
            <span>·</span>
            <span className="font-mono">
              Audited: {new Date(evaluation.evaluated_at).toLocaleString()}
            </span>
          </div>
        )}
      </section>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-[var(--state-fail-border)] bg-[var(--state-fail-bg)] p-4 text-xs text-[var(--state-fail-fg)]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Evaluation Request Failed</p>
            <p className="mt-0.5 opacity-90">{errorMessage}</p>
          </div>
        </div>
      )}

      {evaluation?.judge_error && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border border-[var(--state-warn-border)] bg-[var(--state-warn-bg)] p-4 text-xs text-[var(--state-warn-fg)]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">
              LLM Judge Unavailable (Deterministic Results Preserved)
            </p>
            <p className="mt-0.5 opacity-90">{evaluation.judge_error}</p>
          </div>
        </div>
      )}

      {/* Ledger Summary Scorecard (no decorative progress bars) */}
      <section
        aria-label="Evaluation summary scorecard"
        className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] sm:grid-cols-2 lg:grid-cols-5 lg:divide-x lg:divide-y-0"
      >
        <div className="px-4 py-3.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">Traces Audited</span>
          <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-[var(--ink-primary)]">
            {summary ? formatNumber(summary.total_cases) : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {summary
              ? `${summary.pass_count} Pass · ${summary.pass_with_warnings_count} Warn · ${summary.fail_count} Fail`
              : "Loading…"}
          </p>
        </div>

        <div className="px-4 py-3.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">
            Evidence Compliance
          </span>
          <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-[var(--state-pass-fg)]">
            {summary ? pctLabel(summary.evidence_pass_count, summary.total_cases) : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {summary
              ? `${summary.evidence_pass_count}/${summary.total_cases} cutoff & citations`
              : ""}
          </p>
        </div>

        <div className="px-4 py-3.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">
            Math &amp; A/B Accuracy
          </span>
          <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-[var(--ink-primary)]">
            {summary ? pctLabel(summary.reasoning_pass_count, summary.total_cases) : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {summary
              ? `${summary.reasoning_pass_count}/${summary.total_cases} pooled math`
              : ""}
          </p>
        </div>

        <div className="px-4 py-3.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">
            Guardrail Decisions
          </span>
          <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-[var(--ink-primary)]">
            {summary ? pctLabel(summary.decision_pass_count, summary.total_cases) : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            {summary
              ? `${summary.decision_pass_count}/${summary.total_cases} caps & limits`
              : ""}
          </p>
        </div>

        <div className="px-4 py-3.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">
            Logged Token Spend
          </span>
          <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-[var(--ink-primary)]">
            {cache ? formatUsd(cache.usage_estimated_cost_usd, { precision: "cost" }) : "—"}
          </p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)] tabular-nums">
            {cache
              ? `${formatNumber(cache.usage_total_tokens)} tokens · ${cache.usage_cache_hits_count ?? 0} cache hits`
              : "Loading usage…"}
          </p>
        </div>
      </section>

      {/* Empty Traces Callout */}
      {!loading && summary && summary.total_cases === 0 && (
        <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-8 text-center">
          <p className="text-sm font-semibold text-[var(--ink-primary)]">
            No completed agent traces found yet
          </p>
          <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-[var(--ink-secondary)]">
            Run a campaign case in the workbench to generate audited plans and token telemetry.
          </p>
          <Link
            href="/"
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[var(--accent-primary-hover)]"
          >
            Browse Campaign Cases
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}

      {/* Retry Breakdown + LLM Judge */}
      <section className="grid grid-cols-1 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] lg:grid-cols-2 lg:divide-x lg:divide-y-0">
        {/* Verifier Retry Distribution */}
        <div className="p-5">
          <div className="mb-3 flex items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
                Verifier Retry Distribution
              </h2>
              <p className="text-[11px] text-[var(--ink-muted)]">
                Self-repair cycles needed before passing all checks
              </p>
            </div>
            <span className="shrink-0 rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[11px] whitespace-nowrap text-[var(--ink-secondary)] tabular-nums">
              {summary?.total_cases ?? 0} traces
            </span>
          </div>

          {retryHistogramData.length <= 1 ? (
            <div className="flex flex-col justify-center rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/40 px-4 py-6 text-xs">
              {retryHistogramData.length === 1 ? (
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-[var(--ink-primary)]">
                    All {retryHistogramData[0].count} audited traces cleared in{" "}
                    <span className="font-mono">{retryHistogramData[0].retries}</span>
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full border border-[var(--state-pass-border)] bg-[var(--state-pass-bg)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--state-pass-fg)] tabular-nums">
                    <CheckCircle2 className="h-3 w-3" />
                    100%
                  </span>
                </div>
              ) : (
                <p className="text-center text-[var(--ink-muted)]">No trace retry data yet.</p>
              )}
            </div>
          ) : (
            <div className="h-48 w-full">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={retryHistogramData}
                    margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5E5E0" />
                    <XAxis
                      dataKey="retries"
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <Tooltip contentStyle={LIGHT_TOOLTIP_STYLE} />
                    <Bar
                      dataKey="count"
                      name="Cases"
                      fill="#1D4ED8"
                      barSize={44}
                      isAnimationActive={false}
                      radius={[4, 4, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
              )}
            </div>
          )}
        </div>

        {/* LLM-Judge Verdict Breakdown */}
        <div className="p-5">
          <div className="mb-3 flex items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
                Qualitative LLM Judge Breakdown
              </h2>
              <p className="text-[11px] text-[var(--ink-muted)]">
                Cross-provider audit of rationale, creative grounding, and A/B design
              </p>
            </div>
            {evaluation?.run_llm_judge ? (
              <span className="shrink-0 rounded bg-[var(--state-pass-bg)] px-2 py-0.5 font-mono text-[11px] whitespace-nowrap text-[var(--state-pass-fg)] tabular-nums">
                {evaluation.judge_usage.calls_count} calls ·{" "}
                {formatUsd(evaluation.judge_usage.estimated_cost_usd, { precision: "cost" })}
              </span>
            ) : (
              <span className="shrink-0 rounded bg-[var(--bg-subtle)] px-2 py-0.5 text-[11px] whitespace-nowrap text-[var(--ink-secondary)]">
                Deterministic Only
              </span>
            )}
          </div>

          {!hasJudgeScores ? (
            <div className="flex items-center gap-3 rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-subtle)]/40 px-4 py-5 text-xs">
              <Sparkles className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
              <div className="space-y-0.5">
                <p className="font-semibold text-[var(--ink-primary)]">
                  LLM Judge has not been run for this batch
                </p>
                <p className="text-[11px] leading-relaxed text-[var(--ink-secondary)]">
                  Click <strong>Run LLM Judge Audit</strong> above to score rationale clarity and
                  creative grounding.
                </p>
              </div>
            </div>
          ) : (
            <div className="h-48 w-full">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={judgeBreakdownData}
                    margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5E5E0" />
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <Tooltip contentStyle={LIGHT_TOOLTIP_STYLE} />
                    <Bar
                      dataKey="count"
                      name="Cases"
                      barSize={44}
                      isAnimationActive={false}
                      radius={[4, 4, 0, 0]}
                    >
                      {judgeBreakdownData.map((entry) => (
                        <Cell key={entry.label} fill={entry.color} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
              )}
            </div>
          )}
        </div>
      </section>

      {/* Per-Model Token & Cost Breakdown */}
      <section className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5">
        <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
              Per-Model Token &amp; Cost Usage
            </h2>
            <p className="text-[11px] text-[var(--ink-muted)]">
              {cache?.usage_events_count ?? 0} logged model events ·{" "}
              {cache?.creative_cache_entries ?? 0} cached media analyses
            </p>
          </div>
          {cache && (
            <div className="flex flex-wrap gap-2 font-mono text-[11px] tabular-nums">
              <span className="rounded border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1">
                Input: {formatNumber(cache.usage_input_tokens ?? 0)}
              </span>
              <span className="rounded border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1">
                Output: {formatNumber(cache.usage_output_tokens ?? 0)}
              </span>
              <span className="rounded border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1">
                Cached: {formatNumber(cache.usage_cached_tokens ?? 0)}
              </span>
            </div>
          )}
        </div>

        {modelChartData.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--bg-subtle)]/40 p-6 text-center text-xs text-[var(--ink-secondary)]">
            No live LLM token usage logged yet. Run a case or media upload with an API key
            configured to populate per-model charts.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            <div className="h-60 w-full xl:col-span-5">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={modelChartData}
                    margin={{ top: 10, right: 16, left: 4, bottom: 5 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#E5E5E0" />
                    <XAxis
                      dataKey="model"
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <YAxis
                      width={48}
                      tickFormatter={(v: number) =>
                        v >= 1_000_000
                          ? `${(v / 1_000_000).toFixed(1)}M`
                          : v >= 1_000
                            ? `${Math.round(v / 1_000)}k`
                            : String(v)
                      }
                      tick={{ fontSize: 11, fill: "#68707D" }}
                      axisLine={{ stroke: "#E5E5E0" }}
                      tickLine={{ stroke: "#E5E5E0" }}
                    />
                    <Tooltip contentStyle={LIGHT_TOOLTIP_STYLE} />
                    <Legend wrapperStyle={{ fontSize: "11px" }} />
                    <Bar
                      dataKey="inputTokens"
                      name="Input Tokens"
                      stackId="tokens"
                      fill="#1D4ED8"
                      isAnimationActive={false}
                      radius={[0, 0, 0, 0]}
                    />
                    <Bar
                      dataKey="outputTokens"
                      name="Output Tokens"
                      stackId="tokens"
                      fill="#0F766E"
                      isAnimationActive={false}
                      radius={[4, 4, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full animate-pulse rounded-lg bg-[var(--bg-subtle)]" />
              )}
            </div>

            {/* Mobile Stacked Model Cost Rows (< 768px) */}
            <div className="divide-y divide-[var(--border-hairline)] rounded-lg border border-[var(--border-hairline)] md:hidden">
              {usageByModel.map((row) => (
                <div key={row.model} className="space-y-2 p-3.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-[var(--ink-primary)]">
                      {row.model}
                    </span>
                    <span className="font-mono font-semibold tabular-nums text-[var(--state-pass-fg)]">
                      {formatUsd(row.estimated_cost_usd, { precision: "cost" })}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-[11px] text-[var(--ink-secondary)] tabular-nums">
                    <div>
                      <span className="block text-[var(--ink-muted)]">Calls</span>
                      <span className="font-mono text-[var(--ink-primary)]">{row.calls}</span>
                    </div>
                    <div>
                      <span className="block text-[var(--ink-muted)]">Input</span>
                      <span className="font-mono text-[var(--ink-primary)]">
                        {formatNumber(row.input_tokens)}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[var(--ink-muted)]">Output</span>
                      <span className="font-mono text-[var(--ink-primary)]">
                        {formatNumber(row.output_tokens)}
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {/* Desktop Model Cost Table (>= 768px) */}
            <div className="hidden overflow-x-auto md:block xl:col-span-7">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-hairline)] text-[11px] font-medium tracking-wide text-[var(--ink-muted)] uppercase">
                    <th className="py-2 pr-2.5">Model</th>
                    <th className="py-2 pr-2.5">Provider</th>
                    <th className="py-2 pr-2.5 text-right">Calls</th>
                    <th className="py-2 pr-2.5 text-right">Input</th>
                    <th className="py-2 pr-2.5 text-right">Output</th>
                    <th className="py-2 pr-2.5 text-right">Total</th>
                    <th className="py-2 text-right whitespace-nowrap">Est. Cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)]">
                  {usageByModel.map((row) => (
                    <tr key={row.model}>
                      <td className="py-2.5 pr-2.5 font-mono font-medium whitespace-nowrap text-[var(--ink-primary)]">
                        {row.model}
                      </td>
                      <td className="py-2.5 pr-2.5 capitalize text-[var(--ink-secondary)]">
                        {row.provider}
                      </td>
                      <td className="py-2.5 pr-2.5 text-right font-mono tabular-nums">
                        {row.calls}
                      </td>
                      <td className="py-2.5 pr-2.5 text-right font-mono tabular-nums">
                        {formatNumber(row.input_tokens)}
                      </td>
                      <td className="py-2.5 pr-2.5 text-right font-mono tabular-nums">
                        {formatNumber(row.output_tokens)}
                      </td>
                      <td className="py-2.5 pr-2.5 text-right font-mono font-semibold tabular-nums">
                        {formatNumber(row.total_tokens)}
                      </td>
                      <td className="py-2.5 text-right font-mono font-semibold whitespace-nowrap tabular-nums text-[var(--state-pass-fg)]">
                        {formatUsd(row.estimated_cost_usd, { precision: "cost" })}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Case-Level Verdicts */}
      <section className="overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)]">
        <div className="flex flex-col gap-3 border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)]/50 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--ink-primary)]">
              Per-Case Evaluation Verdicts
            </h2>
            <p className="text-[11px] text-[var(--ink-muted)] tabular-nums">
              Showing {filteredVerdicts.length} of {evaluation?.verdicts?.length ?? 0} audited
              traces
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-0.5">
              <Filter className="ml-1.5 h-3.5 w-3.5 text-[var(--ink-muted)]" />
              {(
                [
                  { id: "ALL", label: "All" },
                  { id: "PASS", label: "Pass" },
                  { id: "PASS_WITH_WARNINGS", label: "Warnings" },
                  { id: "FAIL", label: "Fail" },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setVerdictFilter(tab.id)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    verdictFilter === tab.id
                      ? "bg-[var(--accent-primary)] text-white"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter case ID or note…"
              aria-label="Filter case verdicts"
              className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)]"
            />
          </div>
        </div>

        {filteredVerdicts.length === 0 ? (
          <p className="py-10 text-center text-xs text-[var(--ink-muted)]">
            No matching case verdicts.
          </p>
        ) : (
          <>
            {/* Mobile Stacked Verdict Rows (< 768px) */}
            <div className="divide-y divide-[var(--border-hairline)] md:hidden">
              {filteredVerdicts.map((v) => (
                <div key={v.case_id} className="space-y-2.5 p-4 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <Link
                        href={`/cases/${encodeURIComponent(v.case_id)}`}
                        className="inline-flex items-center gap-1 font-mono font-semibold text-[var(--accent-primary)] hover:underline"
                      >
                        {v.case_id}
                        <ArrowRight className="h-3 w-3" />
                      </Link>
                      <span className="block font-mono text-[10px] text-[var(--ink-muted)]">
                        {v.campaign_id}
                      </span>
                    </div>
                    <VerdictPill verdict={v.final_verdict} />
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    <CheckPill ok={v.evidence_ok} label="Evidence" />
                    <CheckPill ok={v.reasoning_ok} label="Math" />
                    <CheckPill ok={v.decision_ok} label="Decisions" />
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                    <span className="font-mono tabular-nums">Retries: {v.retries_used}</span>
                    <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]">
                      Judge: {v.judge ? v.judge.judge_verdict : v.judge_status}
                    </span>
                  </div>

                  <p className="text-[11px] leading-relaxed text-[var(--ink-secondary)]">
                    {v.note}
                  </p>

                  {(v.errors?.length ?? 0) > 0 && (
                    <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-[var(--state-fail-fg)]">
                      {(v.errors ?? []).map((err, i) => (
                        <li key={i}>{err}</li>
                      ))}
                    </ul>
                  )}
                  {(v.warnings?.length ?? 0) > 0 && (
                    <ul className="list-disc space-y-0.5 pl-4 text-[11px] text-[var(--state-warn-fg)]">
                      {(v.warnings ?? []).map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>

            {/* Desktop Verdicts Table (>= 768px) */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-hairline)] bg-[var(--bg-subtle)]/40 text-[11px] font-medium tracking-wide text-[var(--ink-muted)] uppercase">
                    <th className="px-4 py-3">Case</th>
                    <th className="px-4 py-3">Verdict</th>
                    <th className="px-4 py-3">Deterministic Rules</th>
                    <th className="px-4 py-3 text-right">Retries</th>
                    <th className="px-4 py-3">Judge</th>
                    <th className="px-4 py-3">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-hairline)]">
                  {filteredVerdicts.map((v) => (
                    <tr
                      key={v.case_id}
                      className="align-top transition-colors hover:bg-[var(--bg-subtle)]/40"
                    >
                      <td className="px-4 py-3.5 whitespace-nowrap">
                        <Link
                          href={`/cases/${encodeURIComponent(v.case_id)}`}
                          className="inline-flex items-center gap-1 font-mono font-semibold text-[var(--accent-primary)] hover:underline"
                        >
                          {v.case_id}
                          <ArrowRight className="h-3 w-3" />
                        </Link>
                        <span className="block font-mono text-[10px] text-[var(--ink-muted)]">
                          {v.campaign_id}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 whitespace-nowrap">
                        <VerdictPill verdict={v.final_verdict} />
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="flex flex-wrap gap-1.5">
                          <CheckPill ok={v.evidence_ok} label="Evidence" />
                          <CheckPill ok={v.reasoning_ok} label="Math" />
                          <CheckPill ok={v.decision_ok} label="Decisions" />
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-right font-mono tabular-nums">
                        {v.retries_used}
                      </td>
                      <td className="px-4 py-3.5 whitespace-nowrap">
                        <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--ink-secondary)]">
                          {v.judge ? v.judge.judge_verdict : v.judge_status}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 text-[var(--ink-secondary)]">
                        <p className="max-w-md leading-relaxed">{v.note}</p>
                        {(v.errors?.length ?? 0) > 0 && (
                          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-[var(--state-fail-fg)]">
                            {(v.errors ?? []).map((err, i) => (
                              <li key={i}>{err}</li>
                            ))}
                          </ul>
                        )}
                        {(v.warnings?.length ?? 0) > 0 && (
                          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-[var(--state-warn-fg)]">
                            {(v.warnings ?? []).map((w, i) => (
                              <li key={i}>{w}</li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
