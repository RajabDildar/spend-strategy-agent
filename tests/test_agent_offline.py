#!/usr/bin/env python3
"""Offline tests for schemas.py serialization and LangGraph retry routing."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET_DIR = Path(os.environ.get("SPEND_DATASET_DIR", str(ROOT / "dataset")))

from agent.graph import (  # noqa: E402
    AgentRuntime,
    _build_deterministic_fallback_plan,
    _compute_greedy_allocation_hint,
    build_campaign_graph,
)
from schemas import (  # noqa: E402
    OUTPUT_CSV_COLUMNS,
    AllocationItem,
    CampaignPlan,
    ComparisonItem,
    CreativeRecommendationItem,
    DecisionMetricItem,
    EvidenceRefItem,
    PrimaryMetric,
    ScopeRef,
    SecondaryMetric,
)
from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402
from tools.verifier import verify_campaign_plan  # noqa: E402


def test_schema_serialization() -> None:
    plan = CampaignPlan(
        case_id="case_01",
        allocations_json=[
            AllocationItem(
                ad_variant_id="ad_12",
                scope=ScopeRef(scope_id="scope_110"),
                allocation_usd=55.0,
            )
        ],
        unallocated_budget_usd=15.0,
        decision_metrics_json=[
            DecisionMetricItem(
                ad_variant_id="ad_12",
                scope=ScopeRef(scope_id="scope_29"),
                spend_usd=90.0,
                qualifying_outcomes=0,
                primary=PrimaryMetric(
                    name="max_confirmed_outcomes",
                    value=0,
                    unit="count",
                    status="confirmed",
                ),
                secondary=SecondaryMetric(
                    name="seven_day_uninstall_rate",
                    value=None,
                    unit="percent",
                    status="pending",
                    operator="<=",
                    limit=10.0,
                    meets_limit=None,
                ),
            )
        ],
        creative_recommendations_json=[
            CreativeRecommendationItem(
                ad_variant_id=None,
                element="opening shot",
                proposed_change="Lead with product demo.",
            )
        ],
        comparisons_json=[
            ComparisonItem(
                status="proposed",
                comparison_id=None,
                arms=["control", "treatment"],
                varied=["opening shot"],
                held_fixed=["audience", "offer"],
                decision_rule="Switch if CPO drops and uninstalls <= 10%.",
            )
        ],
        evidence_refs_json=[
            EvidenceRefItem(source_id="case_01", detail="Budget 180")
        ],
        rationale="Compact valid plan.",
    )
    row = plan.to_csv_row()
    assert tuple(row.keys()) == OUTPUT_CSV_COLUMNS
    assert row["unallocated_budget_usd"] == 15
    assert " " not in row["allocations_json"]  # compact JSON
    dm = json.loads(row["decision_metrics_json"])[0]
    assert dm["primary"]["value"] == 0  # confirmed zero preserved
    assert dm["secondary"]["value"] is None  # pending null preserved
    assert dm["secondary"]["meets_limit"] is None
    comp = json.loads(row["comparisons_json"])[0]
    assert comp["comparison_id"] is None
    assert "finding" not in comp
    print("[PASS] Schema compact JSON and null/zero serialization checks passed.")


def test_demo_cases_context_and_verifier() -> None:
    req_csv = DATASET_DIR / "marketing_requests.csv"
    if not req_csv.is_file():
        return
    reqs = {r["case_id"]: r for r in load_marketing_requests(req_csv)}
    if not all(cid in reqs for cid in ("demo_01", "demo_02", "demo_03", "demo_04")):
        return

    store = DatasetStore(DATASET_DIR)

    # demo_01: cheaper ad fails safety metric; passing ad funded up to scope cap ($140)
    ctx1 = store.build_case_context(reqs["demo_01"])
    m1 = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in ctx1["eligible_metrics"]}
    assert m1[("ad_demo_01", "scope_demo_01_a")]["primary"]["value"] == 4.0
    assert m1[("ad_demo_01", "scope_demo_01_a")]["secondary"]["meets_limit"] is False
    assert m1[("ad_demo_02", "scope_demo_01_a")]["primary"]["value"] == 6.25
    assert m1[("ad_demo_02", "scope_demo_01_a")]["secondary"]["meets_limit"] is True
    hint1 = _compute_greedy_allocation_hint(ctx1)
    assert hint1["allocations"] == [
        {
            "ad_variant_id": "ad_demo_02",
            "scope": {"scope_id": "scope_demo_01_a"},
            "allocation_usd": 140,
        }
    ]
    assert hint1["unallocated_budget_usd"] == 60

    # demo_02: pending observation window at as_of -> budget held unallocated
    ctx2 = store.build_case_context(reqs["demo_02"])
    m2 = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in ctx2["eligible_metrics"]}
    sec2 = m2[("ad_demo_03", "scope_demo_02_a")]["secondary"]
    assert sec2["status"] == "pending"
    assert sec2["meets_limit"] is None
    assert "sec_demo_03_post" not in ctx2["valid_source_ids"]
    hint2 = _compute_greedy_allocation_hint(ctx2)
    assert hint2["allocations"] == []
    assert hint2["unallocated_budget_usd"] == 150

    # demo_03: completed multi-delivery A/B test with raw numerator/denominator pooling + 2 PNGs
    ctx3 = store.build_case_context(reqs["demo_03"])
    assert len(ctx3["ab_tests"]) == 1
    arms3 = {a["arm_id"]: a for a in ctx3["ab_tests"][0]["arms"]}
    assert arms3["arm_01"]["primary"]["value"] == 6.0
    assert arms3["arm_01"]["secondary"]["value"] == 6.0
    assert arms3["arm_02"]["primary"]["value"] == 4.0
    assert arms3["arm_02"]["secondary"]["value"] == 8.0
    assert arms3["arm_02"]["secondary"]["meets_limit"] is True
    media_files = [
        DATASET_DIR / p
        for ad in ctx3["client_ads"]
        for p in ad["media_paths"]
    ]
    assert len(media_files) == 2 and all(p.is_file() for p in media_files)

    # demo_04: active vs future-dated effective_on limit in ad_limits.sqlite
    ctx4 = store.build_case_context(reqs["demo_04"])
    active4 = ctx4["ad_limits"]["active"]["scope_demo_04_a::ad_demo_06"]
    assert active4["limit_id"] == "ad-limit_demo_01"
    assert active4["max_spend_usd"] == 60.0
    assert any(u["limit_id"] == "ad-limit_demo_02" for u in ctx4["ad_limits"]["upcoming"])
    hint4 = _compute_greedy_allocation_hint(ctx4)
    assert hint4["allocations"] == [
        {
            "ad_variant_id": "ad_demo_06",
            "scope": {"scope_id": "scope_demo_04_a"},
            "allocation_usd": 60,
        },
        {
            "ad_variant_id": "ad_demo_07",
            "scope": {"scope_id": "scope_demo_04_a"},
            "allocation_usd": 90,
        },
    ]
    assert hint4["unallocated_budget_usd"] == 50

    # Deterministic fallback plans for all 4 demo cases must pass verify_campaign_plan
    for cid, ctx in (("demo_01", ctx1), ("demo_02", ctx2), ("demo_03", ctx3), ("demo_04", ctx4)):
        hint = _compute_greedy_allocation_hint(ctx)
        plan = _build_deterministic_fallback_plan(ctx, hint)
        verdict = verify_campaign_plan(plan.to_parsed_dict(), ctx)
        assert verdict["passed"], f"{cid} failed verifier: {verdict}"

    print("[PASS] Synthetic demo_01..demo_04 context, pooling, cutoff, and verifier checks passed.")


def test_graph_verify_retry_routing() -> None:
    demo_csv = DATASET_DIR / "marketing_requests.csv"
    sample_csv = DATASET_DIR / "sample_marketing_requests.csv"
    target_req: dict[str, str] | None = None
    target_allocs: list[AllocationItem] = []
    good_unalloc = 0.0
    bad_unalloc = 99.0

    if demo_csv.is_file():
        demo_reqs = {r["case_id"]: r for r in load_marketing_requests(demo_csv)}
        if "demo_01" in demo_reqs:
            target_req = demo_reqs["demo_01"]
            target_allocs = [
                AllocationItem(
                    ad_variant_id="ad_demo_02",
                    scope=ScopeRef(scope_id="scope_demo_01_a"),
                    allocation_usd=140,
                )
            ]
            good_unalloc = 60.0

    if target_req is None and sample_csv.is_file():
        sample_reqs = {r["case_id"]: r for r in load_marketing_requests(sample_csv)}
        if "case_02" in sample_reqs:
            target_req = sample_reqs["case_02"]
            target_allocs = [
                AllocationItem(
                    ad_variant_id="ad_05",
                    scope=ScopeRef(scope_id="scope_54"),
                    allocation_usd=77,
                ),
                AllocationItem(
                    ad_variant_id="ad_04",
                    scope=ScopeRef(scope_id="scope_40"),
                    allocation_usd=77,
                ),
            ]
            good_unalloc = 17.0

    if target_req is None:
        raise RuntimeError(
            f"No demo_01 or sample case_02 found under {DATASET_DIR}. "
            "Run `python3 scripts/seed_demo_data.py` first."
        )

    target_case_id = target_req["case_id"]
    with tempfile.TemporaryDirectory() as tmp:
        traces_dir = Path(tmp) / "traces"
        rt = AgentRuntime(
            dataset_dir=DATASET_DIR,
            traces_dir=traces_dir,
            rpm=0,
            max_verify_retries=2,
            api_key="dummy-key",
        )
        call_count = {"n": 0}

        def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
            call_count["n"] += 1
            if getattr(config, "response_schema", None) is None:
                # Tool turn: no tools needed
                return (
                    SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                    "mock-model",
                    {
                        "model": "mock-model",
                        "input_tokens": 100,
                        "output_tokens": 10,
                        "total_tokens": 110,
                        "estimated_cost_usd": 0.0,
                        "cache_hit": False,
                    },
                )
            # First structured attempt returns bad unallocated_budget_usd -> triggers retry!
            unalloc = bad_unalloc if call_count["n"] == 2 else good_unalloc
            plan = CampaignPlan(
                case_id=target_case_id,
                allocations_json=target_allocs,
                unallocated_budget_usd=unalloc,
                decision_metrics_json=[],
                creative_recommendations_json=[],
                comparisons_json=[],
                evidence_refs_json=[
                    EvidenceRefItem(
                        source_id=target_case_id,
                        detail=f"Budget ${target_req['budget_usd']}",
                    )
                ],
                rationale="Allocate to settled, limit-passing eligible placements.",
            )
            return (
                SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
                "mock-model",
                {
                    "model": "mock-model",
                    "input_tokens": 200,
                    "output_tokens": 50,
                    "total_tokens": 250,
                    "estimated_cost_usd": 0.0,
                    "cache_hit": False,
                },
            )

        rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
        graph = build_campaign_graph(rt)
        res = graph.invoke({"request": target_req})
        assert res["verifier_result"]["passed"] is True
        assert len(res["verification_history"]) == 2
        assert (traces_dir / f"{target_case_id}.json").is_file()
        print(f"[PASS] LangGraph verify->retry->save_trace routing passed ({target_case_id}).")


if __name__ == "__main__":
    test_schema_serialization()
    test_demo_cases_context_and_verifier()
    test_graph_verify_retry_routing()
