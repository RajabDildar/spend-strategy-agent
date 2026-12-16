"""Synchronous and SSE-streaming LangGraph allocation endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse, StreamingResponse

from agent.graph import AgentRuntime
from backend.api.deps import (
    AgentRuntimeFactory,
    AppSettings,
    get_checkpointer,
    get_runtime_factory,
    get_settings,
    get_usage_tracker,
)
from backend.api.models import (
    AllocateRequest,
    AllocateResponse,
    RateLimitErrorResponse,
    ResumeAllocationRequest,
    ResumeAllocationResponse,
    SessionExpiredErrorResponse,
)
from backend.api.rate_limit import enforce_allocate_rate_limit
from backend.services.checkpoint_store import AsyncCompatibleSqliteSaver
from backend.services.stream_runner import (
    SSE_RESPONSE_HEADERS,
    PreparedAllocation,
    SessionExpiredError,
    iter_resume_sse_frames,
    iter_sse_frames,
    prepare_allocation_input,
    prepare_resume_state,
    run_allocation_sync,
    run_resume_sync,
)
from tools.usage_tracker import UsageTracker

router = APIRouter(prefix="/api/v1", tags=["allocate"])


async def _prepare_allocation_and_runtime(
    req: AllocateRequest,
    settings: AppSettings,
    usage_tracker: UsageTracker,
    runtime_factory: AgentRuntimeFactory,
) -> tuple[PreparedAllocation, AgentRuntime]:
    prepared = await asyncio.to_thread(prepare_allocation_input, settings, req)
    runtime = await asyncio.to_thread(
        runtime_factory,
        settings,
        usage_tracker,
        req.max_verify_retries,
    )
    return prepared, runtime


@router.post(
    "/allocate",
    response_model=AllocateResponse,
    summary="Run LangGraph campaign allocation synchronously",
    dependencies=[Depends(enforce_allocate_rate_limit)],
    responses={
        429: {
            "description": "Public-demo per-IP allocation quota exceeded",
            "model": RateLimitErrorResponse,
        }
    },
)
async def allocate_sync(
    req: AllocateRequest,
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    runtime_factory: AgentRuntimeFactory = Depends(get_runtime_factory),
    checkpointer: AsyncCompatibleSqliteSaver = Depends(get_checkpointer),
) -> AllocateResponse:
    """Execute the LangGraph spend strategy pipeline and return CampaignPlan + trace summary."""
    prepared, runtime = await _prepare_allocation_and_runtime(
        req, settings, usage_tracker, runtime_factory
    )
    return await run_allocation_sync(prepared, runtime, checkpointer=checkpointer)


@router.post(
    "/allocate/stream",
    summary="Stream live LangGraph campaign allocation via Server-Sent Events (SSE)",
    dependencies=[Depends(enforce_allocate_rate_limit)],
    responses={
        200: {
            "description": "Server-Sent Events stream of live LangGraph execution events",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                }
            },
        },
        429: {
            "description": "Public-demo per-IP allocation quota exceeded",
            "model": RateLimitErrorResponse,
        },
    },
)
async def allocate_stream(
    req: AllocateRequest,
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    runtime_factory: AgentRuntimeFactory = Depends(get_runtime_factory),
    checkpointer: AsyncCompatibleSqliteSaver = Depends(get_checkpointer),
) -> StreamingResponse:
    """Stream live LangGraph node updates, tool calls, and verifier retries over SSE."""
    prepared, runtime = await _prepare_allocation_and_runtime(
        req, settings, usage_tracker, runtime_factory
    )
    return StreamingResponse(
        iter_sse_frames(prepared, runtime, checkpointer=checkpointer),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post(
    "/allocate/{thread_id}/resume",
    response_model=None,
    summary="Resume an interrupted HITL LangGraph allocation session",
    responses={
        200: {
            "description": "Resumed SSE stream or JSON allocation response",
            "model": ResumeAllocationResponse,
            "content": {
                "text/event-stream": {"schema": {"type": "string"}},
            },
        },
        404: {
            "description": "Checkpoint session missing or expired (e.g. ephemeral disk reset)",
            "model": SessionExpiredErrorResponse,
        },
    },
)
async def allocate_resume(
    thread_id: str,
    req: ResumeAllocationRequest,
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    runtime_factory: AgentRuntimeFactory = Depends(get_runtime_factory),
    checkpointer: AsyncCompatibleSqliteSaver = Depends(get_checkpointer),
) -> StreamingResponse | ResumeAllocationResponse | JSONResponse:
    """Resume a paused HITL approval thread from traces/checkpoints.sqlite."""
    runtime = await asyncio.to_thread(
        runtime_factory,
        settings,
        usage_tracker,
        None,
    )
    try:
        compiled_graph, prepared, snapshot_values = await prepare_resume_state(
            thread_id,
            runtime,
            checkpointer=checkpointer,
        )
    except SessionExpiredError as exc:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error_code": exc.error_code,
                "detail": exc.detail,
            },
        )

    if req.stream:
        return StreamingResponse(
            iter_resume_sse_frames(compiled_graph, prepared, snapshot_values, req),
            media_type="text/event-stream",
            headers=SSE_RESPONSE_HEADERS,
        )

    return await run_resume_sync(compiled_graph, prepared, snapshot_values, req)