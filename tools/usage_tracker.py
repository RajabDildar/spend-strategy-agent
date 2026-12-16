"""Shared token usage and cost tracking across media inspection, agent, and evaluator."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Default pricing per 1M tokens (USD) — configurable or extensible per model.
DEFAULT_MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40, "cached_input": 0.01},
    "gemini-2.5-flash": {"input": 0.30, "output": 2.50, "cached_input": 0.03},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00, "cached_input": 0.125},
    "gemini-2.0-flash": {"input": 0.10, "output": 0.40, "cached_input": 0.025},
    "gemini-3.1-flash-lite": {"input": 0.10, "output": 0.40, "cached_input": 0.01},
    "gemini-3-flash-preview": {"input": 0.50, "output": 3.00, "cached_input": 0.05},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60, "cached_input": 0.075},
    "gpt-4o": {"input": 2.50, "output": 10.00, "cached_input": 1.25},
    "gpt-4.1-nano": {"input": 0.10, "output": 0.40, "cached_input": 0.025},
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60, "cached_input": 0.10},
    "gpt-4.1": {"input": 2.00, "output": 8.00, "cached_input": 0.50},
}

_DEFAULT_USAGE_LOG_PATH = (
    Path(__file__).resolve().parent.parent / "cache" / "usage_log.jsonl"
)


def _estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    base_model = model.removeprefix("models/")
    if "/" in base_model:
        base_model = base_model.rsplit("/", 1)[-1]
    pricing = DEFAULT_MODEL_PRICING_PER_1M.get(base_model)
    if pricing is None:
        for key in sorted(DEFAULT_MODEL_PRICING_PER_1M, key=len, reverse=True):
            if base_model.startswith(key):
                pricing = DEFAULT_MODEL_PRICING_PER_1M[key]
                break
    if pricing is None:
        return 0.0
    non_cached_input = max(0, input_tokens - cached_tokens)
    cost = (
        (non_cached_input / 1_000_000.0) * pricing["input"]
        + (cached_tokens / 1_000_000.0) * pricing.get("cached_input", pricing["input"])
        + (output_tokens / 1_000_000.0) * pricing["output"]
    )
    return round(cost, 8)


class UsageTracker:
    """Thread-safe token and cost tracker with optional JSONL persistence."""

    def __init__(self, log_path: str | Path | None = _DEFAULT_USAGE_LOG_PATH) -> None:
        self._lock = threading.Lock()
        self.log_path = Path(log_path) if log_path is not None else None
        self.events: list[dict[str, Any]] = []
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        *,
        component: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cached_tokens: int = 0,
        thoughts_tokens: int = 0,
        total_tokens: int | None = None,
        case_id: str | None = None,
        ad_id: str | None = None,
        cache_hit: bool = False,
        latency_ms: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a single model invocation (or cache hit) with token usage."""
        computed_total = (
            total_tokens
            if total_tokens is not None
            else (input_tokens + output_tokens + thoughts_tokens)
        )
        cost_usd = (
            0.0
            if cache_hit
            else _estimate_cost_usd(
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
            )
        )
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "component": component,
            "model": model,
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "cached_tokens": int(cached_tokens),
            "thoughts_tokens": int(thoughts_tokens),
            "total_tokens": int(computed_total),
            "estimated_cost_usd": cost_usd,
            "case_id": case_id,
            "ad_id": ad_id,
            "cache_hit": cache_hit,
            "latency_ms": round(latency_ms, 2) if latency_ms is not None else None,
        }
        if extra:
            event["extra"] = extra

        with self._lock:
            self.events.append(event)
            if self.log_path is not None:
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def record_genai_response(
        self,
        *,
        component: str,
        model: str,
        response: Any,
        case_id: str | None = None,
        ad_id: str | None = None,
        latency_ms: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Extract usage_metadata from a google-genai response and record it."""
        usage = getattr(response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        cached_tokens = int(getattr(usage, "cached_content_token_count", 0) or 0)
        thoughts_tokens = int(getattr(usage, "thoughts_token_count", 0) or 0)
        total_tokens = getattr(usage, "total_token_count", None)
        if total_tokens is not None:
            total_tokens = int(total_tokens)
        return self.record(
            component=component,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            thoughts_tokens=thoughts_tokens,
            total_tokens=total_tokens,
            case_id=case_id,
            ad_id=ad_id,
            cache_hit=False,
            latency_ms=latency_ms,
            extra=extra,
        )

    def summarize(self, num_requests: int = 1) -> dict[str, Any]:
        """Return per-model and overall token/cost totals."""
        with self._lock:
            events_copy = list(self.events)

        by_model: dict[str, dict[str, Any]] = {}
        total_calls = 0
        total_input = 0
        total_output = 0
        total_tokens = 0
        total_cost = 0.0

        for ev in events_copy:
            if ev.get("cache_hit"):
                continue
            m = ev["model"]
            bucket = by_model.setdefault(
                m,
                {
                    "model": m,
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "thoughts_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                },
            )
            bucket["calls"] += 1
            bucket["input_tokens"] += ev["input_tokens"]
            bucket["output_tokens"] += ev["output_tokens"]
            bucket["cached_tokens"] += ev["cached_tokens"]
            bucket["thoughts_tokens"] += ev["thoughts_tokens"]
            bucket["total_tokens"] += ev["total_tokens"]
            bucket["estimated_cost_usd"] = round(
                bucket["estimated_cost_usd"] + ev["estimated_cost_usd"], 8
            )

            total_calls += 1
            total_input += ev["input_tokens"]
            total_output += ev["output_tokens"]
            total_tokens += ev["total_tokens"]
            total_cost += ev["estimated_cost_usd"]

        denom = max(1, num_requests)
        return {
            "num_requests": num_requests,
            "total_model_calls": total_calls,
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "total_tokens": total_tokens,
            "avg_tokens_per_request": round(total_tokens / denom, 2),
            "estimated_total_cost_usd": round(total_cost, 6),
            "estimated_cost_per_request_usd": round(total_cost / denom, 6),
            "by_model": list(by_model.values()),
        }

    def clear_memory(self) -> None:
        with self._lock:
            self.events.clear()
            if self.log_path is not None and self.log_path.exists():
                os.replace(self.log_path, self.log_path)
