"""Async LangGraph execution runner and Server-Sent Events (SSE) frame emitter."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from agent.graph import AgentRuntime, build_campaign_graph, format_tool_preview
from backend.api.deps import (
    AppSettings,
    ensure_dataset_ready_or_503,
    load_requests_or_503,
    validate_case_id,
    validate_thread_id,
)
from backend.api.models import (
    AllocateRequest,
    AllocateResponse,
    AllocateTraceSummary,
    AllocateUsageSummary,
    ResumeAllocationRequest,
    ResumeAllocationResponse,
    SSEApprovalRequiredPayload,
    SSENodeCompletedPayload,
    SSERunCompletedPayload,
    SSERunErrorPayload,
    SSERunStartedPayload,
    SSEToolCalledPayload,
    SSEVerifierResultPayload,
    VerifierAuditModel,
)
from schemas import CampaignPlan

SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}

_NODE_NAME_MAP: dict[str, str] = {
    "load_context_node": "load_context",
    "agent_node": "agent",
    "verify_node": "verify",
    "approval_gate_node": "approval_gate",
    "save_trace_node": "save_trace",
}


class SessionExpiredError(Exception):
    """Raised when a checkpointed thread_id is missing (e.g. after server restart)."""

    def __init__(
        self,
        detail: str = "Approval session expired after server restart. Please re-run the case.",
    ) -> None:
        super().__init__(detail)
        self.error_code = "SESSION_EXPIRED"
        self.detail = detail

_STREAMABLE_TOOL_NAMES = frozenset(
    {
        "inspect_creative_media",
        "get_peer_benchmarks",
        "recheck_ab_test",
    }
)


@dataclass(frozen=True)
class PreparedAllocation:
    """Validated request context prepared for LangGraph execution."""

    run_id: str
    thread_id: str
    case_id: str
    campaign_id: str
    default_as_of: str
    effective_as_of: str
    as_of_overridden: bool
    default_budget_usd: float
    effective_budget_usd: float
    budget_overridden: bool
    require_approval_above_usd: float | None
    effective_request: dict[str, Any]
    started_at: str


def format_sse_event(
    event_type: str,
    payload: Mapping[str, Any] | BaseModel,
) -> str:
    """Serialize an event frame strictly in `event: <type>\\ndata: <json>\\n\\n` form."""
    data = (
        payload.model_dump(mode="json")
        if isinstance(payload, BaseModel)
        else dict(payload)
    )
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_type}\ndata: {encoded}\n\n"


def prepare_allocation_input(
    settings: AppSettings,
    req: AllocateRequest,
) -> PreparedAllocation:
    """Validate case_id, ensure dataset readiness, and apply optional what-if overrides."""
    case_id = validate_case_id(req.case_id)

    traces_root = settings.traces_dir.resolve()
    trace_path = (traces_root / f"{case_id}.json").resolve()
    if not trace_path.is_relative_to(traces_root):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid trace path for case_id: {case_id!r}",
        )

    ensure_dataset_ready_or_503(settings.dataset_dir)
    rows = load_requests_or_503(settings.dataset_dir)
    target = next((r for r in rows if r["case_id"] == case_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case {case_id!r} not found in marketing_requests.csv.",
        )

    default_as_of = str(target["as_of"])
    default_budget_usd = float(target["budget_usd"])

    effective_request: dict[str, Any] = dict(target)
    if req.as_of_override is not None:
        effective_request["as_of"] = req.as_of_override.isoformat()
    if req.budget_override_usd is not None:
        effective_request["budget_usd"] = float(req.budget_override_usd)

    effective_as_of = str(effective_request["as_of"])
    effective_budget_usd = float(effective_request["budget_usd"])

    run_uid = uuid4().hex[:12]
    return PreparedAllocation(
        run_id=f"run_{run_uid}",
        thread_id=f"thr_{run_uid}",
        case_id=case_id,
        campaign_id=str(target["campaign_id"]),
        default_as_of=default_as_of,
        effective_as_of=effective_as_of,
        as_of_overridden=(
            req.as_of_override is not None and effective_as_of != default_as_of
        ),
        default_budget_usd=default_budget_usd,
        effective_budget_usd=effective_budget_usd,
        budget_overridden=(
            req.budget_override_usd is not None
            and round(effective_budget_usd, 6) != round(default_budget_usd, 6)
        ),
        require_approval_above_usd=req.require_approval_above_usd,
        effective_request=effective_request,
        started_at=datetime.now(timezone.utc).isoformat(),
    )


def _summarize_tool_record(record: Mapping[str, Any]) -> SSEToolCalledPayload | None:
    tool_name = str(record.get("tool") or "")
    if tool_name not in _STREAMABLE_TOOL_NAMES:
        return None
    args = dict(record.get("args") or {})
    cache_hit = bool(record.get("cache_hit", False))
    preview = format_tool_preview(
        tool_name,
        args,
        payload=record.get("result"),
        result_counts=record.get("result_counts"),
        found=record.get("found"),
    )
    return SSEToolCalledPayload(
        tool_name=tool_name,
        args=args,
        cache_hit=cache_hit,
        result_preview=preview,
    )


def summarize_token_usage(
    token_events: list[dict[str, Any]],
    *,
    fallback_used: bool,
) -> AllocateUsageSummary:
    """Aggregate non-cache-hit token usage events for a single run."""
    non_cached = [ev for ev in token_events if not ev.get("cache_hit")]
    models: list[str] = []
    seen_models: set[str] = set()
    for ev in non_cached:
        m = ev.get("model")
        if isinstance(m, str) and m and m not in seen_models:
            seen_models.add(m)
            models.append(m)

    total_input = sum(int(ev.get("input_tokens", 0) or 0) for ev in non_cached)
    total_output = sum(int(ev.get("output_tokens", 0) or 0) for ev in non_cached)
    total_tokens = sum(int(ev.get("total_tokens", 0) or 0) for ev in non_cached)
    total_cost = round(
        sum(float(ev.get("estimated_cost_usd", 0.0) or 0.0) for ev in non_cached),
        8,
    )
    primary_model = (
        models[-1]
        if models
        else ("deterministic_fallback" if fallback_used else None)
    )
    return AllocateUsageSummary(
        model=primary_model,
        models=models,
        calls_count=len(non_cached),
        input_tokens=total_input,
        output_tokens=total_output,
        total_tokens=total_tokens,
        estimated_cost_usd=total_cost,
    )


def _summarize_node_update(
    canonical_node: str,
    node_update: Mapping[str, Any],
    state_acc: Mapping[str, Any],
    *,
    agent_attempt: int,
    prev_tool_count: int,
) -> dict[str, Any]:
    if canonical_node == "load_context":
        ctx = node_update.get("case_context") or state_acc.get("case_context") or {}
        hint = node_update.get("allocation_hint") or state_acc.get("allocation_hint") or {}
        el_scopes = len(ctx.get("eligible_scopes", []))
        inel_scopes = len(ctx.get("ineligible_scopes", []))
        el_metrics = len(ctx.get("eligible_metrics", []))
        ab_tests = len(ctx.get("ab_tests", []))
        video_segs = len(ctx.get("video_segment_metrics", []))
        active_limits = len((ctx.get("ad_limits") or {}).get("active_list", []))
        valid_ids = len(ctx.get("valid_source_ids", []))
        hint_allocs = len(hint.get("allocations", []))
        hint_unalloc = hint.get("unallocated_budget_usd")
        return {
            "message": (
                f"Loaded {el_scopes} eligible scope(s), {el_metrics} placement metric(s), "
                f"{ab_tests} A/B test(s), {video_segs} video segment(s)."
            ),
            "eligible_scopes": el_scopes,
            "ineligible_scopes": inel_scopes,
            "eligible_metrics": el_metrics,
            "ab_tests": ab_tests,
            "video_segments": video_segs,
            "active_ad_limits": active_limits,
            "valid_source_ids_count": valid_ids,
            "hint_allocations_count": hint_allocs,
            "hint_unallocated_usd": hint_unalloc,
        }

    if canonical_node == "agent":
        plan = node_update.get("plan") or state_acc.get("plan") or {}
        all_tools = list(node_update.get("tool_calls") or state_acc.get("tool_calls") or [])
        new_tools = all_tools[prev_tool_count:]
        allocs = plan.get("allocations_json") or []
        unalloc = plan.get("unallocated_budget_usd")
        fallback_used = any(
            t.get("tool") == "deterministic_fallback" for t in new_tools
        )
        return {
            "message": (
                f"Attempt {agent_attempt}: generated plan with {len(allocs)} allocation(s) "
                f"and ${unalloc} unallocated"
                + (" (deterministic fallback)." if fallback_used else ".")
            ),
            "attempt": agent_attempt,
            "allocations_count": len(allocs),
            "unallocated_budget_usd": unalloc,
            "tool_calls_count": len(all_tools),
            "new_tool_calls_count": len(new_tools),
            "fallback_used": fallback_used,
        }

    if canonical_node == "verify":
        verdict = node_update.get("verifier_result") or state_acc.get("verifier_result") or {}
        history = node_update.get("verification_history") or state_acc.get("verification_history") or []
        retry_count = max(0, len(history) - 1) if history else int(node_update.get("retries", 0))
        passed = bool(verdict.get("passed", False))
        errors = list(verdict.get("errors") or [])
        warnings = list(verdict.get("warnings") or [])
        return {
            "message": (
                f"Verification passed (retry {retry_count})."
                if passed
                else f"Verification failed with {len(errors)} error(s) (retry {retry_count})."
            ),
            "passed": passed,
            "retry_count": retry_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "checks": dict(verdict.get("checks") or {}),
        }

    if canonical_node == "approval_gate":
        decision = node_update.get("human_decision") or state_acc.get("human_decision")
        feedback = node_update.get("human_feedback") or state_acc.get("human_feedback")
        if decision == "approved":
            msg = "Human reviewer approved the proposed allocation plan."
        elif decision == "rejected":
            msg = (
                f"Human reviewer requested revision: {feedback}"
                if feedback
                else "Human reviewer rejected the proposed plan for revision."
            )
        else:
            msg = "Completed approval_gate"
        return {
            "message": msg,
            "decision": decision,
            "feedback": feedback,
        }

    if canonical_node == "save_trace":
        raw_path = node_update.get("trace_path") or state_acc.get("trace_path")
        trace_file = Path(str(raw_path)).name if raw_path else None
        history = state_acc.get("verification_history") or []
        retries_used = max(0, len(history) - 1)
        return {
            "message": f"Persisted execution trace {trace_file or ''}".strip(),
            "trace_file": trace_file,
            "retries_used": retries_used,
        }

    return {"message": f"Completed {canonical_node}"}


def _classify_error_code(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "missing_resource"
    if isinstance(exc, (ValidationError, ValueError)):
        return "validation_error"
    if isinstance(exc, TimeoutError):
        return "timeout_error"
    return "graph_execution_error"


def _build_run_metrics(
    state_acc: Mapping[str, Any],
) -> tuple[CampaignPlan, AllocateUsageSummary, bool, int, VerifierAuditModel | None]:
    plan_obj = CampaignPlan.model_validate(state_acc["plan"])
    tool_calls = list(state_acc.get("tool_calls") or [])
    fallback_used = any(
        tc.get("tool") == "deterministic_fallback" for tc in tool_calls
    )
    token_events = list(state_acc.get("token_usage") or [])
    usage_summary = summarize_token_usage(
        token_events,
        fallback_used=fallback_used,
    )
    history = list(state_acc.get("verification_history") or [])
    retries_used = max(0, len(history) - 1)
    verifier_raw = state_acc.get("verifier_result")
    verifier_model = (
        VerifierAuditModel.model_validate(verifier_raw)
        if verifier_raw is not None
        else None
    )
    return plan_obj, usage_summary, fallback_used, retries_used, verifier_model


async def _consume_graph_stream(
    compiled_graph: Any,
    graph_input: Any,
    *,
    run_config: dict[str, Any],
    prepared: PreparedAllocation,
    state_acc: dict[str, Any],
    agent_attempt: int = 0,
    prev_tool_count: int = 0,
    state_out: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Consume LangGraph `astream` updates/custom chunks and emit SSE event pairs."""
    t_node_start = time.perf_counter()
    custom_tools_seen_this_turn = 0
    pending_approval_payload: dict[str, Any] | None = None

    try:
        astream_fn = compiled_graph.astream
        sig = inspect.signature(astream_fn)
        accepts_config = (
            "config" in sig.parameters
            or any(
                p.kind == inspect.Parameter.VAR_KEYWORD
                for p in sig.parameters.values()
            )
        )
        stream_iter = (
            astream_fn(
                graph_input,
                config=run_config,
                stream_mode=["updates", "custom"],
            )
            if accepts_config
            else astream_fn(
                graph_input,
                stream_mode=["updates", "custom"],
            )
        )
        async for item in stream_iter:
            if isinstance(item, tuple) and len(item) == 2:
                mode, chunk = item
            else:
                mode, chunk = "updates", item

            if mode == "custom":
                if isinstance(chunk, Mapping) and chunk.get("type") == "tool_called":
                    tool_ev = SSEToolCalledPayload(
                        tool_name=str(chunk.get("tool_name", "")),
                        args=dict(chunk.get("args") or {}),
                        cache_hit=bool(chunk.get("cache_hit", False)),
                        result_preview=str(chunk.get("result_preview", "")),
                    )
                    custom_tools_seen_this_turn += 1
                    yield ("tool_called", tool_ev.model_dump(mode="json"))
                continue

            if mode != "updates" or not isinstance(chunk, Mapping):
                continue

            for raw_node_name, raw_update in chunk.items():
                if raw_node_name == "__interrupt__":
                    interrupts = (
                        raw_update
                        if isinstance(raw_update, (list, tuple))
                        else (raw_update,)
                    )
                    first_intr = interrupts[0] if interrupts else {}
                    intr_val = getattr(first_intr, "value", first_intr)
                    intr_dict = dict(intr_val) if isinstance(intr_val, Mapping) else {}
                    if "plan" in intr_dict and intr_dict["plan"] is not None:
                        state_acc["plan"] = intr_dict["plan"]
                    plan_obj, usage_summary, fallback_used, retries_used, verifier_model = (
                        _build_run_metrics(state_acc)
                    )
                    total_allocated = float(
                        intr_dict.get(
                            "total_allocated_usd",
                            round(
                                sum(a.allocation_usd for a in plan_obj.allocations_json),
                                2,
                            ),
                        )
                    )
                    approval_payload = SSEApprovalRequiredPayload(
                        run_id=prepared.run_id,
                        thread_id=str(intr_dict.get("thread_id") or prepared.thread_id),
                        case_id=prepared.case_id,
                        as_of=prepared.effective_as_of,
                        budget_usd=prepared.effective_budget_usd,
                        require_approval_above_usd=intr_dict.get(
                            "require_approval_above_usd",
                            prepared.require_approval_above_usd,
                        ),
                        total_allocated_usd=total_allocated,
                        trigger_reasons=list(intr_dict.get("trigger_reasons") or []),
                        plan=plan_obj,
                        verifier_result=verifier_model,
                        usage=usage_summary,
                        fallback_used=fallback_used,
                        retries_used=retries_used,
                    )
                    if state_out is not None:
                        state_out.update(state_acc)
                    pending_approval_payload = approval_payload.model_dump(mode="json")
                    continue

                canonical_node = _NODE_NAME_MAP.get(
                    raw_node_name,
                    raw_node_name.removesuffix("_node"),
                )
                node_update = dict(raw_update) if isinstance(raw_update, Mapping) else {}
                duration_ms = round(
                    max(0.0, (time.perf_counter() - t_node_start) * 1000.0),
                    2,
                )
                t_node_start = time.perf_counter()
                state_acc.update(node_update)

                if canonical_node == "agent":
                    agent_attempt += 1
                    all_tools = list(
                        node_update.get("tool_calls")
                        or state_acc.get("tool_calls")
                        or []
                    )
                    if custom_tools_seen_this_turn == 0:
                        for rec in all_tools[prev_tool_count:]:
                            tool_ev = _summarize_tool_record(rec)
                            if tool_ev is not None:
                                yield ("tool_called", tool_ev.model_dump(mode="json"))
                    custom_tools_seen_this_turn = 0

                summary = _summarize_node_update(
                    canonical_node,
                    node_update,
                    state_acc,
                    agent_attempt=agent_attempt,
                    prev_tool_count=prev_tool_count,
                )
                if canonical_node == "agent":
                    all_tools = list(
                        node_update.get("tool_calls")
                        or state_acc.get("tool_calls")
                        or []
                    )
                    prev_tool_count = len(all_tools)

                node_payload = SSENodeCompletedPayload(
                    node=canonical_node,
                    duration_ms=duration_ms,
                    summary=summary,
                )
                yield ("node_completed", node_payload.model_dump(mode="json"))

                if canonical_node == "verify":
                    verdict = (
                        node_update.get("verifier_result")
                        or state_acc.get("verifier_result")
                        or {}
                    )
                    history = (
                        node_update.get("verification_history")
                        or state_acc.get("verification_history")
                        or []
                    )
                    retry_count = (
                        max(0, len(history) - 1)
                        if history
                        else int(node_update.get("retries", 0))
                    )
                    verifier_payload = SSEVerifierResultPayload(
                        passed=bool(verdict.get("passed", False)),
                        retry_count=retry_count,
                        errors=list(verdict.get("errors") or []),
                        warnings=list(verdict.get("warnings") or []),
                        checks=dict(verdict.get("checks") or {}),
                    )
                    yield ("verifier_result", verifier_payload.model_dump(mode="json"))

        if pending_approval_payload is not None:
            yield ("approval_required", pending_approval_payload)
            return

        raw_plan = state_acc.get("plan")
        if raw_plan is None:
            err_payload = SSERunErrorPayload(
                error_code="incomplete_graph_output",
                message=(
                    f"LangGraph execution completed without producing a CampaignPlan "
                    f"for case {prepared.case_id!r}."
                ),
                run_id=prepared.run_id,
                case_id=prepared.case_id,
            )
            yield ("run_error", err_payload.model_dump(mode="json"))
            return

        plan_obj, usage_summary, fallback_used, retries_used, verifier_model = (
            _build_run_metrics(state_acc)
        )

        if state_out is not None:
            state_out.update(state_acc)

        completed_payload = SSERunCompletedPayload(
            run_id=prepared.run_id,
            case_id=prepared.case_id,
            plan=plan_obj,
            usage=usage_summary,
            fallback_used=fallback_used,
            retries_used=retries_used,
            verifier_result=verifier_model,
        )
        yield ("run_completed", completed_payload.model_dump(mode="json"))

    except asyncio.CancelledError:
        raise
    except Exception as exc:
        err_payload = SSERunErrorPayload(
            error_code=_classify_error_code(exc),
            message=str(exc) or type(exc).__name__,
            run_id=prepared.run_id,
            case_id=prepared.case_id,
        )
        yield ("run_error", err_payload.model_dump(mode="json"))


