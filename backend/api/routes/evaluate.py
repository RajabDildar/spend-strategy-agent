"""Trace retrieval (and upcoming evaluation) endpoints."""

from __future__ import annotations

import asyncio
import json
import re

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.deps import AppSettings, get_settings
from backend.api.models import TraceResponse

router = APIRouter(prefix="/api/v1", tags=["traces"])

_SAFE_CASE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _load_trace_sync(settings: AppSettings, case_id: str) -> TraceResponse:
    if (
        not _SAFE_CASE_ID_RE.fullmatch(case_id)
        or ".." in case_id
        or case_id.startswith(".")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid case_id format: {case_id!r}",
        )

    traces_root = settings.traces_dir.resolve()
    trace_path = (traces_root / f"{case_id}.json").resolve()
    if not trace_path.is_relative_to(traces_root):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid trace path for case_id: {case_id!r}",
        )

    if not trace_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace not found for case_id={case_id!r}.",
        )

    try:
        payload = json.loads(trace_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read trace JSON for {case_id!r}: {exc}",
        ) from exc

    return TraceResponse.model_validate(payload)


@router.get(
    "/traces/{case_id}",
    response_model=TraceResponse,
    summary="Get persisted case trace",
)
async def get_case_trace(
    case_id: str,
    settings: AppSettings = Depends(get_settings),
) -> TraceResponse:
    """Return the persisted JSON execution trace, verifier audit, and token usage for case_id."""
    return await asyncio.to_thread(_load_trace_sync, settings, case_id)
