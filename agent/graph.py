"""LangGraph StateGraph agent for evidence-grounded campaign budget planning."""

from __future__ import annotations

import json
import os
import random
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, TypedDict

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

try:
    from langgraph.config import get_stream_writer
except ImportError:  # pragma: no cover
    def get_stream_writer() -> Any:
        return lambda _payload: None

from backend.services.llm_provider import (
    OpenAICompatibleProvider,
    ProviderName,
    RateLimiter,
    StructuredLLMClient,
    create_agent_llm_client,
    extract_retry_delay_seconds as _extract_retry_delay,
    get_configured_agent_models as _provider_get_agent_models,
    get_configured_agent_provider,
    is_model_unavailable_error as _is_model_unavailable,
    is_retryable_api_error as _is_retryable_api_error,
    normalize_provider_name,
)
from schemas import CampaignPlan
from tools.db_tools import DatasetStore, project_reservation_net_value
from tools.media_inspector import MediaInspector
from tools.usage_tracker import UsageTracker
from tools.verifier import verify_campaign_plan

from .prompts import SYSTEM_PROMPT, format_case_prompt, format_tool_decision_prompt

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_TRACES_DIR = _REPO_ROOT / "traces"
_DEFAULT_AGENT_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
)


def _load_env() -> None:
    env_file = _REPO_ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def get_configured_agent_models(provider: ProviderName | None = None) -> list[str]:
    return _provider_get_agent_models(provider=provider)


def _try_parse_campaign_plan(raw_text: str | None) -> CampaignPlan | None:
    if not raw_text:
        return None
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    if not txt.startswith("{"):
        return None
    try:
        return CampaignPlan.model_validate_json(txt)
    except (ValidationError, ValueError):
        return None


_PER_AD_CONTRIB_RE = re.compile(
    r"effective on (\d{4}-\d{2}-\d{2}) are \$([0-9]+(?:\.[0-9]+)?) per qualifying \w+ for (ad_\d+) and \$([0-9]+(?:\.[0-9]+)?) for (ad_\d+)"
)
_LIMIT_CONTRIB_RE = re.compile(
    r"Contribution is \$([0-9]+(?:\.[0-9]+)?) per qualifying", re.I
)


def _enrich_net_value_context(case_context: dict[str, Any]) -> dict[str, Any] | None:
    """Handle per-ad signed unit contributions in question and reservation projections."""
    req = case_context["request"]
    if req["objective"] != "net_value":
        return None
    q_text = req["question"]
    as_of = req["as_of"]

    # Case A: Per-ad unit contribution terms in question text
    m = _PER_AD_CONTRIB_RE.search(q_text)
    if m:
        eff_date, v1, ad1, v2, ad2 = (
            m.group(1),
            float(m.group(2)),
            m.group(3),
            float(m.group(4)),
            m.group(5),
        )
        if eff_date <= as_of:
            unit_vals = {ad1: v1, ad2: v2}
            incentive = float(req.get("incentive_cost_usd") or 0.0)
            for metric in case_context["eligible_metrics"]:
                aid = metric["ad_variant_id"]
                if (
                    aid in unit_vals
                    and metric["qualifying_outcomes"] is not None
                ):
                    net_val = round(
                        metric["qualifying_outcomes"] * (unit_vals[aid] - incentive)
                        - float(metric["spend_usd"]),
                        2,
                    )
                    metric["primary"] = {
                        "name": "net_value",
                        "value": net_val,
                        "unit": "USD",
                        "status": "confirmed",
                    }
            case_context["_per_ad_terms_applied"] = True
        return None

    # Case B: Full-budget reservation alternatives in question + ad_limits.reason
    if "reservations are full-budget alternatives" in q_text.lower():
        budget = float(req["budget_usd"])
        incentive = float(req.get("incentive_cost_usd") or 0.0)
        active_limits = {
            (lim["scope_id"], lim["ad_id"]): lim
            for lim in case_context["ad_limits"]["active_list"]
        }
        projections: list[dict[str, Any]] = []
        best: dict[str, Any] | None = None
        for metric in case_context["eligible_metrics"]:
            sid = metric["scope"]["scope_id"]
            aid = metric["ad_variant_id"]
            lim = active_limits.get((sid, aid))
            if lim is None:
                continue
            cm = _LIMIT_CONTRIB_RE.search(lim.get("reason", ""))
            if not cm:
                continue
            contrib = float(cm.group(1))
            res_price = (
                float(lim["max_spend_usd"])
                if lim.get("max_spend_usd") is not None
                else budget
            )
            if (
                not metric["scope_eligible"]
                or metric["secondary"]["status"] != "confirmed"
                or metric["secondary"]["meets_limit"] is not True
                or metric["qualifying_outcomes"] is None
                or res_price > budget
                or res_price <= 0
            ):
                continue
            proj = project_reservation_net_value(
                historical_spend_usd=float(metric["spend_usd"]),
                historical_outcomes=int(metric["qualifying_outcomes"]),
                reservation_price_usd=res_price,
                unit_contribution_usd=contrib,
                incentive_cost_usd=incentive,
            )
            entry = {
                "ad_variant_id": aid,
                "scope_id": sid,
                "reservation_price_usd": res_price,
                "unit_contribution_usd": contrib,
                "incentive_cost_usd": incentive,
                **proj,
            }
            projections.append(entry)
            if (
                proj["projected_net_value_usd"] is not None
                and proj["projected_net_value_usd"] > 0
                and (
                    best is None
                    or proj["projected_net_value_usd"] > best["projected_net_value_usd"]
                )
            ):
                best = entry

        if best is not None:
            amt = round(float(best["reservation_price_usd"]), 2)
            unalloc = round(budget - amt, 2)
            return {
                "allocations": [
                    {
                        "ad_variant_id": best["ad_variant_id"],
                        "scope": {"scope_id": best["scope_id"]},
                        "allocation_usd": int(amt) if amt.is_integer() else amt,
                    }
                ],
                "unallocated_budget_usd": int(unalloc) if unalloc.is_integer() else unalloc,
                "reservation_projections": projections,
                "note": "Single highest positive-net-value full-budget reservation.",
            }
        if projections:
            return {
                "allocations": [],
                "unallocated_budget_usd": int(budget) if budget.is_integer() else budget,
                "reservation_projections": projections,
                "note": "No reservation yields positive projected net value; leave unallocated.",
            }
    return None