async def stream_allocation_events(
    prepared: PreparedAllocation,
    runtime: AgentRuntime,
    *,
    graph: Any | None = None,
    checkpointer: Any | None = None,
    state_out: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Execute the campaign LangGraph via `astream` and yield `(event_type, payload)` pairs."""
    started = SSERunStartedPayload(
        run_id=prepared.run_id,
        case_id=prepared.case_id,
        as_of=prepared.effective_as_of,
        budget_usd=prepared.effective_budget_usd,
        timestamp=prepared.started_at,
    )
    yield ("run_started", started.model_dump(mode="json"))

    compiled_graph = (
        graph
        if graph is not None
        else build_campaign_graph(runtime, checkpointer=checkpointer)
    )
    state_acc: dict[str, Any] = {
        "request": dict(prepared.effective_request),
        "thread_id": prepared.thread_id,
        "require_approval_above_usd": prepared.require_approval_above_usd,
    }
    initial_input = dict(state_acc)
    run_config = {"configurable": {"thread_id": prepared.thread_id}}

    async for event_type, payload in _consume_graph_stream(
        compiled_graph,
        initial_input,
        run_config=run_config,
        prepared=prepared,
        state_acc=state_acc,
        state_out=state_out,
    ):
        yield (event_type, payload)


async def prepare_resume_state(
    thread_id: str,
    runtime: AgentRuntime,
    *,
    checkpointer: Any | None = None,
    graph: Any | None = None,
) -> tuple[Any, PreparedAllocation, dict[str, Any]]:
    """Load an interrupted LangGraph checkpoint by thread_id or raise SessionExpiredError."""
    clean_thread_id = validate_thread_id(thread_id)
    compiled_graph = (
        graph
        if graph is not None
        else build_campaign_graph(runtime, checkpointer=checkpointer)
    )
    run_config = {"configurable": {"thread_id": clean_thread_id}}
    snapshot = await compiled_graph.aget_state(run_config)
    if snapshot is None or not getattr(snapshot, "values", None) or getattr(snapshot, "created_at", None) is None:
        raise SessionExpiredError()

    has_pending_interrupt = bool(getattr(snapshot, "next", ())) or any(
        getattr(task, "interrupts", None)
        for task in (getattr(snapshot, "tasks", None) or ())
    )
    if not has_pending_interrupt:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval session {clean_thread_id!r} has already finalized.",
        )

    values = dict(snapshot.values)
    req_data = dict(values.get("request") or {})
    case_id = str(req_data.get("case_id") or "")
    effective_as_of = str(req_data.get("as_of") or "")
    effective_budget_usd = float(req_data.get("budget_usd") or 0.0)
    threshold_raw = values.get("require_approval_above_usd")
    prepared = PreparedAllocation(
        run_id=f"run_{uuid4().hex[:12]}",
        thread_id=clean_thread_id,
        case_id=case_id,
        campaign_id=str(req_data.get("campaign_id") or ""),
        default_as_of=effective_as_of,
        effective_as_of=effective_as_of,
        as_of_overridden=False,
        default_budget_usd=effective_budget_usd,
        effective_budget_usd=effective_budget_usd,
        budget_overridden=False,
        require_approval_above_usd=(
            float(threshold_raw) if threshold_raw is not None else None
        ),
        effective_request=req_data,
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    return compiled_graph, prepared, values


async def stream_resume_events(
    compiled_graph: Any,
    prepared: PreparedAllocation,
    initial_snapshot_values: dict[str, Any],
    decision: ResumeAllocationRequest,
    *,
    state_out: dict[str, Any] | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Resume an interrupted LangGraph execution via Command(resume=...) and yield SSE events."""
    state_acc = dict(initial_snapshot_values)
    prev_tool_count = len(state_acc.get("tool_calls") or [])
    agent_attempt = len(state_acc.get("verification_history") or [])
    run_config = {"configurable": {"thread_id": prepared.thread_id}}
    resume_cmd = Command(
        resume={
            "approved": decision.approved,
            "feedback": decision.feedback,
        }
    )

    async for event_type, payload in _consume_graph_stream(
        compiled_graph,
        resume_cmd,
        run_config=run_config,
        prepared=prepared,
        state_acc=state_acc,
        agent_attempt=agent_attempt,
        prev_tool_count=prev_tool_count,
        state_out=state_out,
    ):
        yield (event_type, payload)


async def iter_sse_frames(
    prepared: PreparedAllocation,
    runtime: AgentRuntime,
    *,
    graph: Any | None = None,
    checkpointer: Any | None = None,
) -> AsyncIterator[str]:
    """Yield formatted `event: ...\\ndata: ...\\n\\n` SSE frames for StreamingResponse."""
    async for event_type, payload in stream_allocation_events(
        prepared,
        runtime,
        graph=graph,
        checkpointer=checkpointer,
    ):
        yield format_sse_event(event_type, payload)


async def iter_resume_sse_frames(
    compiled_graph: Any,
    prepared: PreparedAllocation,
    initial_snapshot_values: dict[str, Any],
    decision: ResumeAllocationRequest,
) -> AsyncIterator[str]:
    """Yield formatted SSE frames while resuming an interrupted LangGraph thread."""
    async for event_type, payload in stream_resume_events(
        compiled_graph,
        prepared,
        initial_snapshot_values,
        decision,
    ):
        yield format_sse_event(event_type, payload)


def _read_trace_saved_at(trace_path_str: str | None) -> str | None:
    if not trace_path_str:
        return None
    p = Path(trace_path_str)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        saved_at = data.get("saved_at")
        return str(saved_at) if saved_at is not None else None
    except (OSError, json.JSONDecodeError):
        return None


def _build_trace_summary(
    prepared: PreparedAllocation,
    state_out: Mapping[str, Any],
    completed_payload: Mapping[str, Any],
    saved_at: str | None,
) -> AllocateTraceSummary:
    tool_calls = list(state_out.get("tool_calls") or [])
    history_raw = list(state_out.get("verification_history") or [])
    history = [VerifierAuditModel.model_validate(item) for item in history_raw]
    verifier_raw = state_out.get("verifier_result") or {
        "case_id": prepared.case_id,
        "passed": False,
        "checks": {},
        "errors": ["Missing verifier_result"],
        "warnings": [],
    }
    verifier_model = VerifierAuditModel.model_validate(verifier_raw)
    trace_path_str = state_out.get("trace_path")
    return AllocateTraceSummary(
        run_id=prepared.run_id,
        case_id=prepared.case_id,
        campaign_id=prepared.campaign_id,
        default_as_of=prepared.default_as_of,
        effective_as_of=prepared.effective_as_of,
        as_of_overridden=prepared.as_of_overridden,
        default_budget_usd=prepared.default_budget_usd,
        effective_budget_usd=prepared.effective_budget_usd,
        budget_overridden=prepared.budget_overridden,
        retries_used=int(completed_payload.get("retries_used", 0)),
        tool_calls_count=len(tool_calls),
        tool_calls=tool_calls,
        verifier_result=verifier_model,
        verification_history=history,
        fallback_used=bool(completed_payload.get("fallback_used", False)),
        saved_at=saved_at,
        trace_file=Path(str(trace_path_str)).name if trace_path_str else None,
    )


async def run_allocation_sync(
    prepared: PreparedAllocation,
    runtime: AgentRuntime,
    *,
    graph: Any | None = None,
    checkpointer: Any | None = None,
) -> AllocateResponse:
    """Execute the LangGraph allocation pipeline and return the final AllocateResponse."""
    state_out: dict[str, Any] = {}
    completed_payload: dict[str, Any] | None = None
    approval_payload: dict[str, Any] | None = None
    error_payload: dict[str, Any] | None = None

    async for event_type, payload in stream_allocation_events(
        prepared,
        runtime,
        graph=graph,
        checkpointer=checkpointer,
        state_out=state_out,
    ):
        if event_type == "run_completed":
            completed_payload = payload
        elif event_type == "approval_required":
            approval_payload = payload
        elif event_type == "run_error":
            error_payload = payload

    if approval_payload is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Allocation paused for human approval (thread_id={approval_payload.get('thread_id')}). "
                "Use POST /api/v1/allocate/stream and POST /api/v1/allocate/{thread_id}/resume."
            ),
        )

    if error_payload is not None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"[{error_payload.get('error_code', 'run_error')}] {error_payload.get('message', 'Allocation failed')}",
        )

    if completed_payload is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Allocation stream terminated without completion for {prepared.case_id!r}.",
        )

    trace_path_str = state_out.get("trace_path")
    saved_at = await asyncio.to_thread(_read_trace_saved_at, trace_path_str)
    trace_summary = _build_trace_summary(prepared, state_out, completed_payload, saved_at)

    return AllocateResponse(
        run_id=prepared.run_id,
        case_id=prepared.case_id,
        plan=CampaignPlan.model_validate(completed_payload["plan"]),
        usage=AllocateUsageSummary.model_validate(completed_payload["usage"]),
        fallback_used=bool(completed_payload["fallback_used"]),
        trace_summary=trace_summary,
    )


