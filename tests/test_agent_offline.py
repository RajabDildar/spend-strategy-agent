#!/usr/bin/env python3
"""Offline tests for schemas.py serialization and LangGraph retry routing."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET_DIR = ROOT / "dataset"

from agent.graph import AgentRuntime, build_campaign_graph  # noqa: E402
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
from tools.db_tools import load_marketing_requests  # noqa: E402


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


def test_graph_verify_retry_routing() -> None:
    reqs = load_marketing_requests(DATASET_DIR / "sample_marketing_requests.csv")
    req_case02 = next(r for r in reqs if r["case_id"] == "case_02")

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
            bad_unalloc = 99.0 if call_count["n"] == 2 else 17.0
            plan = CampaignPlan(
                case_id="case_02",
                allocations_json=[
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
                ],
                unallocated_budget_usd=bad_unalloc,
                decision_metrics_json=[],
                creative_recommendations_json=[],
                comparisons_json=[],
                evidence_refs_json=[
                    EvidenceRefItem(source_id="case_02", detail="Budget $171")
                ],
                rationale="Allocate $77 each to ad_05 and ad_04.",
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
        res = graph.invoke({"request": req_case02})
        assert res["verifier_result"]["passed"] is True
        assert len(res["verification_history"]) == 2
        assert (traces_dir / "case_02.json").is_file()
        print("[PASS] LangGraph verify->retry->save_trace routing passed.")


if __name__ == "__main__":
    test_schema_serialization()
    test_graph_verify_retry_routing()
