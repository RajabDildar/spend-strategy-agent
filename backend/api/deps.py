"""Shared FastAPI dependencies, settings, read-only guards, and SQLite WAL helper."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status

from agent.graph import AgentRuntime
from backend.services.llm_provider import StructuredLLMClient
from tools.db_tools import DatasetStore, load_marketing_requests
from tools.media_inspector import MediaInspector
from tools.usage_tracker import UsageTracker

if TYPE_CHECKING:
    from backend.services.checkpoint_store import AsyncCompatibleSqliteSaver

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_SAFE_CASE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

_DEFAULT_CORS_ORIGINS = ("http://localhost:3000",)
_DEFAULT_RATE_LIMIT_ALLOCATE = "8/hour"
_DEFAULT_RATE_LIMIT_UPLOAD = "10/hour"


def _parse_cors_origins(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return list(_DEFAULT_CORS_ORIGINS)
    origins = [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    return origins or list(_DEFAULT_CORS_ORIGINS)


def _parse_bool_env(raw: str | None, *, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    return default


@dataclass(frozen=True)
class AppSettings:
    """Configuration resolved from environment variables or explicit overrides."""

    dataset_dir: Path
    traces_dir: Path
    cache_path: Path
    usage_log_path: Path
    cors_origins: list[str] = field(default_factory=lambda: list(_DEFAULT_CORS_ORIGINS))
    uploads_dir: Path = field(default_factory=lambda: (REPO_ROOT / "uploads").resolve())
    rate_limit_enabled: bool = field(
        default_factory=lambda: _parse_bool_env(
            os.environ.get("RATE_LIMIT_ENABLED"),
            default=True,
        )
    )
    rate_limit_allocate: str = field(
        default_factory=lambda: (
            os.environ.get("RATE_LIMIT_ALLOCATE", _DEFAULT_RATE_LIMIT_ALLOCATE).strip()
            or _DEFAULT_RATE_LIMIT_ALLOCATE
        )
    )
    rate_limit_upload: str = field(
        default_factory=lambda: (
            os.environ.get("RATE_LIMIT_UPLOAD", _DEFAULT_RATE_LIMIT_UPLOAD).strip()
            or _DEFAULT_RATE_LIMIT_UPLOAD
        )
    )

    @classmethod
    def from_env(cls) -> "AppSettings":
        env_file = REPO_ROOT / ".env"
        if env_file.is_file():
            load_dotenv(env_file, override=False)

        dataset_dir = Path(
            os.environ.get("SPEND_DATASET_DIR", str(REPO_ROOT / "dataset"))
        ).resolve()
        traces_dir = Path(
            os.environ.get("SPEND_TRACES_DIR", str(REPO_ROOT / "traces"))
        ).resolve()
        cache_path = Path(
            os.environ.get(
                "SPEND_CACHE_PATH",
                str(REPO_ROOT / "cache" / "creative_cache.json"),
            )
        ).resolve()
        usage_log_path = Path(
            os.environ.get(
                "SPEND_USAGE_LOG_PATH",
                str(traces_dir / "usage_log.jsonl"),
            )
        ).resolve()
        uploads_dir = Path(
            os.environ.get("SPEND_UPLOADS_DIR", str(REPO_ROOT / "uploads"))
        ).resolve()
        raw_cors = os.environ.get("CORS_ORIGINS")
        if raw_cors is None or not raw_cors.strip():
            raw_cors = os.environ.get("SPEND_CORS_ORIGINS")
        cors_origins = _parse_cors_origins(raw_cors)
        rate_limit_enabled = _parse_bool_env(
            os.environ.get("RATE_LIMIT_ENABLED"),
            default=True,
        )
        rate_limit_allocate = (
            os.environ.get("RATE_LIMIT_ALLOCATE", _DEFAULT_RATE_LIMIT_ALLOCATE).strip()
            or _DEFAULT_RATE_LIMIT_ALLOCATE
        )
        rate_limit_upload = (
            os.environ.get("RATE_LIMIT_UPLOAD", _DEFAULT_RATE_LIMIT_UPLOAD).strip()
            or _DEFAULT_RATE_LIMIT_UPLOAD
        )
        return cls(
            dataset_dir=dataset_dir,
            traces_dir=traces_dir,
            cache_path=cache_path,
            usage_log_path=usage_log_path,
            cors_origins=cors_origins,
            uploads_dir=uploads_dir,
            rate_limit_enabled=rate_limit_enabled,
            rate_limit_allocate=rate_limit_allocate,
            rate_limit_upload=rate_limit_upload,
        )


AgentRuntimeFactory = Callable[[AppSettings, UsageTracker, int | None], AgentRuntime]
EvalLLMFactory = Callable[[AppSettings, str | None, str | None], StructuredLLMClient]
MediaInspectorFactory = Callable[[AppSettings, UsageTracker], MediaInspector]


def configure_sqlite_wal(
    db_path: str | Path,
    *,
    dataset_dir: str | Path | None = None,
) -> sqlite3.Connection:
    """Open a writable runtime SQLite DB with WAL enabled, never inside dataset/.

    All dataset/*.sqlite databases must remain strictly read-only (?mode=ro).
    """
    resolved_db = Path(db_path).resolve()
    forbidden_roots = [REPO_ROOT / "dataset"]
    if dataset_dir is not None:
        forbidden_roots.append(Path(dataset_dir).resolve())
    for forbidden in forbidden_roots:
        resolved_forbidden = forbidden.resolve()
        if resolved_db == resolved_forbidden or resolved_db.is_relative_to(resolved_forbidden):
            raise ValueError(
                f"Refusing to open dataset SQLite path in writable WAL mode: {resolved_db}. "
                "Keep all dataset/ databases strictly read-only (?mode=ro)."
            )

    resolved_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved_db), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


class BackendState:
    """Shared application state initialized during FastAPI lifespan."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.store = DatasetStore(dataset_dir=settings.dataset_dir)
        self.usage_tracker = UsageTracker(log_path=settings.usage_log_path)
        self.checkpoint_db_path = (settings.traces_dir / "checkpoints.sqlite").resolve()
        self._checkpointer: AsyncCompatibleSqliteSaver | None = None

    def get_checkpointer(self) -> AsyncCompatibleSqliteSaver:
        from backend.services.checkpoint_store import create_sqlite_checkpointer

        if self._checkpointer is not None and not self.checkpoint_db_path.is_file():
            self._checkpointer.close()
            self._checkpointer = None
        if self._checkpointer is None:
            self._checkpointer = create_sqlite_checkpointer(
                self.checkpoint_db_path,
                dataset_dir=self.settings.dataset_dir,
            )
        return self._checkpointer

    def close(self) -> None:
        if self._checkpointer is not None:
            self._checkpointer.close()
            self._checkpointer = None


def build_backend_state(settings: AppSettings | None = None) -> BackendState:
    resolved = settings or AppSettings.from_env()
    return BackendState(settings=resolved)


def get_backend_state(request: Request) -> BackendState:
    """Retrieve shared BackendState from app.state (initializing lazily if needed)."""
    backend = getattr(request.app.state, "backend", None)
    if backend is None:
        explicit_settings = getattr(request.app.state, "settings_override", None)
        backend = build_backend_state(explicit_settings)
        request.app.state.backend = backend
    return backend


def get_settings(
    backend: BackendState = Depends(get_backend_state),
) -> AppSettings:
    return backend.settings


def get_dataset_store(
    backend: BackendState = Depends(get_backend_state),
) -> DatasetStore:
    return backend.store


def get_usage_tracker(
    backend: BackendState = Depends(get_backend_state),
) -> UsageTracker:
    return backend.usage_tracker


def get_checkpointer(
    backend: BackendState = Depends(get_backend_state),
) -> AsyncCompatibleSqliteSaver:
    return backend.get_checkpointer()


def check_dataset_availability(dataset_dir: Path) -> tuple[bool, list[str], list[str]]:
    """Return (is_available, present_sqlite_dbs, missing_files)."""
    present_dbs: list[str] = []
    missing_files: list[str] = []

    if not (dataset_dir / "marketing_requests.csv").is_file():
        missing_files.append("marketing_requests.csv")

    for db_name in DatasetStore.DB_FILES:
        if (dataset_dir / db_name).is_file():
            present_dbs.append(db_name)
        else:
            missing_files.append(db_name)

    return len(missing_files) == 0, present_dbs, missing_files


def load_requests_or_503(dataset_dir: Path) -> list[dict[str, str]]:
    """Load marketing_requests.csv or raise HTTP 503 with seeding instructions."""
    csv_path = dataset_dir / "marketing_requests.csv"
    if not csv_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Dataset not available: missing {csv_path}. "
                "Run `python3 scripts/seed_demo_data.py` to generate demo data."
            ),
        )
    return load_marketing_requests(csv_path)


def ensure_dataset_ready_or_503(dataset_dir: Path) -> None:
    """Verify marketing_requests.csv and all 8 SQLite files exist."""
    available, _, missing = check_dataset_availability(dataset_dir)
    if not available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Dataset incomplete at {dataset_dir}; missing: {', '.join(missing)}. "
                "Run `python3 scripts/seed_demo_data.py` to generate demo data."
            ),
        )


def validate_case_id(case_id: str) -> str:
    """Validate case_id contains only path-safe identifier characters."""
    if (
        not _SAFE_CASE_ID_RE.fullmatch(case_id)
        or ".." in case_id
        or case_id.startswith(".")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid case_id format: {case_id!r}",
        )
    return case_id


def validate_thread_id(thread_id: str) -> str:
    """Validate thread_id contains only safe identifier characters."""
    if (
        not thread_id
        or len(thread_id) > 128
        or not _SAFE_CASE_ID_RE.fullmatch(thread_id)
        or ".." in thread_id
        or thread_id.startswith(".")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid thread_id format: {thread_id!r}",
        )
    return thread_id


def create_agent_runtime(
    settings: AppSettings,
    usage_tracker: UsageTracker,
    max_verify_retries: int | None = None,
) -> AgentRuntime:
    """Construct a default AgentRuntime bound to AppSettings paths."""
    raw_rpm = os.environ.get("GEMINI_RPM_LIMIT", "30").strip()
    try:
        rpm = float(raw_rpm) if raw_rpm else 30.0
    except ValueError:
        rpm = 30.0
    return AgentRuntime(
        dataset_dir=settings.dataset_dir,
        traces_dir=settings.traces_dir,
        cache_path=settings.cache_path,
        usage_tracker=usage_tracker,
        rpm=rpm,
        max_verify_retries=max_verify_retries if max_verify_retries is not None else 2,
    )


def get_runtime_factory(request: Request) -> AgentRuntimeFactory:
    """Return configured AgentRuntime factory (or default create_agent_runtime)."""
    factory = getattr(request.app.state, "runtime_factory", None)
    if factory is not None:
        return factory
    return create_agent_runtime


def get_eval_llm_factory(request: Request) -> EvalLLMFactory | None:
    """Return optional custom StructuredLLMClient factory for evaluator tests/overrides."""
    return getattr(request.app.state, "eval_llm_factory", None)


def create_media_inspector(
    settings: AppSettings,
    usage_tracker: UsageTracker,
) -> MediaInspector:
    """Construct a default MediaInspector bound to AppSettings paths."""
    return MediaInspector(
        dataset_dir=settings.dataset_dir,
        cache_path=settings.cache_path,
        usage_tracker=usage_tracker,
    )


def get_media_inspector_factory(request: Request) -> MediaInspectorFactory:
    """Return configured MediaInspector factory (or default create_media_inspector)."""
    factory = getattr(request.app.state, "media_inspector_factory", None)
    if factory is not None:
        return factory
    return create_media_inspector
