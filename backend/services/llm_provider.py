"""Cross-provider structured LLM client abstraction (Gemini + OpenAI-compatible)."""

from __future__ import annotations

import copy
import json
import os
import random
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, Literal, Protocol, TypeVar, runtime_checkable
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from tools.usage_tracker import UsageTracker, _estimate_cost_usd

ProviderName = Literal["gemini", "openai"]
T = TypeVar("T", bound=BaseModel)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_AGENT_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
)
DEFAULT_EVAL_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
)
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

_PLACEHOLDER_API_KEYS = frozenset(
    {
        "your_gemini_api_key_here",
        "your_openai_compatible_api_key_here",
    }
)
_LOCAL_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})


def _load_env() -> None:
    env_file = _REPO_ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def _parse_model_list(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    return [m.strip() for m in raw.split(",") if m.strip()]


def normalize_provider_name(
    raw: str | None,
    *,
    default: ProviderName = "gemini",
) -> ProviderName:
    """Normalize provider identifiers into canonical 'gemini' or 'openai'."""
    if raw is None or not raw.strip():
        return default
    cleaned = raw.strip().lower()
    if cleaned in ("gemini", "google", "google-genai", "google_genai"):
        return "gemini"
    if cleaned in ("openai", "openai-compatible", "openai_compatible"):
        return "openai"
    raise ValueError(
        f"Unsupported LLM provider {raw!r}. Expected 'gemini' or 'openai'."
    )


def get_configured_agent_provider() -> ProviderName:
    _load_env()
    return normalize_provider_name(os.environ.get("AGENT_PROVIDER"), default="gemini")


def get_configured_eval_provider() -> ProviderName:
    _load_env()
    return normalize_provider_name(os.environ.get("EVAL_PROVIDER"), default="gemini")


def get_configured_agent_models(provider: ProviderName | None = None) -> list[str]:
    _load_env()
    resolved_provider = provider or get_configured_agent_provider()
    explicit = _parse_model_list(os.environ.get("AGENT_MODEL"))
    if explicit:
        return explicit
    if resolved_provider == "openai":
        openai_models = _parse_model_list(os.environ.get("OPENAI_MODEL"))
        return openai_models or [DEFAULT_OPENAI_MODEL]
    gemini_models = _parse_model_list(os.environ.get("GEMINI_AGENT_MODELS"))
    return gemini_models or list(DEFAULT_AGENT_MODELS)


def get_configured_eval_models(provider: ProviderName | None = None) -> list[str]:
    _load_env()
    resolved_provider = provider or get_configured_eval_provider()
    explicit = _parse_model_list(os.environ.get("EVAL_MODEL"))
    if explicit:
        return explicit
    if resolved_provider == "openai":
        openai_models = _parse_model_list(os.environ.get("OPENAI_MODEL"))
        return openai_models or [DEFAULT_OPENAI_MODEL]
    gemini_models = _parse_model_list(os.environ.get("GEMINI_EVAL_MODELS"))
    return gemini_models or list(DEFAULT_EVAL_MODELS)


def get_openai_base_url(base_url: str | None = None) -> str:
    _load_env()
    raw = (base_url if base_url is not None else os.environ.get("OPENAI_BASE_URL", "")).strip()
    return raw.rstrip("/") if raw else DEFAULT_OPENAI_BASE_URL


def _resolve_clean_api_key(explicit: str | None, env_var: str) -> str | None:
    _load_env()
    raw = explicit if explicit is not None else os.environ.get(env_var, "")
    cleaned = raw.strip()
    if not cleaned or cleaned in _PLACEHOLDER_API_KEYS:
        return None
    return cleaned


def is_gemini_api_key_configured(api_key: str | None = None) -> bool:
    return _resolve_clean_api_key(api_key, "GEMINI_API_KEY") is not None


def is_openai_api_key_configured(api_key: str | None = None) -> bool:
    return _resolve_clean_api_key(api_key, "OPENAI_API_KEY") is not None


def _get_default_rpm() -> float:
    _load_env()
    raw = os.environ.get("GEMINI_RPM_LIMIT", "30").strip()
    try:
        return float(raw) if raw else 30.0
    except ValueError:
        return 30.0


@dataclass(frozen=True)
class ProviderConfig:
    """Resolved provider/model configuration for agent or evaluator role."""

    role: Literal["agent", "eval"]
    provider: ProviderName
    models: list[str]
    openai_base_url: str
    gemini_api_key_configured: bool
    openai_api_key_configured: bool


def get_provider_config(role: Literal["agent", "eval"]) -> ProviderConfig:
    provider = (
        get_configured_agent_provider()
        if role == "agent"
        else get_configured_eval_provider()
    )
    models = (
        get_configured_agent_models(provider)
        if role == "agent"
        else get_configured_eval_models(provider)
    )
    return ProviderConfig(
        role=role,
        provider=provider,
        models=models,
        openai_base_url=get_openai_base_url(),
        gemini_api_key_configured=is_gemini_api_key_configured(),
        openai_api_key_configured=is_openai_api_key_configured(),
    )


class RateLimiter:
    """Thread-safe RPM pacer for outbound LLM API calls."""

    def __init__(self, rpm: float = 15.0) -> None:
        self.rpm = float(rpm)
        self._min_interval = (60.0 / self.rpm) if self.rpm > 0 else 0.0
        self._lock = threading.Lock()
        self._last_call = 0.0

    def wait(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_call
            if elapsed < self._min_interval:
                time.sleep(self._min_interval - elapsed)
            self._last_call = time.monotonic()


class OpenAIProviderError(RuntimeError):
    """Structured HTTP error raised by OpenAICompatibleProvider."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        retry_after: float | None = None,
        response_body: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.response_body = response_body


def is_retryable_api_error(exc: Exception) -> bool:
    """Return True if exc is a transient rate-limit, timeout, or 5xx error."""
    if isinstance(exc, OpenAIProviderError):
        if exc.status_code in (429, 500, 502, 503, 504):
            return True
        upper = str(exc).upper()
        return any(tok in upper for tok in ("RATE_LIMIT", "OVERLOADED", "TIMEOUT"))
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError)):
        return True
    if isinstance(exc, errors.APIError):
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        msg = str(exc).upper()
        if code in (429, 500, 502, 503, 504):
            return True
        return any(
            tok in status or tok in msg
            for tok in ("RESOURCE_EXHAUSTED", "429", "UNAVAILABLE", "OVERLOADED")
        )
    msg = str(exc).upper()
    return any(tok in msg for tok in ("429", "RESOURCE_EXHAUSTED", "TIMED OUT", "TIMEOUT"))


def is_model_unavailable_error(exc: Exception) -> bool:
    """Return True if exc indicates the target model is invalid or unavailable."""
    if isinstance(exc, OpenAIProviderError):
        if exc.status_code == 404:
            return True
        if exc.status_code == 400:
            upper = f"{exc} {exc.response_body}".upper()
            if "MODEL" in upper and any(
                tok in upper
                for tok in (
                    "NOT FOUND",
                    "NOT_FOUND",
                    "DOES NOT EXIST",
                    "UNKNOWN",
                    "UNAVAILABLE",
                    "NOT A VALID",
                    "INVALID MODEL",
                )
            ):
                return True
        return False
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code == 404:
            return True
        if exc.response.status_code == 400:
            upper = exc.response.text.upper()
            if "MODEL" in upper and any(
                tok in upper
                for tok in (
                    "NOT FOUND",
                    "NOT_FOUND",
                    "DOES NOT EXIST",
                    "UNKNOWN",
                    "UNAVAILABLE",
                    "NOT A VALID",
                    "INVALID MODEL",
                )
            ):
                return True
        return False
    if isinstance(exc, errors.APIError):
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        msg = str(exc).upper()
        if code in (400, 404) and (
            "MODEL" in msg or "NOT_FOUND" in status or "NOT FOUND" in msg
        ):
            return True
    return False


def extract_retry_delay_seconds(exc: Exception) -> float | None:
    """Extract server-suggested retry delay from Retry-After header or error text."""
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is not None:
        return float(retry_after)
    if isinstance(exc, httpx.HTTPStatusError):
        raw_hdr = exc.response.headers.get("Retry-After")
        if raw_hdr:
            try:
                return float(raw_hdr)
            except ValueError:
                pass
    m = re.search(
        r"retry\s*(?:in|delay)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*s",
        str(exc),
        re.I,
    )
    return float(m.group(1)) if m else None


def strip_markdown_json_fences(raw_text: str) -> str:
    """Strip optional ```json ... ``` fences around a JSON response."""
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _sanitize_strict_schema_node(node: Any) -> Any:
    if isinstance(node, list):
        return [_sanitize_strict_schema_node(item) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        return {"$ref": node["$ref"]}

    out: dict[str, Any] = {}
    for key, val in node.items():
        if key == "default":
            continue
        if key in ("$defs", "definitions") and isinstance(val, dict):
            out[key] = {
                def_name: _sanitize_strict_schema_node(def_schema)
                for def_name, def_schema in val.items()
            }
        elif key == "properties" and isinstance(val, dict):
            out[key] = {
                prop_name: _sanitize_strict_schema_node(prop_schema)
                for prop_name, prop_schema in val.items()
            }
        elif key in ("items", "additionalProperties") and isinstance(val, dict):
            out[key] = _sanitize_strict_schema_node(val)
        elif key in ("prefixItems", "anyOf", "oneOf", "allOf") and isinstance(val, list):
            out[key] = [_sanitize_strict_schema_node(item) for item in val]
        else:
            out[key] = val

    if out.get("type") == "object" or "properties" in out:
        props = out.get("properties")
        if isinstance(props, dict):
            out["required"] = list(props.keys())
        out["additionalProperties"] = False

    return out


def to_openai_strict_json_schema(schema_cls: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic v2 model into OpenAI strict json_schema format."""
    raw_schema = copy.deepcopy(schema_cls.model_json_schema())
    sanitized = _sanitize_strict_schema_node(raw_schema)
    assert isinstance(sanitized, dict)
    return sanitized


def _normalize_prompt_messages(
    user_prompt: str | Sequence[Mapping[str, Any] | Any],
) -> list[dict[str, str]]:
    if isinstance(user_prompt, str):
        return [{"role": "user", "content": user_prompt}]

    normalized: list[dict[str, str]] = []
    for item in user_prompt:
        if isinstance(item, Mapping):
            role = str(item.get("role") or "user").strip().lower()
            if role == "model":
                role = "assistant"
            content = str(item.get("content") or "")
            if content:
                normalized.append({"role": role, "content": content})
            continue

        raw_role = str(getattr(item, "role", "user") or "user").strip().lower()
        role = "assistant" if raw_role == "model" else raw_role
        parts = getattr(item, "parts", None) or []
        text_chunks: list[str] = []
        for part in parts:
            text_val = getattr(part, "text", None)
            if isinstance(text_val, str) and text_val:
                text_chunks.append(text_val)
        if text_chunks:
            normalized.append({"role": role, "content": "\n".join(text_chunks)})

    return normalized or [{"role": "user", "content": ""}]


@dataclass(frozen=True)
class StructuredGenerationResult(Generic[T]):
    """Parsed Pydantic model output plus provider, model, and token usage metadata."""

    parsed: T
    model: str
    provider: ProviderName
    raw_text: str
    usage_event: dict[str, Any]
    latency_ms: float


@runtime_checkable
class StructuredLLMClient(Protocol):
    """Minimal protocol for provider-agnostic structured Pydantic JSON generation."""

    def generate_structured(
        self,
        *,
        system_instruction: str,
        user_prompt: str | Sequence[Mapping[str, Any] | Any],
        response_schema: type[T],
        temperature: float = 0.0,
        component: str = "structured_llm",
        case_id: str | None = None,
        usage_tracker: UsageTracker | None = None,
        deadline: float | None = None,
    ) -> StructuredGenerationResult[T]:
        """Generate and validate a structured instance of `response_schema`."""
        ...


class GeminiProvider:
    """StructuredLLMClient adapter backed by Google Gemini (`google-genai`)."""

    provider_name: ProviderName = "gemini"

    def __init__(
        self,
        *,
        models: Sequence[str] | None = None,
        api_key: str | None = None,
        rpm: float = 30.0,
        max_retries_per_model: int = 2,
        timeout_sec: float = 60.0,
        client: Any | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        _load_env()
        self.models = list(models) if models is not None else list(DEFAULT_EVAL_MODELS)
        if not self.models:
            raise ValueError("GeminiProvider requires at least one model name.")
        self._explicit_api_key = api_key
        self.max_retries_per_model = max(1, int(max_retries_per_model))
        self.timeout_sec = float(timeout_sec)
        self._client = client
        self.rate_limiter = rate_limiter or RateLimiter(rpm=rpm)

    def get_client(self) -> Any:
        if self._client is None:
            key = _resolve_clean_api_key(self._explicit_api_key, "GEMINI_API_KEY")
            if not key:
                raise RuntimeError(
                    "GEMINI_API_KEY is required when using GeminiProvider"
                )
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(
                    api_version="v1beta",
                    timeout=int(max(1.0, self.timeout_sec) * 1000),
                ),
            )
        return self._client

    def _record_usage(
        self,
        *,
        usage_tracker: UsageTracker | None,
        component: str,
        model: str,
        response: Any,
        case_id: str | None,
        latency_ms: float,
    ) -> dict[str, Any]:
        if usage_tracker is not None:
            return usage_tracker.record_genai_response(
                component=component,
                model=model,
                response=response,
                case_id=case_id,
                latency_ms=latency_ms,
                extra={"provider": self.provider_name},
            )
        usage = getattr(response, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        cached_tok = int(getattr(usage, "cached_content_token_count", 0) or 0)
        thoughts_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
        tot_tok = getattr(usage, "total_token_count", None)
        total_tok = int(tot_tok) if tot_tok is not None else (in_tok + out_tok + thoughts_tok)
        return {
            "component": component,
            "model": model,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cached_tokens": cached_tok,
            "thoughts_tokens": thoughts_tok,
            "total_tokens": total_tok,
            "estimated_cost_usd": _estimate_cost_usd(
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cached_tokens=cached_tok,
            ),
            "case_id": case_id,
            "cache_hit": False,
            "latency_ms": round(latency_ms, 2),
            "extra": {"provider": self.provider_name},
        }

    def generate_structured(
        self,
        *,
        system_instruction: str,
        user_prompt: str | Sequence[Mapping[str, Any] | Any],
        response_schema: type[T],
        temperature: float = 0.0,
        component: str = "structured_llm",
        case_id: str | None = None,
        usage_tracker: UsageTracker | None = None,
        deadline: float | None = None,
    ) -> StructuredGenerationResult[T]:
        client = self.get_client()
        base_messages = _normalize_prompt_messages(user_prompt)

        last_exc: Exception | None = None
        for model_name in self.models:
            contents: list[types.Content] = [
                types.Content(
                    role="model" if m["role"] == "assistant" else "user",
                    parts=[types.Part.from_text(text=m["content"])],
                )
                for m in base_messages
            ]
            parse_repairs_left = 1
            attempt = 0
            while attempt < self.max_retries_per_model:
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")
                self.rate_limiter.wait()
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")

                t0 = time.perf_counter()
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            temperature=float(temperature),
                            response_mime_type="application/json",
                            response_schema=response_schema,
                        ),
                    )
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    usage_ev = self._record_usage(
                        usage_tracker=usage_tracker,
                        component=component,
                        model=model_name,
                        response=response,
                        case_id=case_id,
                        latency_ms=latency_ms,
                    )
                    raw_text = str(getattr(response, "text", "") or "")
                    parsed = getattr(response, "parsed", None)
                    if isinstance(parsed, response_schema):
                        validated = parsed
                    else:
                        cleaned = strip_markdown_json_fences(raw_text)
                        validated = response_schema.model_validate_json(cleaned)
                        raw_text = cleaned
                    return StructuredGenerationResult(
                        parsed=validated,
                        model=model_name,
                        provider=self.provider_name,
                        raw_text=raw_text or validated.model_dump_json(),
                        usage_event=usage_ev,
                        latency_ms=round(latency_ms, 2),
                    )
                except (ValidationError, ValueError) as exc:
                    last_exc = exc
                    if parse_repairs_left > 0:
                        parse_repairs_left -= 1
                        contents.append(
                            types.Content(
                                role="user",
                                parts=[
                                    types.Part.from_text(
                                        text=(
                                            f"JSON validation failed ({exc}). "
                                            f"Return strictly valid JSON matching {response_schema.__name__}."
                                        )
                                    )
                                ],
                            )
                        )
                        continue
                    break
                except Exception as exc:
                    last_exc = exc
                    if is_model_unavailable_error(exc):
                        break
                    if is_retryable_api_error(exc) and attempt + 1 < self.max_retries_per_model:
                        suggested = extract_retry_delay_seconds(exc) or 0.0
                        delay = max(suggested, 1.5 * (2**attempt)) + random.uniform(0.0, 0.4)
                        if deadline is not None and time.monotonic() + delay >= deadline:
                            raise TimeoutError("Timeout before retry") from exc
                        time.sleep(delay)
                        attempt += 1
                        continue
                    if is_retryable_api_error(exc):
                        break
                    raise

        raise RuntimeError(
            f"GeminiProvider failed across models {self.models}: {last_exc}"
        ) from last_exc


class OpenAICompatibleProvider:
    """StructuredLLMClient adapter for OpenAI, OpenRouter, and local Ollama endpoints."""

    provider_name: ProviderName = "openai"

    def __init__(
        self,
        *,
        models: Sequence[str] | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        rpm: float = 30.0,
        max_retries_per_model: int = 2,
        timeout_sec: float = 60.0,
        http_client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        rate_limiter: RateLimiter | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        _load_env()
        self.models = list(models) if models is not None else [DEFAULT_OPENAI_MODEL]
        if not self.models:
            raise ValueError("OpenAICompatibleProvider requires at least one model name.")
        self.base_url = get_openai_base_url(base_url)
        self._explicit_api_key = api_key
        self.max_retries_per_model = max(1, int(max_retries_per_model))
        self.timeout_sec = float(timeout_sec)
        self._injected_http_client = http_client
        self._transport = transport
        self._client: httpx.Client | None = http_client
        self.rate_limiter = rate_limiter or RateLimiter(rpm=rpm)
        self.extra_headers = dict(extra_headers or {})

    def _chat_completions_url(self) -> str:
        cleaned = self.base_url.rstrip("/")
        if cleaned.endswith("/chat/completions"):
            return cleaned
        return f"{cleaned}/chat/completions"

    def _is_local_endpoint(self) -> bool:
        parsed = urlparse(self.base_url)
        return (parsed.hostname or "").lower() in _LOCAL_HOSTNAMES

    def _build_headers(self) -> dict[str, str]:
        key = _resolve_clean_api_key(self._explicit_api_key, "OPENAI_API_KEY")
        if (
            key is None
            and not self._is_local_endpoint()
            and self._injected_http_client is None
            and self._transport is None
        ):
            raise RuntimeError(
                f"OPENAI_API_KEY is required when using OpenAICompatibleProvider with {self.base_url}"
            )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if key is not None:
            headers["Authorization"] = f"Bearer {key}"
        headers.update(self.extra_headers)
        return headers

    def _get_http_client(self) -> httpx.Client:
        if self._client is None:
            kwargs: dict[str, Any] = {"timeout": self.timeout_sec}
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.Client(**kwargs)
        return self._client

    def _post_chat_completions(self, payload: dict[str, Any]) -> dict[str, Any]:
        client = self._get_http_client()
        headers = self._build_headers()
        resp = client.post(
            self._chat_completions_url(),
            headers=headers,
            json=payload,
        )
        if resp.status_code >= 400:
            retry_after: float | None = None
            raw_ra = resp.headers.get("Retry-After")
            if raw_ra:
                try:
                    retry_after = float(raw_ra)
                except ValueError:
                    retry_after = None
            raise OpenAIProviderError(
                f"OpenAI-compatible API error HTTP {resp.status_code}: {resp.text[:400]}",
                status_code=resp.status_code,
                retry_after=retry_after,
                response_body=resp.text,
            )
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object from chat completions, got {type(data).__name__}")
        return data

    def _record_usage(
        self,
        *,
        usage_tracker: UsageTracker | None,
        component: str,
        model: str,
        data: Mapping[str, Any],
        case_id: str | None,
        latency_ms: float,
    ) -> dict[str, Any]:
        usage = data.get("usage")
        usage_dict = usage if isinstance(usage, Mapping) else {}
        in_tok = int(usage_dict.get("prompt_tokens") or usage_dict.get("input_tokens") or 0)
        out_tok = int(usage_dict.get("completion_tokens") or usage_dict.get("output_tokens") or 0)
        prompt_details = usage_dict.get("prompt_tokens_details")
        cached_tok = int(
            (prompt_details.get("cached_tokens") if isinstance(prompt_details, Mapping) else 0)
            or 0
        )
        comp_details = usage_dict.get("completion_tokens_details")
        thoughts_tok = int(
            (comp_details.get("reasoning_tokens") if isinstance(comp_details, Mapping) else 0)
            or 0
        )
        raw_total = usage_dict.get("total_tokens")
        total_tok = int(raw_total) if raw_total is not None else (in_tok + out_tok)

        extra = {"provider": self.provider_name, "base_url": self.base_url}
        if usage_tracker is not None:
            return usage_tracker.record(
                component=component,
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cached_tokens=cached_tok,
                thoughts_tokens=thoughts_tok,
                total_tokens=total_tok,
                case_id=case_id,
                latency_ms=latency_ms,
                extra=extra,
            )
        return {
            "component": component,
            "model": model,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cached_tokens": cached_tok,
            "thoughts_tokens": thoughts_tok,
            "total_tokens": total_tok,
            "estimated_cost_usd": _estimate_cost_usd(
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cached_tokens=cached_tok,
            ),
            "case_id": case_id,
            "cache_hit": False,
            "latency_ms": round(latency_ms, 2),
            "extra": extra,
        }

    @staticmethod
    def _extract_message_text(data: Mapping[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("OpenAI-compatible response missing 'choices'")
        message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
        if not isinstance(message, Mapping):
            raise ValueError("OpenAI-compatible response choice missing 'message'")
        refusal = message.get("refusal")
        if isinstance(refusal, str) and refusal.strip():
            raise RuntimeError(f"Model refused structured output request: {refusal}")
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                str(block.get("text") or "")
                for block in content
                if isinstance(block, Mapping) and block.get("text")
            ]
            return "\n".join(parts)
        raise ValueError(f"Unsupported message content type: {type(content).__name__}")

    @staticmethod
    def _is_response_format_unsupported(exc: OpenAIProviderError) -> bool:
        if exc.status_code not in (400, 422):
            return False
        upper = f"{exc} {exc.response_body}".upper()
        return any(
            tok in upper
            for tok in ("RESPONSE_FORMAT", "JSON_SCHEMA", "STRICT", "STRUCTURED OUTPUT")
        )

    def generate_structured(
        self,
        *,
        system_instruction: str,
        user_prompt: str | Sequence[Mapping[str, Any] | Any],
        response_schema: type[T],
        temperature: float = 0.0,
        component: str = "structured_llm",
        case_id: str | None = None,
        usage_tracker: UsageTracker | None = None,
        deadline: float | None = None,
    ) -> StructuredGenerationResult[T]:
        strict_schema = to_openai_strict_json_schema(response_schema)
        base_messages = _normalize_prompt_messages(user_prompt)

        last_exc: Exception | None = None
        for model_name in self.models:
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_instruction},
                *base_messages,
            ]
            format_mode: Literal["json_schema", "json_object", "prompt_only"] = "json_schema"
            parse_repairs_left = 1
            attempt = 0

            while attempt < self.max_retries_per_model:
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")
                self.rate_limiter.wait()
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")

                req_messages = list(messages)
                payload: dict[str, Any] = {
                    "model": model_name,
                    "temperature": float(temperature),
                    "messages": req_messages,
                }
                if format_mode == "json_schema":
                    payload["response_format"] = {
                        "type": "json_schema",
                        "json_schema": {
                            "name": response_schema.__name__,
                            "strict": True,
                            "schema": strict_schema,
                        },
                    }
                elif format_mode == "json_object":
                    schema_str = json.dumps(strict_schema, ensure_ascii=False, separators=(",", ":"))
                    req_messages[0] = {
                        "role": "system",
                        "content": (
                            f"{system_instruction}\n\n"
                            f"Respond with a single JSON object strictly matching this JSON Schema:\n{schema_str}"
                        ),
                    }
                    payload["response_format"] = {"type": "json_object"}
                else:
                    schema_str = json.dumps(strict_schema, ensure_ascii=False, separators=(",", ":"))
                    req_messages[0] = {
                        "role": "system",
                        "content": (
                            f"{system_instruction}\n\n"
                            f"Respond ONLY with valid raw JSON (no markdown fences) matching:\n{schema_str}"
                        ),
                    }

                t0 = time.perf_counter()
                try:
                    data = self._post_chat_completions(payload)
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    used_model = str(data.get("model") or model_name)
                    usage_ev = self._record_usage(
                        usage_tracker=usage_tracker,
                        component=component,
                        model=used_model,
                        data=data,
                        case_id=case_id,
                        latency_ms=latency_ms,
                    )
                    raw_text = self._extract_message_text(data)
                    cleaned = strip_markdown_json_fences(raw_text)
                    validated = response_schema.model_validate_json(cleaned)
                    return StructuredGenerationResult(
                        parsed=validated,
                        model=used_model,
                        provider=self.provider_name,
                        raw_text=cleaned,
                        usage_event=usage_ev,
                        latency_ms=round(latency_ms, 2),
                    )
                except (ValidationError, ValueError) as exc:
                    last_exc = exc
                    if parse_repairs_left > 0:
                        parse_repairs_left -= 1
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    f"JSON validation failed ({exc}). "
                                    f"Return ONLY valid JSON matching {response_schema.__name__}."
                                ),
                            }
                        )
                        continue
                    break
                except OpenAIProviderError as exc:
                    last_exc = exc
                    if is_model_unavailable_error(exc):
                        break
                    if self._is_response_format_unsupported(exc):
                        if format_mode == "json_schema":
                            format_mode = "json_object"
                            continue
                        if format_mode == "json_object":
                            format_mode = "prompt_only"
                            continue
                    if is_retryable_api_error(exc) and attempt + 1 < self.max_retries_per_model:
                        suggested = extract_retry_delay_seconds(exc) or 0.0
                        delay = max(suggested, 1.5 * (2**attempt)) + random.uniform(0.0, 0.4)
                        if deadline is not None and time.monotonic() + delay >= deadline:
                            raise TimeoutError("Timeout before retry") from exc
                        time.sleep(delay)
                        attempt += 1
                        continue
                    if is_retryable_api_error(exc):
                        break
                    raise
                except Exception as exc:
                    last_exc = exc
                    if is_model_unavailable_error(exc):
                        break
                    if is_retryable_api_error(exc) and attempt + 1 < self.max_retries_per_model:
                        suggested = extract_retry_delay_seconds(exc) or 0.0
                        delay = max(suggested, 1.5 * (2**attempt)) + random.uniform(0.0, 0.4)
                        if deadline is not None and time.monotonic() + delay >= deadline:
                            raise TimeoutError("Timeout before retry") from exc
                        time.sleep(delay)
                        attempt += 1
                        continue
                    if is_retryable_api_error(exc):
                        break
                    raise

        raise RuntimeError(
            f"OpenAICompatibleProvider failed across models {self.models} ({self.base_url}): {last_exc}"
        ) from last_exc

    def generate_tool_turn(
        self,
        *,
        system_instruction: str,
        messages: Sequence[Mapping[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float = 0.0,
        component: str = "agent_tool_turn",
        case_id: str | None = None,
        usage_tracker: UsageTracker | None = None,
        deadline: float | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], str, dict[str, Any]]:
        """Execute a single OpenAI-compatible chat completion turn with tool definitions."""
        last_exc: Exception | None = None
        for model_name in self.models:
            for attempt in range(self.max_retries_per_model):
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")
                self.rate_limiter.wait()
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"LLM timeout ({self.timeout_sec}s) exceeded")

                payload: dict[str, Any] = {
                    "model": model_name,
                    "temperature": float(temperature),
                    "messages": [
                        {"role": "system", "content": system_instruction},
                        *messages,
                    ],
                    "tools": tools,
                    "tool_choice": "auto",
                }
                t0 = time.perf_counter()
                try:
                    data = self._post_chat_completions(payload)
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    used_model = str(data.get("model") or model_name)
                    usage_ev = self._record_usage(
                        usage_tracker=usage_tracker,
                        component=component,
                        model=used_model,
                        data=data,
                        case_id=case_id,
                        latency_ms=latency_ms,
                    )
                    choices = data.get("choices") or []
                    msg = dict(choices[0].get("message") or {}) if choices else {}
                    raw_calls = msg.get("tool_calls") or []
                    parsed_calls: list[dict[str, Any]] = []
                    for tc in raw_calls:
                        fn_block = tc.get("function") or {}
                        raw_args = fn_block.get("arguments") or "{}"
                        try:
                            args_dict = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        except json.JSONDecodeError:
                            args_dict = {}
                        parsed_calls.append(
                            {
                                "id": str(tc.get("id") or ""),
                                "name": str(fn_block.get("name") or ""),
                                "args": args_dict if isinstance(args_dict, dict) else {},
                            }
                        )
                    return msg, parsed_calls, used_model, usage_ev
                except Exception as exc:
                    last_exc = exc
                    if is_model_unavailable_error(exc):
                        break
                    if is_retryable_api_error(exc):
                        if attempt + 1 < self.max_retries_per_model:
                            suggested = extract_retry_delay_seconds(exc) or 0.0
                            delay = max(suggested, 1.0 * (2**attempt)) + random.uniform(0.0, 0.3)
                            if deadline is not None and time.monotonic() + delay >= deadline:
                                raise TimeoutError("Timeout before retry") from exc
                            time.sleep(delay)
                            continue
                        break
                    raise

        raise RuntimeError(
            f"OpenAICompatibleProvider tool turn failed across models {self.models}: {last_exc}"
        ) from last_exc


