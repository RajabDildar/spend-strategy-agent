#!/usr/bin/env python3
"""Whole-agent evaluator producing evaluation/evaluation.md, evaluation/usage_report.md, and API verdicts."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.services.llm_provider import (  # noqa: E402
    DEFAULT_EVAL_MODELS,
    RateLimiter,
    StructuredLLMClient,
    create_eval_llm_client,
    get_configured_eval_models,
    get_configured_eval_provider,
    normalize_provider_name,
)
from schemas import OUTPUT_CSV_COLUMNS, CampaignPlan  # noqa: E402
from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402
from tools.usage_tracker import UsageTracker, _estimate_cost_usd  # noqa: E402
from tools.verifier import verify_campaign_plan  # noqa: E402

_DEFAULT_EVAL_MODELS = DEFAULT_EVAL_MODELS


class CaseJudgeVerdict(BaseModel):
    case_id: str
    reasoning_quality: Literal["PASS", "WARN", "FAIL"]
    creative_grounding: Literal["PASS", "WARN", "FAIL", "N/A"]
    test_feasibility: Literal["PASS", "WARN", "FAIL", "N/A"]
    judge_verdict: Literal["PASS", "WARN", "FAIL"]
    note: str = Field(description="Concise 1-sentence assessment citing evidence or gap.")


class BatchJudgeOutput(BaseModel):
    verdicts: list[CaseJudgeVerdict]


_JUDGE_SYSTEM_INSTRUCTION = (
    "You are an independent QA auditor reviewing marketing agency campaign plans. "
    "For each case in the batch, review the request question, context summary, tool calls, "
    "and output plan (allocations, unallocated budget, creative_recommendations, comparisons, rationale). "
    "Return one CaseJudgeVerdict per case_id judging:\n"
    "- reasoning_quality: PASS if rationale and math align with objective, cutoff, and caps; WARN on minor omission; FAIL on clear error.\n"
    "- creative_grounding: PASS if creative_recommendations cite valid media/segment details or N/A if creative_recommendations is empty and not needed; WARN/FAIL if ungrounded or missed when explicitly requested.\n"
    "- test_feasibility: PASS if comparisons isolate varied/held_fixed and address cost/deadline when requested, or N/A if no comparison is present/needed; WARN/FAIL if flawed.\n"
    "- judge_verdict: overall PASS, WARN, or FAIL."
)


def _get_eval_models(provider: str | None = None) -> list[str]:
    norm = normalize_provider_name(provider, default=get_configured_eval_provider()) if provider else None
    return get_configured_eval_models(provider=norm)


def _parse_json_field(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def _resolve_out_row_from_trace(trace: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(trace, dict):
        return None
    csv_row = trace.get("csv_row")
    if isinstance(csv_row, dict) and all(col in csv_row for col in OUTPUT_CSV_COLUMNS):
        return dict(csv_row)
    final_plan = trace.get("final_plan")
    if isinstance(final_plan, dict):
        return CampaignPlan.model_validate(final_plan).to_csv_row()
    return None


def _evaluate_deterministic_case(
    req: dict[str, str],
    out_row: dict[str, Any] | None,
    trace: dict[str, Any] | None,
    ctx: dict[str, Any],
) -> dict[str, Any]:
    cid = req["case_id"]
    evidence_errors: list[str] = []
    reasoning_errors: list[str] = []
    decision_errors: list[str] = []

    # 1. Evidence checks: trace presence, cutoff compliance, scope retrieval, valid citations
    if trace is None:
        evidence_errors.append("Missing saved agent trace JSON")
    else:
        if trace.get("as_of") != req["as_of"]:
            evidence_errors.append(
                f"Trace as_of={trace.get('as_of')!r} != {req['as_of']!r}"
            )
        csum = trace.get("context_summary") or {}
        if csum.get("eligible_scopes") != len(ctx["eligible_scopes"]):
            evidence_errors.append("Eligible scope count mismatch in trace")
        if csum.get("ineligible_scopes") != len(ctx["ineligible_scopes"]):
            evidence_errors.append("Ineligible scope count mismatch in trace")

    if out_row is None:
        decision_errors.append("Missing row in output.csv")
        return {
            "case_id": cid,
            "evidence_ok": False,
            "reasoning_ok": False,
            "decision_ok": False,
            "errors": evidence_errors + reasoning_errors + decision_errors,
            "warnings": [],
            "retries_used": int((trace or {}).get("retries_used", 0)),
            "tools_used": [tc.get("tool") for tc in (trace or {}).get("tool_calls", []) if tc.get("tool")],
        }

    # Check evidence citations & funded scope grounding
    valid_ids = set(ctx["valid_source_ids"])
    try:
        refs = _parse_json_field(out_row["evidence_refs_json"])
        cited_ids = {r.get("source_id") for r in refs if isinstance(r, dict)}
        bad_ids = [sid for sid in cited_ids if sid and sid not in valid_ids]
        if bad_ids:
            evidence_errors.append(f"Invalid source_ids: {bad_ids}")
        if not refs:
            evidence_errors.append("Empty evidence_refs_json")
    except Exception as exc:
        evidence_errors.append(f"Invalid evidence_refs_json: {exc}")

    # 2. Reasoning checks: metric math, A/B coverage, test budget arithmetic
    verdict = verify_campaign_plan(out_row, ctx)
    if not verdict["checks"]["valid_evidence_refs"]:
        evidence_errors.extend(
            e for e in verdict["errors"] if "source_id" in e or "comparison_id" in e
        )
    if not verdict["checks"]["valid_json_schema"]:
        reasoning_errors.extend(
            e for e in verdict["errors"] if "JSON" in e or "decision_metrics" in e
        )
    if (
        not verdict["checks"]["eligible_placements"]
        or not verdict["checks"]["spend_limits_respected"]
        or not verdict["checks"]["budget_reconciliation"]
        or not verdict["checks"]["secondary_limit_satisfied"]
    ):
        for err in verdict["errors"]:
            if "decision_metrics_json" in err:
                reasoning_errors.append(err)
            elif "source_id" not in err and "comparison_id" not in err:
                decision_errors.append(err)

    # Check A/B test coverage when completed comparisons exist
    try:
        comps = _parse_json_field(out_row["comparisons_json"])
        if ctx["ab_tests"]:
            analyzed_ids = {
                c.get("comparison_id") for c in comps if c.get("status") == "analyzed"
            }
            ctx_ab_ids = {ab["comparison_id"] for ab in ctx["ab_tests"]}
            if not (analyzed_ids & ctx_ab_ids):
                reasoning_errors.append(
                    f"Completed A/B test {sorted(ctx_ab_ids)} not analyzed in comparisons_json"
                )
        for c in comps:
            if (
                c.get("status") == "proposed"
                and c.get("estimated_cost_usd") is not None
                and c.get("available_for_test_usd") is not None
                and c.get("fits_budget") is not None
            ):
                expected_fit = (
                    float(c["available_for_test_usd"]) >= float(c["estimated_cost_usd"])
                )
                if bool(c["fits_budget"]) != expected_fit:
                    reasoning_errors.append(
                        f"fits_budget={c['fits_budget']} contradicts available={c['available_for_test_usd']} vs cost={c['estimated_cost_usd']}"
                    )
    except Exception as exc:
        reasoning_errors.append(f"Invalid comparisons_json: {exc}")

    # 3. Decision checks: ensure verify_campaign_plan passed overall
    if not verdict["passed"] and not decision_errors and not reasoning_errors and not evidence_errors:
        decision_errors.extend(verdict["errors"])

    tools_used = [
        str(tc.get("tool"))
        for tc in (trace or {}).get("tool_calls", [])
        if tc.get("tool")
    ]
    return {
        "case_id": cid,
        "evidence_ok": len(evidence_errors) == 0,
        "reasoning_ok": len(reasoning_errors) == 0,
        "decision_ok": len(decision_errors) == 0 and verdict["passed"],
        "errors": evidence_errors + reasoning_errors + decision_errors,
        "warnings": verdict.get("warnings", []),
        "retries_used": int((trace or {}).get("retries_used", 0)),
        "tools_used": tools_used,
    }


def _run_batched_llm_judge(
    *,
    batch_items: list[dict[str, Any]],
    models: list[str] | None = None,
    rate_limiter: RateLimiter | None = None,
    judge_tracker: UsageTracker,
    llm_client: StructuredLLMClient | None = None,
    eval_provider: str | None = None,
) -> dict[str, CaseJudgeVerdict]:
    client = llm_client or create_eval_llm_client(
        provider=eval_provider,
        models=models,
        rate_limiter=rate_limiter,
    )
    prompt = (
        "Evaluate each of the following cases and return BatchJudgeOutput with exactly one verdict per case_id.\n\n"
        + json.dumps(batch_items, ensure_ascii=False, separators=(",", ":"))
    )
    try:
        result = client.generate_structured(
            system_instruction=_JUDGE_SYSTEM_INSTRUCTION,
            user_prompt=prompt,
            response_schema=BatchJudgeOutput,
            temperature=0.0,
            component="evaluator_llm_judge",
            usage_tracker=judge_tracker,
        )
    except Exception as exc:
        raise RuntimeError(f"LLM judge batch failed: {exc}") from exc
    return {v.case_id: v for v in result.parsed.verdicts}


def evaluate_cases(
    *,
    requests: list[dict[str, str]],
    dataset_dir: Path,
    traces_dir: Path,
    out_rows: dict[str, dict[str, Any]] | None = None,
    allow_trace_row_fallback: bool = False,
    run_llm_judge: bool = True,
    batch_size: int = 10,
    max_llm_batches: int | None = 5,
    rpm: float = 60.0,
    eval_provider: str | None = None,
    eval_model: str | None = None,
    llm_client: StructuredLLMClient | None = None,
    store: DatasetStore | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run deterministic checks and optional cross-provider LLM-judge evaluation."""
    resolved_provider = (
        normalize_provider_name(
            eval_provider or getattr(llm_client, "provider_name", None),
            default=get_configured_eval_provider(),
        )
    )
    if eval_model and eval_model.strip():
        resolved_models = [m.strip() for m in eval_model.split(",") if m.strip()]
    elif llm_client is not None and getattr(llm_client, "models", None):
        resolved_models = list(getattr(llm_client, "models"))
    else:
        resolved_models = _get_eval_models(resolved_provider)

    active_store = store or DatasetStore(dataset_dir)
    out_map = out_rows or {}
    traces_by_cid: dict[str, dict[str, Any]] = {}
    det_results: dict[str, dict[str, Any]] = {}
    judge_inputs: list[dict[str, Any]] = []

    for req in requests:
        cid = req["case_id"]
        trace_file = traces_dir / f"{cid}.json"
        trace = (
            json.loads(trace_file.read_text(encoding="utf-8"))
            if trace_file.is_file()
            else None
        )
        if trace is not None:
            traces_by_cid[cid] = trace
        ctx = active_store.build_case_context(req)
        out_row: dict[str, Any] | None = out_map.get(cid)
        if out_row is None and allow_trace_row_fallback:
            out_row = _resolve_out_row_from_trace(trace)

        det = _evaluate_deterministic_case(req, out_row, trace, ctx)
        det_results[cid] = det

        if out_row is not None and run_llm_judge:
            judge_inputs.append(
                {
                    "case_id": cid,
                    "objective": req["objective"],
                    "budget_usd": req["budget_usd"],
                    "as_of": req["as_of"],
                    "question": req["question"],
                    "tools_called": [
                        {"tool": tc.get("tool"), "args": tc.get("args")}
                        for tc in (trace or {}).get("tool_calls", [])
                    ],
                    "allocations": _parse_json_field(out_row["allocations_json"]),
                    "unallocated_budget_usd": out_row["unallocated_budget_usd"],
                    "creative_recommendations": _parse_json_field(
                        out_row["creative_recommendations_json"]
                    ),
                    "comparisons": _parse_json_field(out_row["comparisons_json"]),
                    "rationale": out_row["rationale"],
                }
            )

    judge_verdicts: dict[str, CaseJudgeVerdict] = {}
    judge_tracker = UsageTracker(log_path=None)
    judge_error: str | None = None

    if run_llm_judge and judge_inputs:
        try:
            active_client = llm_client or create_eval_llm_client(
                provider=resolved_provider,
                models=resolved_models,
                rate_limiter=RateLimiter(rpm=rpm),
            )
            bs = max(1, int(batch_size))
            batches = [judge_inputs[i : i + bs] for i in range(0, len(judge_inputs), bs)]
            if max_llm_batches and len(batches) > max_llm_batches:
                step = len(batches) / max_llm_batches
                batches = [batches[int(i * step)] for i in range(max_llm_batches)]
            total_batches = len(batches)
            for batch_no, batch in enumerate(batches, 1):
                verdicts = _run_batched_llm_judge(
                    batch_items=batch,
                    judge_tracker=judge_tracker,
                    llm_client=active_client,
                )
                judge_verdicts.update(verdicts)
                if progress_cb is not None:
                    progress_cb(
                        f"LLM-judge batch {batch_no}/{total_batches} complete ({len(verdicts)} verdicts)"
                    )
        except Exception as exc:
            judge_error = str(exc)
            if progress_cb is not None:
                progress_cb(
                    f"LLM-judge skipped due to API limit/error: {exc}"
                )

    verdict_counts: Counter[str] = Counter()
    ev_pass = reas_pass = dec_pass = judge_pass = judge_warn = judge_fail = 0
    retry_counts: Counter[int] = Counter()
    case_results: list[dict[str, Any]] = []

    for req in requests:
        cid = req["case_id"]
        det = det_results[cid]
        jv = judge_verdicts.get(cid)

        if det["evidence_ok"]:
            ev_pass += 1
        if det["reasoning_ok"]:
            reas_pass += 1
        if det["decision_ok"]:
            dec_pass += 1
        retry_counts[det["retries_used"]] += 1

        det_all_ok = det["evidence_ok"] and det["reasoning_ok"] and det["decision_ok"]
        if jv is None:
            judge_status: Literal["SKIPPED", "DET_ONLY", "EVALUATED"] = (
                "SKIPPED" if not run_llm_judge else "DET_ONLY"
            )
            final_verdict: Literal["PASS", "PASS_WITH_WARNINGS", "FAIL"] = (
                "PASS" if det_all_ok else "FAIL"
            )
            note = (
                "; ".join(det["errors"])
                if det["errors"]
                else "All deterministic checks passed."
            )
        else:
            judge_status = "EVALUATED"
            if jv.judge_verdict == "PASS":
                judge_pass += 1
            elif jv.judge_verdict == "WARN":
                judge_warn += 1
            else:
                judge_fail += 1

            if not det_all_ok or jv.judge_verdict == "FAIL":
                final_verdict = "FAIL"
            elif jv.judge_verdict == "WARN" or det["warnings"]:
                final_verdict = "PASS_WITH_WARNINGS"
            else:
                final_verdict = "PASS"
            note = "; ".join(det["errors"]) if det["errors"] else jv.note

        verdict_counts[final_verdict] += 1
        case_results.append(
            {
                "case_id": cid,
                "campaign_id": req["campaign_id"],
                "final_verdict": final_verdict,
                "evidence_ok": det["evidence_ok"],
                "reasoning_ok": det["reasoning_ok"],
                "decision_ok": det["decision_ok"],
                "errors": det["errors"],
                "warnings": det["warnings"],
                "retries_used": det["retries_used"],
                "tools_used": det["tools_used"],
                "judge": jv,
                "judge_status": judge_status,
                "note": note,
            }
        )

    return {
        "case_results": case_results,
        "traces_by_cid": traces_by_cid,
        "eval_provider": resolved_provider,
        "eval_models": resolved_models,
        "judge_tracker": judge_tracker,
        "judge_error": judge_error,
        "summary": {
            "total_cases": len(requests),
            "evidence_pass_count": ev_pass,
            "reasoning_pass_count": reas_pass,
            "decision_pass_count": dec_pass,
            "judge_pass_count": judge_pass,
            "judge_warn_count": judge_warn,
            "judge_fail_count": judge_fail,
            "pass_count": verdict_counts["PASS"],
            "pass_with_warnings_count": verdict_counts["PASS_WITH_WARNINGS"],
            "fail_count": verdict_counts["FAIL"],
            "retry_distribution": {str(k): v for k, v in sorted(retry_counts.items())},
        },
    }