def _compute_greedy_allocation_hint(case_context: dict[str, Any]) -> dict[str, Any]:
    """Compute a deterministic baseline allocation respecting scope and ad_limit caps."""
    req = case_context["request"]
    budget = float(req["budget_usd"])
    objective = req["objective"]

    if budget <= 0:
        return {
            "allocations": [],
            "unallocated_budget_usd": 0.0,
            "note": "Budget is 0; no rollout spend possible.",
        }

    scope_caps: dict[str, float | None] = case_context["scope_spend_caps"]
    active_limits: dict[tuple[str, str], dict[str, Any]] = {
        (lim["scope_id"], lim["ad_id"]): lim
        for lim in case_context["ad_limits"]["active_list"]
    }

    candidates: list[dict[str, Any]] = []
    for m in case_context["eligible_metrics"]:
        if not m["scope_eligible"]:
            continue
        if m["primary"]["status"] != "confirmed" or m["primary"]["value"] is None:
            continue
        if (
            m["secondary"]["status"] != "confirmed"
            or m["secondary"]["meets_limit"] is not True
        ):
            continue
        eff_cap = float(m["effective_max_spend_usd"])
        if eff_cap <= 0:
            continue

        spend = float(m["spend_usd"])
        outcomes = m["qualifying_outcomes"] or 0
        pval = float(m["primary"]["value"])

        if objective == "cost_per_outcome":
            sort_key = (pval, -outcomes, m["scope"]["scope_id"], m["ad_variant_id"])
        elif objective == "max_confirmed_outcomes":
            rate = (outcomes / spend) if spend > 0 else 0.0
            sort_key = (-rate, -pval, m["scope"]["scope_id"], m["ad_variant_id"])
        elif objective == "net_value":
            if pval <= 0:
                continue
            roi = (pval / spend) if spend > 0 else 0.0
            sort_key = (-roi, -pval, m["scope"]["scope_id"], m["ad_variant_id"])
        else:
            continue

        candidates.append(
            {
                "ad_variant_id": m["ad_variant_id"],
                "scope_id": m["scope"]["scope_id"],
                "sort_key": sort_key,
                "primary_value": pval,
            }
        )

    candidates.sort(key=lambda c: c["sort_key"])

    remaining_budget = budget
    remaining_scope_cap: dict[str, float] = {
        sid: float(cap) if cap is not None else budget
        for sid, cap in scope_caps.items()
    }
    allocations: list[dict[str, Any]] = []

    for c in candidates:
        if remaining_budget <= 1e-9:
            break
        sid = c["scope_id"]
        ad_id = c["ad_variant_id"]
        sc_rem = remaining_scope_cap.get(sid, remaining_budget)
        if sc_rem <= 1e-9:
            continue

        lim = active_limits.get((sid, ad_id))
        ad_cap = (
            float(lim["max_spend_usd"])
            if lim is not None and lim["max_spend_usd"] is not None
            else remaining_budget
        )
        if lim is not None and lim["remaining_capacity"] == 0:
            ad_cap = 0.0

        amt = min(remaining_budget, sc_rem, ad_cap)
        amt = round(amt, 2)
        if amt <= 0:
            continue

        alloc_num: int | float = int(amt) if amt.is_integer() else amt
        allocations.append(
            {
                "ad_variant_id": ad_id,
                "scope": {"scope_id": sid},
                "allocation_usd": alloc_num,
            }
        )
        remaining_budget = round(remaining_budget - amt, 2)
        remaining_scope_cap[sid] = round(sc_rem - amt, 2)

    unalloc_num: int | float = (
        int(remaining_budget) if remaining_budget.is_integer() else remaining_budget
    )
    per_ad_note = (
        "Exact allocation incorporating per-ad signed unit contributions from the request question; "
        "do NOT pick a lower net-value ad just because its unit dollar figure is higher."
        if case_context.get("_per_ad_terms_applied")
        else (
            "Advisory greedy baseline over settled, limit-passing eligible placements. "
            "Follow any overriding rules in the request question (e.g., hold spend, "
            "reservation full-budget alternatives, or test-only cases)."
        )
    )
    return {
        "allocations": allocations,
        "unallocated_budget_usd": unalloc_num,
        "note": per_ad_note,
    }


class AgentState(TypedDict, total=False):
    request: dict[str, Any]
    case_context: dict[str, Any]
    allocation_hint: dict[str, Any]
    messages: list[Any]
    tool_calls: list[dict[str, Any]]
    token_usage: list[dict[str, Any]]
    plan: dict[str, Any]
    csv_row: dict[str, Any]
    verifier_result: dict[str, Any]
    verification_history: list[dict[str, Any]]
    verification_errors: list[str]
    retries: int
    trace_path: str
    thread_id: str
    require_approval_above_usd: float | None
    human_decision: Literal["approved", "rejected"] | None
    human_feedback: str | None
    human_approval: dict[str, Any] | None