async def run_resume_sync(
    compiled_graph: Any,
    prepared: PreparedAllocation,
    initial_snapshot_values: dict[str, Any],
    decision: ResumeAllocationRequest,
) -> ResumeAllocationResponse:
    """Resume an interrupted LangGraph thread synchronously and return JSON."""
    state_out: dict[str, Any] = {}
    completed_payload: dict[str, Any] | None = None
    approval_payload: dict[str, Any] | None = None
    error_payload: dict[str, Any] | None = None

    async for event_type, payload in stream_resume_events(
        compiled_graph,
        prepared,
        initial_snapshot_values,
        decision,
        state_out=state_out,
    ):
        if event_type == "run_completed":
            completed_payload = payload
        elif event_type == "approval_required":
            approval_payload = payload
        elif event_type == "run_error":
            error_payload = payload

    if error_payload is not None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"[{error_payload.get('error_code', 'run_error')}] {error_payload.get('message', 'Resume failed')}",
        )

    if approval_payload is not None:
        approval_model = SSEApprovalRequiredPayload.model_validate(approval_payload)
        return ResumeAllocationResponse(
            status="approval_required",
            thread_id=prepared.thread_id,
            run_id=prepared.run_id,
            case_id=prepared.case_id,
            plan=approval_model.plan,
            usage=approval_model.usage,
            fallback_used=approval_model.fallback_used,
            trace_summary=None,
            approval_required=approval_model,
        )

    if completed_payload is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Resume stream terminated without completion for {prepared.thread_id!r}.",
        )

    trace_path_str = state_out.get("trace_path")
    saved_at = await asyncio.to_thread(_read_trace_saved_at, trace_path_str)
    trace_summary = _build_trace_summary(prepared, state_out, completed_payload, saved_at)

    return ResumeAllocationResponse(
        status="completed",
        thread_id=prepared.thread_id,
        run_id=prepared.run_id,
        case_id=prepared.case_id,
        plan=CampaignPlan.model_validate(completed_payload["plan"]),
        usage=AllocateUsageSummary.model_validate(completed_payload["usage"]),
        fallback_used=bool(completed_payload["fallback_used"]),
        trace_summary=trace_summary,
        approval_required=None,
    )