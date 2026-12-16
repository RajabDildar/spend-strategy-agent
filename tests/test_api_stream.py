#!/usr/bin/env python3
"""Offline tests for LangGraph SSE streaming (/api/v1/allocate/stream) and sync /api/v1/allocate."""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import uvicorn
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.graph import AgentRuntime  # noqa: E402
from backend.api.app import create_app  # noqa: E402
from backend.api.deps import AppSettings  # noqa: E402
from schemas import (  # noqa: E402
    AllocationItem,
    CampaignPlan,
    ComparisonItem,
    DecisionMetricItem,
    EvidenceRefItem,
    PrimaryMetric,
    ScopeRef,
    SecondaryMetric,
)
from scripts.seed_demo_data import seed_demo_dataset  # noqa: E402
from tools.media_inspector import CreativeInspectionResult  # noqa: E402
from tools.usage_tracker import UsageTracker  # noqa: E402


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


def _hash_sqlite_files(dataset_dir: Path) -> dict[str, str]:
    return {
        db.name: hashlib.sha256(db.read_bytes()).hexdigest()
        for db in sorted(dataset_dir.glob("*.sqlite"))
    }


def _parse_sse_frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse SSE frames strictly formatted as `event: <type>\\ndata: <json>\\n\\n`."""
    normalized = body.replace("\r\n", "\n")
    raw_frames = [frame for frame in normalized.split("\n\n") if frame.strip()]
    parsed: list[tuple[str, dict[str, Any]]] = []
    for frame in raw_frames:
        event_name: str | None = None
        data_lines: list[str] = []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        assert event_name is not None, f"SSE frame missing event line: {frame!r}"
        assert data_lines, f"SSE frame missing data line: {frame!r}"
        payload = json.loads("\n".join(data_lines))
        parsed.append((event_name, payload))
    return parsed


def test_sse_streaming_ordering_and_headers() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        before_hashes = _hash_sqlite_files(dataset_dir)

        def runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                max_verify_retries=max_retries if max_retries is not None else 2,
                api_key="dummy-key",
            )

            def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
                if getattr(config, "response_schema", None) is None:
                    ev = rt.usage_tracker.record(
                        component=component,
                        model="gemini-2.5-flash",
                        input_tokens=100,
                        output_tokens=5,
                        case_id=case_id,
                    )
                    return (
                        SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                        "gemini-2.5-flash",
                        ev,
                    )
                plan = CampaignPlan(
                    case_id=case_id,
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
                    rationale="Allocated $140 to ad_demo_02 up to scope cap and held $60.",
                )
                ev = rt.usage_tracker.record(
                    component=component,
                    model="gemini-2.5-flash",
                    input_tokens=200,
                    output_tokens=60,
                    case_id=case_id,
                )
                return (
                    SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
                    "gemini-2.5-flash",
                    ev,
                )

            rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=runtime_factory)
        with TestClient(app) as client:
            resp = client.post("/api/v1/allocate/stream", json={"case_id": "demo_01"})
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers.get("cache-control") == "no-cache"
            assert resp.headers.get("x-accel-buffering") == "no"

            events = _parse_sse_frames(resp.text)
            assert [ev for ev, _ in events] == [
                "run_started",
                "node_completed",
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "run_completed",
            ]

            started = events[0][1]
            assert started["case_id"] == "demo_01"
            assert started["as_of"] == "2026-06-10"
            assert started["budget_usd"] == 200.0
            assert started["run_id"].startswith("run_")
            assert started["timestamp"]

            nodes = [p for name, p in events if name == "node_completed"]
            assert [n["node"] for n in nodes] == [
                "load_context",
                "agent",
                "verify",
                "save_trace",
            ]
            for n in nodes:
                assert isinstance(n["duration_ms"], (int, float)) and n["duration_ms"] >= 0
                assert isinstance(n["summary"], dict) and n["summary"].get("message")

            verifier = events[4][1]
            assert verifier["passed"] is True
            assert verifier["retry_count"] == 0
            assert verifier["errors"] == []

            completed = events[-1][1]
            assert completed["fallback_used"] is False
            assert completed["plan"]["allocations_json"] == [
                {
                    "ad_variant_id": "ad_demo_02",
                    "scope": {"scope_id": "scope_demo_01_a"},
                    "allocation_usd": 140,
                }
            ]
            assert completed["plan"]["unallocated_budget_usd"] == 60
            assert completed["usage"]["model"] == "gemini-2.5-flash"
            assert completed["usage"]["total_tokens"] == 365
            assert completed["usage"]["estimated_cost_usd"] > 0

        assert before_hashes == _hash_sqlite_files(dataset_dir)
        assert not list(dataset_dir.glob("*-wal"))
        assert not list(dataset_dir.glob("*-shm"))

    print("[PASS] SSE streaming headers and event ordering checks passed.")


def test_sse_retry_streaming_on_budget_cap_violation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)

        def runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                max_verify_retries=max_retries if max_retries is not None else 2,
                api_key="dummy-key",
            )
            schema_calls = {"n": 0}

            def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
                if getattr(config, "response_schema", None) is None:
                    ev = rt.usage_tracker.record(
                        component=component,
                        model="mock-gemini",
                        input_tokens=60,
                        output_tokens=5,
                        case_id=case_id,
                    )
                    return (
                        SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                        "mock-gemini",
                        ev,
                    )

                schema_calls["n"] += 1
                if schema_calls["n"] == 1:
                    # Violates scope_demo_01_a cap ($140) by allocating $180!
                    alloc_amt = 180
                    unalloc_amt = 20
                else:
                    # Verify retry prompt includes the cap violation feedback
                    combined_text = " ".join(
                        getattr(part, "text", "") or ""
                        for msg in contents
                        for part in getattr(msg, "parts", [])
                    )
                    assert "exceeds scope max_spend_usd" in combined_text
                    alloc_amt = 140
                    unalloc_amt = 60

                plan = CampaignPlan(
                    case_id=case_id,
                    allocations_json=[
                        AllocationItem(
                            ad_variant_id="ad_demo_02",
                            scope=ScopeRef(scope_id="scope_demo_01_a"),
                            allocation_usd=alloc_amt,
                        )
                    ],
                    unallocated_budget_usd=unalloc_amt,
                    decision_metrics_json=[],
                    creative_recommendations_json=[],
                    comparisons_json=[],
                    evidence_refs_json=[
                        EvidenceRefItem(source_id="demo_01", detail="Budget $200"),
                        EvidenceRefItem(source_id="scope_demo_01_a", detail="Scope cap $140"),
                    ],
                    rationale="Allocate to passing placement within scope cap.",
                )
                ev = rt.usage_tracker.record(
                    component=component,
                    model="mock-gemini",
                    input_tokens=150,
                    output_tokens=40,
                    case_id=case_id,
                )
                return (
                    SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
                    "mock-gemini",
                    ev,
                )

            rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=runtime_factory)
        with TestClient(app) as client:
            resp = client.post("/api/v1/allocate/stream", json={"case_id": "demo_01"})
            assert resp.status_code == 200
            events = _parse_sse_frames(resp.text)

            assert [ev for ev, _ in events] == [
                "run_started",
                "node_completed",
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "run_completed",
            ]

            node_seq = [p["node"] for ev, p in events if ev == "node_completed"]
            assert node_seq == [
                "load_context",
                "agent",
                "verify",
                "agent",
                "verify",
                "save_trace",
            ]

            verdicts = [p for ev, p in events if ev == "verifier_result"]
            assert len(verdicts) == 2
            assert verdicts[0]["passed"] is False
            assert verdicts[0]["retry_count"] == 0
            assert any("max_spend_usd" in err for err in verdicts[0]["errors"])

            assert verdicts[1]["passed"] is True
            assert verdicts[1]["retry_count"] == 1
            assert verdicts[1]["errors"] == []

            completed = events[-1][1]
            assert completed["retries_used"] == 1
            assert completed["plan"]["allocations_json"][0]["allocation_usd"] == 140
            assert completed["plan"]["unallocated_budget_usd"] == 60

            # Persisted trace also reflects the retry
            trace_resp = client.get("/api/v1/traces/demo_01")
            assert trace_resp.status_code == 200
            trace = trace_resp.json()
            assert trace["retries_used"] == 1
            assert len(trace["verification_history"]) == 2

    print("[PASS] SSE retry streaming on budget/scope cap violation passed.")


def test_sse_tool_called_events_and_cache_hits() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        media_model_calls = {"n": 0}

        class _FakeModels:
            def generate_content(self, *, model: str, contents: list, config: object) -> SimpleNamespace:
                media_model_calls["n"] += 1
                parsed = CreativeInspectionResult(
                    media_kind="image",
                    visual_elements=["hiking backpack", "mountain trail"],
                    visible_headlines_and_text=["Built for Every Ridge"],
                    visible_cta="Shop Now",
                    creative_language="English",
                    audio_or_voiceover_summary=None,
                    timestamped_scenes=[],
                    segment_window_analysis=[],
                    concise_summary="Product callout image featuring backpack spec overlay.",
                )
                return SimpleNamespace(
                    parsed=parsed,
                    text=parsed.model_dump_json(),
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=300,
                        candidates_token_count=50,
                        cached_content_token_count=0,
                        thoughts_token_count=0,
                        total_token_count=350,
                    ),
                )

        def runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                max_verify_retries=max_retries if max_retries is not None else 2,
                api_key="dummy-key",
            )
            rt.media_inspector._client = SimpleNamespace(models=_FakeModels())
            tool_turn = {"n": 0}

            def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
                if getattr(config, "response_schema", None) is None:
                    tool_turn["n"] += 1
                    ev = rt.usage_tracker.record(
                        component=component,
                        model="gemini-2.5-flash",
                        input_tokens=110,
                        output_tokens=20,
                        case_id=case_id,
                    )
                    if tool_turn["n"] == 1:
                        fcalls = [
                            SimpleNamespace(
                                name="recheck_ab_test",
                                args={"comparison_id": "ab-test_demo_01"},
                            ),
                            SimpleNamespace(
                                name="get_peer_benchmarks",
                                args={},
                            ),
                            SimpleNamespace(
                                name="inspect_creative_media",
                                args={"ad_id": "ad_demo_04"},
                            ),
                        ]
                        return (
                            SimpleNamespace(
                                candidates=[],
                                function_calls=fcalls,
                                text="",
                            ),
                            "gemini-2.5-flash",
                            ev,
                        )
                    return (
                        SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                        "gemini-2.5-flash",
                        ev,
                    )

                plan = CampaignPlan(
                    case_id="demo_03",
                    allocations_json=[
                        AllocationItem(
                            ad_variant_id="ad_demo_04",
                            scope=ScopeRef(scope_id="scope_demo_03_a"),
                            allocation_usd=160,
                        )
                    ],
                    unallocated_budget_usd=0,
                    decision_metrics_json=[
                        DecisionMetricItem(
                            ad_variant_id="ad_demo_04",
                            scope=ScopeRef(scope_id="scope_demo_03_a"),
                            spend_usd=120,
                            qualifying_outcomes=20,
                            primary=PrimaryMetric(
                                name="cost_per_outcome",
                                value=6.0,
                                unit="USD",
                                status="confirmed",
                            ),
                            secondary=SecondaryMetric(
                                name="seven_day_return_rate",
                                value=6.0,
                                unit="percent",
                                status="confirmed",
                                operator="<=",
                                limit=10.0,
                                meets_limit=True,
                            ),
                        )
                    ],
                    creative_recommendations_json=[],
                    comparisons_json=[
                        ComparisonItem(
                            status="analyzed",
                            comparison_id="ab-test_demo_01",
                            arms=["arm_01", "arm_02"],
                            varied=["creative_visual"],
                            held_fixed=["audience", "offer"],
                            finding="arm_02 outperformed arm_01 ($4.00 vs $6.00 CPO).",
                        )
                    ],
                    evidence_refs_json=[
                        EvidenceRefItem(source_id="demo_03", detail="Budget $160"),
                        EvidenceRefItem(source_id="ab-test_demo_01", detail="Completed A/B test"),
                        EvidenceRefItem(source_id="ad_demo_04", detail="Inspected creative"),
                    ],
                    rationale="Pooled multi-delivery A/B evidence and inspected creative media.",
                )
                ev = rt.usage_tracker.record(
                    component=component,
                    model="gemini-2.5-flash",
                    input_tokens=220,
                    output_tokens=80,
                    case_id=case_id,
                )
                return (
                    SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
                    "gemini-2.5-flash",
                    ev,
                )

            rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=runtime_factory)
        with TestClient(app) as client:
            # First run: inspect_creative_media hits fake media model (cache_hit=False)
            resp1 = client.post("/api/v1/allocate/stream", json={"case_id": "demo_03"})
            assert resp1.status_code == 200
            events1 = _parse_sse_frames(resp1.text)
            tool_events1 = [p for ev, p in events1 if ev == "tool_called"]
            assert [t["tool_name"] for t in tool_events1] == [
                "recheck_ab_test",
                "get_peer_benchmarks",
                "inspect_creative_media",
            ]
            assert tool_events1[2]["args"] == {"ad_id": "ad_demo_04"}
            assert tool_events1[2]["cache_hit"] is False
            assert "Shop Now" in tool_events1[2]["result_preview"]
            assert media_model_calls["n"] == 1

            # tool_called events must arrive strictly before node_completed(agent)
            names1 = [ev for ev, _ in events1]
            agent_done_idx = next(
                i for i, (ev, p) in enumerate(events1)
                if ev == "node_completed" and p["node"] == "agent"
            )
            last_tool_idx = max(i for i, ev in enumerate(names1) if ev == "tool_called")
            assert last_tool_idx < agent_done_idx

            # Second run: inspect_creative_media hits disk cache (cache_hit=True, 0 new calls)
            resp2 = client.post("/api/v1/allocate/stream", json={"case_id": "demo_03"})
            assert resp2.status_code == 200
            events2 = _parse_sse_frames(resp2.text)
            tool_events2 = [p for ev, p in events2 if ev == "tool_called"]
            assert tool_events2[2]["tool_name"] == "inspect_creative_media"
            assert tool_events2[2]["cache_hit"] is True
            assert media_model_calls["n"] == 1

    print("[PASS] SSE live tool_called events and cache-hit badge tests passed.")


def test_sync_allocate_what_if_overrides_and_fallback() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)

        def fallback_runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                max_verify_retries=max_retries if max_retries is not None else 2,
                api_key="dummy-key",
            )

            def failing_call_gemini(*, contents, config, component, case_id, deadline=None):
                raise TimeoutError("Simulated Gemini timeout")

            rt.call_gemini = failing_call_gemini  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=fallback_runtime_factory)
        with TestClient(app) as client:
            # 1. Sync /allocate on demo_01 with budget_override_usd=100.0
            sync_resp = client.post(
                "/api/v1/allocate",
                json={"case_id": "demo_01", "budget_override_usd": 100.0},
            )
            assert sync_resp.status_code == 200
            data = sync_resp.json()
            assert data["case_id"] == "demo_01"
            assert data["fallback_used"] is True
            assert data["usage"]["model"] == "deterministic_fallback"
            assert data["usage"]["total_tokens"] == 0
            assert data["plan"]["allocations_json"] == [
                {
                    "ad_variant_id": "ad_demo_02",
                    "scope": {"scope_id": "scope_demo_01_a"},
                    "allocation_usd": 100,
                }
            ]
            assert data["plan"]["unallocated_budget_usd"] == 0
            assert data["trace_summary"]["budget_overridden"] is True
            assert data["trace_summary"]["default_budget_usd"] == 200.0
            assert data["trace_summary"]["effective_budget_usd"] == 100.0
            assert data["trace_summary"]["verifier_result"]["passed"] is True

            # 2. What-if as_of_override on demo_02:
            #    default as_of=2026-07-10 -> pending -> unallocated 150
            #    as_of_override=2026-07-12 -> settled -> funded 150!
            default_r = client.post("/api/v1/allocate", json={"case_id": "demo_02"})
            assert default_r.status_code == 200
            assert default_r.json()["plan"]["allocations_json"] == []
            assert default_r.json()["plan"]["unallocated_budget_usd"] == 150

            stream_override = client.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_02", "as_of_override": "2026-07-12"},
            )
            assert stream_override.status_code == 200
            events = _parse_sse_frames(stream_override.text)
            assert events[0][0] == "run_started"
            assert events[0][1]["as_of"] == "2026-07-12"
            assert events[-1][0] == "run_completed"
            assert events[-1][1]["fallback_used"] is True
            assert events[-1][1]["plan"]["allocations_json"] == [
                {
                    "ad_variant_id": "ad_demo_03",
                    "scope": {"scope_id": "scope_demo_02_a"},
                    "allocation_usd": 150,
                }
            ]
            assert events[-1][1]["plan"]["unallocated_budget_usd"] == 0

            # 3. Zero budget edge case
            zero_r = client.post(
                "/api/v1/allocate",
                json={"case_id": "demo_01", "budget_override_usd": 0.0},
            )
            assert zero_r.status_code == 200
            assert zero_r.json()["plan"]["allocations_json"] == []
            assert zero_r.json()["plan"]["unallocated_budget_usd"] == 0

    print("[PASS] Sync /allocate, what-if overrides (as_of & budget), and fallback tests passed.")


def test_run_error_and_http_guards() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)

        def broken_runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                api_key="dummy-key",
            )

            def boom(_req: Any) -> dict[str, Any]:
                raise RuntimeError("Simulated store failure during stream")

            rt.store.build_case_context = boom  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=broken_runtime_factory)
        with TestClient(app) as client:
            # OpenAPI includes new endpoints
            spec = client.get("/openapi.json").json()
            assert "/api/v1/allocate" in spec["paths"]
            assert "/api/v1/allocate/stream" in spec["paths"]

            # Unhandled graph error streams run_error after run_started
            err_stream = client.post("/api/v1/allocate/stream", json={"case_id": "demo_01"})
            assert err_stream.status_code == 200
            events = _parse_sse_frames(err_stream.text)
            assert [ev for ev, _ in events] == ["run_started", "run_error"]
            assert events[1][1]["error_code"] == "graph_execution_error"
            assert "Simulated store failure" in events[1][1]["message"]

            # Sync /allocate turns run_error into HTTP 500
            err_sync = client.post("/api/v1/allocate", json={"case_id": "demo_01"})
            assert err_sync.status_code == 500
            assert "Simulated store failure" in err_sync.json()["detail"]

            # Input & lookup error guards
            assert client.post("/api/v1/allocate", json={"case_id": "unknown_999"}).status_code == 404
            assert client.post("/api/v1/allocate/stream", json={"case_id": "unknown_999"}).status_code == 404
            assert client.post("/api/v1/allocate", json={"case_id": "../.env"}).status_code == 400
            assert client.post("/api/v1/allocate", json={"case_id": "demo_01", "budget_override_usd": -1}).status_code == 422
            assert client.post("/api/v1/allocate", json={"case_id": "demo_01", "as_of_override": "2026-02-30"}).status_code == 422

        # Missing dataset -> HTTP 503
        empty_ds = tmp_path / "empty_ds"
        empty_ds.mkdir()
        empty_app = create_app(_make_settings(tmp_path, dataset_dir=empty_ds))
        with TestClient(empty_app) as empty_client:
            r503 = empty_client.post("/api/v1/allocate/stream", json={"case_id": "demo_01"})
            assert r503.status_code == 503
            assert "seed_demo_data.py" in r503.json()["detail"]

    print("[PASS] SSE run_error and HTTP 400/404/422/503 guard tests passed.")


def test_live_incremental_sse_delivery() -> None:
    """Verify SSE events flush incrementally mid-run (before agent_node returns)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        phase2_gate = threading.Event()

        def gated_runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                rpm=0,
                api_key="dummy-key",
            )
            tool_turn = {"n": 0}

            def fake_call_gemini(*, contents, config, component, case_id, deadline=None):
                if getattr(config, "response_schema", None) is None:
                    tool_turn["n"] += 1
                    ev = rt.usage_tracker.record(
                        component=component,
                        model="mock-gemini",
                        input_tokens=50,
                        output_tokens=10,
                        case_id=case_id,
                    )
                    if tool_turn["n"] == 1:
                        return (
                            SimpleNamespace(
                                candidates=[],
                                function_calls=[
                                    SimpleNamespace(name="get_peer_benchmarks", args={})
                                ],
                                text="",
                            ),
                            "mock-gemini",
                            ev,
                        )
                    return (
                        SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                        "mock-gemini",
                        ev,
                    )

                # Block Phase 2 until client has already received run_started, load_context, and tool_called!
                assert phase2_gate.wait(timeout=5.0), "Client did not receive pre-agent events incrementally"
                plan = CampaignPlan(
                    case_id=case_id,
                    allocations_json=[
                        AllocationItem(
                            ad_variant_id="ad_demo_04",
                            scope=ScopeRef(scope_id="scope_demo_03_a"),
                            allocation_usd=160,
                        )
                    ],
                    unallocated_budget_usd=0,
                    decision_metrics_json=[],
                    creative_recommendations_json=[],
                    comparisons_json=[],
                    evidence_refs_json=[EvidenceRefItem(source_id="demo_03", detail="Budget $160")],
                    rationale="Incremental stream test plan.",
                )
                ev = rt.usage_tracker.record(
                    component=component,
                    model="mock-gemini",
                    input_tokens=100,
                    output_tokens=30,
                    case_id=case_id,
                )
                return SimpleNamespace(parsed=plan, text=plan.model_dump_json()), "mock-gemini", ev

            rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
            return rt

        app = create_app(settings, runtime_factory=gated_runtime_factory)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        server = uvicorn.Server(config)
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, "Uvicorn test server failed to start within 5s"

        async def _run() -> None:
            received_before_gate: list[tuple[str, dict[str, Any]]] = []
            received_after_gate: list[tuple[str, dict[str, Any]]] = []

            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",
                timeout=10.0,
            ) as client:
                async with client.stream(
                    "POST",
                    "/api/v1/allocate/stream",
                    json={"case_id": "demo_03"},
                ) as resp:
                    assert resp.status_code == 200
                    assert resp.headers["content-type"].startswith("text/event-stream")
                    assert resp.headers.get("cache-control") == "no-cache"
                    assert resp.headers.get("x-accel-buffering") == "no"
                    lines_iter = resp.aiter_lines()

                    async def _next_event() -> tuple[str, dict[str, Any]] | None:
                        ev_name: str | None = None
                        data_raw: str | None = None
                        async for line in lines_iter:
                            if line == "":
                                if ev_name is not None and data_raw is not None:
                                    return ev_name, json.loads(data_raw)
                                continue
                            if line.startswith("event:"):
                                ev_name = line[len("event:") :].strip()
                            elif line.startswith("data:"):
                                data_raw = line[len("data:") :].strip()
                        return None

                    # Read first 3 events while Phase 2 is blocked!
                    for _ in range(3):
                        frame = await asyncio.wait_for(_next_event(), timeout=3.0)
                        assert frame is not None
                        received_before_gate.append(frame)

                    assert [e for e, _ in received_before_gate] == [
                        "run_started",
                        "node_completed",
                        "tool_called",
                    ]
                    assert received_before_gate[1][1]["node"] == "load_context"
                    assert received_before_gate[2][1]["tool_name"] == "get_peer_benchmarks"

                    # Now release Phase 2 and read remaining events
                    phase2_gate.set()
                    while True:
                        frame = await asyncio.wait_for(_next_event(), timeout=3.0)
                        if frame is None:
                            break
                        received_after_gate.append(frame)

            assert [e for e, _ in received_after_gate] == [
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "run_completed",
            ]
            assert [p["node"] for e, p in received_after_gate if e == "node_completed"] == [
                "agent",
                "verify",
                "save_trace",
            ]

        try:
            asyncio.run(_run())
        finally:
            server.should_exit = True
            server_thread.join(timeout=3.0)

    print("[PASS] Live incremental SSE delivery (pre-agent tool streaming) test passed.")


