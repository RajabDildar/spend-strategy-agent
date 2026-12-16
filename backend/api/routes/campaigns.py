"""Read-only campaign, case listing, and time-travel case context endpoints."""

from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.api.deps import (
    AppSettings,
    ensure_dataset_ready_or_503,
    get_dataset_store,
    get_settings,
    load_requests_or_503,
)
from backend.api.models import (
    CampaignListResponse,
    CampaignSummary,
    CaseContextResponse,
    CaseListResponse,
    CaseSummary,
)
from tools.db_tools import DatasetStore, load_case_context

router = APIRouter(prefix="/api/v1", tags=["campaigns"])

_CAMPAIGN_NUM_RE = re.compile(r"(\d+)$")


def _natural_campaign_key(campaign_id: str) -> tuple[int, str]:
    m = _CAMPAIGN_NUM_RE.search(campaign_id)
    return (int(m.group(1)), campaign_id) if m else (10**9, campaign_id)


def _opt_float(val: str | None) -> float | None:
    if val is None or val == "":
        return None
    return float(val)


def _load_brief_index(settings: AppSettings, store: DatasetStore) -> dict[str, dict[str, Any]]:
    """Return an up-to-date campaign brief mapping reusing DatasetStore indexing."""
    fresh = DatasetStore(settings.dataset_dir)
    if fresh._brief_cache:
        return dict(fresh._brief_cache)
    return dict(store._brief_cache)


def _is_case_completed(traces_dir: Path, case_id: str) -> bool:
    trace_path = traces_dir / f"{case_id}.json"
    return trace_path.is_file() and trace_path.stat().st_size > 0


def _read_trace_summary(traces_dir: Path, case_id: str) -> tuple[bool | None, int | None, str | None]:
    trace_path = traces_dir / f"{case_id}.json"
    if not trace_path.is_file():
        return None, None, None
    try:
        data = json.loads(trace_path.read_text(encoding="utf-8"))
        verdict = data.get("verifier_result")
        passed = verdict.get("passed") if isinstance(verdict, dict) else None
        retries = data.get("retries_used")
        saved_at = data.get("saved_at")
        return (
            bool(passed) if passed is not None else None,
            int(retries) if retries is not None else None,
            str(saved_at) if saved_at is not None else None,
        )
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        return None, None, None


def _list_campaigns_sync(settings: AppSettings, store: DatasetStore) -> CampaignListResponse:
    rows = load_requests_or_503(settings.dataset_dir)
    briefs = _load_brief_index(settings, store)

    grouped_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped_rows[row["campaign_id"]].append(row)

    all_cids = sorted(set(grouped_rows.keys()) | set(briefs.keys()), key=_natural_campaign_key)
    items: list[CampaignSummary] = []
    for cid in all_cids:
        c_rows = grouped_rows.get(cid, [])
        brief = briefs.get(cid)
        completed = sum(1 for r in c_rows if _is_case_completed(settings.traces_dir, r["case_id"]))
        objectives = sorted({r["objective"] for r in c_rows if r.get("objective")})
        items.append(
            CampaignSummary(
                campaign_id=cid,
                title=brief["title"] if brief else None,
                brief_file=brief["brief_file"] if brief else None,
                total_cases=len(c_rows),
                completed_cases=completed,
                unrun_cases=len(c_rows) - completed,
                objectives=objectives,
                case_ids=[r["case_id"] for r in c_rows],
            )
        )
    return CampaignListResponse(total=len(items), items=items)