class AgentRuntime:
    """Shared dependencies (store, media inspector, usage tracker, LLM clients, pacer)."""

    def __init__(
        self,
        *,
        dataset_dir: str | Path | None = None,
        traces_dir: str | Path = _DEFAULT_TRACES_DIR,
        cache_path: str | Path | None = None,
        usage_tracker: UsageTracker | None = None,
        models: list[str] | None = None,
        agent_provider: str | None = None,
        openai_base_url: str | None = None,
        openai_api_key: str | None = None,
        llm_client: StructuredLLMClient | None = None,
        rpm: float = 15.0,
        max_retries_per_model: int = 1,
        max_verify_retries: int = 2,
        llm_timeout_sec: float = 60.0,
        api_key: str | None = None,
    ) -> None:
        _load_env()
        self.store = (
            DatasetStore(dataset_dir) if dataset_dir is not None else DatasetStore()
        )
        self.traces_dir = Path(traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self.usage_tracker = usage_tracker or UsageTracker(
            log_path=self.traces_dir / "usage_log.jsonl"
        )
        self.media_inspector = MediaInspector(
            dataset_dir=self.store.dataset_dir,
            **(
                {"cache_path": cache_path}
                if cache_path is not None
                else {}
            ),
            usage_tracker=self.usage_tracker,
            max_retries_per_model=1,
            base_backoff_sec=0.5,
            max_backoff_sec=2.0,
            api_key=api_key,
        )
        if llm_client is not None:
            inferred = getattr(llm_client, "provider_name", None)
            self.agent_provider: ProviderName = normalize_provider_name(
                agent_provider or inferred,
                default=get_configured_agent_provider(),
            )
        else:
            self.agent_provider = normalize_provider_name(
                agent_provider,
                default=get_configured_agent_provider(),
            )
        if models is not None:
            self.models = list(models)
        elif llm_client is not None and getattr(llm_client, "models", None):
            self.models = list(getattr(llm_client, "models"))
        else:
            self.models = get_configured_agent_models(provider=self.agent_provider)
        self.rate_limiter = RateLimiter(rpm=rpm)
        self.max_retries_per_model = max_retries_per_model
        self.max_verify_retries = max_verify_retries
        self.llm_timeout_sec = float(llm_timeout_sec)
        self._explicit_api_key = api_key
        self._openai_base_url = openai_base_url
        self._openai_api_key = openai_api_key
        self._llm_client: StructuredLLMClient | None = llm_client
        self._client: genai.Client | None = None

    def get_structured_client(self) -> StructuredLLMClient:
        if self._llm_client is None:
            self._llm_client = create_agent_llm_client(
                provider=self.agent_provider,
                models=self.models,
                base_url=self._openai_base_url,
                api_key=(
                    self._openai_api_key
                    if self.agent_provider == "openai"
                    else self._explicit_api_key
                ),
                max_retries_per_model=self.max_retries_per_model,
                timeout_sec=self.llm_timeout_sec,
                rate_limiter=self.rate_limiter,
            )
        return self._llm_client

    def get_client(self) -> genai.Client:
        if self._client is None:
            _load_env()
            key = self._explicit_api_key or os.environ.get("GEMINI_API_KEY")
            if not key:
                raise RuntimeError("GEMINI_API_KEY is not set in environment or .env")
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(
                    api_version="v1beta",
                    timeout=int(max(1.0, self.llm_timeout_sec) * 1000),
                ),
            )
        return self._client

    def call_gemini(
        self,
        *,
        contents: list[Any],
        config: types.GenerateContentConfig,
        component: str,
        case_id: str,
        deadline: float | None = None,
    ) -> tuple[Any, str, dict[str, Any]]:
        client = self.get_client()
        last_exc: Exception | None = None
        for model_name in self.models:
            for attempt in range(self.max_retries_per_model):
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"Per-case LLM timeout ({self.llm_timeout_sec}s) exceeded")
                self.rate_limiter.wait()
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"Per-case LLM timeout ({self.llm_timeout_sec}s) exceeded")
                t0 = time.perf_counter()
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    usage_ev = self.usage_tracker.record_genai_response(
                        component=component,
                        model=model_name,
                        response=response,
                        case_id=case_id,
                        latency_ms=latency_ms,
                    )
                    return response, model_name, usage_ev
                except Exception as exc:
                    last_exc = exc
                    if _is_model_unavailable(exc):
                        break
                    if _is_retryable_api_error(exc):
                        if attempt + 1 < self.max_retries_per_model:
                            if deadline is not None and time.monotonic() + 1.0 >= deadline:
                                raise TimeoutError("Timeout before retry") from exc
                            time.sleep(0.5 + random.uniform(0.0, 0.3))
                            continue
                        break
                    raise
        raise RuntimeError(
            f"All Gemini agent models failed ({self.models}) for {case_id}: {last_exc}"
        ) from last_exc


def _truncate_preview(text: str, limit: int = 240) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def format_tool_preview(
    tool_name: str,
    args: dict[str, Any],
    *,
    payload: dict[str, Any] | None = None,
    result_counts: dict[str, Any] | None = None,
    found: bool | None = None,
) -> str:
    """Build a concise bounded preview string for tool_called SSE events."""
    if tool_name == "inspect_creative_media":
        res = payload or {}
        if "error" in res:
            return _truncate_preview(str(res["error"]))
        inspection = res.get("inspection") or {}
        summary = str(inspection.get("concise_summary") or "").strip()
        kind = inspection.get("media_kind") or "media"
        cta = inspection.get("visible_cta")
        ad_id = str(args.get("ad_id") or "")
        preview = f"[{kind}] {summary}" if summary else f"[{kind}] inspected {ad_id}"
        if cta:
            preview = f"{preview} (CTA: {cta})"
        return _truncate_preview(preview)

    if tool_name == "get_peer_benchmarks":
        if result_counts is not None:
            peer_ads_cnt = result_counts.get("peer_ads", 0)
            peer_deliv_cnt = result_counts.get("peer_deliveries", 0)
        else:
            res = payload or {}
            peer_ads_cnt = len(res.get("peer_ads") or [])
            peer_deliv_cnt = len(res.get("peer_deliveries") or [])
        return _truncate_preview(
            f"Loaded {peer_ads_cnt} peer ads and {peer_deliv_cnt} peer deliveries."
        )

    if tool_name == "recheck_ab_test":
        comp_id = str(args.get("comparison_id") or "")
        res = payload or {}
        if "error" in res:
            return _truncate_preview(str(res["error"]))
        if res.get("arms") is not None:
            arms_desc = ", ".join(a["arm_id"] for a in res["arms"])
            return _truncate_preview(
                f"A/B test {comp_id} ({len(res['arms'])} arms: {arms_desc}; "
                f"reported_on={res.get('reported_on')})"
            )
        if found:
            return _truncate_preview(f"Retrieved A/B test {comp_id}.")
        return _truncate_preview(
            f"A/B test {comp_id!r} not found or not reported by as_of."
        )

    return _truncate_preview(json.dumps(payload or args, ensure_ascii=False))


