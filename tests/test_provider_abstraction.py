#!/usr/bin/env python3
"""Offline tests for cross-provider StructuredLLMClient abstraction and POST /api/v1/evaluate."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.graph import AgentRuntime, build_campaign_graph  # noqa: E402
from backend.api.app import create_app  # noqa: E402
from backend.api.deps import AppSettings  # noqa: E402
from backend.services.llm_provider import (  # noqa: E402
    DEFAULT_AGENT_MODELS,
    DEFAULT_EVAL_MODELS,
    GeminiProvider,
    OpenAICompatibleProvider,
    RateLimiter,
    StructuredGenerationResult,
    StructuredLLMClient,
    create_agent_llm_client,
    create_eval_llm_client,
    create_structured_llm_client,
    get_provider_config,
    to_openai_strict_json_schema,
)
from evaluator import BatchJudgeOutput, CaseJudgeVerdict, _run_batched_llm_judge, evaluate_cases  # noqa: E402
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
from tools.db_tools import load_marketing_requests  # noqa: E402
from tools.media_inspector import CreativeInspectionResult  # noqa: E402
from tools.usage_tracker import UsageTracker  # noqa: E402


class _FakeGeminiAPIError(Exception):
    def __init__(self, code: int, status: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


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


def _walk_schema_nodes(node: Any, path: str = "$") -> None:
    if isinstance(node, list):
        for i, item in enumerate(node):
            _walk_schema_nodes(item, f"{path}[{i}]")
        return
    if not isinstance(node, dict):
        return
    if "$ref" in node:
        assert set(node.keys()) == {"$ref"}, f"$ref node at {path} has extra keys: {node}"
        return
    assert "default" not in node, f"Unexpected 'default' key at {path}"
    if node.get("type") == "object" or "properties" in node:
        assert node.get("additionalProperties") is False, f"Missing additionalProperties=False at {path}"
        props = node.get("properties")
        if isinstance(props, dict):
            assert node.get("required") == list(props.keys()), f"required mismatch at {path}"
            for prop_name, prop_schema in props.items():
                _walk_schema_nodes(prop_schema, f"{path}.properties.{prop_name}")
    for defs_key in ("$defs", "definitions"):
        defs = node.get(defs_key)
        if isinstance(defs, dict):
            for def_name, def_schema in defs.items():
                _walk_schema_nodes(def_schema, f"{path}.{defs_key}.{def_name}")
    for sub_key in ("items", "additionalProperties"):
        if isinstance(node.get(sub_key), dict):
            _walk_schema_nodes(node[sub_key], f"{path}.{sub_key}")
    for list_key in ("prefixItems", "anyOf", "oneOf", "allOf"):
        if isinstance(node.get(list_key), list):
            _walk_schema_nodes(node[list_key], f"{path}.{list_key}")


def test_provider_env_routing_and_factory() -> None:
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "AGENT_PROVIDER",
            "AGENT_MODEL",
            "EVAL_PROVIDER",
            "EVAL_MODEL",
            "OPENAI_BASE_URL",
            "OPENAI_API_KEY",
            "OPENAI_MODEL",
            "GEMINI_AGENT_MODELS",
            "GEMINI_EVAL_MODELS",
        }
    }
    with patch("backend.services.llm_provider._load_env", return_value=None):
        with patch.dict(os.environ, clean_env, clear=True):
            # Defaults: both roles route to Gemini with default models
            agent_default = create_agent_llm_client()
            eval_default = create_eval_llm_client()
            assert isinstance(agent_default, GeminiProvider)
            assert isinstance(eval_default, GeminiProvider)
            assert isinstance(agent_default, StructuredLLMClient)
            assert isinstance(eval_default, StructuredLLMClient)
            assert agent_default.models == list(DEFAULT_AGENT_MODELS)
            assert eval_default.models == list(DEFAULT_EVAL_MODELS)

        # Cross-provider: Gemini Agent + OpenAI-compatible Eval (OpenRouter)
        env_cross_1 = {
            **clean_env,
            "AGENT_PROVIDER": "gemini",
            "GEMINI_AGENT_MODELS": "gemini-2.5-flash",
            "EVAL_PROVIDER": "openai",
            "EVAL_MODEL": "openai/gpt-4o-mini,openai/gpt-4o",
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1/",
            "OPENAI_API_KEY": "sk-or-test-key",
        }
        with patch.dict(os.environ, env_cross_1, clear=True):
            agent_client = create_agent_llm_client()
            eval_client = create_eval_llm_client()
            assert isinstance(agent_client, GeminiProvider)
            assert isinstance(eval_client, OpenAICompatibleProvider)
            assert agent_client.models == ["gemini-2.5-flash"]
            assert eval_client.models == ["openai/gpt-4o-mini", "openai/gpt-4o"]
            assert eval_client.base_url == "https://openrouter.ai/api/v1"

            cfg_agent = get_provider_config("agent")
            cfg_eval = get_provider_config("eval")
            assert cfg_agent.provider == "gemini"
            assert cfg_eval.provider == "openai"
            assert cfg_eval.openai_api_key_configured is True

        # Reverse cross-provider: Local Ollama Agent + Gemini Eval
        env_cross_2 = {
            **clean_env,
            "AGENT_PROVIDER": "openai",
            "AGENT_MODEL": "qwen2.5:14b",
            "OPENAI_BASE_URL": "http://localhost:11434/v1",
            "EVAL_PROVIDER": "gemini",
            "EVAL_MODEL": "gemini-2.5-pro",
        }
        with patch.dict(os.environ, env_cross_2, clear=True):
            agent_client = create_agent_llm_client()
            eval_client = create_eval_llm_client()
            assert isinstance(agent_client, OpenAICompatibleProvider)
            assert isinstance(eval_client, GeminiProvider)
            assert agent_client.models == ["qwen2.5:14b"]
            assert agent_client.base_url == "http://localhost:11434/v1"
            assert eval_client.models == ["gemini-2.5-pro"]

        # Unsupported provider name fails fast
        try:
            create_structured_llm_client(provider="unknown_llm")
            raise AssertionError("Expected ValueError for unsupported provider")
        except ValueError:
            pass

        # Minimal duck-typed mock satisfies StructuredLLMClient protocol
        class _MinimalMock:
            def generate_structured(
                self,
                *,
                system_instruction: str,
                user_prompt: Any,
                response_schema: Any,
                temperature: float = 0.0,
                component: str = "structured_llm",
                case_id: str | None = None,
                usage_tracker: Any = None,
                deadline: float | None = None,
            ) -> StructuredGenerationResult[Any]:
                raise NotImplementedError

        assert isinstance(_MinimalMock(), StructuredLLMClient)

    print("[PASS] Provider env routing, independent AGENT/EVAL selection, and factory tests passed.")


def test_openai_strict_schema_conversion() -> None:
    judge_schema = to_openai_strict_json_schema(BatchJudgeOutput)
    _walk_schema_nodes(judge_schema)

    plan_schema = to_openai_strict_json_schema(CampaignPlan)
    _walk_schema_nodes(plan_schema)
    assert set(plan_schema["required"]) == set(plan_schema["properties"].keys())
    print("[PASS] OpenAI strict JSON schema conversion checks passed.")


def test_gemini_provider_structured_parsing_and_fallback() -> None:
    calls: list[str] = []
    tracker = UsageTracker(log_path=None)

    sample_verdict = BatchJudgeOutput(
        verdicts=[
            CaseJudgeVerdict(
                case_id="demo_01",
                reasoning_quality="PASS",
                creative_grounding="N/A",
                test_feasibility="N/A",
                judge_verdict="PASS",
                note="Respects secondary limit and scope cap.",
            )
        ]
    )

    class _FakeModels:
        def generate_content(self, *, model: str, contents: list[Any], config: Any) -> Any:
            calls.append(model)
            if model == "gemini-missing":
                raise _FakeGeminiAPIError(404, "NOT_FOUND", "Model gemini-missing not found")
            if len(calls) == 2:
                # Simulate invalid JSON first -> schema repair retry
                return SimpleNamespace(
                    parsed=None,
                    text="{not valid json",
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=40,
                        candidates_token_count=10,
                        cached_content_token_count=0,
                        thoughts_token_count=0,
                        total_token_count=50,
                    ),
                )
            # Return markdown-fenced JSON without pre-parsed object
            return SimpleNamespace(
                parsed=None,
                text=f"```json\n{sample_verdict.model_dump_json()}\n```",
                usage_metadata=SimpleNamespace(
                    prompt_token_count=120,
                    candidates_token_count=45,
                    cached_content_token_count=0,
                    thoughts_token_count=0,
                    total_token_count=165,
                ),
            )

    provider = GeminiProvider(
        models=["gemini-missing", "gemini-2.5-flash"],
        rpm=0,
        max_retries_per_model=2,
        client=SimpleNamespace(models=_FakeModels()),
    )

    with patch("backend.services.llm_provider.is_model_unavailable_error", side_effect=lambda exc: getattr(exc, "code", None) == 404):
        result = provider.generate_structured(
            system_instruction="Judge cases",
            user_prompt="Evaluate demo_01",
            response_schema=BatchJudgeOutput,
            component="evaluator_llm_judge",
            usage_tracker=tracker,
        )

    assert calls == ["gemini-missing", "gemini-2.5-flash", "gemini-2.5-flash"]
    assert result.provider == "gemini"
    assert result.model == "gemini-2.5-flash"
    assert len(result.parsed.verdicts) == 1
    assert result.parsed.verdicts[0].judge_verdict == "PASS"
    assert tracker.summarize()["total_model_calls"] == 2
    assert tracker.events[-1]["extra"]["provider"] == "gemini"
    print("[PASS] GeminiProvider structured parsing, repair retry, and fallback tests passed.")


def test_openai_compatible_provider_structured_fallback_and_ollama() -> None:
    # 1. Strict json_schema + 429 Retry-After + 404 model fallback + usage tracking
    seen_requests: list[dict[str, Any]] = []
    call_idx = {"n": 0}
    tracker = UsageTracker(log_path=None)

    verdict_payload = BatchJudgeOutput(
        verdicts=[
            CaseJudgeVerdict(
                case_id="demo_01",
                reasoning_quality="PASS",
                creative_grounding="N/A",
                test_feasibility="N/A",
                judge_verdict="PASS",
                note="All guardrails verified via OpenAI judge.",
            )
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        call_idx["n"] += 1
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers.get("authorization") == "Bearer sk-test-openai"
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append(body)

        if body["model"] == "bad-model":
            return httpx.Response(404, json={"error": {"message": "Model not found"}})
        if call_idx["n"] == 2:
            return httpx.Response(
                429,
                headers={"Retry-After": "0.001"},
                json={"error": {"message": "Rate limit exceeded"}},
            )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-123",
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": verdict_payload.model_dump_json(),
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 500,
                    "completion_tokens": 100,
                    "total_tokens": 600,
                },
            },
        )

    provider = OpenAICompatibleProvider(
        models=["bad-model", "gpt-4o-mini"],
        base_url="https://openrouter.ai/api/v1/",
        api_key="sk-test-openai",
        rpm=0,
        max_retries_per_model=2,
        transport=httpx.MockTransport(handler),
    )

    with patch("backend.services.llm_provider.time.sleep", return_value=None):
        res = provider.generate_structured(
            system_instruction="Independent QA judge",
            user_prompt="Evaluate demo_01",
            response_schema=BatchJudgeOutput,
            component="evaluator_llm_judge",
            usage_tracker=tracker,
        )

    assert [r["model"] for r in seen_requests] == ["bad-model", "gpt-4o-mini", "gpt-4o-mini"]
    assert seen_requests[-1]["response_format"]["type"] == "json_schema"
    assert seen_requests[-1]["response_format"]["json_schema"]["strict"] is True
    assert res.provider == "openai"
    assert res.model == "gpt-4o-mini"
    assert res.parsed.verdicts[0].judge_verdict == "PASS"
    assert tracker.summarize()["total_tokens"] == 600
    assert tracker.summarize()["estimated_total_cost_usd"] > 0
    assert tracker.events[0]["extra"]["provider"] == "openai"

    # 2. Automatic fallback from json_schema -> json_object + local Ollama without API key
    ollama_modes: list[str | None] = []
    plan_sample = CampaignPlan(
        case_id="demo_01",
        allocations_json=[
            AllocationItem(
                ad_variant_id="ad_demo_02",
                scope=ScopeRef(scope_id="scope_demo_01_a"),
                allocation_usd=140,
            )
        ],
        unallocated_budget_usd=60,
        evidence_refs_json=[EvidenceRefItem(source_id="demo_01", detail="Budget $200")],
        rationale="Funded passing ad within scope cap.",
    )

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:11434/v1/chat/completions"
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        body = json.loads(request.content.decode("utf-8"))
        rf = body.get("response_format") or {}
        ollama_modes.append(rf.get("type"))
        if rf.get("type") == "json_schema":
            return httpx.Response(
                400,
                json={"error": {"message": "response_format json_schema is unsupported"}},
            )
        return httpx.Response(
            200,
            json={
                "model": "llama3.2",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"```json\n{plan_sample.model_dump_json()}\n```",
                        }
                    }
                ],
                "usage": {"prompt_tokens": 300, "completion_tokens": 80, "total_tokens": 380},
            },
        )

    with patch("backend.services.llm_provider._load_env", return_value=None), patch.dict(
        os.environ, {}, clear=True
    ):
        ollama_provider = OpenAICompatibleProvider(
            models=["llama3.2"],
            base_url="http://localhost:11434/v1",
            api_key=None,
            rpm=0,
            transport=httpx.MockTransport(ollama_handler),
        )
        ollama_res = ollama_provider.generate_structured(
            system_instruction="Marketing analyst",
            user_prompt="Plan demo_01",
            response_schema=CampaignPlan,
            component="agent_plan",
            case_id="demo_01",
        )

    assert ollama_modes == ["json_schema", "json_object"]
    assert ollama_res.parsed.allocations_json[0].allocation_usd == 140
    assert ollama_res.parsed.unallocated_budget_usd == 60

    # 3. Remote endpoint without OPENAI_API_KEY fails clearly on outbound call
    with patch("backend.services.llm_provider._load_env", return_value=None), patch.dict(
        os.environ, {"OPENAI_API_KEY": "your_openai_compatible_api_key_here"}, clear=True
    ):
        remote_no_key = OpenAICompatibleProvider(
            models=["gpt-4o-mini"],
            base_url="https://api.openai.com/v1",
            rpm=0,
        )
        try:
            remote_no_key.generate_structured(
                system_instruction="sys",
                user_prompt="hi",
                response_schema=BatchJudgeOutput,
            )
            raise AssertionError("Expected RuntimeError when OPENAI_API_KEY is missing/placeholder")
        except RuntimeError as exc:
            assert "OPENAI_API_KEY" in str(exc)

    print("[PASS] OpenAICompatibleProvider strict schema, json_object fallback, Ollama, and retry tests passed.")


def test_cross_provider_agent_and_evaluator_end_to_end() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        traces_dir = tmp_path / "traces"
        cache_path = tmp_path / "cache" / "creative_cache.json"
        assert seed_demo_dataset(dataset_dir) == 0

        reqs = {r["case_id"]: r for r in load_marketing_requests(dataset_dir / "marketing_requests.csv")}

        # Agent uses OpenAICompatibleProvider (with Phase 1 tool calls + Phase 2 CampaignPlan)
        agent_calls: list[dict[str, Any]] = []
        plan_03 = CampaignPlan(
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
                    finding="arm_02 ($4.00 CPO, 8.0% return) beat arm_01 ($6.00 CPO, 6.0% return).",
                )
            ],
            evidence_refs_json=[
                EvidenceRefItem(source_id="demo_03", detail="Budget $160"),
                EvidenceRefItem(source_id="ab-test_demo_01", detail="Completed A/B test"),
                EvidenceRefItem(source_id="ad_demo_04", detail="Inspected creative"),
            ],
            rationale="Analyzed completed A/B test and funded eligible passing placement ad_demo_04.",
        )

        def agent_openai_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            agent_calls.append(body)
            if "tools" in body:
                # First tool turn calls recheck_ab_test + inspect_creative_media; second turn finishes
                if len(agent_calls) == 1:
                    return httpx.Response(
                        200,
                        json={
                            "model": "gpt-4o-mini",
                            "choices": [
                                {
                                    "message": {
                                        "role": "assistant",
                                        "content": "",
                                        "tool_calls": [
                                            {
                                                "id": "call_1",
                                                "type": "function",
                                                "function": {
                                                    "name": "recheck_ab_test",
                                                    "arguments": json.dumps({"comparison_id": "ab-test_demo_01"}),
                                                },
                                            },
                                            {
                                                "id": "call_2",
                                                "type": "function",
                                                "function": {
                                                    "name": "inspect_creative_media",
                                                    "arguments": json.dumps({"ad_id": "ad_demo_04"}),
                                                },
                                            },
                                        ],
                                    }
                                }
                            ],
                            "usage": {"prompt_tokens": 120, "completion_tokens": 25, "total_tokens": 145},
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "model": "gpt-4o-mini",
                        "choices": [{"message": {"role": "assistant", "content": "READY"}}],
                        "usage": {"prompt_tokens": 200, "completion_tokens": 5, "total_tokens": 205},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": plan_03.model_dump_json(),
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 400, "completion_tokens": 90, "total_tokens": 490},
                },
            )

        agent_provider = OpenAICompatibleProvider(
            models=["gpt-4o-mini"],
            base_url="https://api.openai.com/v1",
            api_key="sk-agent-test",
            rpm=0,
            transport=httpx.MockTransport(agent_openai_handler),
        )

        class _FakeMediaModels:
            def generate_content(self, *, model: str, contents: list[Any], config: Any) -> Any:
                parsed = CreativeInspectionResult(
                    media_kind="image",
                    visual_elements=["backpack"],
                    visible_headlines_and_text=["Trail Ready"],
                    visible_cta="Shop Now",
                    creative_language="English",
                    concise_summary="Product hero creative.",
                )
                return SimpleNamespace(
                    parsed=parsed,
                    text=parsed.model_dump_json(),
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=150,
                        candidates_token_count=40,
                        cached_content_token_count=0,
                        thoughts_token_count=0,
                        total_token_count=190,
                    ),
                )

        rt = AgentRuntime(
            dataset_dir=dataset_dir,
            traces_dir=traces_dir,
            cache_path=cache_path,
            agent_provider="openai",
            llm_client=agent_provider,
            rpm=0,
            api_key="dummy-gemini-media-key",
        )
        rt.media_inspector._client = SimpleNamespace(models=_FakeMediaModels())
        graph = build_campaign_graph(rt)
        state = graph.invoke({"request": reqs["demo_03"]})
        assert state["verifier_result"]["passed"] is True
        saved_trace = json.loads((traces_dir / "demo_03.json").read_text(encoding="utf-8"))
        assert saved_trace["agent_provider"] == "openai"
        assert [tc["tool"] for tc in saved_trace["tool_calls"]] == [
            "recheck_ab_test",
            "inspect_creative_media",
        ]

        # Independent Evaluator uses GeminiProvider (different provider from OpenAI agent!)
        judge_out = BatchJudgeOutput(
            verdicts=[
                CaseJudgeVerdict(
                    case_id="demo_03",
                    reasoning_quality="PASS",
                    creative_grounding="PASS",
                    test_feasibility="PASS",
                    judge_verdict="PASS",
                    note="Cross-provider judge verified A/B analysis and creative check.",
                )
            ]
        )

        class _FakeJudgeGeminiModels:
            def generate_content(self, *, model: str, contents: list[Any], config: Any) -> Any:
                return SimpleNamespace(
                    parsed=judge_out,
                    text=judge_out.model_dump_json(),
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=310,
                        candidates_token_count=45,
                        cached_content_token_count=0,
                        thoughts_token_count=0,
                        total_token_count=355,
                    ),
                )

        eval_gemini = GeminiProvider(
            models=["gemini-2.5-flash"],
            rpm=0,
            client=SimpleNamespace(models=_FakeJudgeGeminiModels()),
        )
        eval_res = evaluate_cases(
            requests=[reqs["demo_03"]],
            dataset_dir=dataset_dir,
            traces_dir=traces_dir,
            allow_trace_row_fallback=True,
            run_llm_judge=True,
            llm_client=eval_gemini,
        )
        assert eval_res["eval_provider"] == "gemini"
        assert eval_res["summary"]["pass_count"] == 1
        assert eval_res["summary"]["judge_pass_count"] == 1
        assert eval_res["case_results"][0]["judge_status"] == "EVALUATED"

        # Also check _run_batched_llm_judge directly with OpenAI provider
        def judge_openai_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {"message": {"role": "assistant", "content": judge_out.model_dump_json()}}
                    ],
                    "usage": {"prompt_tokens": 250, "completion_tokens": 50, "total_tokens": 300},
                },
            )

        judge_tracker = UsageTracker(log_path=None)
        verdicts = _run_batched_llm_judge(
            batch_items=[{"case_id": "demo_03"}],
            judge_tracker=judge_tracker,
            llm_client=OpenAICompatibleProvider(
                models=["gpt-4o-mini"],
                api_key="sk-eval-test",
                rpm=0,
                transport=httpx.MockTransport(judge_openai_handler),
            ),
            rate_limiter=RateLimiter(rpm=0),
        )
        assert verdicts["demo_03"].judge_verdict == "PASS"
        assert judge_tracker.summarize()["total_tokens"] == 300

    print("[PASS] End-to-end cross-provider Agent (OpenAI) + Evaluator (Gemini/OpenAI) tests passed.")


def _seed_trace(dataset_dir: Path, traces_dir: Path, case_id: str, plan: CampaignPlan) -> None:
    reqs = {r["case_id"]: r for r in load_marketing_requests(dataset_dir / "marketing_requests.csv")}
    rt = AgentRuntime(
        dataset_dir=dataset_dir,
        traces_dir=traces_dir,
        agent_provider="gemini",
        rpm=0,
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
            return SimpleNamespace(candidates=[], function_calls=[], text="READY"), "gemini-2.5-flash", ev
        ev = rt.usage_tracker.record(
            component=component,
            model="gemini-2.5-flash",
            input_tokens=140,
            output_tokens=40,
            case_id=case_id,
        )
        return SimpleNamespace(parsed=plan, text=plan.model_dump_json()), "gemini-2.5-flash", ev

    rt.call_gemini = fake_call_gemini  # type: ignore[method-assign]
    graph = build_campaign_graph(rt)
    res = graph.invoke({"request": reqs[case_id]})
    assert res["verifier_result"]["passed"] is True


def test_api_evaluate_endpoint_and_health() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)

        plan_01 = CampaignPlan(
            case_id="demo_01",
            allocations_json=[
                AllocationItem(
                    ad_variant_id="ad_demo_02",
                    scope=ScopeRef(scope_id="scope_demo_01_a"),
                    allocation_usd=140,
                )
            ],
            unallocated_budget_usd=60,
            evidence_refs_json=[
                EvidenceRefItem(source_id="demo_01", detail="Budget $200"),
                EvidenceRefItem(source_id="scope_demo_01_a", detail="Scope cap $140"),
            ],
            rationale="Funded ad_demo_02 up to cap $140 and held $60 unallocated.",
        )
        plan_04 = CampaignPlan(
            case_id="demo_04",
            allocations_json=[
                AllocationItem(
                    ad_variant_id="ad_demo_06",
                    scope=ScopeRef(scope_id="scope_demo_04_a"),
                    allocation_usd=60,
                ),
                AllocationItem(
                    ad_variant_id="ad_demo_07",
                    scope=ScopeRef(scope_id="scope_demo_04_a"),
                    allocation_usd=90,
                ),
            ],
            unallocated_budget_usd=50,
            evidence_refs_json=[
                EvidenceRefItem(source_id="demo_04", detail="Budget $200"),
                EvidenceRefItem(source_id="ad-limit_demo_01", detail="Active limit $60"),
            ],
            rationale="Respected active ad limit on ad_demo_06 and funded ad_demo_07.",
        )
        _seed_trace(dataset_dir, settings.traces_dir, "demo_01", plan_01)
        _seed_trace(dataset_dir, settings.traces_dir, "demo_04", plan_04)
        before_hashes = _hash_sqlite_files(dataset_dir)

        judge_mode = {"fail": False}

        def eval_llm_factory(
            _cfg: AppSettings,
            eval_provider: str | None,
            eval_model: str | None,
        ) -> StructuredLLMClient:
            resolved_prov = eval_provider or "openai"
            resolved_models = [eval_model] if eval_model else ["gpt-4o-mini"]

            if judge_mode["fail"]:
                def fail_handler(_req: httpx.Request) -> httpx.Response:
                    return httpx.Response(500, json={"error": {"message": "Upstream judge down"}})

                return OpenAICompatibleProvider(
                    models=resolved_models,
                    api_key="sk-eval",
                    rpm=0,
                    max_retries_per_model=1,
                    transport=httpx.MockTransport(fail_handler),
                )

            if resolved_prov == "gemini":
                out_g = BatchJudgeOutput(
                    verdicts=[
                        CaseJudgeVerdict(
                            case_id="demo_01",
                            reasoning_quality="PASS",
                            creative_grounding="N/A",
                            test_feasibility="N/A",
                            judge_verdict="PASS",
                            note="Gemini judge confirmed demo_01.",
                        )
                    ]
                )
                fake_models = SimpleNamespace(
                    generate_content=lambda **_kw: SimpleNamespace(
                        parsed=out_g,
                        text=out_g.model_dump_json(),
                        usage_metadata=SimpleNamespace(
                            prompt_token_count=100,
                            candidates_token_count=20,
                            cached_content_token_count=0,
                            thoughts_token_count=0,
                            total_token_count=120,
                        ),
                    )
                )
                return GeminiProvider(
                    models=resolved_models,
                    rpm=0,
                    client=SimpleNamespace(models=fake_models),
                )

            def openai_handler(request: httpx.Request) -> httpx.Response:
                body = json.loads(request.content.decode("utf-8"))
                user_msg = body["messages"][-1]["content"]
                # Extract case_ids sent in batch
                batch_verdicts: list[dict[str, Any]] = []
                if "demo_01" in user_msg:
                    batch_verdicts.append(
                        {
                            "case_id": "demo_01",
                            "reasoning_quality": "PASS",
                            "creative_grounding": "N/A",
                            "test_feasibility": "N/A",
                            "judge_verdict": "PASS",
                            "note": "OpenAI judge passed demo_01.",
                        }
                    )
                if "demo_04" in user_msg:
                    batch_verdicts.append(
                        {
                            "case_id": "demo_04",
                            "reasoning_quality": "PASS",
                            "creative_grounding": "N/A",
                            "test_feasibility": "N/A",
                            "judge_verdict": "WARN",
                            "note": "Minor warning on omitted upcoming limit note.",
                        }
                    )
                return httpx.Response(
                    200,
                    json={
                        "model": body["model"],
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": json.dumps({"verdicts": batch_verdicts}),
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 220, "completion_tokens": 55, "total_tokens": 275},
                    },
                )

            return OpenAICompatibleProvider(
                models=resolved_models,
                base_url="https://api.openai.com/v1",
                api_key="sk-eval-test",
                rpm=0,
                transport=httpx.MockTransport(openai_handler),
            )

        clean_env = {
            **os.environ,
            "AGENT_PROVIDER": "gemini",
            "EVAL_PROVIDER": "openai",
            "EVAL_MODEL": "gpt-4o-mini",
            "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
            "OPENAI_API_KEY": "sk-or-health-check",
        }
        with patch("backend.services.llm_provider._load_env", return_value=None), patch.dict(
            os.environ, clean_env, clear=True
        ):
            app = create_app(settings, eval_llm_factory=eval_llm_factory)
            with TestClient(app) as client:
                # 1. OpenAPI 3.1 includes POST /api/v1/evaluate
                spec = client.get("/openapi.json").json()
                assert "/api/v1/evaluate" in spec["paths"]
                assert "post" in spec["paths"]["/api/v1/evaluate"]
                assert "EvaluateRequest" in spec["components"]["schemas"]
                assert "EvaluateResponse" in spec["components"]["schemas"]

                # 2. Health reflects independent agent & eval providers
                health = client.get("/api/v1/health").json()
                assert health["models"]["agent_provider"] == "gemini"
                assert health["models"]["eval_provider"] == "openai"
                assert health["models"]["eval_models"] == ["gpt-4o-mini"]
                assert health["models"]["openai_api_key_configured"] is True
                assert health["models"]["openai_base_url"] == "https://openrouter.ai/api/v1"

                # 3. Single case deterministic evaluation
                r_det = client.post("/api/v1/evaluate", json={"case_id": "demo_01"})
                assert r_det.status_code == 200
                det_data = r_det.json()
                assert det_data["run_llm_judge"] is False
                assert det_data["summary"]["total_cases"] == 1
                assert det_data["summary"]["pass_count"] == 1
                assert det_data["verdicts"][0]["judge_status"] == "SKIPPED"

                # 4. Batch evaluation with OpenAI LLM-judge (PASS + PASS_WITH_WARNINGS)
                r_batch = client.post(
                    "/api/v1/evaluate",
                    json={
                        "case_ids": ["demo_01", "demo_04"],
                        "run_llm_judge": True,
                        "eval_provider": "openai",
                        "eval_model": "gpt-4o-mini",
                    },
                )
                assert r_batch.status_code == 200
                batch_data = r_batch.json()
                assert batch_data["agent_provider"] == "gemini"
                assert batch_data["eval_provider"] == "openai"
                assert batch_data["eval_models"] == ["gpt-4o-mini"]
                assert batch_data["summary"]["total_cases"] == 2
                assert batch_data["summary"]["pass_count"] == 1
                assert batch_data["summary"]["pass_with_warnings_count"] == 1
                assert batch_data["summary"]["judge_pass_count"] == 1
                assert batch_data["summary"]["judge_warn_count"] == 1
                assert batch_data["judge_usage"]["calls_count"] == 1
                assert batch_data["judge_usage"]["total_tokens"] == 275

                # 5. Auto-discover all completed traces when no case_id(s) supplied
                r_auto = client.post("/api/v1/evaluate", json={"run_llm_judge": True})
                assert r_auto.status_code == 200
                assert [v["case_id"] for v in r_auto.json()["verdicts"]] == ["demo_01", "demo_04"]

                # 6. Switch eval_provider per request back to Gemini
                r_gem = client.post(
                    "/api/v1/evaluate",
                    json={
                        "case_id": "demo_01",
                        "run_llm_judge": True,
                        "eval_provider": "gemini",
                        "eval_model": "gemini-2.5-flash",
                    },
                )
                assert r_gem.status_code == 200
                assert r_gem.json()["eval_provider"] == "gemini"
                assert r_gem.json()["verdicts"][0]["judge"]["judge_verdict"] == "PASS"

                # 7. Unrun case returns FAIL verdict cleanly; unknown/bad IDs return 404/400
                r_unrun = client.post("/api/v1/evaluate", json={"case_id": "demo_02"})
                assert r_unrun.status_code == 200
                assert r_unrun.json()["verdicts"][0]["final_verdict"] == "FAIL"
                assert r_unrun.json()["verdicts"][0]["evidence_ok"] is False

                assert client.post("/api/v1/evaluate", json={"case_id": "unknown_999"}).status_code == 404
                assert client.post("/api/v1/evaluate", json={"case_id": "../.env"}).status_code == 400
                assert client.post("/api/v1/evaluate", json={"case_id": "   "}).status_code == 422
                assert client.post("/api/v1/evaluate", json={"case_ids": []}).status_code == 422

                # 8. Judge failure graceful DET_ONLY vs fail_on_judge_error=True -> 502
                judge_mode["fail"] = True
                r_soft = client.post(
                    "/api/v1/evaluate",
                    json={"case_id": "demo_01", "run_llm_judge": True, "fail_on_judge_error": False},
                )
                assert r_soft.status_code == 200
                assert r_soft.json()["judge_error"] is not None
                assert r_soft.json()["verdicts"][0]["judge_status"] == "DET_ONLY"

                r_strict = client.post(
                    "/api/v1/evaluate",
                    json={"case_id": "demo_01", "run_llm_judge": True, "fail_on_judge_error": True},
                )
                assert r_strict.status_code == 502

        assert before_hashes == _hash_sqlite_files(dataset_dir)
        assert not list(dataset_dir.glob("*-wal"))
        assert not list(dataset_dir.glob("*-shm"))

        # 9. Missing dataset -> HTTP 503
        empty_ds = tmp_path / "empty_ds"
        empty_ds.mkdir()
        empty_app = create_app(_make_settings(tmp_path, dataset_dir=empty_ds))
        with TestClient(empty_app) as empty_client:
            r503 = empty_client.post("/api/v1/evaluate", json={"case_id": "demo_01"})
            assert r503.status_code == 503
            assert "seed_demo_data.py" in r503.json()["detail"]

    print("[PASS] POST /api/v1/evaluate and /api/v1/health cross-provider API tests passed.")


def test_sse_streaming_openai_agent_and_cli_evaluator() -> None:
    import csv
    import evaluator
    from schemas import OUTPUT_CSV_COLUMNS

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)

        plan_01 = CampaignPlan(
            case_id="demo_01",
            allocations_json=[
                AllocationItem(
                    ad_variant_id="ad_demo_02",
                    scope=ScopeRef(scope_id="scope_demo_01_a"),
                    allocation_usd=140,
                )
            ],
            unallocated_budget_usd=60,
            evidence_refs_json=[
                EvidenceRefItem(source_id="demo_01", detail="Budget $200"),
                EvidenceRefItem(source_id="scope_demo_01_a", detail="Scope cap $140"),
            ],
            rationale="OpenAI agent funded ad_demo_02 up to scope cap.",
        )

        def sse_runtime_factory(
            cfg: AppSettings, tracker: UsageTracker, max_retries: int | None
        ) -> AgentRuntime:
            turn_count = {"n": 0}

            def handler(request: httpx.Request) -> httpx.Response:
                body = json.loads(request.content.decode("utf-8"))
                turn_count["n"] += 1
                if "tools" in body:
                    if turn_count["n"] == 1:
                        return httpx.Response(
                            200,
                            json={
                                "model": "gpt-4o-mini",
                                "choices": [
                                    {
                                        "message": {
                                            "role": "assistant",
                                            "content": "",
                                            "tool_calls": [
                                                {
                                                    "id": "call_bench",
                                                    "type": "function",
                                                    "function": {"name": "get_peer_benchmarks", "arguments": "{}"},
                                                }
                                            ],
                                        }
                                    }
                                ],
                                "usage": {"prompt_tokens": 90, "completion_tokens": 12, "total_tokens": 102},
                            },
                        )
                    return httpx.Response(
                        200,
                        json={
                            "model": "gpt-4o-mini",
                            "choices": [{"message": {"role": "assistant", "content": "READY"}}],
                            "usage": {"prompt_tokens": 110, "completion_tokens": 4, "total_tokens": 114},
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "model": "gpt-4o-mini",
                        "choices": [{"message": {"role": "assistant", "content": plan_01.model_dump_json()}}],
                        "usage": {"prompt_tokens": 250, "completion_tokens": 60, "total_tokens": 310},
                    },
                )

            client = OpenAICompatibleProvider(
                models=["gpt-4o-mini"],
                api_key="sk-stream-test",
                rpm=0,
                transport=httpx.MockTransport(handler),
            )
            return AgentRuntime(
                dataset_dir=cfg.dataset_dir,
                traces_dir=cfg.traces_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                agent_provider="openai",
                llm_client=client,
                rpm=0,
                max_verify_retries=max_retries if max_retries is not None else 2,
                api_key="dummy-key",
            )

        app = create_app(settings, runtime_factory=sse_runtime_factory)
        with TestClient(app) as client:
            resp = client.post("/api/v1/allocate/stream", json={"case_id": "demo_01"})
            assert resp.status_code == 200
            frames = [
                frame.replace("\r\n", "\n")
                for frame in resp.text.replace("\r\n", "\n").split("\n\n")
                if frame.strip()
            ]
            names = [
                line[len("event:") :].strip()
                for f in frames
                for line in f.split("\n")
                if line.startswith("event:")
            ]
            assert names == [
                "run_started",
                "node_completed",
                "tool_called",
                "node_completed",
                "node_completed",
                "verifier_result",
                "node_completed",
                "run_completed",
            ]

        # Run evaluator.main() CLI against temp output.csv & traces_dir -> writes temp evaluation.md & usage_report.md
        out_csv = tmp_path / "output.csv"
        with out_csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(OUTPUT_CSV_COLUMNS), lineterminator="\n")
            writer.writeheader()
            writer.writerow(plan_01.to_csv_row())

        eval_dir = tmp_path / "evaluation"
        rc = evaluator.main(
            [
                "--output",
                str(out_csv),
                "--requests",
                str(dataset_dir / "marketing_requests.csv"),
                "--dataset-dir",
                str(dataset_dir),
                "--traces-dir",
                str(settings.traces_dir),
                "--eval-dir",
                str(eval_dir),
                "--case-id",
                "demo_01",
                "--skip-llm-judge",
            ]
        )
        assert rc == 0
        eval_md = (eval_dir / "evaluation.md").read_text(encoding="utf-8")
        usage_md = (eval_dir / "usage_report.md").read_text(encoding="utf-8")
        assert "`demo_01` | **PASS**" in eval_md
        assert "OpenAI-Compatible API" in usage_md
        assert "`gpt-4o-mini`" in usage_md

    print("[PASS] SSE streaming with OpenAI agent and evaluator CLI report tests passed.")


if __name__ == "__main__":
    test_provider_env_routing_and_factory()
    test_openai_strict_schema_conversion()
    test_gemini_provider_structured_parsing_and_fallback()
    test_openai_compatible_provider_structured_fallback_and_ollama()
    test_cross_provider_agent_and_evaluator_end_to_end()
    test_api_evaluate_endpoint_and_health()
    test_sse_streaming_openai_agent_and_cli_evaluator()
