"""FastAPI application factory, CORS configuration, lifespan, and OpenAPI metadata."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from backend.api.deps import (
    AgentRuntimeFactory,
    AppSettings,
    EvalLLMFactory,
    MediaInspectorFactory,
    build_backend_state,
)
from backend.api.rate_limit import build_limiter, rate_limit_exceeded_handler
from backend.api.routes import (
    allocate_router,
    campaigns_router,
    evaluate_router,
    health_router,
    media_router,
)


def create_app(
    settings: AppSettings | None = None,
    runtime_factory: AgentRuntimeFactory | None = None,
    eval_llm_factory: EvalLLMFactory | None = None,
    media_inspector_factory: MediaInspectorFactory | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_for_cors = settings or AppSettings.from_env()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        app_instance.state.settings_override = settings
        app_instance.state.runtime_factory = runtime_factory
        app_instance.state.eval_llm_factory = eval_llm_factory
        app_instance.state.media_inspector_factory = media_inspector_factory
        backend = await asyncio.to_thread(build_backend_state, settings)
        app_instance.state.backend = backend
        try:
            yield
        finally:
            await asyncio.to_thread(backend.close)

    application = FastAPI(
        title="Spend Strategy Agent API",
        version="3.0.0",
        description=(
            "Campaign intelligence, temporal cutoff inspection (`as_of`), "
            "live LangGraph SSE streaming allocation, HITL approval, and trace audit API for Spend Strategy Agent."
        ),
        lifespan=lifespan,
    )
    application.state.settings_override = settings
    application.state.runtime_factory = runtime_factory
    application.state.eval_llm_factory = eval_llm_factory
    application.state.media_inspector_factory = media_inspector_factory
    application.state.limiter = build_limiter(resolved_for_cors)
    application.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_for_cors.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    application.include_router(health_router)
    application.include_router(campaigns_router)
    application.include_router(allocate_router)
    application.include_router(evaluate_router)
    application.include_router(media_router)

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": "spend-strategy-agent",
            "version": "3.0.0",
            "docs": "/docs",
            "openapi": "/openapi.json",
            "health": "/api/v1/health",
        }

    return application


app = create_app()