def create_structured_llm_client(
    *,
    provider: str | None = None,
    models: Sequence[str] | None = None,
    role: Literal["agent", "eval"] = "eval",
    base_url: str | None = None,
    api_key: str | None = None,
    rpm: float | None = None,
    max_retries_per_model: int = 2,
    timeout_sec: float = 60.0,
    gemini_client: Any | None = None,
    http_client: httpx.Client | None = None,
    transport: httpx.BaseTransport | None = None,
    rate_limiter: RateLimiter | None = None,
) -> StructuredLLMClient:
    """Instantiate the configured StructuredLLMClient adapter for Gemini or OpenAI-compatible APIs."""
    default_provider = (
        get_configured_agent_provider()
        if role == "agent"
        else get_configured_eval_provider()
    )
    resolved_provider = normalize_provider_name(provider, default=default_provider)
    resolved_rpm = _get_default_rpm() if rpm is None else float(rpm)

    if models is not None:
        resolved_models = list(models)
    elif role == "agent":
        resolved_models = get_configured_agent_models(resolved_provider)
    else:
        resolved_models = get_configured_eval_models(resolved_provider)

    if resolved_provider == "openai":
        return OpenAICompatibleProvider(
            models=resolved_models,
            base_url=base_url,
            api_key=api_key,
            rpm=resolved_rpm,
            max_retries_per_model=max_retries_per_model,
            timeout_sec=timeout_sec,
            http_client=http_client,
            transport=transport,
            rate_limiter=rate_limiter,
        )

    return GeminiProvider(
        models=resolved_models,
        api_key=api_key,
        rpm=resolved_rpm,
        max_retries_per_model=max_retries_per_model,
        timeout_sec=timeout_sec,
        client=gemini_client,
        rate_limiter=rate_limiter,
    )


def create_agent_llm_client(**kwargs: Any) -> StructuredLLMClient:
    """Build a StructuredLLMClient configured via AGENT_PROVIDER and AGENT_MODEL."""
    return create_structured_llm_client(role="agent", **kwargs)


def create_eval_llm_client(**kwargs: Any) -> StructuredLLMClient:
    """Build a StructuredLLMClient configured via EVAL_PROVIDER and EVAL_MODEL."""
    return create_structured_llm_client(role="eval", **kwargs)
