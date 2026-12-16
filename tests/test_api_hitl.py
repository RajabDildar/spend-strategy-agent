#!/usr/bin/env python3
"""Offline tests for Milestone 3.3 Human-in-the-Loop (HITL) approval gate and resume API."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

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
    EvidenceRefItem,
    ScopeRef,
)
from scripts.seed_demo_data import seed_demo_dataset  # noqa: E402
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
        parsed.append((event_name, json.loads("\n".join(data_lines))))
    return parsed


def _build_demo01_runtime_factory(*, revise_on_feedback: bool = False):
    """Build a mock AgentRuntime factory for demo_01 supporting HITL revision."""
    recorded_prompts: list[str] = []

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
                    input_tokens=80,
                    output_tokens=5,
                    case_id=case_id,
                )
                return (
                    SimpleNamespace(candidates=[], function_calls=[], text="READY"),
                    "gemini-2.5-flash",
                    ev,
                )

            combined_text = " ".join(
                getattr(part, "text", "") or ""
                for msg in contents
                for part in getattr(msg, "parts", [])
            )
            recorded_prompts.append(combined_text)

            if revise_on_feedback and "Human reviewer rejected" in combined_text:
                alloc_usd = 80
                unalloc_usd = 120
                rationale = "Revised per human feedback: capped ad_demo_02 allocation at $80."
            else:
                alloc_usd = 140
                unalloc_usd = 60
                rationale = "Allocated $140 to ad_demo_02 up to scope cap."

            plan = CampaignPlan(
                case_id=case_id,
                allocations_json=[
                    AllocationItem(
                        ad_variant_id="ad_demo_02",
                        scope=ScopeRef(scope_id="scope_demo_01_a"),
                        allocation_usd=alloc_usd,
                    )
                ],
                unallocated_budget_usd=unalloc_usd,
                decision_metrics_json=[],
                creative_recommendations_json=[],
                comparisons_json=[],
                evidence_refs_json=[
                    EvidenceRefItem(source_id="demo_01", detail="Budget $200"),
                    EvidenceRefItem(source_id="scope_demo_01_a", detail="Scope cap $140"),
                ],
                rationale=rationale,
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

    return runtime_factory, recorded_prompts


def test_hitl_pause_and_approve_across_restart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        before_hashes = _hash_sqlite_files(dataset_dir)
        factory, _ = _build_demo01_runtime_factory()

        # 1. Start stream with require_approval_above_usd=100 -> pauses at interrupt
        app1 = create_app(settings, runtime_factory=factory)
        with TestClient(app1) as client1:
            resp = client1.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_01", "require_approval_above_usd": 100.0},
            )
            assert resp.status_code == 200
            events = _parse_sse_frames(resp.text)
            assert [ev for ev, _ in events] == [
                "run_started",
                "node_completed",
                "node_completed",
                "node_completed",
                "verifier_result",
                "approval_required",
            ]
            approval = events[-1][1]
            thread_id = approval["thread_id"]
            assert thread_id.startswith("thr_")
            assert approval["case_id"] == "demo_01"
            assert approval["total_allocated_usd"] == 140.0
            assert approval["require_approval_above_usd"] == 100.0
            assert any("exceeds approval threshold" in r for r in approval["trigger_reasons"])
            assert approval["plan"]["allocations_json"][0]["allocation_usd"] == 140
            assert not (settings.traces_dir / "demo_01.json").exists()
            assert (settings.traces_dir / "checkpoints.sqlite").is_file()

        # 2. Resume with approval from a fresh app instance backed by the same checkpoints.sqlite
        app2 = create_app(settings, runtime_factory=factory)
        with TestClient(app2) as client2:
            resume_resp = client2.post(
                f"/api/v1/allocate/{thread_id}/resume",
                json={"approved": True, "feedback": "Looks good, proceed."},
            )
            assert resume_resp.status_code == 200, (
                f"Expected 200, got {resume_resp.status_code}: {resume_resp.text}"
            )
            assert resume_resp.headers["content-type"].startswith("text/event-stream")
            resume_events = _parse_sse_frames(resume_resp.text)
            assert [ev for ev, _ in resume_events] == [
                "node_completed",
                "node_completed",
                "run_completed",
            ]
            assert [p["node"] for ev, p in resume_events if ev == "node_completed"] == [
                "approval_gate",
                "save_trace",
            ]
            assert resume_events[0][1]["summary"]["decision"] == "approved"
            done = resume_events[-1][1]
            assert done["case_id"] == "demo_01"
            assert done["plan"]["allocations_json"][0]["allocation_usd"] == 140

            trace_file = settings.traces_dir / "demo_01.json"
            assert trace_file.is_file()
            saved_trace = json.loads(trace_file.read_text(encoding="utf-8"))
            assert saved_trace["human_approval"]["decision"] == "approved"
            assert saved_trace["human_approval"]["feedback"] == "Looks good, proceed."

            # Re-resuming finalized thread returns HTTP 409
            dup_resp = client2.post(
                f"/api/v1/allocate/{thread_id}/resume",
                json={"approved": True},
            )
            assert dup_resp.status_code == 409

        assert before_hashes == _hash_sqlite_files(dataset_dir)
        assert not list(dataset_dir.glob("*-wal"))
        assert not list(dataset_dir.glob("*-shm"))

    print("[PASS] HITL pause at interrupt and resume with approval passed.")


def test_hitl_reject_with_feedback_and_verifier_warning_trigger() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        factory, prompts = _build_demo01_runtime_factory(revise_on_feedback=True)

        app = create_app(settings, runtime_factory=factory)
        with TestClient(app) as client:
            # 1. Pause at $140 > $100 threshold
            r1 = client.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_01", "require_approval_above_usd": 100.0},
            )
            assert r1.status_code == 200
            events1 = _parse_sse_frames(r1.text)
            assert events1[-1][0] == "approval_required"
            thread_id = events1[-1][1]["thread_id"]

            # 2. Reject with feedback -> agent revises to $80 <= $100 -> completes cleanly
            r2 = client.post(
                f"/api/v1/allocate/{thread_id}/resume",
                json={
                    "approved": False,
                    "feedback": "Cap allocation at $80 to limit initial spend.",
                },
            )
            assert r2.status_code == 200
            events2 = _parse_sse_frames(r2.text)
            assert [ev for ev, _ in events2] == [
                "node_completed",
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "run_completed",
            ]
            assert [p["node"] for ev, p in events2 if ev == "node_completed"] == [
                "approval_gate",
                "agent",
                "verify",
                "save_trace",
            ]
            assert any("Cap allocation at $80" in p for p in prompts)
            done = events2[-1][1]
            assert done["plan"]["allocations_json"] == [
                {
                    "ad_variant_id": "ad_demo_02",
                    "scope": {"scope_id": "scope_demo_01_a"},
                    "allocation_usd": 80,
                }
            ]
            assert done["plan"]["unallocated_budget_usd"] == 120

        # 3. Verifier warning triggers HITL even when total allocated spend <= threshold
        def warning_runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            rt = factory(cfg, tracker, max_retries)
            orig_call = rt.call_gemini

            def warn_call_gemini(*, contents, config, component, case_id, deadline=None):
                resp, model, ev = orig_call(
                    contents=contents,
                    config=config,
                    component=component,
                    case_id=case_id,
                    deadline=deadline,
                )
                if getattr(config, "response_schema", None) is not None:
                    # Add scope_demo_01_b with $10 (if not present, no historical delivery -> verifier warning,
                    # wait: verifier requires settled secondary metric; instead patch verifier warning via store/ctx
                    # or test sync resume on a warning plan).
                    pass
                return resp, model, ev

            rt.call_gemini = warn_call_gemini  # type: ignore[method-assign]
            return rt

        # Patch verifier warning deterministically in agent/graph via monkeypatch of verify_campaign_plan
        import agent.graph as ag

        orig_verify = ag.verify_campaign_plan
        try:
            def warn_verify(plan: Any, ctx: Any, **kwargs: Any) -> dict[str, Any]:
                res = orig_verify(plan, ctx, **kwargs)
                res["warnings"] = ["Synthetic guardrail warning: high concentration in single ad."]
                return res

            ag.verify_campaign_plan = warn_verify
            app_warn = create_app(settings, runtime_factory=warning_runtime_factory)
            with TestClient(app_warn) as client_w:
                # Threshold $500 > $140 allocated, yet warning still pauses for approval!
                rw = client_w.post(
                    "/api/v1/allocate/stream",
                    json={"case_id": "demo_01", "require_approval_above_usd": 500.0},
                )
                assert rw.status_code == 200
                ew = _parse_sse_frames(rw.text)
                assert ew[-1][0] == "approval_required"
                assert any("warning" in r.lower() for r in ew[-1][1]["trigger_reasons"])
                tid_w = ew[-1][1]["thread_id"]

                # Test stream=false JSON resume mode
                rs = client_w.post(
                    f"/api/v1/allocate/{tid_w}/resume",
                    json={"approved": True, "stream": False},
                )
                assert rs.status_code == 200
                js = rs.json()
                assert js["status"] == "completed"
                assert js["thread_id"] == tid_w
                assert js["plan"]["allocations_json"][0]["allocation_usd"] == 140
        finally:
            ag.verify_campaign_plan = orig_verify

    print("[PASS] HITL reject with feedback and verifier-warning trigger checks passed.")


def test_hitl_missing_thread_and_disk_wipe_returns_404_session_expired() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        factory, _ = _build_demo01_runtime_factory()

        app = create_app(settings, runtime_factory=factory)
        with TestClient(app) as client:
            # 1. Missing thread_id -> 404 SESSION_EXPIRED
            r_missing = client.post(
                "/api/v1/allocate/thr_missing_999/resume",
                json={"approved": True},
            )
            assert r_missing.status_code == 404
            assert r_missing.json() == {
                "error_code": "SESSION_EXPIRED",
                "detail": "Approval session expired after server restart. Please re-run the case.",
            }

            # 2. Invalid thread_id format -> 400
            r_bad = client.post(
                "/api/v1/allocate/..bad/resume",
                json={"approved": True},
            )
            assert r_bad.status_code == 400

            # 3. Create checkpointed session, then delete traces/checkpoints.sqlite (Render disk wipe)
            r_pause = client.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_01", "require_approval_above_usd": 50.0},
            )
            assert r_pause.status_code == 200
            events = _parse_sse_frames(r_pause.text)
            assert events[-1][0] == "approval_required"
            thread_id = events[-1][1]["thread_id"]

            for p in settings.traces_dir.glob("checkpoints.sqlite*"):
                p.unlink()

            r_wiped = client.post(
                f"/api/v1/allocate/{thread_id}/resume",
                json={"approved": True},
            )
            assert r_wiped.status_code == 404
            assert r_wiped.json() == {
                "error_code": "SESSION_EXPIRED",
                "detail": "Approval session expired after server restart. Please re-run the case.",
            }

    print("[PASS] HITL missing/wiped thread_id HTTP 404 SESSION_EXPIRED tests passed.")


if __name__ == "__main__":
    test_hitl_pause_and_approve_across_restart()
    test_hitl_reject_with_feedback_and_verifier_warning_trigger()
    test_hitl_missing_thread_and_disk_wipe_returns_404_session_expired()
