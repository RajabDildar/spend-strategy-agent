#!/usr/bin/env python3
"""Offline tests for slowapi rate limiting and /api/v1/health usage breakdown."""

from __future__ import annotations

import json
import os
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
from scripts.seed_demo_data import _make_synthetic_png, seed_demo_dataset  # noqa: E402
from tools.media_inspector import (  # noqa: E402
    CreativeInspectionResult,
    MediaInspector,
    TimestampedScene,
)
from tools.usage_tracker import UsageTracker  # noqa: E402

_MINIMAL_PNG = _make_synthetic_png(16, 16, bg_rgb=(240, 240, 240), accent_rgb=(30, 80, 200))


def _make_settings(
    tmp_path: Path,
    *,
    rate_limit_enabled: bool = True,
    rate_limit_allocate: str = "2/hour",
    rate_limit_upload: str = "2/hour",
    cors_origins: list[str] | None = None,
) -> AppSettings:
    ds_dir = tmp_path / "dataset"
    traces_dir = tmp_path / "traces"
    cache_path = tmp_path / "cache" / "creative_cache.json"
    usage_log = traces_dir / "usage_log.jsonl"
    uploads_dir = tmp_path / "uploads"
    return AppSettings(
        dataset_dir=ds_dir,
        traces_dir=traces_dir,
        cache_path=cache_path,
        usage_log_path=usage_log,
        cors_origins=cors_origins or ["http://localhost:3000"],
        uploads_dir=uploads_dir,
        rate_limit_enabled=rate_limit_enabled,
        rate_limit_allocate=rate_limit_allocate,
        rate_limit_upload=rate_limit_upload,
    )


def _offline_runtime_factory(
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
                input_tokens=50,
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
            rationale="Allocated $140 to ad_demo_02 up to scope cap.",
        )
        ev = rt.usage_tracker.record(
            component=component,
            model="gemini-2.5-flash",
            input_tokens=150,
            output_tokens=60,
            case_id=case_id,
        )
        return (
            SimpleNamespace(parsed=plan, text=plan.model_dump_json()),
            "gemini-2.5-flash",
            ev,
        )

    rt._call_gemini = fake_call_gemini  # type: ignore[method-assign]
    return rt


def _offline_media_inspector_factory(
    cfg: AppSettings, tracker: UsageTracker
) -> MediaInspector:
    class _FakeModels:
        def generate_content(
            self, *, model: str, contents: list[Any], config: object
        ) -> SimpleNamespace:
            parsed = CreativeInspectionResult(
                media_kind="image",
                visual_elements=["high-contrast border"],
                visible_headlines_and_text=["Order ahead"],
                visible_cta="Order Now",
                creative_language="English",
                audio_or_voiceover_summary=None,
                timestamped_scenes=[
                    TimestampedScene(
                        start_mm_ss="00:00",
                        end_mm_ss="00:00",
                        description="Banner graphic",
                        on_screen_text=["Order ahead"],
                        cta_visible="Order Now",
                    )
                ],
                segment_window_analysis=[],
                concise_summary="Clean synthetic PNG banner.",
            )
            return SimpleNamespace(
                parsed=parsed,
                text=parsed.model_dump_json(),
                usage_metadata=SimpleNamespace(
                    prompt_token_count=20,
                    candidates_token_count=15,
                    cached_content_token_count=0,
                    thoughts_token_count=0,
                    total_token_count=35,
                ),
            )

    inspector = MediaInspector(
        dataset_dir=cfg.dataset_dir,
        cache_path=cfg.cache_path,
        usage_tracker=tracker,
        models=["gemini-2.5-flash"],
        api_key="dummy-key",
    )
    inspector._client = SimpleNamespace(models=_FakeModels(), files=SimpleNamespace())
    return inspector