def _list_cases_sync(
    settings: AppSettings,
    store: DatasetStore,
    campaign_id: str | None,
    case_status: Literal["unrun", "completed"] | None,
    search: str | None,
    limit: int,
    offset: int,
) -> CaseListResponse:
    rows = load_requests_or_503(settings.dataset_dir)
    briefs = _load_brief_index(settings, store)

    search_low = search.strip().lower() if search and search.strip() else None

    filtered: list[tuple[dict[str, str], Literal["unrun", "completed"]]] = []
    completed_count = 0
    unrun_count = 0

    for row in rows:
        if campaign_id is not None and row["campaign_id"] != campaign_id:
            continue
        if search_low is not None:
            if (
                search_low not in row["case_id"].lower()
                and search_low not in row["question"].lower()
            ):
                continue
        row_status: Literal["unrun", "completed"] = (
            "completed" if _is_case_completed(settings.traces_dir, row["case_id"]) else "unrun"
        )
        if case_status is not None and row_status != case_status:
            continue
        if row_status == "completed":
            completed_count += 1
        else:
            unrun_count += 1
        filtered.append((row, row_status))

    page_slice = filtered[offset : offset + limit]
    items: list[CaseSummary] = []
    for row, row_status in page_slice:
        cid = row["case_id"]
        brief = briefs.get(row["campaign_id"])
        verifier_passed: bool | None = None
        retries_used: int | None = None
        saved_at: str | None = None
        if row_status == "completed":
            verifier_passed, retries_used, saved_at = _read_trace_summary(settings.traces_dir, cid)

        items.append(
            CaseSummary(
                case_id=cid,
                campaign_id=row["campaign_id"],
                campaign_title=brief["title"] if brief else None,
                question=row["question"],
                as_of=row["as_of"],
                decision_deadline=row["decision_deadline"],
                budget_usd=float(row["budget_usd"]),
                objective=row["objective"],
                success_event=row["success_event"],
                outcome_value_usd=_opt_float(row.get("outcome_value_usd")),
                incentive_cost_usd=_opt_float(row.get("incentive_cost_usd")),
                secondary_metric=row["secondary_metric"],
                secondary_operator=row["secondary_operator"],
                secondary_limit_pct=float(row["secondary_limit_pct"]),
                status=row_status,
                verifier_passed=verifier_passed,
                retries_used=retries_used,
                saved_at=saved_at,
            )
        )

    return CaseListResponse(
        total=len(filtered),
        limit=limit,
        offset=offset,
        completed_count=completed_count,
        unrun_count=unrun_count,
        items=items,
    )


def _load_case_context_sync(
    settings: AppSettings,
    case_id: str,
    as_of_override: date | None,
) -> CaseContextResponse:
    ensure_dataset_ready_or_503(settings.dataset_dir)
    rows = load_requests_or_503(settings.dataset_dir)
    target = next((r for r in rows if r["case_id"] == case_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case {case_id!r} not found in marketing_requests.csv.",
        )

    default_as_of = str(target["as_of"])
    effective_row = dict(target)
    if as_of_override is not None:
        effective_row["as_of"] = as_of_override.isoformat()

    try:
        ctx = load_case_context(effective_row, dataset_dir=settings.dataset_dir)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    effective_as_of = str(effective_row["as_of"])
    return CaseContextResponse(
        default_as_of=default_as_of,
        effective_as_of=effective_as_of,
        as_of_overridden=(as_of_override is not None and effective_as_of != default_as_of),
        **ctx,
    )


@router.get("/campaigns", response_model=CampaignListResponse, summary="List campaigns")
async def list_campaigns(
    settings: AppSettings = Depends(get_settings),
    store: DatasetStore = Depends(get_dataset_store),
) -> CampaignListResponse:
    """List campaigns with brief titles and completed/unrun case counts."""
    return await asyncio.to_thread(_list_campaigns_sync, settings, store)


@router.get("/cases", response_model=CaseListResponse, summary="List marketing cases")
async def list_cases(
    campaign_id: str | None = Query(default=None, description="Filter by campaign_id"),
    case_status: Literal["unrun", "completed"] | None = Query(
        default=None,
        alias="status",
        description="Filter by run status ('unrun' or 'completed')",
    ),
    search: str | None = Query(
        default=None,
        description="Case-insensitive substring search in case_id or question",
    ),
    limit: int = Query(default=50, ge=1, le=500, description="Maximum cases per page"),
    offset: int = Query(default=0, ge=0, description="Zero-based pagination offset"),
    settings: AppSettings = Depends(get_settings),
    store: DatasetStore = Depends(get_dataset_store),
) -> CaseListResponse:
    """List cases from marketing_requests.csv with pagination, filters, and trace status."""
    return await asyncio.to_thread(
        _list_cases_sync,
        settings,
        store,
        campaign_id,
        case_status,
        search,
        limit,
        offset,
    )


@router.get(
    "/cases/{case_id}/context",
    response_model=CaseContextResponse,
    summary="Load cutoff-enforced case context (with optional as_of override)",
)
async def get_case_context(
    case_id: str,
    as_of: date | None = Query(
        default=None,
        description="Optional override cutoff date (YYYY-MM-DD) for time-travel inspection",
    ),
    settings: AppSettings = Depends(get_settings),
) -> CaseContextResponse:
    """Build and return the read-only CaseContext for case_id at the given or default as_of date."""
    return await asyncio.to_thread(_load_case_context_sync, settings, case_id, as_of)
