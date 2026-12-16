"""Multimodal creative inspector using google-genai with disk caching and model fallback."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import random
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

from .usage_tracker import UsageTracker

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATASET_DIR = _REPO_ROOT / "dataset"
_DEFAULT_CACHE_PATH = _REPO_ROOT / "cache" / "creative_cache.json"
_INLINE_SIZE_LIMIT_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_MEDIA_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB

ALLOWED_UPLOAD_MIME_TYPES: dict[str, tuple[str, ...]] = {
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
    "image/webp": (".webp",),
    "video/mp4": (".mp4",),
}
MIME_TYPE_ALIASES: dict[str, str] = {
    "image/jpg": "image/jpeg",
}
_ALL_UPLOAD_EXTENSIONS: frozenset[str] = frozenset(
    ext for exts in ALLOWED_UPLOAD_MIME_TYPES.values() for ext in exts
)
ALLOWED_SERVED_MEDIA_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov"}
)
_PLACEHOLDER_API_KEYS: frozenset[str] = frozenset(
    {
        "your_gemini_api_key_here",
        "your_openai_compatible_api_key_here",
    }
)
_DEFAULT_MEDIA_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
)


class MediaValidationError(ValueError):
    """Raised when an uploaded media asset fails MIME, extension, or content checks."""

    def __init__(self, message: str, *, status_code: int = 415) -> None:
        super().__init__(message)
        self.status_code = status_code


class TimestampedScene(BaseModel):
    start_mm_ss: str = Field(description="Scene start formatted MM:SS or MM:SS.s")
    end_mm_ss: str = Field(description="Scene end formatted MM:SS or MM:SS.s")
    description: str = Field(description="Concrete visual and action description")
    on_screen_text: list[str] = Field(default_factory=list)
    cta_visible: str | None = Field(default=None)


class CreativeInspectionResult(BaseModel):
    media_kind: Literal["image", "carousel", "video"]
    visual_elements: list[str] = Field(default_factory=list)
    visible_headlines_and_text: list[str] = Field(default_factory=list)
    visible_cta: str | None = Field(default=None)
    creative_language: str
    audio_or_voiceover_summary: str | None = Field(default=None)
    timestamped_scenes: list[TimestampedScene] = Field(default_factory=list)
    segment_window_analysis: list[str] = Field(default_factory=list)
    concise_summary: str


def _ms_to_mm_ss(ms: int) -> str:
    total_sec = ms / 1000.0
    mins = int(total_sec // 60)
    secs = total_sec - mins * 60
    if abs(secs - round(secs)) < 1e-6:
        return f"{mins:02d}:{int(round(secs)):02d}"
    return f"{mins:02d}:{secs:04.1f}"


def normalize_segment_hint(
    segment_hint: str | Sequence[Mapping[str, Any]] | None,
) -> tuple[str, str]:
    """Return (canonical_cache_key_str, human_readable_prompt_hint)."""
    if segment_hint is None or segment_hint == "":
        return "", ""
    if isinstance(segment_hint, str):
        cleaned = segment_hint.strip()
        return cleaned, cleaned

    windows: set[tuple[int, int]] = set()
    detailed_lines: list[str] = []
    for seg in segment_hint:
        s_ms = int(seg["segment_start_ms"])
        e_ms = int(seg["segment_end_ms"])
        windows.add((s_ms, e_ms))
        start_s = _ms_to_mm_ss(s_ms)
        end_s = _ms_to_mm_ss(e_ms)
        starts = seg.get("playbacks_at_start")
        ends = seg.get("playbacks_at_end")
        ctas = seg.get("cta_clicks")
        detailed_lines.append(
            f"- {start_s}–{end_s} ({s_ms}ms–{e_ms}ms): "
            f"playbacks_start={starts}, playbacks_end={ends}, cta_clicks={ctas}"
        )

    sorted_windows = sorted(windows)
    canonical = "|".join(f"{_ms_to_mm_ss(s)}-{_ms_to_mm_ss(e)}" for s, e in sorted_windows)
    prompt_hint = "\n".join(sorted(set(detailed_lines)))
    return canonical, prompt_hint


def make_cache_key(ad_id: str, media_path: str, segment_hint_key: str) -> str:
    """Canonical string cache key for (ad_id, media_path, segment_hint)."""
    return json.dumps(
        [ad_id, media_path.strip(), segment_hint_key],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def guess_media_mime_type(path: Path) -> str:
    """Return canonical MIME type for an image or video path."""
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    if ext == ".mp4":
        return "video/mp4"
    if ext == ".mov":
        return "video/quicktime"
    mime, _ = mimetypes.guess_type(str(path))
    return mime or "application/octet-stream"


def _guess_mime_type(path: Path) -> str:
    return guess_media_mime_type(path)


def normalize_media_mime_type(content_type: str | None) -> str:
    """Strip parameters, lowercase, and normalize common MIME aliases."""
    if not content_type:
        return ""
    base = content_type.split(";", 1)[0].strip().lower()
    return MIME_TYPE_ALIASES.get(base, base)


def validate_media_magic_bytes(data: bytes, mime_type: str) -> bool:
    """Verify leading file signature bytes match the declared upload MIME type."""
    normalized = normalize_media_mime_type(mime_type)
    if normalized == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if normalized == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if normalized == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if normalized == "video/mp4":
        return len(data) >= 12 and data[4:8] == b"ftyp"
    return False


def validate_upload_metadata(
    filename: str | None,
    content_type: str | None,
) -> tuple[str, str, str]:
    """Validate upload MIME type and filename extension.

    Returns ``(normalized_mime_type, canonical_extension, sanitized_original_filename)``.
    Raises ``MediaValidationError`` if validation fails.
    """
    normalized_mime = normalize_media_mime_type(content_type)
    allowed_exts = ALLOWED_UPLOAD_MIME_TYPES.get(normalized_mime)
    if allowed_exts is None:
        allowed_display = ", ".join(sorted(ALLOWED_UPLOAD_MIME_TYPES))
        raise MediaValidationError(
            f"Unsupported MIME type {content_type!r}. Allowed types: {allowed_display}.",
            status_code=415,
        )

    raw_name = (filename or "").replace("\\", "/").split("/")[-1].strip()
    if "\x00" in raw_name:
        raise MediaValidationError("Invalid filename containing null byte.", status_code=400)
    if raw_name.startswith("."):
        raise MediaValidationError(
            "Invalid filename: dotfiles are not allowed.",
            status_code=400,
        )

    if not raw_name:
        canonical_ext = allowed_exts[0]
        return normalized_mime, canonical_ext, f"upload{canonical_ext}"

    ext = Path(raw_name).suffix.lower()
    if ext:
        if ext not in _ALL_UPLOAD_EXTENSIONS:
            raise MediaValidationError(
                f"Unsupported file extension {ext!r}. Allowed: .png, .jpg, .jpeg, .webp, .mp4.",
                status_code=415,
            )
        if ext not in allowed_exts:
            raise MediaValidationError(
                f"File extension {ext!r} does not match declared MIME type {normalized_mime!r}.",
                status_code=415,
            )
        canonical_ext = ext
        sanitized_name = raw_name
    else:
        canonical_ext = allowed_exts[0]
        sanitized_name = f"{raw_name}{canonical_ext}"

    return normalized_mime, canonical_ext, sanitized_name


def compute_files_sha256(files: Sequence[Path]) -> str:
    """Compute a deterministic SHA-256 hex digest over one or more media files."""
    hasher = hashlib.sha256()
    for file_path in files:
        with file_path.open("rb") as f:
            while True:
                chunk = f.read(64 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
    return hasher.hexdigest()


def _resolve_media_files(media_path: str, dataset_dir: Path) -> list[Path]:
    raw_entries = [line.strip() for line in media_path.splitlines() if line.strip()]
    resolved: list[Path] = []
    for entry in raw_entries:
        candidates = [
            dataset_dir / entry,
            dataset_dir / "media" / entry,
            Path(entry),
        ]
        found = next((c for c in candidates if c.is_file()), None)
        if found is None:
            raise FileNotFoundError(
                f"Media file not found for entry {entry!r} under {dataset_dir}"
            )
        resolved.append(found)
    return resolved


def _is_retryable_rate_or_transient_error(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError):
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        msg = str(exc).upper()
        if code in (429, 500, 502, 503, 504):
            return True
        if "RESOURCE_EXHAUSTED" in status or "RESOURCE_EXHAUSTED" in msg or "429" in msg:
            return True
        if "UNAVAILABLE" in status or "OVERLOADED" in msg:
            return True
        return False
    msg = str(exc).upper()
    return any(tok in msg for tok in ("429", "RESOURCE_EXHAUSTED", "TIMED OUT", "TIMEOUT"))


def _is_model_unavailable_error(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError):
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        msg = str(exc).upper()
        if code in (400, 404) and ("MODEL" in msg or "NOT_FOUND" in status or "NOT FOUND" in msg):
            return True
    return False


def _extract_retry_delay_seconds(exc: Exception) -> float | None:
    m = re.search(r"retry\s*(?:in|delay)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*s", str(exc), re.I)
    if m:
        return float(m.group(1))
    return None


def _load_env_vars(env_file: Path | None = None) -> None:
    target = env_file or (_REPO_ROOT / ".env")
    if target.is_file():
        load_dotenv(target, override=False)


def get_configured_media_models() -> list[str]:
    _load_env_vars()
    raw = os.environ.get("GEMINI_MEDIA_MODELS", "").strip()
    if not raw:
        return list(_DEFAULT_MEDIA_MODELS)
    models = [m.strip() for m in raw.split(",") if m.strip()]
    return models or list(_DEFAULT_MEDIA_MODELS)


class MediaInspector:
    """Inspects image and video creatives via Gemini with disk cache, fallback, and backoff."""

    def __init__(
        self,
        *,
        dataset_dir: str | Path = _DEFAULT_DATASET_DIR,
        cache_path: str | Path = _DEFAULT_CACHE_PATH,
        usage_tracker: UsageTracker | None = None,
        models: Sequence[str] | None = None,
        max_retries_per_model: int = 3,
        base_backoff_sec: float = 2.0,
        max_backoff_sec: float = 32.0,
        api_key: str | None = None,
    ) -> None:
        _load_env_vars()
        self.dataset_dir = Path(dataset_dir)
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.usage_tracker = usage_tracker or UsageTracker()
        self.models = list(models) if models is not None else get_configured_media_models()
        self.max_retries_per_model = max_retries_per_model
        self.base_backoff_sec = base_backoff_sec
        self.max_backoff_sec = max_backoff_sec
        self._explicit_api_key = api_key
        self._client: genai.Client | None = None
        self._cache_lock = threading.Lock()
        self._cache: dict[str, dict[str, Any]] = self._load_cache()

    def _get_client(self) -> genai.Client:
        if self._client is None:
            _load_env_vars()
            key = self._explicit_api_key or os.environ.get("GEMINI_API_KEY")
            if not key or not key.strip() or key.strip() in _PLACEHOLDER_API_KEYS:
                raise RuntimeError(
                    "GEMINI_API_KEY is not set in environment or .env"
                )
            self._client = genai.Client(
                api_key=key.strip(),
                http_options=types.HttpOptions(api_version="v1beta", timeout=12000),
            )
        return self._client

    def _load_cache(self) -> dict[str, dict[str, Any]]:
        if not self.cache_path.is_file():
            return {}
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_cache_locked(self) -> None:
        tmp_path = self.cache_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(self._cache, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, self.cache_path)

    def _build_prompt(
        self,
        *,
        ad_id: str,
        media_kind: str,
        ad_copy: str | None,
        cta: str | None,
        prompt_segment_hint: str,
    ) -> str:
        lines = [
            "You are inspecting a real marketing creative asset for an advertising agency review.",
            "Report ONLY facts directly observable in the media (visuals, on-screen text, audio/voiceover, and exact scene timestamps).",
            "Do not invent metrics or details that are not visible or audible.",
            f"Ad ID: {ad_id}",
            f"Media kind: {media_kind}",
        ]
        if ad_copy:
            lines.append(f"Companion ad copy (context only): {ad_copy}")
        if cta:
            lines.append(f"Companion CTA button (context only): {cta}")

        lines.append(
            "Return concise structured JSON with:\n"
            "1. visual_elements: concrete objects, people, UI/product shots, setting, and framing.\n"
            "2. visible_headlines_and_text: exact headlines, captions, offers, or overlays visible inside the creative.\n"
            "3. visible_cta: call-to-action visible in the media itself (or null if none).\n"
            "4. creative_language: primary language of text/speech in the creative (e.g., English, Hindi, Vietnamese, Spanish, Korean).\n"
            "5. audio_or_voiceover_summary: brief summary of spoken words/audio for videos (or null for images).\n"
            "6. timestamped_scenes: for videos, exact MM:SS–MM:SS scene descriptions (start_mm_ss, end_mm_ss, description, on_screen_text, cta_visible); empty list for images.\n"
            "7. segment_window_analysis: if segment windows are provided below, describe exactly what appears and happens in each window.\n"
            "8. concise_summary: 1-2 sentence takeaway on the creative's hook, product demo timing, and clarity."
        )
        if prompt_segment_hint:
            lines.append(
                "Pay special attention to these video_segment_metrics windows and describe the exact scenes in each:\n"
                + prompt_segment_hint
            )
        return "\n\n".join(lines)

    def _prepare_media_contents(
        self,
        client: genai.Client,
        files: list[Path],
    ) -> tuple[list[Any], list[str]]:
        """Build multimodal parts (inline bytes <15MB, client.files.upload >=15MB)."""
        parts: list[Any] = []
        uploaded_names: list[str] = []
        for path in files:
            mime_type = _guess_mime_type(path)
            size_bytes = path.stat().st_size
            if size_bytes < _INLINE_SIZE_LIMIT_BYTES:
                raw_bytes = path.read_bytes()
                parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime_type))
            else:
                uploaded = client.files.upload(
                    file=str(path),
                    config=types.UploadFileConfig(
                        mime_type=mime_type,
                        display_name=path.name,
                    ),
                )
                uploaded_names.append(uploaded.name)
                while getattr(getattr(uploaded, "state", None), "name", str(getattr(uploaded, "state", ""))) == "PROCESSING":
                    time.sleep(2.0)
                    uploaded = client.files.get(name=uploaded.name)
                state_name = getattr(getattr(uploaded, "state", None), "name", str(getattr(uploaded, "state", "")))
                if state_name == "FAILED":
                    raise RuntimeError(
                        f"Gemini Files API processing failed for {path}: {uploaded}"
                    )
                parts.append(uploaded)
        return parts, uploaded_names

    def _generate_with_fallback(
        self,
        *,
        client: genai.Client,
        contents: list[Any],
        case_id: str | None,
        ad_id: str,
    ) -> tuple[CreativeInspectionResult, str, dict[str, int]]:
        last_exc: Exception | None = None
        for model_name in self.models:
            for attempt in range(self.max_retries_per_model):
                t0 = time.perf_counter()
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            temperature=0.1,
                            response_mime_type="application/json",
                            response_schema=CreativeInspectionResult,
                        ),
                    )
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    usage_ev = self.usage_tracker.record_genai_response(
                        component="media_inspector",
                        model=model_name,
                        response=response,
                        case_id=case_id,
                        ad_id=ad_id,
                        latency_ms=latency_ms,
                    )
                    parsed = getattr(response, "parsed", None)
                    if isinstance(parsed, CreativeInspectionResult):
                        result = parsed
                    else:
                        result = CreativeInspectionResult.model_validate_json(response.text)
                    usage_dict = {
                        "input_tokens": usage_ev["input_tokens"],
                        "output_tokens": usage_ev["output_tokens"],
                        "total_tokens": usage_ev["total_tokens"],
                    }
                    return result, model_name, usage_dict
                except Exception as exc:
                    last_exc = exc
                    if _is_model_unavailable_error(exc):
                        break
                    if _is_retryable_rate_or_transient_error(exc):
                        if attempt + 1 < self.max_retries_per_model:
                            suggested = _extract_retry_delay_seconds(exc)
                            backoff = min(
                                self.max_backoff_sec,
                                self.base_backoff_sec * (2**attempt),
                            )
                            delay = max(suggested or 0.0, backoff) + random.uniform(0.0, 0.5)
                            time.sleep(delay)
                            continue
                        break
                    raise
        raise RuntimeError(
            f"All configured Gemini media models failed ({self.models}): {last_exc}"
        ) from last_exc

    @staticmethod
    def _empty_inspection_result(*, ad_id: str, cta: str | None) -> dict[str, Any]:
        return {
            "ad_id": ad_id,
            "media_path": "",
            "segment_hint": "",
            "cache_hit": True,
            "model": None,
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            "inspection": {
                "media_kind": "image",
                "visual_elements": [],
                "visible_headlines_and_text": [],
                "visible_cta": cta,
                "creative_language": "unknown",
                "audio_or_voiceover_summary": None,
                "timestamped_scenes": [],
                "segment_window_analysis": [],
                "concise_summary": "Text-only ad (no attached image or video).",
            },
        }

    def _inspect_files(
        self,
        *,
        ad_id: str,
        media_path_label: str,
        cache_key: str,
        seg_key: str,
        seg_prompt: str,
        files_resolver: Callable[[], list[Path]],
        ad_copy: str | None = None,
        cta: str | None = None,
        case_id: str | None = None,
        force_refresh: bool = False,
        use_cache: bool = True,
        files_sha256: str | None = None,
    ) -> dict[str, Any]:
        if use_cache and not force_refresh:
            with self._cache_lock:
                cached = self._cache.get(cache_key)
                if cached is not None:
                    self.usage_tracker.record(
                        component="media_inspector",
                        model=cached.get("model") or "cache",
                        input_tokens=0,
                        output_tokens=0,
                        total_tokens=0,
                        case_id=case_id,
                        ad_id=ad_id,
                        cache_hit=True,
                    )
                    entry = dict(cached)
                    entry["cache_hit"] = True
                    if files_sha256 is not None and "sha256" not in entry:
                        entry["sha256"] = files_sha256
                    return entry

        files = files_resolver()
        if len(files) > 1:
            media_kind = "carousel"
        elif files[0].suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"):
            media_kind = "video"
        else:
            media_kind = "image"

        client = self._get_client()
        uploaded_names: list[str] = []
        try:
            media_parts, uploaded_names = self._prepare_media_contents(client, files)
            prompt = self._build_prompt(
                ad_id=ad_id,
                media_kind=media_kind,
                ad_copy=ad_copy,
                cta=cta,
                prompt_segment_hint=seg_prompt,
            )
            contents = [*media_parts, prompt]
            result, used_model, usage_dict = self._generate_with_fallback(
                client=client,
                contents=contents,
                case_id=case_id,
                ad_id=ad_id,
            )
        finally:
            for remote_name in uploaded_names:
                try:
                    client.files.delete(name=remote_name)
                except Exception:
                    pass

        record: dict[str, Any] = {
            "cache_key": cache_key,
            "ad_id": ad_id,
            "media_path": media_path_label,
            "segment_hint": seg_key,
            "file_sizes_bytes": [p.stat().st_size for p in files],
            "model": used_model,
            "usage": usage_dict,
            "inspection": result.model_dump(),
        }
        if files_sha256 is not None:
            record["sha256"] = files_sha256

        if use_cache:
            with self._cache_lock:
                self._cache[cache_key] = record
                self._save_cache_locked()

        output = dict(record)
        output["cache_hit"] = False
        return output

    def inspect_creative(
        self,
        *,
        ad_id: str,
        media_path: str,
        segment_hint: str | Sequence[Mapping[str, Any]] | None = None,
        ad_copy: str | None = None,
        cta: str | None = None,
        case_id: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Inspect an image, carousel, or MP4 creative with disk cache."""
        if not media_path or not media_path.strip():
            return self._empty_inspection_result(ad_id=ad_id, cta=cta)

        seg_key, seg_prompt = normalize_segment_hint(segment_hint)
        cleaned_media_path = media_path.strip()
        cache_key = make_cache_key(ad_id, cleaned_media_path, seg_key)
        return self._inspect_files(
            ad_id=ad_id,
            media_path_label=cleaned_media_path,
            cache_key=cache_key,
            seg_key=seg_key,
            seg_prompt=seg_prompt,
            files_resolver=lambda: _resolve_media_files(cleaned_media_path, self.dataset_dir),
            ad_copy=ad_copy,
            cta=cta,
            case_id=case_id,
            force_refresh=force_refresh,
            use_cache=True,
        )

    def inspect(
        self,
        media_path: str | Path,
        *,
        ad_id: str | None = None,
        segment_hint: str | Sequence[Mapping[str, Any]] | None = None,
        ad_copy: str | None = None,
        cta: str | None = None,
        case_id: str | None = None,
        force_refresh: bool = False,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Inspect a local image, carousel, or MP4 creative file on demand.

        Returns structured inspection output including ``timestamped_scenes``,
        ``visible_cta``, ``visible_headlines_and_text``, and ``creative_language``
        under ``result["inspection"]``.
        """
        if isinstance(media_path, Path):
            if not media_path.is_file():
                raise FileNotFoundError(f"Media file not found: {media_path}")
            files = [media_path]
            raw_media_label = str(media_path)
        else:
            if not media_path or not media_path.strip():
                return self._empty_inspection_result(
                    ad_id=(ad_id.strip() if ad_id and ad_id.strip() else "custom_media"),
                    cta=cta,
                )
            raw_media_label = media_path.strip()
            files = _resolve_media_files(raw_media_label, self.dataset_dir)

        seg_key, seg_prompt = normalize_segment_hint(segment_hint)
        files_sha256 = compute_files_sha256(files)
        explicit_ad_id = ad_id.strip() if ad_id and ad_id.strip() else None
        effective_ad_id = explicit_ad_id or f"upload_{files_sha256[:12]}"
        cache_media_id = raw_media_label if explicit_ad_id else f"sha256:{files_sha256}"
        cache_key = make_cache_key(effective_ad_id, cache_media_id, seg_key)

        return self._inspect_files(
            ad_id=effective_ad_id,
            media_path_label=raw_media_label,
            cache_key=cache_key,
            seg_key=seg_key,
            seg_prompt=seg_prompt,
            files_resolver=lambda: files,
            ad_copy=ad_copy,
            cta=cta,
            case_id=case_id,
            force_refresh=force_refresh,
            use_cache=use_cache,
            files_sha256=files_sha256,
        )
