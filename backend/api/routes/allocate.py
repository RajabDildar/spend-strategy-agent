"""Synchronous and SSE-streaming LangGraph allocation endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from agent.graph import AgentRuntime
from backend.api.deps import (
    AgentRuntimeFactory,
    AppSettings,
    get_runtime_factory,
    get_settings,
    get_usage_tracker,
)
from backend.api.models import AllocateRequest, AllocateResponse
from backend.services.stream_runner import (
    SSE_RESPONSE_HEADERS,
    PreparedAllocation,
    iter_sse_frames,
    prepare_allocation_input,
    run_allocation_sync,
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
)
async def allocate_sync(
    req: AllocateRequest,
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    runtime_factory: AgentRuntimeFactory = Depends(get_runtime_factory),
) -> AllocateResponse:
    """Execute the LangGraph spend strategy pipeline and return CampaignPlan + trace summary."""
    prepared, runtime = await _prepare_allocation_and_runtime(
        req, settings, usage_tracker, runtime_factory
    )
    return await run_allocation_sync(prepared, runtime)


@router.post(
    "/allocate/stream",
    summary="Stream live LangGraph campaign allocation via Server-Sent Events (SSE)",
    responses={
        200: {
            "description": "Server-Sent Events stream of live LangGraph execution events",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                }
            },
        }
    },
)
async def allocate_stream(
    req: AllocateRequest,
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    runtime_factory: AgentRuntimeFactory = Depends(get_runtime_factory),
) -> StreamingResponse:
    """Stream live LangGraph node updates, tool calls, and verifier retries over SSE."""
    prepared, runtime = await _prepare_allocation_and_runtime(
        req, settings, usage_tracker, runtime_factory
    )
    return StreamingResponse(
        iter_sse_frames(prepared, runtime),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )