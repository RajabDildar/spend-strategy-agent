#!/usr/bin/env python3
"""Tests for db_tools.py and verifier.py across sample and full datasets."""

from __future__ import annotations

import copy
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET_DIR = ROOT / "dataset"

from tools.db_tools import (  # noqa: E402
    VALID_STATUSES,
    DatasetStore,
    compute_secondary_status,
    load_marketing_requests,
    project_reservation_net_value,
)
from tools.verifier import verify_campaign_plan  # noqa: E402


def _assert_cutoff_integrity(ctx: dict) -> None:
    as_of = ctx["request"]["as_of"]
    for d in ctx["client_deliveries"] + ctx["peer_deliveries"]:
        assert d["delivery_date"] <= as_of, f"Delivery after as_of: {d}"
        for o in d["outcome_reports"]:
            assert o["reported_on"] <= as_of, f"Outcome after as_of: {o}"
        for s in d["secondary_reports"]:
            assert s["reported_on"] <= as_of, f"Secondary after as_of: {s}"
    for lim in ctx["ad_limits"]["all_visible"]:
        assert lim["reported_on"] <= as_of, f"Ad limit reported after as_of: {lim}"
    for lim in ctx["ad_limits"]["active_list"]:
        assert lim["effective_on"] <= as_of, f"Active ad limit effective after as_of: {lim}"
    for ab in ctx["ab_tests"]:
        assert ab["reported_on"] <= as_of, f"AB test reported after as_of: {ab}"
    for vs in ctx["video_segment_metrics"]:
        assert vs["reported_on"] <= as_of, f"Video segment reported after as_of: {vs}"


def test_sample_requests_and_sample_output() -> None:
    store = DatasetStore(DATASET_DIR)
    sample_reqs = load_marketing_requests(DATASET_DIR / "sample_marketing_requests.csv")
    with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as f:
        sample_outs = {r["case_id"]: r for r in csv.DictReader(f)}

    assert len(sample_reqs) == 37, f"Expected 37 sample requests, got {len(sample_reqs)}"
    assert len(sample_outs) == 37, f"Expected 37 sample outputs, got {len(sample_outs)}"

    passed_count = 0
    matched_dms = 0
    for req in sample_reqs:
        cid = req["case_id"]
        ctx = store.build_case_context(req)
        # Verify JSON serializability
        json.dumps(ctx, ensure_ascii=False)
        _assert_cutoff_integrity(ctx)

        # Compare computed eligible_metrics against sample_output decision_metrics_json
        ctx_dm_map = {
            (m["ad_variant_id"], m["scope"]["scope_id"]): m
            for m in ctx["eligible_metrics"]
        }
        out_row = sample_outs[cid]
        for dm in json.loads(out_row["decision_metrics_json"]):
            key = (dm["ad_variant_id"], dm["scope"]["scope_id"])
            assert key in ctx_dm_map, f"{cid}: missing {key} in eligible_metrics"
            computed = ctx_dm_map[key]
            assert computed["primary"]["value"] == dm["primary"]["value"], (
                f"{cid} {key} primary mismatch: {computed['primary']} vs {dm['primary']}"
            )
            assert computed["primary"]["status"] == dm["primary"]["status"], (
                f"{cid} {key} primary status mismatch: {computed['primary']} vs {dm['primary']}"
            )
            assert computed["secondary"]["value"] == dm["secondary"]["value"], (
                f"{cid} {key} secondary mismatch: {computed['secondary']} vs {dm['secondary']}"
            )
            assert computed["secondary"]["status"] == dm["secondary"]["status"], (
                f"{cid} {key} secondary status mismatch: {computed['secondary']} vs {dm['secondary']}"
            )
            assert computed["secondary"]["meets_limit"] == dm["secondary"]["meets_limit"], (
                f"{cid} {key} meets_limit mismatch: {computed['secondary']} vs {dm['secondary']}"
            )
            matched_dms += 1

        verdict = verify_campaign_plan(out_row, ctx)
        assert verdict["passed"], f"{cid} failed verifier: {verdict}"
        passed_count += 1

    print(
        f"[PASS] Sample suite: {passed_count}/37 verified, {matched_dms} decision metrics matched 100%."
    )


def test_verifier_negative_cases() -> None:
    store = DatasetStore(DATASET_DIR)
    sample_reqs = {
        r["case_id"]: r
        for r in load_marketing_requests(DATASET_DIR / "sample_marketing_requests.csv")
    }
    with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as f:
        sample_outs = {r["case_id"]: r for r in csv.DictReader(f)}

    # 1. Ineligible scope funded (case_02 scope_41 or any ineligible scope)
    ctx2 = store.build_case_context(sample_reqs["case_02"])
    inelig_sid = ctx2["ineligible_scopes"][0]["scope_id"]
    bad_plan = copy.deepcopy(sample_outs["case_02"])
    allocs = json.loads(bad_plan["allocations_json"])
    allocs[0]["scope"]["scope_id"] = inelig_sid
    bad_plan["allocations_json"] = json.dumps(allocs)
    res = verify_campaign_plan(bad_plan, ctx2)
    assert not res["passed"] and not res["checks"]["eligible_placements"]

    # 2. Peer ad funded (case_01)
    ctx1 = store.build_case_context(sample_reqs["case_01"])
    peer_ad = ctx1["peer_ads"][0]["ad_id"]
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    allocs = json.loads(bad_plan["allocations_json"])
    allocs[0]["ad_variant_id"] = peer_ad
    bad_plan["allocations_json"] = json.dumps(allocs)
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["eligible_placements"]

    # 3. Exceed ad_limit cap (case_01 ad_12 in scope_110 has cap $55)
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    allocs = json.loads(bad_plan["allocations_json"])
    allocs[0]["allocation_usd"] = 60
    bad_plan["allocations_json"] = json.dumps(allocs)
    bad_plan["unallocated_budget_usd"] = "10"
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["spend_limits_respected"]

    # 4. Budget reconciliation broken (subtracting test cost from unallocated_budget_usd)
    ctx636 = store.build_case_context(sample_reqs["case_636"])
    bad_plan = copy.deepcopy(sample_outs["case_636"])
    bad_plan["unallocated_budget_usd"] = "10"  # 60 - 50 test cost (forbidden!)
    res = verify_campaign_plan(bad_plan, ctx636)
    assert not res["passed"] and not res["checks"]["budget_reconciliation"]

    # 5. Secondary meets_limit == False funded (case_01 ad_13 in scope_110 has 12% > 10%)
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    allocs = json.loads(bad_plan["allocations_json"])
    allocs[0]["ad_variant_id"] = "ad_13"
    bad_plan["allocations_json"] = json.dumps(allocs)
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["secondary_limit_satisfied"]

    # 6. Pending secondary (meets_limit is None) funded (case_01 ad_12 in scope_29)
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    allocs = json.loads(bad_plan["allocations_json"])
    allocs[1]["ad_variant_id"] = "ad_12"
    bad_plan["allocations_json"] = json.dumps(allocs)
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["secondary_limit_satisfied"]

    # 7. Unknown/post-cutoff source_id
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    refs = json.loads(bad_plan["evidence_refs_json"])
    refs.append({"source_id": "outcome-report_99999", "detail": "Fake ref"})
    bad_plan["evidence_refs_json"] = json.dumps(refs)
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["valid_evidence_refs"]

    # 8. Malformed JSON array
    bad_plan = copy.deepcopy(sample_outs["case_01"])
    bad_plan["allocations_json"] = "{}"
    res = verify_campaign_plan(bad_plan, ctx1)
    assert not res["passed"] and not res["checks"]["valid_json_schema"]

    print("[PASS] Verifier negative tests (8/8 checks caught violations).")


