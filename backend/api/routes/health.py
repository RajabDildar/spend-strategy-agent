"""Health and system status endpoint."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends

from agent.graph import get_configured_agent_models
from backend.api.deps import (
    AppSettings,
    check_dataset_availability,
    get_settings,
    get_usage_tracker,
)
from backend.api.models import (
    CacheStatsInfo,
    DatasetHealthInfo,
    HealthResponse,
    ModelsInfo,
)
from tools.db_tools import load_marketing_requests
from tools.media_inspector import get_configured_media_models
from tools.usage_tracker import UsageTracker

router = APIRouter(prefix="/api/v1", tags=["health"])

_DEFAULT_EVAL_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
)


def _get_configured_eval_models() -> list[str]:
    raw = os.environ.get("GEMINI_EVAL_MODELS", "").strip()
    if not raw:
        return list(_DEFAULT_EVAL_MODELS)
    models = [m.strip() for m in raw.split(",") if m.strip()]
    return models or list(_DEFAULT_EVAL_MODELS)


def _count_creative_cache_entries(cache_path: Path) -> tuple[bool, int]:
    if not cache_path.is_file():
        return False, 0
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return True, len(data) if isinstance(data, dict) else 0
    except (json.JSONDecodeError, OSError):
        return True, 0


def _read_usage_log_stats(usage_log_path: Path) -> tuple[int, int, float]:
    if not usage_log_path.is_file():
        return 0, 0, 0.0
    events_count = 0
    total_tokens = 0
    total_cost = 0.0
    try:
        with usage_log_path.open("r", encoding="utf-8") as f:
            for line in f:
                raw = line.strip()
                if not raw:
                    continue
                events_count += 1
                try:
                    ev = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not ev.get("cache_hit"):
                    total_tokens += int(ev.get("total_tokens", 0) or 0)
                    total_cost += float(ev.get("estimated_cost_usd", 0.0) or 0.0)
    except OSError:
        return 0, 0, 0.0
    return events_count, total_tokens, round(total_cost, 6)


def _collect_health_payload(
    settings: AppSettings,
    usage_tracker: UsageTracker,
    api_version: str,
) -> HealthResponse:
    available, present_dbs, missing_files = check_dataset_availability(settings.dataset_dir)

    requests_count = 0
    csv_path = settings.dataset_dir / "marketing_requests.csv"
    if csv_path.is_file():
        try:
            requests_count = len(load_marketing_requests(csv_path))
        except OSError:
            requests_count = 0

    briefs_dir = settings.dataset_dir / "campaign_briefs"
    briefs_count = len(list(briefs_dir.glob("*.md"))) if briefs_dir.is_dir() else 0

    cache_exists, cache_entries = _count_creative_cache_entries(settings.cache_path)
    traces_count = (
        len(list(settings.traces_dir.glob("*.json")))
        if settings.traces_dir.is_dir()
        else 0
    )
    usage_events, usage_tokens, usage_cost = _read_usage_log_stats(settings.usage_log_path)
    session_summary = usage_tracker.summarize()

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    key_configured = bool(api_key) and api_key != "your_gemini_api_key_here"

    return HealthResponse(
        status="ok",
        version=api_version,
        timestamp=datetime.now(timezone.utc).isoformat(),
        models=ModelsInfo(
            agent_models=get_configured_agent_models(),
            media_models=get_configured_media_models(),
            eval_models=_get_configured_eval_models(),
            gemini_api_key_configured=key_configured,
        ),
        dataset=DatasetHealthInfo(
            available=available,
            dataset_dir=str(settings.dataset_dir),
            requests_count=requests_count,
            campaign_briefs_count=briefs_count,
            sqlite_dbs_present=present_dbs,
            missing_files=missing_files,
        ),
        cache=CacheStatsInfo(
            creative_cache_exists=cache_exists,
            creative_cache_entries=cache_entries,
            completed_traces_count=traces_count,
            usage_events_count=usage_events,
            usage_total_tokens=usage_tokens,
            usage_estimated_cost_usd=usage_cost,
            session_model_calls=int(session_summary.get("total_model_calls", 0)),
        ),
    )


@router.get("/health", response_model=HealthResponse, summary="Service health and status")
async def get_health(
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
) -> HealthResponse:
    """Return service status, configured models, dataset availability, and cache statistics."""
    return await asyncio.to_thread(_collect_health_payload, settings, usage_tracker, "2.0.0")