def test_updates_only_fallback_tool_emission() -> None:
    """Verify stream_allocation_events handles plain `updates` dicts without custom stream events."""
    from backend.api.models import AllocateRequest
    from backend.services.stream_runner import prepare_allocation_input, stream_allocation_events

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        prepared = prepare_allocation_input(settings, AllocateRequest(case_id="demo_03"))
        rt = AgentRuntime(
            dataset_dir=settings.dataset_dir,
            traces_dir=settings.traces_dir,
            cache_path=settings.cache_path,
            rpm=0,
            api_key="dummy-key",
        )

        class _UpdatesOnlyFakeGraph:
            async def astream(self, state: dict[str, Any], stream_mode: Any = None):
                yield {"load_context_node": {"case_context": {"eligible_scopes": [], "ineligible_scopes": [], "eligible_metrics": [], "ab_tests": [], "video_segment_metrics": [], "ad_limits": {"active_list": []}, "valid_source_ids": []}, "allocation_hint": {"allocations": [], "unallocated_budget_usd": 160}}}
                yield {
                    "agent_node": {
                        "tool_calls": [
                            {"tool": "recheck_ab_test", "args": {"comparison_id": "ab-test_demo_01"}, "found": True},
                            {"tool": "get_peer_benchmarks", "args": {}, "result_counts": {"peer_ads": 1, "peer_deliveries": 1}},
                        ],
                        "token_usage": [{"model": "mock-model", "input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "estimated_cost_usd": 0.0, "cache_hit": False}],
                        "plan": CampaignPlan(
                            case_id="demo_03",
                            allocations_json=[],
                            unallocated_budget_usd=160,
                            rationale="Hold spend in updates-only mock.",
                        ).to_parsed_dict(),
                    }
                }
                yield {
                    "verify_node": {
                        "verifier_result": {"case_id": "demo_03", "passed": True, "checks": {}, "errors": [], "warnings": []},
                        "verification_history": [{"case_id": "demo_03", "passed": True, "checks": {}, "errors": [], "warnings": []}],
                        "retries": 0,
                    }
                }
                yield {"save_trace_node": {"trace_path": str(settings.traces_dir / "demo_03.json")}}

        async def _collect() -> list[tuple[str, dict[str, Any]]]:
            return [
                ev
                async for ev in stream_allocation_events(
                    prepared,
                    rt,
                    graph=_UpdatesOnlyFakeGraph(),
                )
            ]

        events = asyncio.run(_collect())
        assert [ev for ev, _ in events] == [
            "run_started",
            "node_completed",
            "tool_called",
            "tool_called",
            "node_completed",
            "node_completed",
            "verifier_result",
            "node_completed",
            "run_completed",
        ]
        tool_events = [p for ev, p in events if ev == "tool_called"]
        assert [t["tool_name"] for t in tool_events] == ["recheck_ab_test", "get_peer_benchmarks"]

    print("[PASS] Updates-only fallback tool emission checks passed.")


if __name__ == "__main__":
    test_sse_streaming_ordering_and_headers()
    test_sse_retry_streaming_on_budget_cap_violation()
    test_sse_tool_called_events_and_cache_hits()
    test_sync_allocate_what_if_overrides_and_fallback()
    test_run_error_and_http_guards()
    test_live_incremental_sse_delivery()
    test_updates_only_fallback_tool_emission()