def test_full_dataset_and_edge_cases() -> None:
    store = DatasetStore(DATASET_DIR)
    full_reqs = {
        r["case_id"]: r
        for r in load_marketing_requests(DATASET_DIR / "marketing_requests.csv")
    }
    assert len(full_reqs) == 500

    for cid, req in full_reqs.items():
        ctx = store.build_case_context(req)
        json.dumps(ctx, ensure_ascii=False)
        _assert_cutoff_integrity(ctx)
        for m in ctx["eligible_metrics"] + ctx["ineligible_metrics"]:
            assert m["primary"]["status"] in VALID_STATUSES
            assert m["secondary"]["status"] in VALID_STATUSES

    # Specific edge cases in marketing_requests.csv:
    # 1. Operational dashboard export must not override signed 7-day reconciliation
    ctx164 = store.build_case_context(full_reqs["case_164"])
    m164 = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in ctx164["eligible_metrics"]
    }
    assert m164[("ad_01", "scope_400")]["qualifying_outcomes"] == 23
    assert m164[("ad_01", "scope_400")]["outcome_report_ids"] == ["outcome-report_1879"]

    ctx323 = store.build_case_context(full_reqs["case_323"])
    m323 = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in ctx323["eligible_metrics"]
    }
    assert m323[("ad_01", "scope_490")]["qualifying_outcomes"] == 13
    assert m323[("ad_01", "scope_490")]["outcome_report_ids"] == ["outcome-report_2200"]

    # 2. Confirmed zero outcomes -> max_confirmed_outcomes=0 (confirmed) vs cost_per_outcome=None (unavailable)
    ctx55 = store.build_case_context(full_reqs["case_55"])
    m55 = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in ctx55["eligible_metrics"]
    }
    zero_entry = [v for v in m55.values() if "delivery_828" in v["delivery_ids"]][0]
    assert zero_entry["qualifying_outcomes"] == 0
    assert zero_entry["primary"]["status"] == "unavailable"
    assert zero_entry["primary"]["value"] is None

    # 3. Pending outcome (count=None, settles_on > as_of)
    ctx58 = store.build_case_context(full_reqs["case_58"])
    m58 = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in ctx58["eligible_metrics"]
    }
    assert m58[("ad_184", "scope_241")]["primary"]["status"] == "pending"
    assert m58[("ad_184", "scope_241")]["primary"]["value"] is None

    # 4. Future-effective ad_limit (reported<=as_of, effective_on>as_of) stays in upcoming, not active
    ctx62 = store.build_case_context(full_reqs["case_62"])
    active62 = ctx62["ad_limits"]["active"]["scope_674::ad_135"]
    assert active62["limit_id"] == "ad-limit_138" and active62["max_spend_usd"] == 0.0
    assert any(u["limit_id"] == "ad-limit_139" for u in ctx62["ad_limits"]["upcoming"])

    # 5. Secondary partial_window & projection helper sanity
    pw = compute_secondary_status(
        [
            (
                {
                    "report_id": "sr_test",
                    "numerator": 1,
                    "denominator": 20,
                    "window_days": 7,
                    "settles_on": None,
                },
                "2026-06-01",
            )
        ],
        as_of="2026-06-05",
        metric_name="seven_day_uninstall_rate",
        operator="<=",
        limit_pct=10.0,
    )
    assert pw["status"] == "partial_window" and pw["meets_limit"] is None

    proj = project_reservation_net_value(
        historical_spend_usd=100.0,
        historical_outcomes=25,
        reservation_price_usd=120.0,
        unit_contribution_usd=8.0,
        incentive_cost_usd=0.65,
    )
    assert proj["status"] == "projected" and proj["projected_outcomes"] == 30

    print("[PASS] Full 500-case dataset + edge-case tests passed.")


if __name__ == "__main__":
    test_sample_requests_and_sample_output()
    test_verifier_negative_cases()
    test_full_dataset_and_edge_cases()
