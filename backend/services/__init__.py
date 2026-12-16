"""Backend service modules."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .llm_provider import (
        GeminiProvider,
        OpenAICompatibleProvider,
        OpenAIProviderError,
        ProviderConfig,
        ProviderName,
        RateLimiter,
        StructuredGenerationResult,
        StructuredLLMClient,
        create_agent_llm_client,
        create_eval_llm_client,
        create_structured_llm_client,
        get_configured_agent_models,
        get_configured_agent_provider,
        get_configured_eval_models,
        get_configured_eval_provider,
        get_provider_config,
        to_openai_strict_json_schema,
    )
    from .stream_runner import (
        SSE_RESPONSE_HEADERS,
        PreparedAllocation,
        format_sse_event,
        iter_sse_frames,
        prepare_allocation_input,
        run_allocation_sync,
        stream_allocation_events,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "PreparedAllocation": (".stream_runner", "PreparedAllocation"),
    "SSE_RESPONSE_HEADERS": (".stream_runner", "SSE_RESPONSE_HEADERS"),
    "format_sse_event": (".stream_runner", "format_sse_event"),
    "iter_sse_frames": (".stream_runner", "iter_sse_frames"),
    "prepare_allocation_input": (".stream_runner", "prepare_allocation_input"),
    "run_allocation_sync": (".stream_runner", "run_allocation_sync"),
    "stream_allocation_events": (".stream_runner", "stream_allocation_events"),
    "GeminiProvider": (".llm_provider", "GeminiProvider"),
    "OpenAICompatibleProvider": (".llm_provider", "OpenAICompatibleProvider"),
    "OpenAIProviderError": (".llm_provider", "OpenAIProviderError"),
    "ProviderConfig": (".llm_provider", "ProviderConfig"),
    "ProviderName": (".llm_provider", "ProviderName"),
    "RateLimiter": (".llm_provider", "RateLimiter"),
    "StructuredGenerationResult": (".llm_provider", "StructuredGenerationResult"),
    "StructuredLLMClient": (".llm_provider", "StructuredLLMClient"),
    "create_agent_llm_client": (".llm_provider", "create_agent_llm_client"),
    "create_eval_llm_client": (".llm_provider", "create_eval_llm_client"),
    "create_structured_llm_client": (".llm_provider", "create_structured_llm_client"),
    "get_configured_agent_models": (".llm_provider", "get_configured_agent_models"),
    "get_configured_agent_provider": (".llm_provider", "get_configured_agent_provider"),
    "get_configured_eval_models": (".llm_provider", "get_configured_eval_models"),
    "get_configured_eval_provider": (".llm_provider", "get_configured_eval_provider"),
    "get_provider_config": (".llm_provider", "get_provider_config"),
    "to_openai_strict_json_schema": (".llm_provider", "to_openai_strict_json_schema"),
}

__all__ = list(_LAZY_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    mod = importlib.import_module(module_name, package=__name__)
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value
