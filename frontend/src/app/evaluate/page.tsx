"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Coins,
  Cpu,
  Database,
  Filter,
  Loader2,
  Play,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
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

type VerdictFilter = "ALL" | "PASS" | "PASS_WITH_WARNINGS" | "FAIL";
type JudgeProviderChoice = "default" | "gemini" | "openai";

function formatNumber(n: number): string {
  return n.toLocaleString("en-US");
}

function formatUsd(amount: number): string {
  if (amount === 0) return "$0.00";
  if (amount < 0.01) return `$${amount.toFixed(6)}`;
  return `$${amount.toFixed(4)}`;
}

function pctLabel(passed: number, total: number): string {
  if (total <= 0) return "—";
  return `${((passed / total) * 100).toFixed(1)}%`;
}

function pctWidth(passed: number, total: number): number {
  if (total <= 0) return 0;
  return Math.min(100, Math.max(0, (passed / total) * 100));
}

function VerdictPill({ verdict }: { verdict: EvaluateCaseVerdict["final_verdict"] }) {
  if (verdict === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-300/80 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/60 dark:text-emerald-300">
        <CheckCircle2 className="h-3 w-3" />
        PASS
      </span>
    );
  }
  if (verdict === "PASS_WITH_WARNINGS") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-300/80 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800 dark:border-amber-500/40 dark:bg-amber-950/60 dark:text-amber-300">
        <AlertTriangle className="h-3 w-3" />
        WARN
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-rose-300/80 bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/60 dark:text-rose-300">
      <XCircle className="h-3 w-3" />
      FAIL
    </span>
  );
}

