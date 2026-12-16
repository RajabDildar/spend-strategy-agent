#!/usr/bin/env python3
"""Compare generated sample_pred.csv against dataset/sample_output.csv."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from schemas import OUTPUT_CSV_COLUMNS  # noqa: E402
from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402
from tools.verifier import verify_campaign_plan  # noqa: E402


def _load_csv_by_case(path: Path) -> tuple[list[str], dict[str, dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = list(reader.fieldnames or [])
        rows = {r["case_id"]: r for r in reader}
    return cols, rows


def _alloc_map(allocs_json: str) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = {}
    for a in json.loads(allocs_json):
        out[(a["ad_variant_id"], a["scope"]["scope_id"])] = float(a["allocation_usd"])
    return out


def main() -> int:
    default_dataset_dir = Path(
        os.environ.get("SPEND_DATASET_DIR", str(REPO_ROOT / "dataset"))
    )
    parser = argparse.ArgumentParser(description="Compare predictions against sample_output.csv")
    parser.add_argument("--pred", default=str(REPO_ROOT / "sample_pred.csv"))
    parser.add_argument("--gold", default=str(default_dataset_dir / "sample_output.csv"))
    parser.add_argument(
        "--requests", default=str(default_dataset_dir / "sample_marketing_requests.csv")
    )
    parser.add_argument(
        "--dataset-dir",
        default=str(default_dataset_dir),
        help="Path to dataset directory (default: dataset/).",
    )
    args = parser.parse_args()

    dataset_dir = Path(args.dataset_dir)
    if not dataset_dir.is_dir() or not (dataset_dir / "ads.sqlite").is_file():
        print(
            f"Dataset not found or incomplete at {dataset_dir}.\n"
            "Run `python3 scripts/seed_demo_data.py` first to generate a synthetic demo dataset "
            "(and provide worked reference files via --gold / --requests if comparing against gold outputs).",
            file=sys.stderr,
        )
        return 1

    gold_path = Path(args.gold)
    requests_path = Path(args.requests)
    pred_path = Path(args.pred)

    if not gold_path.is_file() or not requests_path.is_file():
        missing = [str(p) for p in (gold_path, requests_path) if not p.is_file()]
        print(
            f"Reference sample file(s) not found: {', '.join(missing)}.\n"
            "Note: `python3 scripts/seed_demo_data.py` generates a minimal synthetic demo dataset "
            "without worked reference outputs; pass --gold and --requests to compare custom files.",
            file=sys.stderr,
        )
        return 1

    if not pred_path.is_file():
        print(
            f"Prediction CSV not found at {pred_path}.\n"
            f"Generate predictions first (e.g., `python3 main.py --input {requests_path} --output {pred_path}`).",
            file=sys.stderr,
        )
        return 1

    pred_cols, pred_rows = _load_csv_by_case(pred_path)
    gold_cols, gold_rows = _load_csv_by_case(gold_path)
    reqs = {r["case_id"]: r for r in load_marketing_requests(requests_path)}
    store = DatasetStore(dataset_dir)

    assert pred_cols == list(OUTPUT_CSV_COLUMNS), f"Header mismatch: {pred_cols}"
    assert gold_cols == list(OUTPUT_CSV_COLUMNS)

    common_ids = [cid for cid in gold_rows if cid in pred_rows]
    print(f"Comparing {len(common_ids)} / {len(gold_rows)} cases ({args.pred} vs {args.gold})\n")

    exact_alloc_matches = 0
    placement_set_matches = 0
    unalloc_exact_matches = 0
    unalloc_diffs: list[float] = []
    verifier_passes = 0
    json_valid_count = 0

    dm_pairs_compared = 0
    dm_primary_status_match = 0
    dm_secondary_status_match = 0
    dm_meets_limit_match = 0
    dm_primary_value_match = 0
    dm_secondary_value_match = 0

    cr_gold_pos = cr_pred_pos = cr_tp = 0
    comp_gold_pos = comp_pred_pos = comp_tp = 0
    analyzed_comp_id_gold = analyzed_comp_id_hit = 0
    proposed_fits_gold = proposed_fits_hit = 0

    mismatches: list[dict[str, Any]] = []

    for cid in common_ids:
        pred = pred_rows[cid]
        gold = gold_rows[cid]
        ctx = store.build_case_context(reqs[cid])

        # 1. JSON validity & deterministic verifier
        all_json_ok = True
        for col in (
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ):
            try:
                parsed = json.loads(pred[col])
                if not isinstance(parsed, list):
                    all_json_ok = False
            except Exception:
                all_json_ok = False
        if all_json_ok:
            json_valid_count += 1

        verdict = verify_campaign_plan(pred, ctx)
        if verdict["passed"]:
            verifier_passes += 1

        # 2. Allocations & unallocated budget
        p_alloc = _alloc_map(pred["allocations_json"])
        g_alloc = _alloc_map(gold["allocations_json"])
        if p_alloc == g_alloc:
            exact_alloc_matches += 1
        if set(p_alloc.keys()) == set(g_alloc.keys()):
            placement_set_matches += 1

        p_unalloc = float(pred["unallocated_budget_usd"])
        g_unalloc = float(gold["unallocated_budget_usd"])
        diff = abs(p_unalloc - g_unalloc)
        unalloc_diffs.append(diff)
        if diff < 1e-6:
            unalloc_exact_matches += 1

        if p_alloc != g_alloc or diff >= 1e-6 or not verdict["passed"]:
            mismatches.append(
                {
                    "case_id": cid,
                    "verifier_passed": verdict["passed"],
                    "verifier_errors": verdict["errors"],
                    "pred_alloc": {
                        f"{ad_id}::{sid}": amt
                        for (ad_id, sid), amt in sorted(p_alloc.items())
                    },
                    "gold_alloc": {
                        f"{ad_id}::{sid}": amt
                        for (ad_id, sid), amt in sorted(g_alloc.items())
                    },
                    "pred_unalloc": p_unalloc,
                    "gold_unalloc": g_unalloc,
                }
            )

        # 3. Decision metrics status & values
        p_dms = {
            (m["ad_variant_id"], m["scope"]["scope_id"]): m
            for m in json.loads(pred["decision_metrics_json"])
        }
        g_dms = {
            (m["ad_variant_id"], m["scope"]["scope_id"]): m
            for m in json.loads(gold["decision_metrics_json"])
        }
        for key, gm in g_dms.items():
            pm = p_dms.get(key)
            if pm is None:
                continue
            dm_pairs_compared += 1
            if pm["primary"]["status"] == gm["primary"]["status"]:
                dm_primary_status_match += 1
            if pm["secondary"]["status"] == gm["secondary"]["status"]:
                dm_secondary_status_match += 1
            if pm["secondary"]["meets_limit"] == gm["secondary"]["meets_limit"]:
                dm_meets_limit_match += 1
            if pm["primary"]["value"] == gm["primary"]["value"]:
                dm_primary_value_match += 1
            if pm["secondary"]["value"] == gm["secondary"]["value"]:
                dm_secondary_value_match += 1

        # 4. Creative & Comparison coverage
        p_crs = json.loads(pred["creative_recommendations_json"])
        g_crs = json.loads(gold["creative_recommendations_json"])
        if g_crs:
            cr_gold_pos += 1
        if p_crs:
            cr_pred_pos += 1
        if g_crs and p_crs:
            cr_tp += 1

        p_comps = json.loads(pred["comparisons_json"])
        g_comps = json.loads(gold["comparisons_json"])
        if g_comps:
            comp_gold_pos += 1
        if p_comps:
            comp_pred_pos += 1
        if g_comps and p_comps:
            comp_tp += 1

        g_analyzed = {c["comparison_id"] for c in g_comps if c.get("status") == "analyzed"}
        p_analyzed = {c["comparison_id"] for c in p_comps if c.get("status") == "analyzed"}
        analyzed_comp_id_gold += len(g_analyzed)
        analyzed_comp_id_hit += len(g_analyzed & p_analyzed)

        for gc in g_comps:
            if gc.get("status") == "proposed" and "fits_budget" in gc:
                proposed_fits_gold += 1
                if any(
                    pc.get("status") == "proposed" and pc.get("fits_budget") == gc["fits_budget"]
                    for pc in p_comps
                ):
                    proposed_fits_hit += 1

    n = max(1, len(common_ids))
    print(f"JSON Validity:            {json_valid_count}/{n}")
    print(f"Verifier Passed:          {verifier_passes}/{n}")
    print(f"Exact Allocation Match:   {exact_alloc_matches}/{n} ({100.0*exact_alloc_matches/n:.1f}%)")
    print(f"Placement Set Match:      {placement_set_matches}/{n} ({100.0*placement_set_matches/n:.1f}%)")
    print(f"Exact Unallocated Match:  {unalloc_exact_matches}/{n} ({100.0*unalloc_exact_matches/n:.1f}%)")
    print(f"Mean Abs Unalloc Diff:    ${sum(unalloc_diffs)/n:.2f}")
    if dm_pairs_compared:
        print(
            f"\nDecision Metrics ({dm_pairs_compared} matched pairs across {n} cases):\n"
            f"  Primary status match:   {dm_primary_status_match}/{dm_pairs_compared} ({100.0*dm_primary_status_match/dm_pairs_compared:.1f}%)\n"
            f"  Primary value match:    {dm_primary_value_match}/{dm_pairs_compared} ({100.0*dm_primary_value_match/dm_pairs_compared:.1f}%)\n"
            f"  Secondary status match: {dm_secondary_status_match}/{dm_pairs_compared} ({100.0*dm_secondary_status_match/dm_pairs_compared:.1f}%)\n"
            f"  Secondary value match:  {dm_secondary_value_match}/{dm_pairs_compared} ({100.0*dm_secondary_value_match/dm_pairs_compared:.1f}%)\n"
            f"  meets_limit match:      {dm_meets_limit_match}/{dm_pairs_compared} ({100.0*dm_meets_limit_match/dm_pairs_compared:.1f}%)"
        )
    print(
        f"\nCreative & Comparison Coverage:\n"
        f"  Creative recs: gold={cr_gold_pos}, pred={cr_pred_pos}, overlap={cr_tp}\n"
        f"  Comparisons:   gold={comp_gold_pos}, pred={comp_pred_pos}, overlap={comp_tp}\n"
        f"  Analyzed IDs:  {analyzed_comp_id_hit}/{analyzed_comp_id_gold}\n"
        f"  Proposed fits_budget: {proposed_fits_hit}/{proposed_fits_gold}"
    )

    if mismatches:
        print(f"\n--- Differences / Verifier Failures ({len(mismatches)}) ---")
        for mm in mismatches:
            print(f"  {mm['case_id']}: {json.dumps(mm, ensure_ascii=False)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