def _emit_tool_event(
    *,
    tool_name: str,
    args: dict[str, Any],
    cache_hit: bool,
    result_preview: str,
) -> None:
    """Emit a live tool_called event to LangGraph's custom stream when streaming."""
    try:
        writer = get_stream_writer()
        writer(
            {
                "type": "tool_called",
                "tool_name": tool_name,
                "args": args,
                "cache_hit": cache_hit,
                "result_preview": _truncate_preview(result_preview),
            }
        )
    except Exception:
        pass


def _make_case_tools(
    case_context: dict[str, Any],
    runtime: AgentRuntime,
    tool_log: list[dict[str, Any]],
    token_log: list[dict[str, Any]],
) -> tuple[list[Any], dict[str, Any]]:
    """Build per-case callable tools and lookup dispatcher."""
    case_id = case_context["request"]["case_id"]
    all_ads = {
        a["ad_id"]: a
        for a in case_context["client_ads"] + case_context["peer_ads"]
    }
    segs_by_ad: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for seg in case_context["video_segment_metrics"]:
        if seg.get("ad_id"):
            segs_by_ad[seg["ad_id"]].append(seg)
    ab_by_id = {ab["comparison_id"]: ab for ab in case_context["ab_tests"]}

    def inspect_creative_media(ad_id: str) -> dict[str, Any]:
        """Inspect the image or MP4 video creative attached to ad_id using multimodal vision."""
        ad = all_ads.get(ad_id)
        if ad is None:
            err_payload = {"error": f"ad_id {ad_id!r} not found in campaign ads"}
            _emit_tool_event(
                tool_name="inspect_creative_media",
                args={"ad_id": ad_id},
                cache_hit=False,
                result_preview=err_payload["error"],
            )
            return err_payload
        seg_hint = segs_by_ad.get(ad_id)
        with runtime.usage_tracker._lock:
            before_idx = len(runtime.usage_tracker.events)
        result = runtime.media_inspector.inspect_creative(
            ad_id=ad_id,
            media_path=ad["media_path"],
            segment_hint=seg_hint,
            ad_copy=ad.get("ad_copy"),
            cta=ad.get("cta"),
            case_id=case_id,
        )
        with runtime.usage_tracker._lock:
            new_events = [
                ev
                for ev in runtime.usage_tracker.events[before_idx:]
                if ev.get("case_id") == case_id
            ]
        token_log.extend(new_events)
        payload = {
            "ad_id": ad_id,
            "is_peer": ad["is_peer"],
            "ad_copy": ad.get("ad_copy"),
            "cta": ad.get("cta"),
            "media_paths": ad.get("media_paths", []),
            "cache_hit": result["cache_hit"],
            "inspection": result["inspection"],
        }
        tool_log.append(
            {
                "tool": "inspect_creative_media",
                "args": {"ad_id": ad_id},
                "cache_hit": result["cache_hit"],
                "result": payload,
            }
        )
        _emit_tool_event(
            tool_name="inspect_creative_media",
            args={"ad_id": ad_id},
            cache_hit=bool(result["cache_hit"]),
            result_preview=format_tool_preview(
                "inspect_creative_media",
                {"ad_id": ad_id},
                payload=payload,
            ),
        )
        return payload

    def get_peer_benchmarks() -> dict[str, Any]:
        """Retrieve peer ads and peer deliveries (marked is_peer=True) for benchmark comparison."""
        payload = {
            "peer_ads": case_context["peer_ads"],
            "peer_deliveries": case_context["peer_deliveries"],
            "note": (
                "Peer ads (ad_source='peer') cannot be funded and are comparable ONLY "
                "when goal, audience, offer, and measurement window match."
            ),
        }
        counts = {
            "peer_ads": len(case_context["peer_ads"]),
            "peer_deliveries": len(case_context["peer_deliveries"]),
        }
        tool_log.append(
            {
                "tool": "get_peer_benchmarks",
                "args": {},
                "result_counts": counts,
            }
        )
        _emit_tool_event(
            tool_name="get_peer_benchmarks",
            args={},
            cache_hit=False,
            result_preview=format_tool_preview(
                "get_peer_benchmarks",
                {},
                result_counts=counts,
            ),
        )
        return payload

    def recheck_ab_test(comparison_id: str) -> dict[str, Any]:
        """Retrieve complete arm-by-arm details and raw counts for a completed A/B test."""
        ab = ab_by_id.get(comparison_id)
        if ab is None:
            payload: dict[str, Any] = {
                "error": f"comparison_id {comparison_id!r} not found or not reported by as_of",
                "available_comparison_ids": list(ab_by_id.keys()),
            }
        else:
            payload = dict(ab)
        tool_log.append(
            {
                "tool": "recheck_ab_test",
                "args": {"comparison_id": comparison_id},
                "found": ab is not None,
            }
        )
        _emit_tool_event(
            tool_name="recheck_ab_test",
            args={"comparison_id": comparison_id},
            cache_hit=False,
            result_preview=format_tool_preview(
                "recheck_ab_test",
                {"comparison_id": comparison_id},
                payload=payload,
                found=ab is not None,
            ),
        )
        return payload

    funcs = [inspect_creative_media, get_peer_benchmarks, recheck_ab_test]
    dispatch = {
        "inspect_creative_media": inspect_creative_media,
        "get_peer_benchmarks": get_peer_benchmarks,
        "recheck_ab_test": recheck_ab_test,
    }
    return funcs, dispatch


def _ms_fmt(ms: int) -> str:
    sec = ms / 1000.0
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{int(round(s)):02d}" if abs(s - round(s)) < 1e-6 else f"{m:02d}:{s:04.1f}"


