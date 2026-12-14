#!/usr/bin/env python3
"""CLI runner for the LangGraph marketing allocation agent."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agent.graph import AgentRuntime, build_campaign_graph  # noqa: E402
from schemas import OUTPUT_CSV_COLUMNS  # noqa: E402
from tools.db_tools import load_marketing_requests  # noqa: E402
from tools.usage_tracker import UsageTracker  # noqa: E402


def _resolve_path(raw: str, *, default_base: Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    if p.exists() or p.parent.exists():
        return p.resolve()
    return (default_base / p).resolve()


def _write_output_csv(output_path: Path, rows: list[dict[str, Any]]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(OUTPUT_CSV_COLUMNS),
            lineterminator="\n",
        )
        writer.writeheader()
        for r in rows:
            writer.writerow({col: r[col] for col in OUTPUT_CSV_COLUMNS})
    os.replace(tmp_path, output_path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    load_dotenv(REPO_ROOT / ".env", override=False)
    default_rpm = float(os.environ.get("GEMINI_RPM_LIMIT", "30"))
    parser = argparse.ArgumentParser(
        description="Run the LangGraph campaign planner across marketing requests."
    )
    parser.add_argument(
        "--input",
        default=str(REPO_ROOT / "dataset" / "marketing_requests.csv"),
        help="Path to marketing requests CSV (default: dataset/marketing_requests.csv)",
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "output.csv"),
        help="Path to output CSV (default: output.csv at repository root)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of requests to process.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip case_ids that already have saved traces in traces/.",
    )
    parser.add_argument(
        "--rpm",
        type=float,
        default=default_rpm,
        help=f"Maximum Gemini requests per minute pacing (default: {default_rpm}; 0 disables pacing).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Number of concurrent case workers (default: 1).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Per-case LLM timeout in seconds before deterministic fallback (default: 60.0).",
    )
    parser.add_argument(
        "--traces-dir",
        default=str(REPO_ROOT / "traces"),
        help="Directory for per-case JSON traces and usage_log.jsonl.",
    )
    return parser.parse_args(argv)


def _try_load_saved_row(trace_file: Path) -> dict[str, Any] | None:
    if not trace_file.is_file():
        return None
    try:
        saved = json.loads(trace_file.read_text(encoding="utf-8"))
        csv_row = saved.get("csv_row")
        if isinstance(csv_row, dict) and all(
            col in csv_row for col in OUTPUT_CSV_COLUMNS
        ):
            return csv_row
    except (json.JSONDecodeError, OSError):
        pass
    return None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = _resolve_path(args.input, default_base=REPO_ROOT)
    output_path = _resolve_path(args.output, default_base=REPO_ROOT)
    traces_dir = _resolve_path(args.traces_dir, default_base=REPO_ROOT)
    traces_dir.mkdir(parents=True, exist_ok=True)

    requests = load_marketing_requests(input_path)
    if args.limit is not None:
        requests = requests[: args.limit]

    usage_log_path = traces_dir / "usage_log.jsonl"
    if not args.resume and usage_log_path.exists():
        usage_log_path.unlink()

    tracker = UsageTracker(log_path=usage_log_path)
    runtime = AgentRuntime(
        dataset_dir=REPO_ROOT / "dataset",
        traces_dir=traces_dir,
        usage_tracker=tracker,
        rpm=args.rpm,
        llm_timeout_sec=args.timeout,
    )
    graph = build_campaign_graph(runtime)

    total = len(requests)
    rows_by_idx: dict[int, dict[str, Any]] = {}
    pending_indices: list[int] = []
    resumed_count = 0
    executed_count = 0
    failed_verify_count = 0
    t_start = time.perf_counter()

    for idx, req in enumerate(requests):
        case_id = req["case_id"]
        if args.resume:
            saved_row = _try_load_saved_row(traces_dir / f"{case_id}.json")
            if saved_row is not None:
                rows_by_idx[idx] = saved_row
                resumed_count += 1
                continue
        pending_indices.append(idx)

    if resumed_count > 0:
        print(f"Resumed {resumed_count}/{total} cases from {traces_dir}.")

    io_lock = threading.Lock()
    done_counter = {"n": resumed_count}

    def _run_one(idx: int) -> None:
        nonlocal executed_count, failed_verify_count
        req = requests[idx]
        case_id = req["case_id"]
        case_t0 = time.perf_counter()
        result_state = graph.invoke({"request": req})
        csv_row = result_state["csv_row"]
        verdict = result_state["verifier_result"]
        retries_used = max(0, len(result_state.get("verification_history", [])) - 1)
        toks = sum(
            e.get("total_tokens", 0)
            for e in result_state.get("token_usage", [])
            if not e.get("cache_hit")
        )
        elapsed = time.perf_counter() - case_t0
        with io_lock:
            rows_by_idx[idx] = csv_row
            executed_count += 1
            if not verdict["passed"]:
                failed_verify_count += 1
            done_counter["n"] += 1
            if done_counter["n"] % 5 == 0 or done_counter["n"] == total or args.workers == 1:
                ordered = [rows_by_idx[i] for i in sorted(rows_by_idx)]
                _write_output_csv(output_path, ordered)
            print(
                f"[{done_counter['n']}/{total}] {case_id}: verified={verdict['passed']} "
                f"retries={retries_used} tools={len(result_state.get('tool_calls', []))} "
                f"tokens={toks} ({elapsed:.1f}s)",
                flush=True,
            )

    if args.workers <= 1:
        for idx in pending_indices:
            _run_one(idx)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(_run_one, idx) for idx in pending_indices]
            for fut in concurrent.futures.as_completed(futures):
                fut.result()

    final_rows = [rows_by_idx[i] for i in range(total) if i in rows_by_idx]
    _write_output_csv(output_path, final_rows)
    total_sec = time.perf_counter() - t_start
    summary = tracker.summarize(num_requests=max(1, executed_count))

    print("\n=== Run Complete ===")
    print(f"Input: {input_path} ({total} cases)")
    print(f"Output: {output_path} ({len(final_rows)} rows)")
    print(
        f"Executed: {executed_count}, Resumed: {resumed_count}, "
        f"Verifier Failures: {failed_verify_count}, Elapsed: {total_sec:.1f}s"
    )
    print(f"Usage Summary (this session): {json.dumps(summary, indent=2)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
