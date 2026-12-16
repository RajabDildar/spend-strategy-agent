"""API route modules."""

from .allocate import router as allocate_router
from .campaigns import router as campaigns_router
from .evaluate import router as evaluate_router
from .health import router as health_router
from .media import router as media_router

__all__ = [
    "allocate_router",
    "campaigns_router",
    "evaluate_router",
    "health_router",
    "media_router",
]