def _build_deterministic_fallback_plan(
    case_context: dict[str, Any],
    allocation_hint: dict[str, Any],
    reason_note: str = "rate_limit_or_timeout_fallback",
) -> CampaignPlan:
    """Construct a verified CampaignPlan deterministically when LLM hits timeout/429."""
    req = case_context["request"]
    case_id = req["case_id"]
    allocs = allocation_hint.get("allocations", [])
    unalloc = float(allocation_hint.get("unallocated_budget_usd", req["budget_usd"]))

    dms = []
    for m in case_context["eligible_metrics"]:
        dms.append(
            {
                "ad_variant_id": m["ad_variant_id"],
                "scope": {"scope_id": m["scope"]["scope_id"]},
                "spend_usd": m["spend_usd"],
                "qualifying_outcomes": m["qualifying_outcomes"],
                "primary": m["primary"],
                "secondary": m["secondary"],
            }
        )

    creatives = []
    q_low = req["question"].lower()
    if case_context["video_segment_metrics"] and any(
        w in q_low for w in ("opening", "video", "timestamp", "shot", "cut", "edit")
    ):
        client_segs = [
            s
            for s in case_context["video_segment_metrics"]
            if not s.get("is_peer") and s.get("ad_id") and s.get("cta_clicks_per_100_starts") is not None
        ]
        later = [s for s in client_segs if int(s["segment_start_ms"]) > 0]
        best_seg = max(later or client_segs, key=lambda s: float(s["cta_clicks_per_100_starts"]), default=None)
        if best_seg:
            ref = f"{_ms_fmt(int(best_seg['segment_start_ms']))}–{_ms_fmt(int(best_seg['segment_end_ms']))}"
            creatives.append(
                {
                    "ad_variant_id": best_seg["ad_id"],
                    "element": "opening shot",
                    "proposed_change": f"Test leading with the {ref} segment that drew higher CTA engagement.",
                    "reference": ref,
                    "reason": f"Segment drew {best_seg['cta_clicks']} CTA clicks across {best_seg['playbacks_at_start']} starts ({best_seg['cta_clicks_per_100_starts']} per 100).",
                    "source_id": best_seg["segment_report_id"],
                }
            )

    comps = []
    for ab in case_context["ab_tests"]:
        arm_strs = [a["arm_id"] for a in ab["arms"]]
        summaries = []
        for a in ab["arms"]:
            summaries.append(
                f"{a['arm_id']} spent ${a['spend_usd']} for {a['qualifying_outcomes']} outcomes "
                f"(primary={a['primary']['value']} {a['primary']['unit']}, "
                f"secondary={a['secondary']['value']}% {a['secondary']['status']}, meets_limit={a['secondary']['meets_limit']})"
            )
        comps.append(
            {
                "status": "analyzed",
                "comparison_id": ab["comparison_id"],
                "arms": arm_strs,
                "varied": [ab["arms"][0]["changed_element"][:160]] if ab["arms"] else ["creative variant"],
                "held_fixed": [ab["arms"][0]["held_fixed"][:160]] if ab["arms"] else ["audience and placement"],
                "finding": "; ".join(summaries),
            }
        )

    valid_ids = set(case_context["valid_source_ids"])
    refs = [{"source_id": case_id, "detail": f"Budget ${req['budget_usd']}, cutoff {req['as_of']}, objective {req['objective']}."}]
    seen_sids = {case_id}

    for sc in case_context["eligible_scopes"]:
        sid = sc["scope_id"]
        if sid not in seen_sids and sid in valid_ids:
            seen_sids.add(sid)
            refs.append({"source_id": sid, "detail": f"Eligible {sc.get('region') or sc.get('country')} scope; cap=${sc.get('max_spend_usd')}."})

    for lim in case_context["ad_limits"]["active_list"]:
        lid = lim["limit_id"]
        if lid not in seen_sids and lid in valid_ids:
            seen_sids.add(lid)
            refs.append({"source_id": lid, "detail": f"Active ad limit for {lim['ad_id']} on {lim['scope_id']}: max=${lim['max_spend_usd']}."})

    for m in case_context["eligible_metrics"]:
        for rid in m.get("outcome_report_ids", []):
            if rid not in seen_sids and rid in valid_ids:
                seen_sids.add(rid)
                refs.append({"source_id": rid, "detail": f"Outcome count={m['qualifying_outcomes']} for {m['ad_variant_id']} on {m['scope']['scope_id']}."})
        for rid in m.get("secondary_report_ids", []):
            if rid not in seen_sids and rid in valid_ids:
                seen_sids.add(rid)
                refs.append({"source_id": rid, "detail": f"Secondary {m['secondary']['name']}={m['secondary']['value']}% ({m['secondary']['status']})."})

    for ab in case_context["ab_tests"]:
        cid_ab = ab["comparison_id"]
        if cid_ab not in seen_sids and cid_ab in valid_ids:
            seen_sids.add(cid_ab)
            refs.append({"source_id": cid_ab, "detail": "Completed A/B comparison visible by cutoff."})

    if allocs:
        alloc_desc = ", ".join(
            f"{a['ad_variant_id']} on {a['scope']['scope_id']} (${a['allocation_usd']})"
            for a in allocs
        )
        rationale = (
            f"Allocated to settled, limit-passing eligible placements respecting all scope and ad caps: {alloc_desc}. "
            f"Unallocated budget is ${unalloc}. ({reason_note})"
        )
    else:
        rationale = (
            f"Held full ${unalloc} budget unallocated because no eligible placement had settled metrics passing the "
            f"{req['secondary_metric']} {req['secondary_operator']} {req['secondary_limit_pct']}% limit with positive value by {req['as_of']}. ({reason_note})"
        )

    return CampaignPlan.model_validate(
        {
            "case_id": case_id,
            "allocations_json": allocs,
            "unallocated_budget_usd": unalloc,
            "decision_metrics_json": dms,
            "creative_recommendations_json": creatives,
            "comparisons_json": comps,
            "evidence_refs_json": refs,
            "rationale": rationale,
        }
    )


_OPENAI_AGENT_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "inspect_creative_media",
            "description": "Inspect the image or MP4 video creative attached to ad_id using multimodal vision.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ad_id": {
                        "type": "string",
                        "description": "Ad identifier (e.g., ad_01)",
                    }
                },
                "required": ["ad_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_peer_benchmarks",
            "description": "Retrieve peer ads and peer deliveries (marked is_peer=True) for benchmark comparison.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recheck_ab_test",
            "description": "Retrieve complete arm-by-arm details and raw counts for a completed A/B test.",
            "parameters": {
                "type": "object",
                "properties": {
                    "comparison_id": {
                        "type": "string",
                        "description": "Completed A/B test comparison_id",
                    }
                },
                "required": ["comparison_id"],
                "additionalProperties": False,
            },
        },
    },
]