def test_allocate_rate_limit_enforced_per_ip_with_cors_and_retry_after() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = _make_settings(
            tmp_path,
            rate_limit_enabled=True,
            rate_limit_allocate="2/hour",
            cors_origins=["https://spend-dashboard.vercel.app"],
        )
        assert seed_demo_dataset(settings.dataset_dir) == 0

        app = create_app(settings=settings, runtime_factory=_offline_runtime_factory)
        with TestClient(app) as client:
            headers_ip1 = {
                "Origin": "https://spend-dashboard.vercel.app",
                "X-Forwarded-For": "198.51.100.10, 10.0.0.1",
            }
            # 1st call: sync /allocate -> 200
            r1 = client.post("/api/v1/allocate", json={"case_id": "demo_01"}, headers=headers_ip1)
            assert r1.status_code == 200, r1.text

            # 2nd call: SSE /allocate/stream -> 200 (shares RATE_LIMIT_ALLOCATE bucket)
            r2 = client.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_01"},
                headers=headers_ip1,
            )
            assert r2.status_code == 200, r2.text

            # 3rd call from same X-Forwarded-For IP -> 429 + Retry-After + CORS header
            r3 = client.post(
                "/api/v1/allocate/stream",
                json={"case_id": "demo_01"},
                headers=headers_ip1,
            )
            assert r3.status_code == 429, r3.text
            body = r3.json()
            assert body["error_code"] == "RATE_LIMIT_EXCEEDED"
            assert "detail" in body and "rate limit" in body["detail"].lower()
            retry_after = int(r3.headers.get("retry-after", "0"))
            assert retry_after >= 1
            assert (
                r3.headers.get("access-control-allow-origin")
                == "https://spend-dashboard.vercel.app"
            )

            # Different visitor IP has an independent bucket
            r_other_ip = client.post(
                "/api/v1/allocate",
                json={"case_id": "demo_01"},
                headers={"X-Forwarded-For": "203.0.113.42"},
            )
            assert r_other_ip.status_code == 200, r_other_ip.text

            # Read-only & deterministic evaluate routes remain available when allocate quota is full
            assert client.get("/api/v1/health", headers=headers_ip1).status_code == 200
            assert client.get("/api/v1/cases", headers=headers_ip1).status_code == 200
            assert (
                client.post(
                    "/api/v1/evaluate",
                    json={"case_id": "demo_01", "run_llm_judge": False},
                    headers=headers_ip1,
                ).status_code
                == 200
            )

    print("[PASS] Allocate & SSE rate limit per-IP, Retry-After, and CORS checks passed.")


def test_upload_rate_limit_enforced() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = _make_settings(
            tmp_path,
            rate_limit_enabled=True,
            rate_limit_upload="2/hour",
        )
        assert seed_demo_dataset(settings.dataset_dir) == 0

        app = create_app(
            settings=settings,
            media_inspector_factory=_offline_media_inspector_factory,
        )
        with TestClient(app) as client:
            for idx in range(2):
                resp = client.post(
                    "/api/v1/media/upload",
                    files={"file": (f"creative_{idx}.png", _MINIMAL_PNG, "image/png")},
                    headers={"X-Real-IP": "192.0.2.77"},
                )
                assert resp.status_code == 200, resp.text

            blocked = client.post(
                "/api/v1/media/upload",
                files={"file": ("creative_3.png", _MINIMAL_PNG, "image/png")},
                headers={"X-Real-IP": "192.0.2.77"},
            )
            assert blocked.status_code == 429, blocked.text
            assert blocked.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
            assert int(blocked.headers.get("retry-after", "0")) >= 1

    print("[PASS] Media upload rate limit per-IP checks passed.")


