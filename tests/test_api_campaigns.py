#!/usr/bin/env python3
"""Offline API tests for FastAPI campaign, context (as_of override), health, and trace endpoints."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.graph import AgentRuntime, build_campaign_graph  # noqa: E402
from backend.api.app import app as default_app  # noqa: E402
from backend.api.app import create_app  # noqa: E402
from backend.api.deps import AppSettings, configure_sqlite_wal  # noqa: E402
from schemas import AllocationItem, CampaignPlan, EvidenceRefItem, ScopeRef  # noqa: E402
from scripts.seed_demo_data import REQUEST_COLUMNS, seed_demo_dataset  # noqa: E402
from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402


def _hash_sqlite_files(dataset_dir: Path) -> dict[str, str]:
    return {
        db.name: hashlib.sha256(db.read_bytes()).hexdigest()
        for db in sorted(dataset_dir.glob("*.sqlite"))
    }


def _make_settings(tmp_path: Path, dataset_dir: Path | None = None) -> AppSettings:
    ds_dir = dataset_dir or (tmp_path / "dataset")
    traces_dir = tmp_path / "traces"
    cache_path = tmp_path / "cache" / "creative_cache.json"
    usage_log = traces_dir / "usage_log.jsonl"
    return AppSettings(
        dataset_dir=ds_dir,
        traces_dir=traces_dir,
        cache_path=cache_path,
        usage_log_path=usage_log,
    )


def _seed_trace_for_demo_01(dataset_dir: Path, traces_dir: Path) -> None:
    reqs = {r["case_id"]: r for r in load_marketing_requests(dataset_dir / "marketing_requests.csv")}
    demo_01 = reqs["demo_01"]
    rt = AgentRuntime(
        dataset_dir=dataset_dir,
        traces_dir=traces_dir,
        rpm=0,
        api_key="dummy-key",
    )

    def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
        if getattr(config, "response_schema", None) is None:
            usage_ev = rt.usage_tracker.record(
                component=component,
                model="mock-model",
                input_tokens=80,
                output_tokens=5,
                case_id=case_id,
            )
            return (
                SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                "mock-model",
                usage_ev,
            )
        plan = CampaignPlan(
            case_id="demo_01",
            allocations_json=[
                AllocationItem(
                    ad_variant_id="ad_demo_02",
                    scope=ScopeRef(scope_id="scope_demo_01_a"),
                    allocation_usd=140,
                )
            ],
            unallocated_budget_usd=60,
            decision_metrics_json=[],
            creative_recommendations_json=[],
            comparisons_json=[],
            evidence_refs_json=[
                EvidenceRefItem(source_id="demo_01", detail="Budget $200"),
                EvidenceRefItem(source_id="scope_demo_01_a", detail="Scope cap $140"),
            ],
            rationale="Funded ad_demo_02 up to scope cap while holding $60 unallocated.",
        )
        usage_ev = rt.usage_tracker.record(
            component=component,
            model="mock-model",
            input_tokens=150,
            output_tokens=45,
            case_id=case_id,
        )
        return (
            SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
            "mock-model",
            usage_ev,
        )

    rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
    graph = build_campaign_graph(rt)
    res = graph.invoke({"request": demo_01})
    assert res["verifier_result"]["passed"] is True


def test_openapi_31_and_docs() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        settings = _make_settings(Path(tmp))
        test_app = create_app(settings)
        with TestClient(test_app) as client:
            docs_resp = client.get("/docs")
            assert docs_resp.status_code == 200
            assert "SwaggerUIBundle" in docs_resp.text

            spec_resp = client.get("/openapi.json")
            assert spec_resp.status_code == 200
            spec = spec_resp.json()
            assert spec["openapi"].startswith("3.1")
            expected_paths = {
                "/api/v1/health",
                "/api/v1/campaigns",
                "/api/v1/cases",
                "/api/v1/cases/{case_id}/context",
                "/api/v1/traces/{case_id}",
            }
            assert expected_paths.issubset(set(spec["paths"].keys()))
            assert "CaseContextResponse" in spec["components"]["schemas"]
            assert "TraceResponse" in spec["components"]["schemas"]

    print("[PASS] OpenAPI 3.1 schema and /docs rendering checks passed.")


def test_health_and_missing_dataset_guard() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        empty_ds = tmp_path / "missing_dataset"
        empty_ds.mkdir()
        settings = _make_settings(tmp_path, dataset_dir=empty_ds)
        test_app = create_app(settings)
        with TestClient(test_app) as client:
            health = client.get("/api/v1/health")
            assert health.status_code == 200
            payload = health.json()
            assert payload["status"] == "ok"
            assert payload["dataset"]["available"] is False
            assert "marketing_requests.csv" in payload["dataset"]["missing_files"]
            assert len(payload["models"]["agent_models"]) >= 1
            assert len(payload["models"]["eval_models"]) >= 1

            cases_resp = client.get("/api/v1/cases")
            assert cases_resp.status_code == 503
            assert "seed_demo_data.py" in cases_resp.json()["detail"]

            ctx_resp = client.get("/api/v1/cases/demo_01/context")
            assert ctx_resp.status_code == 503

    print("[PASS] Health endpoint and missing-dataset 503 guards passed.")


def test_campaigns_cases_traces_and_readonly_invariants() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0

        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        settings.cache_path.parent.mkdir(parents=True, exist_ok=True)
        settings.cache_path.write_text(
            json.dumps({"sample_key": {"ad_id": "ad_demo_04"}}),
            encoding="utf-8",
        )
        _seed_trace_for_demo_01(dataset_dir, settings.traces_dir)

        before_hashes = _hash_sqlite_files(dataset_dir)

        test_app = create_app(settings)
        with TestClient(test_app) as client:
            # 1. Health reflects seeded dataset + cache + trace
            health = client.get("/api/v1/health").json()
            assert health["dataset"]["available"] is True
            assert health["dataset"]["requests_count"] == 4
            assert health["dataset"]["campaign_briefs_count"] == 4
            assert len(health["dataset"]["sqlite_dbs_present"]) == 8
            assert health["cache"]["creative_cache_exists"] is True
            assert health["cache"]["creative_cache_entries"] == 1
            assert health["cache"]["completed_traces_count"] == 1
            assert health["cache"]["usage_events_count"] >= 2

            # 2. Campaigns list
            camp_resp = client.get("/api/v1/campaigns")
            assert camp_resp.status_code == 200
            camps = camp_resp.json()
            assert camps["total"] == 4
            by_cid = {c["campaign_id"]: c for c in camps["items"]}
            assert by_cid["campaign_01"]["completed_cases"] == 1
            assert by_cid["campaign_01"]["unrun_cases"] == 0
            assert by_cid["campaign_02"]["completed_cases"] == 0
            assert by_cid["campaign_02"]["unrun_cases"] == 1

            # 3. Cases list: pagination + filters
            all_cases = client.get("/api/v1/cases").json()
            assert all_cases["total"] == 4
            assert all_cases["completed_count"] == 1
            assert all_cases["unrun_count"] == 3

            paged = client.get("/api/v1/cases?limit=2&offset=1").json()
            assert paged["total"] == 4
            assert paged["limit"] == 2
            assert paged["offset"] == 1
            assert [c["case_id"] for c in paged["items"]] == ["demo_02", "demo_03"]

            filtered_camp = client.get("/api/v1/cases?campaign_id=campaign_03").json()
            assert filtered_camp["total"] == 1
            assert filtered_camp["items"][0]["case_id"] == "demo_03"

            filtered_done = client.get("/api/v1/cases?status=completed").json()
            assert filtered_done["total"] == 1
            assert filtered_done["items"][0]["case_id"] == "demo_01"
            assert filtered_done["items"][0]["verifier_passed"] is True

            filtered_unrun = client.get("/api/v1/cases?status=unrun").json()
            assert filtered_unrun["total"] == 3
            assert all(item["status"] == "unrun" for item in filtered_unrun["items"])

            empty_search = client.get("/api/v1/cases?campaign_id=campaign_999").json()
            assert empty_search["total"] == 0
            assert empty_search["items"] == []

            # 4. Trace retrieval: 200 for completed, 404 for unrun, 400/404 for traversal
            trace_ok = client.get("/api/v1/traces/demo_01")
            assert trace_ok.status_code == 200
            trace_data = trace_ok.json()
            assert trace_data["case_id"] == "demo_01"
            assert trace_data["verifier_result"]["passed"] is True
            assert trace_data["final_plan"]["allocations_json"][0]["allocation_usd"] == 140
            assert trace_data["token_usage"]["total_tokens"] == 280

            trace_missing = client.get("/api/v1/traces/demo_02")
            assert trace_missing.status_code == 404

            trace_bad = client.get("/api/v1/traces/..%2F.env")
            assert trace_bad.status_code in (400, 404)

            trace_dotdot = client.get("/api/v1/traces/foo..bar")
            assert trace_dotdot.status_code == 400

        # Ensure zero SQLite mutations and no -wal/-shm sidecars inside dataset/
        after_hashes = _hash_sqlite_files(dataset_dir)
        assert before_hashes == after_hashes
        assert not list(dataset_dir.glob("*-wal"))
        assert not list(dataset_dir.glob("*-shm"))

        # Ensure configure_sqlite_wal refuses dataset/ paths and configures WAL outside dataset/
        try:
            configure_sqlite_wal(dataset_dir / "ads.sqlite", dataset_dir=dataset_dir)
            raise AssertionError("Expected ValueError for dataset SQLite WAL attempt")
        except ValueError:
            pass

        wal_db = tmp_path / "runtime" / "checkpoints.sqlite"
        conn = configure_sqlite_wal(wal_db, dataset_dir=dataset_dir)
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert str(mode).lower() == "wal"
        finally:
            conn.close()

    print("[PASS] Campaigns, cases, pagination, traces, and read-only SQLite checks passed.")


def test_context_200_404_and_as_of_time_travel_settled_to_pending() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0

        # Adjust demo_02's default as_of in marketing_requests.csv to 2026-07-12 (settled!)
        # so shifting as_of earlier (?as_of=2026-07-10) flips secondary from confirmed -> pending.
        csv_path = dataset_dir / "marketing_requests.csv"
        rows = load_marketing_requests(csv_path)
        for row in rows:
            if row["case_id"] == "demo_02":
                row["as_of"] = "2026-07-12"
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(REQUEST_COLUMNS), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

        # Also add a pending primary snapshot + later settled primary snapshot for demo_01
        # so shifting demo_01 earlier (?as_of=2026-06-03) flips primary confirmed -> pending too.
        out_conn = sqlite3.connect(dataset_dir / "outcome_reports.sqlite")
        try:
            out_conn.execute(
                "INSERT INTO outcome_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "out_demo_01_pending",
                    "deliv_demo_01",
                    "first_paid_order",
                    "outcome",
                    None,
                    "2026-06-02",
                    "2026-06-04",
                    "Preliminary attribution awaiting 72-hour settlement",
                ),
            )
            out_conn.commit()
        finally:
            out_conn.close()

        before_hashes = _hash_sqlite_files(dataset_dir)
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        test_app = create_app(settings)

        with TestClient(test_app) as client:
            # 404 for unknown case_id
            missing_resp = client.get("/api/v1/cases/unknown_case_999/context")
            assert missing_resp.status_code == 404

            # 422 for malformed/invalid calendar date
            bad_date_resp = client.get("/api/v1/cases/demo_01/context?as_of=2026-02-30")
            assert bad_date_resp.status_code == 422

            # Secondary settled -> pending when shifting as_of earlier (2026-07-12 -> 2026-07-10)
            settled_resp = client.get("/api/v1/cases/demo_02/context")
            assert settled_resp.status_code == 200
            settled_ctx = settled_resp.json()
            assert settled_ctx["default_as_of"] == "2026-07-12"
            assert settled_ctx["effective_as_of"] == "2026-07-12"
            assert settled_ctx["as_of_overridden"] is False
            sec_settled = settled_ctx["eligible_metrics"][0]["secondary"]
            assert sec_settled["status"] == "confirmed"
            assert sec_settled["value"] == 4.0
            assert sec_settled["meets_limit"] is True
            assert "sec_demo_03_post" in settled_ctx["valid_source_ids"]

            earlier_resp = client.get("/api/v1/cases/demo_02/context?as_of=2026-07-10")
            assert earlier_resp.status_code == 200
            earlier_ctx = earlier_resp.json()
            assert earlier_ctx["default_as_of"] == "2026-07-12"
            assert earlier_ctx["effective_as_of"] == "2026-07-10"
            assert earlier_ctx["as_of_overridden"] is True
            assert earlier_ctx["request"]["as_of"] == "2026-07-10"
            sec_pending = earlier_ctx["eligible_metrics"][0]["secondary"]
            assert sec_pending["status"] == "pending"
            assert sec_pending["value"] is None
            assert sec_pending["meets_limit"] is None
            assert "sec_demo_03_post" not in earlier_ctx["valid_source_ids"]

            # Primary settled -> pending when shifting as_of earlier (2026-06-10 -> 2026-06-03)
            p_settled = client.get("/api/v1/cases/demo_01/context").json()
            m1_settled = {
                m["ad_variant_id"]: m for m in p_settled["eligible_metrics"]
            }
            assert m1_settled["ad_demo_01"]["primary"]["status"] == "confirmed"

            p_earlier = client.get("/api/v1/cases/demo_01/context?as_of=2026-06-03").json()
            m1_earlier = {
                m["ad_variant_id"]: m for m in p_earlier["eligible_metrics"]
            }
            assert m1_earlier["ad_demo_01"]["primary"]["status"] == "pending"
            assert m1_earlier["ad_demo_01"]["primary"]["value"] is None

        assert before_hashes == _hash_sqlite_files(dataset_dir)

    # Also verify against active workspace dataset/ if populated (500-case benchmark or demo)
    active_csv = ROOT / "dataset" / "marketing_requests.csv"
    if active_csv.is_file():
        active_reqs = {r["case_id"]: r for r in load_marketing_requests(active_csv)}
        with TestClient(default_app) as client:
            if "case_43" in active_reqs:
                r_default = client.get("/api/v1/cases/case_43/context")
                assert r_default.status_code == 200
                m_def = {m["ad_variant_id"]: m for m in r_default.json()["eligible_metrics"]}
                assert m_def["ad_41"]["primary"]["status"] == "confirmed"

                r_shift = client.get("/api/v1/cases/case_43/context?as_of=2026-03-23")
                assert r_shift.status_code == 200
                m_shift = {m["ad_variant_id"]: m for m in r_shift.json()["eligible_metrics"]}
                assert m_shift["ad_41"]["primary"]["status"] == "pending"
            elif "demo_02" in active_reqs:
                r_demo = client.get("/api/v1/cases/demo_02/context")
                assert r_demo.status_code == 200
                assert r_demo.json()["eligible_metrics"][0]["secondary"]["status"] == "pending"
                r_later = client.get("/api/v1/cases/demo_02/context?as_of=2026-07-12")
                assert r_later.status_code == 200
                assert r_later.json()["eligible_metrics"][0]["secondary"]["status"] == "confirmed"

    print("[PASS] Context 200/404/422 and as_of time-travel settled->pending tests passed.")


if __name__ == "__main__":
    test_openapi_31_and_docs()
    test_health_and_missing_dataset_guard()
    test_campaigns_cases_traces_and_readonly_invariants()
    test_context_200_404_and_as_of_time_travel_settled_to_pending()
