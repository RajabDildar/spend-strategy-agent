"""Health and system status endpoint."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends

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
    ModelUsageBreakdown,
)
from backend.services.llm_provider import get_provider_config
from tools.db_tools import load_marketing_requests
from tools.media_inspector import get_configured_media_models
from tools.usage_tracker import UsageTracker, _estimate_cost_usd

router = APIRouter(prefix="/api/v1", tags=["health"])


def _infer_usage_provider(event: dict, model: str) -> str:
    extra = event.get("extra")
    if isinstance(extra, dict):
        provider = str(extra.get("provider", "")).strip().lower()
        if provider:
            return provider
    return "gemini" if "gemini" in model.lower() else "openai"


def _count_creative_cache_entries(cache_path: Path) -> tuple[bool, int]:
    if not cache_path.is_file():
        return False, 0
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return True, len(data) if isinstance(data, dict) else 0
    except (json.JSONDecodeError, OSError):
        return True, 0


def _read_usage_log_stats(
    usage_log_path: Path,
) -> tuple[int, int, int, int, int, int, float, list[ModelUsageBreakdown]]:
    if not usage_log_path.is_file():
        return 0, 0, 0, 0, 0, 0, 0.0, []
    events_count = 0
    cache_hits_count = 0
    total_input = 0
    total_output = 0
    total_cached = 0
    total_tokens = 0
    total_cost = 0.0
    by_model: dict[str, dict] = {}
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
                if ev.get("cache_hit"):
                    cache_hits_count += 1
                    continue
                model = str(ev.get("model") or "unknown")
                in_tok = int(ev.get("input_tokens", 0) or 0)
                out_tok = int(ev.get("output_tokens", 0) or 0)
                cached_tok = int(ev.get("cached_tokens", 0) or 0)
                tot_tok = int(ev.get("total_tokens", in_tok + out_tok) or 0)
                raw_cost = ev.get("estimated_cost_usd")
                cost = (
                    float(raw_cost)
                    if raw_cost is not None
                    else _estimate_cost_usd(model, in_tok, out_tok, cached_tok)
                )
                provider = _infer_usage_provider(ev, model)

                bucket = by_model.setdefault(
                    model,
                    {
                        "model": model,
                        "provider": provider,
                        "calls": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cached_tokens": 0,
                        "total_tokens": 0,
                        "estimated_cost_usd": 0.0,
                    },
                )
                bucket["calls"] += 1
                bucket["input_tokens"] += in_tok
                bucket["output_tokens"] += out_tok
                bucket["cached_tokens"] += cached_tok
                bucket["total_tokens"] += tot_tok
                bucket["estimated_cost_usd"] = round(
                    bucket["estimated_cost_usd"] + cost, 8
                )

                total_input += in_tok
                total_output += out_tok
                total_cached += cached_tok
                total_tokens += tot_tok
                total_cost += cost
    except OSError:
        return 0, 0, 0, 0, 0, 0, 0.0, []

    breakdown = [
        ModelUsageBreakdown(
            model=item["model"],
            provider=item["provider"],
            calls=item["calls"],
            input_tokens=item["input_tokens"],
            output_tokens=item["output_tokens"],
            cached_tokens=item["cached_tokens"],
            total_tokens=item["total_tokens"],
            estimated_cost_usd=round(item["estimated_cost_usd"], 6),
        )
        for item in sorted(by_model.values(), key=lambda x: (-x["total_tokens"], x["model"]))
    ]
    return (
        events_count,
        cache_hits_count,
        total_input,
        total_output,
        total_cached,
        total_tokens,
        round(total_cost, 6),
        breakdown,
    )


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
    (
        usage_events,
        usage_cache_hits_count,
        usage_input_tokens,
        usage_output_tokens,
        usage_cached_tokens,
        usage_tokens,
        usage_cost,
        usage_by_model,
    ) = _read_usage_log_stats(settings.usage_log_path)
    session_summary = usage_tracker.summarize()

    agent_cfg = get_provider_config("agent")
    eval_cfg = get_provider_config("eval")

    return HealthResponse(
        status="ok",
        version=api_version,
        timestamp=datetime.now(timezone.utc).isoformat(),
        models=ModelsInfo(
            agent_provider=agent_cfg.provider,
            agent_models=agent_cfg.models,
            media_models=get_configured_media_models(),
            eval_provider=eval_cfg.provider,
            eval_models=eval_cfg.models,
            gemini_api_key_configured=agent_cfg.gemini_api_key_configured,
            openai_api_key_configured=agent_cfg.openai_api_key_configured,
            openai_base_url=agent_cfg.openai_base_url,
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
            usage_input_tokens=usage_input_tokens,
            usage_output_tokens=usage_output_tokens,
            usage_cached_tokens=usage_cached_tokens,
            usage_cache_hits_count=usage_cache_hits_count,
            usage_by_model=usage_by_model,
        ),
    )


@router.get("/health", response_model=HealthResponse, summary="Service health and status")
async def get_health(
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
) -> HealthResponse:
    """Return service status, configured models, dataset availability, and cache statistics."""
    return await asyncio.to_thread(_collect_health_payload, settings, usage_tracker, "3.0.0")