function CheckDot({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      title={`${label}: ${ok ? "PASS" : "FAIL"}`}
      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium ${
        ok
          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
          : "bg-rose-50 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300"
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
      return [
        { retries: "0 retries", count: 0 },
        { retries: "1 retry", count: 0 },
        { retries: "2 retries", count: 0 },
      ];
    }
    return entries.map(([retryStr, count]) => {
      const n = Number(retryStr);
      return {
        retries: n === 1 ? "1 retry" : `${retryStr} retries`,
        count,
      };
    });
  }, [summary]);

  const judgeBreakdownData = useMemo(() => {
    if (!evaluation || !summary) return [];
    const verdicts = evaluation.verdicts ?? [];
    const detOnlyCount = verdicts.filter((v) => v.judge_status === "DET_ONLY").length;
    const skippedCount = verdicts.filter((v) => v.judge_status === "SKIPPED").length;
    return [
      { label: "Judge PASS", count: summary.judge_pass_count, color: "#10b981" },
      { label: "Judge WARN", count: summary.judge_warn_count, color: "#f59e0b" },
      { label: "Judge FAIL", count: summary.judge_fail_count, color: "#ef4444" },
      {
        label: "Det Only / Skipped",
        count: detOnlyCount + skippedCount,
        color: "#64748b",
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
    <div className="space-y-6">
      {/* Page Header & Controls */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Scale className="h-5 w-5 text-indigo-500" />
              <h1 className="text-lg font-semibold tracking-tight text-slate-900 dark:text-white">
                Evaluation &amp; Token Cost Dashboard
              </h1>
            </div>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Deterministic Evidence / Reasoning / Decision invariant pass rates, verifier retry
              histogram, cross-provider LLM-as-a-Judge verdicts, and per-model usage from{" "}
              <code className="font-mono">usage_log.jsonl</code> &amp;{" "}
              <code className="font-mono">GET /api/v1/health</code>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadDashboard({ runLlmJudge: false })}
              disabled={loading || runningJudge}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh Deterministic
            </button>

            <button
              type="button"
              onClick={() => void loadDashboard({ runLlmJudge: true })}
              disabled={loading || runningJudge || (summary?.total_cases ?? 0) === 0}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {runningJudge ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              {runningJudge ? "Running LLM Judge…" : "Run LLM Judge Audit"}
            </button>
          </div>
        </div>

        {/* Cross-Provider Judge Options */}
        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-slate-200 pt-4 sm:grid-cols-4 dark:border-slate-800">
          <label className="block text-xs">
            <span className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
              Judge Provider
            </span>
            <select
              value={evalProvider}
              onChange={(e) => setEvalProvider(e.target.value as JudgeProviderChoice)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            >
              <option value="default">
                Server Default ({health?.models.eval_provider ?? "gemini"})
              </option>
              <option value="gemini">Gemini (google-genai)</option>
              <option value="openai">OpenAI-Compatible</option>
            </select>
          </label>

          <label className="block text-xs sm:col-span-2">
            <span className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
              Optional Judge Model Override
            </span>
            <input
              type="text"
              value={evalModel}
              onChange={(e) => setEvalModel(e.target.value)}
              placeholder={
                health?.models.eval_models.join(", ") || "e.g., gemini-2.5-flash or gpt-4o-mini"
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
              Trace Cap (limit)
            </span>
            <input
              type="number"
              min={1}
              max={500}
              value={limitInput}
              onChange={(e) => setLimitInput(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </label>
        </div>

        {evaluation && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 font-mono dark:bg-slate-800">
              <Cpu className="h-3 w-3 text-indigo-500" />
              Agent: {evaluation.agent_provider}
            </span>
            <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2.5 py-0.5 font-mono dark:bg-slate-800">
              <Sparkles className="h-3 w-3 text-emerald-500" />
              Eval Judge: {evaluation.eval_provider} (
              {(evaluation.eval_models ?? []).join(", ") || "default"})
            </span>
            <span className="font-mono">
              Evaluated: {new Date(evaluation.evaluated_at).toLocaleString()}
            </span>
          </div>
        )}
      </section>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-2xl border border-rose-300 bg-rose-50 p-4 text-xs text-rose-900 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
          <div>
            <p className="font-semibold">Evaluation Request Failed</p>
            <p className="mt-0.5 opacity-90">{errorMessage}</p>
          </div>
        </div>
      )}

      {evaluation?.judge_error && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-950 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          <div>
            <p className="font-semibold">
              LLM-as-a-Judge Fallback (Deterministic Results Preserved)
            </p>
            <p className="mt-0.5 opacity-90">{evaluation.judge_error}</p>
          </div>
        </div>
      )}

      {/* KPI Summary Cards */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>Traces Audited</span>
            <Database className="h-4 w-4 text-indigo-500" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-900 dark:text-white">
            {summary ? summary.total_cases : "—"}
          </p>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {summary
              ? `${summary.pass_count} PASS · ${summary.pass_with_warnings_count} WARN · ${summary.fail_count} FAIL`
              : "Loading traces…"}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>Evidence Rate</span>
            <ShieldCheck className="h-4 w-4 text-emerald-500" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-900 dark:text-white">
            {summary ? pctLabel(summary.evidence_pass_count, summary.total_cases) : "—"}
          </p>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-emerald-500 transition-all"
              style={{
                width: `${summary ? pctWidth(summary.evidence_pass_count, summary.total_cases) : 0}%`,
              }}
            />
          </div>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {summary
              ? `${summary.evidence_pass_count}/${summary.total_cases} cutoff & citations`
              : ""}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>Reasoning Rate</span>
            <Activity className="h-4 w-4 text-sky-500" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-900 dark:text-white">
            {summary ? pctLabel(summary.reasoning_pass_count, summary.total_cases) : "—"}
          </p>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-sky-500 transition-all"
              style={{
                width: `${summary ? pctWidth(summary.reasoning_pass_count, summary.total_cases) : 0}%`,
              }}
            />
          </div>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {summary
              ? `${summary.reasoning_pass_count}/${summary.total_cases} pooled math & A/B`
              : ""}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>Decision Rate</span>
            <ShieldAlert className="h-4 w-4 text-indigo-500" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-900 dark:text-white">
            {summary ? pctLabel(summary.decision_pass_count, summary.total_cases) : "—"}
          </p>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-indigo-500 transition-all"
              style={{
                width: `${summary ? pctWidth(summary.decision_pass_count, summary.total_cases) : 0}%`,
              }}
            />
          </div>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {summary
              ? `${summary.decision_pass_count}/${summary.total_cases} caps & guardrails`
              : ""}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>Logged Token Spend</span>
            <Coins className="h-4 w-4 text-amber-500" />
          </div>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-900 dark:text-white">
            {cache ? formatUsd(cache.usage_estimated_cost_usd) : "—"}
          </p>
          <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
            {cache
              ? `${formatNumber(cache.usage_total_tokens)} tokens · ${cache.usage_cache_hits_count ?? 0} cache hits`
              : "Reading health stats…"}
          </p>
        </div>
      </section>

      {/* Empty Traces Callout */}
      {!loading && summary && summary.total_cases === 0 && (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-6 text-center dark:border-slate-700 dark:bg-slate-900/60">
          <p className="text-sm font-semibold text-slate-900 dark:text-white">
            No completed agent traces found yet
          </p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            Run a campaign case in the workbench (or run <code className="font-mono">main.py</code>)
            to generate persisted traces and token usage telemetry.
          </p>
          <Link
            href="/"
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-700"
          >
            Browse Campaigns &amp; Cases
            <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}

      {/* Charts Section: Retry Histogram + LLM Judge + Per-Model Token Breakdown */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Verifier Retry Histogram */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                Verifier Retry Histogram
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Distribution of deterministic verifier repair cycles per trace
              </p>
            </div>
            <span className="rounded-lg bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
              {summary?.total_cases ?? 0} traces
            </span>
          </div>

          <div className="h-60 w-full">
            {mounted ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={retryHistogramData}
                  margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.2} />
                  <XAxis dataKey="retries" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="count" name="Cases" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
            )}
          </div>
        </div>

        {/* LLM-Judge Verdict Breakdown */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                LLM-as-a-Judge Breakdown
              </h2>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Cross-provider qualitative audit (reasoning, creative grounding, test feasibility)
              </p>
            </div>
            {evaluation?.run_llm_judge ? (
              <span className="rounded-lg bg-emerald-50 px-2 py-1 font-mono text-[11px] text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                {evaluation.judge_usage.calls_count} judge calls ·{" "}
                {formatUsd(evaluation.judge_usage.estimated_cost_usd)}
              </span>
            ) : (
              <span className="rounded-lg bg-slate-100 px-2 py-1 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                Deterministic Only
              </span>
            )}
          </div>

          <div className="h-60 w-full">
            {mounted ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={judgeBreakdownData}
                  margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.2} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="count" name="Cases" radius={[6, 6, 0, 0]}>
                    {judgeBreakdownData.map((entry) => (
                      <Cell key={entry.label} fill={entry.color} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="h-full animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
            )}
          </div>
        </div>
      </section>

      {/* Per-Model Token & Cost Breakdown (usage_log.jsonl via /api/v1/health) */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
        <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Per-Model Token &amp; Cost Breakdown
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Aggregated from <code className="font-mono">usage_log.jsonl</code> via{" "}
              <code className="font-mono">GET /api/v1/health</code> ({cache?.usage_events_count ?? 0}{" "}
              events · {cache?.creative_cache_entries ?? 0} cached media items)
            </p>
          </div>
          {cache && (
            <div className="flex flex-wrap gap-2 font-mono text-[11px]">
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 dark:border-slate-800 dark:bg-slate-950">
                Input: {formatNumber(cache.usage_input_tokens ?? 0)}
              </span>
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 dark:border-slate-800 dark:bg-slate-950">
                Output: {formatNumber(cache.usage_output_tokens ?? 0)}
              </span>
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 dark:border-slate-800 dark:bg-slate-950">
                Cached: {formatNumber(cache.usage_cached_tokens ?? 0)}
              </span>
            </div>
          )}
        </div>

        {modelChartData.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
            No live LLM token events recorded in <code className="font-mono">usage_log.jsonl</code>{" "}
            yet. Run an agent case or media upload with an API key configured to populate per-model
            charts.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <div className="h-64 w-full">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={modelChartData}
                    margin={{ top: 10, right: 16, left: 4, bottom: 5 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.2} />
                    <XAxis dataKey="model" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Legend wrapperStyle={{ fontSize: "11px" }} />
                    <Bar
                      dataKey="inputTokens"
                      name="Input Tokens"
                      stackId="tokens"
                      fill="#6366f1"
                      radius={[0, 0, 0, 0]}
                    />
                    <Bar
                      dataKey="outputTokens"
                      name="Output Tokens"
                      stackId="tokens"
                      fill="#10b981"
                      radius={[6, 6, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
              )}
            </div>

            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-500 dark:border-slate-800 dark:text-slate-400">
                    <th className="py-2 pr-3">Model</th>
                    <th className="py-2 pr-3">Provider</th>
                    <th className="py-2 pr-3 text-right">Calls</th>
                    <th className="py-2 pr-3 text-right">Input</th>
                    <th className="py-2 pr-3 text-right">Output</th>
                    <th className="py-2 pr-3 text-right">Total</th>
                    <th className="py-2 text-right">Est. Cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                  {usageByModel.map((row) => (
                    <tr key={row.model}>
                      <td className="py-2 pr-3 font-mono font-medium text-slate-900 dark:text-white">
                        {row.model}
                      </td>
                      <td className="py-2 pr-3 capitalize text-slate-600 dark:text-slate-400">
                        {row.provider}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono">{row.calls}</td>
                      <td className="py-2 pr-3 text-right font-mono">
                        {formatNumber(row.input_tokens)}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono">
                        {formatNumber(row.output_tokens)}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono font-semibold">
                        {formatNumber(row.total_tokens)}
                      </td>
                      <td className="py-2 text-right font-mono text-emerald-700 dark:text-emerald-300">
                        {formatUsd(row.estimated_cost_usd)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* Case-Level Verdicts Table */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900/80">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Per-Case Evaluation Verdicts
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Showing {filteredVerdicts.length} of {evaluation?.verdicts?.length ?? 0} audited traces
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1 dark:border-slate-800 dark:bg-slate-950">
              <Filter className="ml-1.5 h-3.5 w-3.5 text-slate-400" />
              {(["ALL", "PASS", "PASS_WITH_WARNINGS", "FAIL"] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setVerdictFilter(tab)}
                  className={`rounded-lg px-2.5 py-1 text-[11px] font-medium transition ${
                    verdictFilter === tab
                      ? "bg-white text-slate-900 shadow-2xs dark:bg-slate-800 dark:text-white"
                      : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
                  }`}
                >
                  {tab === "PASS_WITH_WARNINGS" ? "WARN" : tab}
                </button>
              ))}
            </div>

            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter case_id or note…"
              className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </div>
        </div>

        {filteredVerdicts.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-500 dark:text-slate-400">
            No matching case verdicts.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-500 dark:border-slate-800 dark:text-slate-400">
                  <th className="py-2.5 pr-3">Case</th>
                  <th className="py-2.5 pr-3">Verdict</th>
                  <th className="py-2.5 pr-3">Deterministic Checks</th>
                  <th className="py-2.5 pr-3 text-right">Retries</th>
                  <th className="py-2.5 pr-3">Judge</th>
                  <th className="py-2.5">Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {filteredVerdicts.map((v) => (
                  <tr key={v.case_id} className="align-top">
                    <td className="py-3 pr-3">
                      <Link
                        href={`/cases/${encodeURIComponent(v.case_id)}`}
                        className="inline-flex items-center gap-1 font-mono font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                      >
                        {v.case_id}
                        <ArrowUpRight className="h-3 w-3" />
                      </Link>
                      <span className="block font-mono text-[10px] text-slate-500">
                        {v.campaign_id}
                      </span>
                    </td>
                    <td className="py-3 pr-3">
                      <VerdictPill verdict={v.final_verdict} />
                    </td>
                    <td className="py-3 pr-3">
                      <div className="flex flex-wrap gap-1">
                        <CheckDot ok={v.evidence_ok} label="Ev" />
                        <CheckDot ok={v.reasoning_ok} label="Reas" />
                        <CheckDot ok={v.decision_ok} label="Dec" />
                      </div>
                    </td>
                    <td className="py-3 pr-3 text-right font-mono">{v.retries_used}</td>
                    <td className="py-3 pr-3">
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {v.judge ? v.judge.judge_verdict : v.judge_status}
                      </span>
                    </td>
                    <td className="py-3 text-slate-700 dark:text-slate-300">
                      <p className="max-w-md leading-relaxed">{v.note}</p>
                      {(v.errors?.length ?? 0) > 0 && (
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-rose-600 dark:text-rose-400">
                          {(v.errors ?? []).map((err, i) => (
                            <li key={i}>{err}</li>
                          ))}
                        </ul>
                      )}
                      {(v.warnings?.length ?? 0) > 0 && (
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-amber-600 dark:text-amber-400">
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
        )}
      </section>
    </div>
  );
}