def test_rate_limit_disabled_via_env_in_ci() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        saved_env = {
            key: os.environ.get(key)
            for key in (
                "RATE_LIMIT_ENABLED",
                "RATE_LIMIT_ALLOCATE",
                "RATE_LIMIT_UPLOAD",
                "SPEND_DATASET_DIR",
                "SPEND_TRACES_DIR",
                "SPEND_CACHE_PATH",
                "SPEND_UPLOADS_DIR",
            )
        }
        try:
            os.environ["RATE_LIMIT_ENABLED"] = "false"
            os.environ["RATE_LIMIT_ALLOCATE"] = "1/hour"
            os.environ["RATE_LIMIT_UPLOAD"] = "1/hour"
            os.environ["SPEND_DATASET_DIR"] = str(tmp_path / "dataset")
            os.environ["SPEND_TRACES_DIR"] = str(tmp_path / "traces")
            os.environ["SPEND_CACHE_PATH"] = str(tmp_path / "cache" / "creative_cache.json")
            os.environ["SPEND_UPLOADS_DIR"] = str(tmp_path / "uploads")

            settings = AppSettings.from_env()
            assert settings.rate_limit_enabled is False
            assert settings.rate_limit_allocate == "1/hour"
            assert settings.rate_limit_upload == "1/hour"
            assert seed_demo_dataset(settings.dataset_dir) == 0

            app = create_app(
                settings=settings,
                runtime_factory=_offline_runtime_factory,
                media_inspector_factory=_offline_media_inspector_factory,
            )
            with TestClient(app) as client:
                for _ in range(3):
                    r_alloc = client.post("/api/v1/allocate", json={"case_id": "demo_01"})
                    assert r_alloc.status_code == 200, r_alloc.text
                    r_up = client.post(
                        "/api/v1/media/upload",
                        files={"file": ("ci_test.png", _MINIMAL_PNG, "image/png")},
                    )
                    assert r_up.status_code == 200, r_up.text
        finally:
            for key, prev in saved_env.items():
                if prev is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = prev

    print("[PASS] RATE_LIMIT_ENABLED=false CI bypass checks passed.")


def test_health_usage_by_model_breakdown() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = _make_settings(tmp_path)
        assert seed_demo_dataset(settings.dataset_dir) == 0
        settings.traces_dir.mkdir(parents=True, exist_ok=True)
        records = [
            {
                "component": "agent_plan",
                "model": "gemini-2.5-flash",
                "input_tokens": 1000,
                "output_tokens": 250,
                "cached_tokens": 100,
                "total_tokens": 1250,
                "estimated_cost_usd": 0.000898,
                "cache_hit": False,
            },
            {
                "component": "media_inspect",
                "model": "gemini-2.5-flash",
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "cache_hit": True,
            },
            {
                "component": "eval_judge",
                "model": "gpt-4o-mini",
                "input_tokens": 600,
                "output_tokens": 150,
                "cached_tokens": 0,
                "total_tokens": 750,
                "estimated_cost_usd": 0.00018,
                "cache_hit": False,
                "extra": {"provider": "openai"},
            },
        ]
        settings.usage_log_path.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8",
        )

        app = create_app(settings=settings)
        with TestClient(app) as client:
            health = client.get("/api/v1/health").json()
            assert health["version"] == "3.0.0"
            cache = health["cache"]
            assert cache["usage_events_count"] == 3
            assert cache["usage_cache_hits_count"] == 1
            assert cache["usage_input_tokens"] == 1600
            assert cache["usage_output_tokens"] == 400
            assert cache["usage_cached_tokens"] == 100
            assert cache["usage_total_tokens"] == 2000
            assert len(cache["usage_by_model"]) == 2
            by_name = {item["model"]: item for item in cache["usage_by_model"]}
            assert by_name["gemini-2.5-flash"]["calls"] == 1
            assert by_name["gemini-2.5-flash"]["provider"] == "gemini"
            assert by_name["gpt-4o-mini"]["provider"] == "openai"

    print("[PASS] /api/v1/health per-model usage_log.jsonl breakdown checks passed.")


if __name__ == "__main__":
    test_allocate_rate_limit_enforced_per_ip_with_cors_and_retry_after()
    test_upload_rate_limit_enforced()
    test_rate_limit_disabled_via_env_in_ci()
    test_health_usage_by_model_breakdown()