def _execute_agent_tool(
    dispatch: dict[str, Any],
    fn_name: str,
    fn_args: dict[str, Any],
) -> dict[str, Any]:
    """Execute a local agent tool and emit error event on invalid call or exception."""
    fn = dispatch.get(fn_name)
    if fn is None:
        out: dict[str, Any] = {"error": f"Unknown tool {fn_name!r}"}
        _emit_tool_event(
            tool_name=fn_name,
            args=fn_args,
            cache_hit=False,
            result_preview=out["error"],
        )
        return out
    try:
        return fn(**fn_args)
    except Exception as exc:
        out = {"error": f"Tool execution error: {exc}"}
        _emit_tool_event(
            tool_name=fn_name,
            args=fn_args,
            cache_hit=False,
            result_preview=out["error"],
        )
        return out


def _build_verify_retry_prompt(ver_errors: list[str]) -> str:
    return (
        "Your previous CampaignPlan failed deterministic verification with these errors:\n"
        + "\n".join(f"- {e}" for e in ver_errors)
        + "\n\nFix EVERY error above and return a corrected valid CampaignPlan JSON. "
        "Remember: only cite exact source_ids from valid_source_ids, respect all caps and "
        "secondary limits, and ensure sum(allocations_usd) + unallocated_budget_usd == budget_usd."
    )


def _evaluate_hitl_triggers(state: AgentState) -> tuple[float, list[str]]:
    """Compute total allocated USD and human-approval trigger reasons."""
    plan = state.get("plan") or {}
    total_allocated = round(
        sum(float(a.get("allocation_usd", 0) or 0) for a in (plan.get("allocations_json") or [])),
        2,
    )
    threshold = state.get("require_approval_above_usd")
    verdict = state.get("verifier_result") or {}
    warnings = list(verdict.get("warnings") or [])
    reasons: list[str] = []
    if threshold is not None and total_allocated > float(threshold) + 1e-9:
        reasons.append(
            f"Total allocated spend (${total_allocated:.2f}) exceeds approval threshold (${float(threshold):.2f})."
        )
    if warnings:
        reasons.append(
            f"Verifier flagged {len(warnings)} warning(s): " + "; ".join(str(w) for w in warnings)
        )
    return total_allocated, reasons