def _infer_provider_label(event: dict[str, Any], model: str) -> str:
    extra = event.get("extra")
    if isinstance(extra, dict):
        prov = str(extra.get("provider") or "").lower()
        if prov == "openai":
            return "OpenAI-Compatible API"
        if prov == "gemini":
            return "Google Gemini API (google-genai)"
    if "gemini" in model.lower():
        return "Google Gemini API (google-genai)"
    return "OpenAI-Compatible API"


def _build_usage_report(
    *,
    requests: list[dict[str, str]],
    traces_by_cid: dict[str, dict[str, Any]],
    traces_dir: Path,
) -> str:
    """Aggregate exact token counts and costs across the final 500-case run."""
    by_model: dict[str, dict[str, Any]] = {}
    total_calls = 0
    total_input = 0
    total_output = 0
    total_cached = 0
    total_tokens = 0
    total_cost = 0.0
    cache_hits = 0

    usage_log_path = traces_dir / "usage_log.jsonl"
    events: list[dict[str, Any]] = []
    if usage_log_path.is_file():
        for line in usage_log_path.open("r", encoding="utf-8"):
            line = line.strip()
            if line:
                events.append(json.loads(line))
    else:
        seen: set[tuple[Any, ...]] = set()
        for req in requests:
            tr = traces_by_cid.get(req["case_id"])
            if not tr:
                continue
            for ev in tr.get("token_usage", {}).get("calls", []):
                k = (
                    ev.get("timestamp"),
                    ev.get("component"),
                    ev.get("model"),
                    ev.get("case_id"),
                    ev.get("input_tokens"),
                    ev.get("output_tokens"),
                )
                if k not in seen:
                    seen.add(k)
                    events.append(ev)

    for ev in events:
        if ev.get("cache_hit"):
            cache_hits += 1
            continue
        model = ev.get("model", "unknown")
        in_tok = int(ev.get("input_tokens", 0))
        out_tok = int(ev.get("output_tokens", 0))
        cached_tok = int(ev.get("cached_tokens", 0))
        tot_tok = int(ev.get("total_tokens", in_tok + out_tok))
        cost = float(
            ev.get("estimated_cost_usd")
            if ev.get("estimated_cost_usd") is not None
            else _estimate_cost_usd(model, in_tok, out_tok, cached_tok)
        )
        bucket = by_model.setdefault(
            model,
            {
                "provider": _infer_provider_label(ev, model),
                "model": model,
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
            },
        )
        bucket["calls"] += 1
        bucket["input_tokens"] += in_tok
        bucket["output_tokens"] += out_tok
        bucket["cached_tokens"] += cached_tok
        bucket["total_tokens"] += tot_tok
        bucket["estimated_cost_usd"] += cost

        total_calls += 1
        total_input += in_tok
        total_output += out_tok
        total_cached += cached_tok
        total_tokens += tot_tok
        total_cost += cost

    num_requests = len(requests)
    avg_tokens = total_tokens / max(1, num_requests)
    avg_cost = total_cost / max(1, num_requests)
    log_events = len(events)
    fb_traces = sum(
        1
        for tr in traces_by_cid.values()
        if any(tc.get("tool") == "deterministic_fallback" for tc in tr.get("tool_calls", []))
    )
    llm_traces = len(traces_by_cid) - fb_traces

    lines = [
        f"# Token Usage and Cost Analysis (Final {num_requests}-Case Run)",
        "",
        f"- **Scored requests in run**: {num_requests}",
        f"- **Traces aggregated**: {len(traces_by_cid)} / {num_requests} ({llm_traces} full LLM traces + {fb_traces} deterministic-fallback traces under rate-limit/timeout protection)",
        f"- **Total model API calls**: {total_calls} (plus {cache_hits} disk-cache hits saving duplicate media calls)",
        f"- **Usage log records (`traces/usage_log.jsonl`)**: {log_events}",
        f"- **Total input tokens**: {total_input:,} (of which {total_cached:,} cached prompt tokens)",
        f"- **Total output tokens**: {total_output:,}",
        f"- **Total tokens**: {total_tokens:,}",
        f"- **Average tokens per request**: {avg_tokens:,.2f}",
        f"- **Estimated total cost (USD)**: \\${total_cost:.6f}",
        f"- **Estimated cost per request (USD)**: \\${avg_cost:.6f}",
        "",
        "## Per-Model Breakdown",
        "",
        "| Provider | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Avg Tokens / Request | Est. Cost (USD) | Est. Cost / Request (USD) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in sorted(by_model.values(), key=lambda x: x["model"]):
        m_avg_tok = m["total_tokens"] / max(1, num_requests)
        m_avg_cost = m["estimated_cost_usd"] / max(1, num_requests)
        lines.append(
            f"| {m['provider']} | `{m['model']}` | {m['calls']} | {m['input_tokens']:,} | "
            f"{m['output_tokens']:,} | {m['total_tokens']:,} | {m_avg_tok:,.2f} | "
            f"\\${m['estimated_cost_usd']:.6f} | \\${m_avg_cost:.6f} |"
        )
    lines.extend(
        [
            f"| **All Models (Total)** | **Total** | **{total_calls}** | **{total_input:,}** | "
            f"**{total_output:,}** | **{total_tokens:,}** | **{avg_tokens:,.2f}** | "
            f"**\\${total_cost:.6f}** | **\\${avg_cost:.6f}** |",
            "",
            "## Pricing Assumptions",
            "",
            "- Token pricing rates per 1M tokens (USD): `gemini-2.5-flash` ($0.30 input / $0.03 cached / $2.50 output), `gemini-2.5-flash-lite` ($0.10 input / $0.01 cached / $0.40 output), `gemini-3.1-flash-lite` ($0.10 input / $0.01 cached / $0.40 output). On free-tier API quotas, billed dollar spend is $0.00; standard list-rate equivalents are reported above.",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate full 500-case output.csv and traces.")
    parser.add_argument("--output", default=str(REPO_ROOT / "output.csv"))
    parser.add_argument(
        "--requests", default=str(REPO_ROOT / "dataset" / "marketing_requests.csv")
    )
    parser.add_argument("--dataset-dir", default=str(REPO_ROOT / "dataset"))
    parser.add_argument("--traces-dir", default=str(REPO_ROOT / "traces"))
    parser.add_argument("--eval-dir", default=str(REPO_ROOT / "evaluation"))
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--max-llm-batches", type=int, default=5)
    parser.add_argument("--rpm", type=float, default=60.0)
    parser.add_argument("--skip-llm-judge", action="store_true")
    parser.add_argument(
        "--eval-provider",
        choices=["gemini", "openai"],
        default=None,
        help="Override EVAL_PROVIDER for LLM-judge ('gemini' or 'openai').",
    )
    parser.add_argument(
        "--eval-model",
        default=None,
        help="Override EVAL_MODEL (single model or comma-separated fallback list).",
    )
    parser.add_argument(
        "--case-id",
        default=None,
        help="Optional single case_id filter.",
    )
    args = parser.parse_args(argv)

    output_path = Path(args.output).resolve()
    requests_path = Path(args.requests).resolve()
    dataset_dir = Path(args.dataset_dir).resolve()
    traces_dir = Path(args.traces_dir).resolve()
    eval_dir = Path(args.eval_dir).resolve()
    eval_dir.mkdir(parents=True, exist_ok=True)

    requests = load_marketing_requests(requests_path)
    if args.case_id:
        requests = [r for r in requests if r["case_id"] == args.case_id]

    with output_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        out_cols = list(reader.fieldnames or [])
        out_rows = {r["case_id"]: r for r in reader}

    assert out_cols == list(OUTPUT_CSV_COLUMNS), f"Unexpected header in {output_path}: {out_cols}"

    result = evaluate_cases(
        requests=requests,
        dataset_dir=dataset_dir,
        traces_dir=traces_dir,
        out_rows=out_rows,
        allow_trace_row_fallback=False,
        run_llm_judge=not args.skip_llm_judge,
        batch_size=args.batch_size,
        max_llm_batches=args.max_llm_batches,
        rpm=args.rpm,
        eval_provider=args.eval_provider,
        eval_model=args.eval_model,
        progress_cb=lambda msg: print(msg, flush=True),
    )

    summary = result["summary"]
    n = summary["total_cases"]
    table_rows: list[str] = []
    for item in result["case_results"]:
        jv: CaseJudgeVerdict | None = item["judge"]
        if jv is None:
            j_label = item["judge_status"]
        else:
            j_label = f"{jv.judge_verdict} (R:{jv.reasoning_quality}/C:{jv.creative_grounding}/T:{jv.test_feasibility})"
        tools_str = ", ".join(item["tools_used"]) if item["tools_used"] else "none"
        safe_note = item["note"].replace("|", "\\|").replace("\n", " ")
        table_rows.append(
            f"| `{item['case_id']}` | **{item['final_verdict']}** | {'PASS' if item['evidence_ok'] else 'FAIL'} | "
            f"{'PASS' if item['reasoning_ok'] else 'FAIL'} | {'PASS' if item['decision_ok'] else 'FAIL'} | "
            f"{j_label} | {item['retries_used']} | {tools_str} | {safe_note} |"
        )

    retry_dict = {int(k): v for k, v in summary["retry_distribution"].items()}
    eval_md_lines = [
        f"# Whole-Agent Evaluation Report ({n} Scored Cases)",
        "",
        "## Summary",
        "",
        f"- **Scored cases evaluated**: {n}",
        f"- **Deterministic Evidence pass**: {summary['evidence_pass_count']}/{n} ({100.0 * summary['evidence_pass_count'] / max(1, n):.1f}%)",
        f"- **Deterministic Reasoning pass**: {summary['reasoning_pass_count']}/{n} ({100.0 * summary['reasoning_pass_count'] / max(1, n):.1f}%)",
        f"- **Deterministic Decision pass**: {summary['decision_pass_count']}/{n} ({100.0 * summary['decision_pass_count'] / max(1, n):.1f}%)",
        f"- **Verifier retry distribution**: {retry_dict}",
        (
            f"- **LLM-Judge PASS**: {summary['judge_pass_count']}/{n} (`{result['eval_provider']}`: `{', '.join(result['eval_models'])}`)"
            if not args.skip_llm_judge
            else "- **LLM-Judge**: skipped (`--skip-llm-judge`)"
        ),
        f"- **Final Verdict Breakdown**: `PASS`={summary['pass_count']}, `PASS_WITH_WARNINGS`={summary['pass_with_warnings_count']}, `FAIL`={summary['fail_count']}",
        "",
        "## Per-Case Verdicts",
        "",
        "| Case ID | Final Verdict | Evidence | Reasoning | Decision | LLM Judge | Retries | Tools Used | Reason / Notes |",
        "| --- | --- | --- | --- | --- | --- | ---: | --- | --- |",
        *table_rows,
        "",
    ]

    eval_md_path = eval_dir / "evaluation.md"
    eval_md_path.write_text("\n".join(eval_md_lines), encoding="utf-8")

    usage_md = _build_usage_report(
        requests=requests,
        traces_by_cid=result["traces_by_cid"],
        traces_dir=traces_dir,
    )
    usage_md_path = eval_dir / "usage_report.md"
    usage_md_path.write_text(usage_md, encoding="utf-8")

    print(f"Wrote {eval_md_path} ({n} case verdicts)")
    print(f"Wrote {usage_md_path}")
    print(
        "Verdict summary: "
        f"{{'PASS': {summary['pass_count']}, 'PASS_WITH_WARNINGS': {summary['pass_with_warnings_count']}, 'FAIL': {summary['fail_count']}}}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
