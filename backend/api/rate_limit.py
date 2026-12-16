"""Per-IP public-demo rate limiting powered by slowapi."""

from __future__ import annotations

import os
import time
import warnings
from typing import TYPE_CHECKING

from fastapi import Request, status
from fastapi.responses import JSONResponse
from limits import parse_many
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from slowapi.wrappers import Limit

if TYPE_CHECKING:
    from backend.api.deps import AppSettings


def get_client_ip(request: Request) -> str:
    """Resolve visitor IP cleanly behind reverse proxies (e.g., Render) or TestClient."""
    forwarded_for = request.headers.get("x-forwarded-for", "").strip()
    if forwarded_for:
        first_ip = forwarded_for.split(",", 1)[0].strip()
        if first_ip:
            return first_ip

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip

    return get_remote_address(request) or "127.0.0.1"


def build_limiter(settings: AppSettings) -> Limiter:
    """Build an isolated in-memory slowapi Limiter bound to AppSettings."""
    # Validate configured rate-limit expressions upfront so misconfiguration fails fast.
    parse_many(settings.rate_limit_allocate)
    parse_many(settings.rate_limit_upload)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        limiter = Limiter(
            key_func=get_client_ip,
            enabled=settings.rate_limit_enabled,
            headers_enabled=False,
            config_filename=os.devnull,
        )
    # Override Starlette Config('.env') lookup so AppSettings remains authoritative.
    limiter.enabled = settings.rate_limit_enabled
    return limiter


def _check_rate_limit(request: Request, *, scope: str, limit_expr: str) -> None:
    limiter: Limiter | None = getattr(request.app.state, "limiter", None)
    if limiter is None or not limiter.enabled:
        return

    client_ip = get_client_ip(request)
    for item in parse_many(limit_expr):
        args = [client_ip, scope]
        if not limiter.limiter.hit(item, *args):
            request.state.view_rate_limit = (item, args)
            limit_wrapper = Limit(
                limit=item,
                key_func=get_client_ip,
                scope=scope,
                per_method=False,
                methods=None,
                error_message=None,
                exempt_when=None,
                cost=1,
                override_defaults=False,
            )
            raise RateLimitExceeded(limit_wrapper)


def enforce_allocate_rate_limit(request: Request) -> None:
    """Enforce shared per-IP rate limit across /allocate and /allocate/stream."""
    from backend.api.deps import get_settings, get_backend_state

    backend = get_backend_state(request)
    settings = get_settings(backend)
    _check_rate_limit(
        request,
        scope="allocate",
        limit_expr=settings.rate_limit_allocate,
    )


def enforce_upload_rate_limit(request: Request) -> None:
    """Enforce per-IP rate limit on /media/upload."""
    from backend.api.deps import get_settings, get_backend_state

    backend = get_backend_state(request)
    settings = get_settings(backend)
    _check_rate_limit(
        request,
        scope="media_upload",
        limit_expr=settings.rate_limit_upload,
    )


def _compute_retry_after_seconds(request: Request) -> int:
    limiter: Limiter | None = getattr(request.app.state, "limiter", None)
    view_rate_limit = getattr(request.state, "view_rate_limit", None)
    if limiter is None or not view_rate_limit:
        return 60
    try:
        item, args = view_rate_limit
        window_stats = limiter.limiter.get_window_stats(item, *args)
        reset_epoch = int(window_stats[0])
        return max(1, reset_epoch - int(time.time()) + 1)
    except Exception:
        return 60


async def rate_limit_exceeded_handler(
    request: Request,
    exc: RateLimitExceeded,
) -> JSONResponse:
    """Return structured JSON 429 with Retry-After for UI countdowns."""
    retry_after = _compute_retry_after_seconds(request)
    detail_suffix = f" ({exc.detail})" if getattr(exc, "detail", None) else ""
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "error_code": "RATE_LIMIT_EXCEEDED",
            "detail": (
                f"Public demo rate limit exceeded{detail_suffix}. "
                f"Please retry in {retry_after}s."
            ),
        },
        headers={"Retry-After": str(retry_after)},
    )