def build_campaign_graph(
    runtime: AgentRuntime,
    *,
    checkpointer: Any | None = None,
) -> Any:
    """Construct and compile the LangGraph StateGraph."""

    def load_context_node(state: AgentState) -> dict[str, Any]:
        req = state["request"]
        ctx = runtime.store.build_case_context(req)
        reservation_hint = _enrich_net_value_context(ctx)
        hint = reservation_hint or _compute_greedy_allocation_hint(ctx)
        prompt_text = format_case_prompt(ctx, hint)
        return {
            "case_context": ctx,
            "allocation_hint": hint,
            "messages": [types.Content(role="user", parts=[types.Part.from_text(text=prompt_text)])],
            "tool_calls": [],
            "token_usage": [],
            "verification_history": [],
            "verification_errors": [],
            "retries": 0,
            "human_decision": None,
            "human_feedback": None,
            "human_approval": None,
        }

    def agent_node(state: AgentState) -> dict[str, Any]:
        ctx = state["case_context"]
        case_id = ctx["request"]["case_id"]
        retries = int(state.get("retries", 0))
        messages: list[Any] = list(state.get("messages", []))
        tool_log: list[dict[str, Any]] = list(state.get("tool_calls", []))
        token_log: list[dict[str, Any]] = list(state.get("token_usage", []))
        ver_errors = state.get("verification_errors") or []

        funcs, dispatch = _make_case_tools(ctx, runtime, tool_log, token_log)
        deadline = time.monotonic() + runtime.llm_timeout_sec
        plan_obj: CampaignPlan | None = None
        use_legacy_call_gemini = ("call_gemini" in runtime.__dict__) or (
            runtime.agent_provider == "gemini" and runtime._llm_client is None
        )
        schema_prompt = (
            "Emit the final, strictly valid CampaignPlan JSON object matching all schema rules."
        )

        human_rejected = (
            state.get("human_decision") == "rejected"
            and bool(state.get("human_feedback"))
        )

        try:
            if retries > 0 and ver_errors:
                messages.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=_build_verify_retry_prompt(ver_errors))],
                    )
                )
            elif human_rejected:
                # Human feedback message was appended by approval_gate_node;
                # skip tool re-routing and regenerate the structured plan directly.
                pass
            elif use_legacy_call_gemini:
                # Phase 1: Lightweight tool-routing loop using compact ~700-token summary
                tool_messages: list[Any] = [
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=format_tool_decision_prompt(ctx))],
                    )
                ]
                gathered_tools: list[dict[str, Any]] = []
                tool_config = types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    temperature=0.0,
                    tools=funcs,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        disable=True
                    ),
                )
                for _ in range(3):
                    resp, _, usage_ev = runtime.call_gemini(
                        contents=tool_messages,
                        config=tool_config,
                        component="agent_tool_turn",
                        case_id=case_id,
                        deadline=deadline,
                    )
                    token_log.append(usage_ev)
                    cand = resp.candidates[0] if getattr(resp, "candidates", None) else None
                    if cand is not None and getattr(cand, "content", None) is not None:
                        tool_messages.append(cand.content)

                    fcalls = getattr(resp, "function_calls", None) or []
                    if not fcalls:
                        break

                    fn_resp_parts: list[types.Part] = []
                    for fc in fcalls:
                        fn_name = fc.name
                        fn_args = dict(fc.args or {})
                        out = _execute_agent_tool(dispatch, fn_name, fn_args)
                        gathered_tools.append(
                            {"tool": fn_name, "args": fn_args, "output": out}
                        )
                        fn_resp_parts.append(
                            types.Part.from_function_response(
                                name=fn_name,
                                response={"result": out},
                            )
                        )
                    tool_messages.append(types.Content(role="user", parts=fn_resp_parts))

                if gathered_tools:
                    messages.append(
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_text(
                                    text="Tool Evidence Gathered:\n"
                                    + json.dumps(
                                        gathered_tools,
                                        ensure_ascii=False,
                                        separators=(",", ":"),
                                    )
                                )
                            ],
                        )
                    )
            else:
                llm_client = runtime.get_structured_client()
                if isinstance(llm_client, OpenAICompatibleProvider):
                    oai_tool_messages: list[dict[str, Any]] = [
                        {"role": "user", "content": format_tool_decision_prompt(ctx)}
                    ]
                    gathered_tools = []
                    for _ in range(3):
                        assistant_msg, parsed_calls, _, usage_ev = llm_client.generate_tool_turn(
                            system_instruction=SYSTEM_PROMPT,
                            messages=oai_tool_messages,
                            tools=_OPENAI_AGENT_TOOLS,
                            temperature=0.0,
                            component="agent_tool_turn",
                            case_id=case_id,
                            usage_tracker=runtime.usage_tracker,
                            deadline=deadline,
                        )
                        token_log.append(usage_ev)
                        if not parsed_calls:
                            break
                        oai_tool_messages.append(
                            {
                                "role": "assistant",
                                "content": assistant_msg.get("content") or "",
                                "tool_calls": assistant_msg.get("tool_calls") or [],
                            }
                        )
                        for tc in parsed_calls:
                            fn_name = tc["name"]
                            fn_args = dict(tc["args"])
                            out = _execute_agent_tool(dispatch, fn_name, fn_args)
                            gathered_tools.append(
                                {"tool": fn_name, "args": fn_args, "output": out}
                            )
                            oai_tool_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc["id"],
                                    "content": json.dumps(
                                        out,
                                        ensure_ascii=False,
                                        separators=(",", ":"),
                                    ),
                                }
                            )

                    if gathered_tools:
                        messages.append(
                            types.Content(
                                role="user",
                                parts=[
                                    types.Part.from_text(
                                        text="Tool Evidence Gathered:\n"
                                        + json.dumps(
                                            gathered_tools,
                                            ensure_ascii=False,
                                            separators=(",", ":"),
                                        )
                                    )
                                ],
                            )
                        )

            # Phase 2: Strict Pydantic structured output (CampaignPlan)
            if plan_obj is None:
                if use_legacy_call_gemini:
                    schema_messages = list(messages)
                    schema_messages.append(
                        types.Content(role="user", parts=[types.Part.from_text(text=schema_prompt)])
                    )

                    for parse_try in range(2):
                        struct_config = types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            temperature=0.0,
                            response_mime_type="application/json",
                            response_schema=CampaignPlan,
                        )
                        resp, _, usage_ev = runtime.call_gemini(
                            contents=schema_messages,
                            config=struct_config,
                            component="agent_retry" if retries > 0 else "agent_plan",
                            case_id=case_id,
                            deadline=deadline,
                        )
                        token_log.append(usage_ev)
                        try:
                            parsed = getattr(resp, "parsed", None)
                            if isinstance(parsed, CampaignPlan):
                                plan_obj = parsed
                            else:
                                plan_obj = CampaignPlan.model_validate_json(resp.text)
                            break
                        except (ValidationError, ValueError) as exc:
                            schema_messages.append(
                                types.Content(
                                    role="user",
                                    parts=[
                                        types.Part.from_text(
                                            text=f"JSON validation failed ({exc}). Return a strictly valid CampaignPlan."
                                        )
                                    ],
                                )
                            )
                            if parse_try == 1:
                                raise
                else:
                    llm_client = runtime.get_structured_client()
                    schema_history = list(messages)
                    schema_history.append({"role": "user", "content": schema_prompt})
                    gen_res = llm_client.generate_structured(
                        system_instruction=SYSTEM_PROMPT,
                        user_prompt=schema_history,
                        response_schema=CampaignPlan,
                        temperature=0.0,
                        component="agent_retry" if retries > 0 else "agent_plan",
                        case_id=case_id,
                        usage_tracker=runtime.usage_tracker,
                        deadline=deadline,
                    )
                    token_log.append(gen_res.usage_event)
                    plan_obj = gen_res.parsed
        except (TimeoutError, errors.APIError, httpx.HTTPError, RuntimeError, ConnectionError, OSError) as exc:
            plan_obj = _build_deterministic_fallback_plan(
                ctx,
                state.get("allocation_hint") or _compute_greedy_allocation_hint(ctx),
                reason_note=f"deterministic_fallback:{type(exc).__name__}",
            )
            tool_log.append(
                {
                    "tool": "deterministic_fallback",
                    "reason": str(exc)[:300],
                }
            )

        assert plan_obj is not None
        parsed_plan = plan_obj.to_parsed_dict()
        csv_row = plan_obj.to_csv_row()
        messages.append(
            types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text=json.dumps(parsed_plan, ensure_ascii=False)
                    )
                ],
            )
        )

        return {
            "messages": messages,
            "tool_calls": tool_log,
            "token_usage": token_log,
            "plan": parsed_plan,
            "csv_row": csv_row,
            "human_decision": None,
            "human_feedback": None,
        }

    def verify_node(state: AgentState) -> dict[str, Any]:
        ctx = state["case_context"]
        plan = state["plan"]
        verdict = verify_campaign_plan(plan, ctx)
        history = list(state.get("verification_history", []))
        history.append(verdict)
        retries = int(state.get("retries", 0))
        if not verdict["passed"]:
            retries += 1
        return {
            "verifier_result": verdict,
            "verification_history": history,
            "verification_errors": verdict["errors"],
            "retries": retries,
        }

    def route_after_verify(state: AgentState) -> str:
        verdict = state["verifier_result"]
        if not verdict["passed"] and int(state.get("retries", 0)) <= runtime.max_verify_retries:
            return "agent_node"
        if checkpointer is not None and state.get("require_approval_above_usd") is not None:
            _, trigger_reasons = _evaluate_hitl_triggers(state)
            if trigger_reasons:
                return "approval_gate_node"
        return "save_trace_node"

    def approval_gate_node(state: AgentState) -> dict[str, Any]:
        ctx = state["case_context"]
        case_id = ctx["request"]["case_id"]
        total_allocated, trigger_reasons = _evaluate_hitl_triggers(state)
        decision = interrupt(
            {
                "thread_id": state.get("thread_id") or "",
                "case_id": case_id,
                "total_allocated_usd": total_allocated,
                "require_approval_above_usd": state.get("require_approval_above_usd"),
                "trigger_reasons": trigger_reasons,
                "plan": state["plan"],
                "verifier_result": state.get("verifier_result"),
            }
        )
        if isinstance(decision, dict):
            approved = bool(decision.get("approved", False))
            raw_fb = decision.get("feedback")
            feedback_text = (
                str(raw_fb).strip()
                if raw_fb is not None and str(raw_fb).strip()
                else None
            )
        else:
            approved = bool(decision)
            feedback_text = None

        decided_at = datetime.now(timezone.utc).isoformat()
        if approved:
            return {
                "human_decision": "approved",
                "human_feedback": feedback_text,
                "human_approval": {
                    "decision": "approved",
                    "feedback": feedback_text,
                    "decided_at": decided_at,
                    "trigger_reasons": trigger_reasons,
                },
            }

        effective_feedback = (
            feedback_text
            or "Human reviewer rejected the proposed plan. Revise allocations and rationale accordingly."
        )
        messages = list(state.get("messages", []))
        messages.append(
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=(
                            "Human reviewer rejected the proposed CampaignPlan with feedback:\n"
                            f"{effective_feedback}\n\n"
                            "Revise the CampaignPlan to address this feedback while satisfying all "
                            "temporal cutoffs, spend caps, secondary guardrails, and budget reconciliation."
                        )
                    )
                ],
            )
        )
        return {
            "messages": messages,
            "human_decision": "rejected",
            "human_feedback": effective_feedback,
            "human_approval": {
                "decision": "rejected",
                "feedback": effective_feedback,
                "decided_at": decided_at,
                "trigger_reasons": trigger_reasons,
            },
            "retries": 0,
            "verification_errors": [],
        }

    def route_after_approval(state: AgentState) -> str:
        if state.get("human_decision") == "approved":
            return "save_trace_node"
        return "agent_node"

    def save_trace_node(state: AgentState) -> dict[str, Any]:
        ctx = state["case_context"]
        req = ctx["request"]
        case_id = req["case_id"]
        token_events = state.get("token_usage", [])

        trace_payload: dict[str, Any] = {
            "case_id": case_id,
            "campaign_id": req["campaign_id"],
            "as_of": req["as_of"],
            "agent_provider": runtime.agent_provider,
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "context_summary": {
                "objective": req["objective"],
                "budget_usd": req["budget_usd"],
                "eligible_scopes": len(ctx["eligible_scopes"]),
                "ineligible_scopes": len(ctx["ineligible_scopes"]),
                "client_ads": len(ctx["client_ads"]),
                "peer_ads": len(ctx["peer_ads"]),
                "active_ad_limits": len(ctx["ad_limits"]["active_list"]),
                "ab_tests": len(ctx["ab_tests"]),
                "video_segment_metrics": len(ctx["video_segment_metrics"]),
                "valid_source_ids_count": len(ctx["valid_source_ids"]),
            },
            "allocation_hint": state.get("allocation_hint"),
            "tool_calls": state.get("tool_calls", []),
            "retries_used": max(0, len(state.get("verification_history", [])) - 1),
            "verification_history": state.get("verification_history", []),
            "verifier_result": state.get("verifier_result"),
            "final_plan": state.get("plan"),
            "csv_row": state.get("csv_row"),
            "token_usage": {
                "calls": token_events,
                "total_input_tokens": sum(
                    e.get("input_tokens", 0) for e in token_events if not e.get("cache_hit")
                ),
                "total_output_tokens": sum(
                    e.get("output_tokens", 0) for e in token_events if not e.get("cache_hit")
                ),
                "total_tokens": sum(
                    e.get("total_tokens", 0) for e in token_events if not e.get("cache_hit")
                ),
                "estimated_cost_usd": round(
                    sum(
                        e.get("estimated_cost_usd", 0.0)
                        for e in token_events
                        if not e.get("cache_hit")
                    ),
                    8,
                ),
            },
        }
        if state.get("human_approval") is not None:
            trace_payload["human_approval"] = state["human_approval"]
        trace_path = runtime.traces_dir / f"{case_id}.json"
        trace_path.write_text(
            json.dumps(trace_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return {"trace_path": str(trace_path)}

    builder = StateGraph(AgentState)
    builder.add_node("load_context_node", load_context_node)
    builder.add_node("agent_node", agent_node)
    builder.add_node("verify_node", verify_node)
    builder.add_node("approval_gate_node", approval_gate_node)
    builder.add_node("save_trace_node", save_trace_node)

    builder.add_edge(START, "load_context_node")
    builder.add_edge("load_context_node", "agent_node")
    builder.add_edge("agent_node", "verify_node")
    builder.add_conditional_edges(
        "verify_node",
        route_after_verify,
        {
            "agent_node": "agent_node",
            "approval_gate_node": "approval_gate_node",
            "save_trace_node": "save_trace_node",
        },
    )
    builder.add_conditional_edges(
        "approval_gate_node",
        route_after_approval,
        {
            "save_trace_node": "save_trace_node",
            "agent_node": "agent_node",
        },
    )
    builder.add_edge("save_trace_node", END)

    return builder.compile(checkpointer=checkpointer)


def run_case_agent(
    request_row: dict[str, Any],
    runtime: AgentRuntime | None = None,
    graph: Any | None = None,
) -> dict[str, Any]:
    """Run the compiled LangGraph agent for a single request row."""
    rt = runtime or AgentRuntime()
    compiled = graph or build_campaign_graph(rt)
    return compiled.invoke({"request": dict(request_row)})
