"""Custom media upload, on-demand multimodal inspection, and safe media serving endpoints."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from backend.api.deps import (
    AppSettings,
    MediaInspectorFactory,
    get_media_inspector_factory,
    get_settings,
    get_usage_tracker,
)
from backend.api.models import MediaUploadResponse, MediaUsageModel, RateLimitErrorResponse
from backend.api.rate_limit import enforce_upload_rate_limit
from tools.media_inspector import (
    ALLOWED_SERVED_MEDIA_EXTENSIONS,
    MAX_MEDIA_UPLOAD_BYTES,
    MediaInspector,
    MediaValidationError,
    guess_media_mime_type,
    validate_media_magic_bytes,
    validate_upload_metadata,
)
from tools.usage_tracker import UsageTracker

router = APIRouter(prefix="/api/v1", tags=["media"])

_CHUNK_SIZE_BYTES = 64 * 1024  # 64 KB
_HTTP_413_STATUS = getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
_SAFE_AD_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


def _sanitize_ad_id(raw_ad_id: str | None) -> str | None:
    if raw_ad_id is None:
        return None
    cleaned = raw_ad_id.strip()
    if not cleaned:
        return None
    if (
        len(cleaned) > 128
        or not _SAFE_AD_ID_RE.fullmatch(cleaned)
        or ".." in cleaned
        or cleaned.startswith(".")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid ad_id format: {raw_ad_id!r}",
        )
    return cleaned


def _parse_segment_hint(raw_hint: str | None) -> str | Sequence[Mapping[str, Any]] | None:
    if raw_hint is None:
        return None
    cleaned = raw_hint.strip()
    if not cleaned:
        return None
    if cleaned.startswith("["):
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid JSON in segment_hint: {exc}",
            ) from exc
        if isinstance(parsed, list) and all(
            isinstance(item, Mapping)
            and "segment_start_ms" in item
            and "segment_end_ms" in item
            for item in parsed
        ):
            return parsed
    return cleaned


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an UploadFile in chunks, rejecting payloads exceeding max_bytes with HTTP 413."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(_CHUNK_SIZE_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=_HTTP_413_STATUS,
                detail=(
                    f"Uploaded file exceeds maximum allowed size of "
                    f"{max_bytes // (1024 * 1024)} MB ({max_bytes} bytes)."
                ),
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _build_safe_upload_target(
    uploads_dir: Path,
    sanitized_original_name: str,
    canonical_ext: str,
    payload: bytes,
) -> tuple[Path, str, str, bool]:
    """Resolve and atomically write uploaded media bytes inside uploads_dir.

    Returns ``(target_path, stored_filename, sha256_hex, created_new)``.
    """
    uploads_root = uploads_dir.resolve()
    uploads_root.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256(payload).hexdigest()
    raw_stem = Path(sanitized_original_name).stem
    safe_stem = _SAFE_STEM_RE.sub("_", raw_stem).strip("_-")[:48] or "creative"

    stored_filename = f"{digest[:16]}_{safe_stem}{canonical_ext}"
    target_path = (uploads_root / stored_filename).resolve()
    if not target_path.is_relative_to(uploads_root):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid upload target path.",
        )

    if target_path.is_file():
        existing_digest = hashlib.sha256(target_path.read_bytes()).hexdigest()
        if existing_digest == digest:
            return target_path, stored_filename, digest, False
        stored_filename = f"{digest[:16]}_{uuid4().hex[:6]}_{safe_stem}{canonical_ext}"
        target_path = (uploads_root / stored_filename).resolve()
        if not target_path.is_relative_to(uploads_root):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid upload target path.",
            )

    fd, tmp_name = tempfile.mkstemp(prefix=".upload_", suffix=".tmp", dir=str(uploads_root))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(payload)
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return target_path, stored_filename, digest, True


def _save_and_inspect_sync(
    *,
    settings: AppSettings,
    usage_tracker: UsageTracker,
    inspector: MediaInspector,
    payload: bytes,
    sanitized_original_name: str,
    canonical_ext: str,
    normalized_mime: str,
    ad_id: str | None,
    ad_copy: str | None,
    cta: str | None,
    segment_hint: str | Sequence[Mapping[str, Any]] | None,
    force_refresh: bool,
) -> MediaUploadResponse:
    target_path, stored_filename, digest, created_new = _build_safe_upload_target(
        settings.uploads_dir,
        sanitized_original_name,
        canonical_ext,
        payload,
    )
    try:
        result = inspector.inspect(
            target_path,
            ad_id=ad_id,
            segment_hint=segment_hint,
            ad_copy=ad_copy,
            cta=cta,
            force_refresh=force_refresh,
        )
    except RuntimeError as exc:
        if created_new:
            target_path.unlink(missing_ok=True)
        msg = str(exc)
        if "GEMINI_API_KEY" in msg:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=msg,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Multimodal media inspection failed: {msg}",
        ) from exc
    except Exception as exc:
        if created_new:
            target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Multimodal media inspection failed: {exc}",
        ) from exc

    return MediaUploadResponse(
        filename=stored_filename,
        original_filename=sanitized_original_name,
        media_url=f"/api/v1/media/{stored_filename}",
        mime_type=normalized_mime,
        size_bytes=len(payload),
        sha256=digest,
        ad_id=result.get("ad_id"),
        model=result.get("model"),
        cache_hit=bool(result.get("cache_hit", False)),
        usage=MediaUsageModel.model_validate(result.get("usage") or {}),
        inspection=result["inspection"],
    )


def _validate_relative_media_segments(raw_filename: str) -> list[str]:
    """Validate and split a requested media path, rejecting all traversal patterns."""
    if not raw_filename or not raw_filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Media filename must not be empty.",
        )

    candidates = [raw_filename]
    current = raw_filename
    for _ in range(2):
        decoded = unquote(current)
        if decoded == current:
            break
        candidates.append(decoded)
        current = decoded

    for variant in candidates:
        if "\x00" in variant or "\\" in variant or ":" in variant:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid media path: {raw_filename!r}",
            )
        if variant.startswith("/"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Absolute media path is not allowed: {raw_filename!r}",
            )
        parts = variant.split("/")
        if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid path segment in media request: {raw_filename!r}",
            )

    final_parts = candidates[-1].split("/")
    ext = Path(final_parts[-1]).suffix.lower()
    if ext not in ALLOWED_SERVED_MEDIA_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported media file extension: {ext or '(none)'}",
        )
    return final_parts


def _check_containment_and_file(candidate: Path, root: Path) -> Path | None:
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Access outside permitted media directories is forbidden.",
        )
    if resolved.is_file():
        return resolved
    return None


def _resolve_media_for_serving(raw_filename: str, settings: AppSettings) -> Path:
    """Safely resolve a requested media file from uploads/ or dataset/media/."""
    parts = _validate_relative_media_segments(raw_filename)
    rel_path = Path(*parts)

    uploads_root = settings.uploads_dir.resolve()
    found = _check_containment_and_file(uploads_root / rel_path, uploads_root)
    if found is not None:
        return found

    dataset_media_root = (settings.dataset_dir / "media").resolve()
    dataset_rel_candidates = [rel_path]
    if parts[0] == "media" and len(parts) > 1:
        dataset_rel_candidates.append(Path(*parts[1:]))

    for sub_rel in dataset_rel_candidates:
        found = _check_containment_and_file(dataset_media_root / sub_rel, dataset_media_root)
        if found is not None:
            return found

    if len(parts) == 1 and dataset_media_root.is_dir():
        demo_found = _check_containment_and_file(
            dataset_media_root / "demo" / parts[0],
            dataset_media_root,
        )
        if demo_found is not None:
            return demo_found

        for match in sorted(dataset_media_root.rglob(parts[0])):
            matched = _check_containment_and_file(match, dataset_media_root)
            if matched is not None:
                return matched

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Media file not found: {raw_filename!r}",
    )


@router.post(
    "/media/upload",
    response_model=MediaUploadResponse,
    summary="Upload an image or short MP4 creative and inspect it via MediaInspector",
    dependencies=[Depends(enforce_upload_rate_limit)],
    responses={
        429: {
            "description": "Public-demo per-IP upload quota exceeded",
            "model": RateLimitErrorResponse,
        }
    },
)
async def upload_media(
    file: UploadFile = File(..., description="Creative image (png, jpg, webp) or MP4 video (max 20 MB)"),
    ad_id: str | None = Form(default=None, description="Optional ad identifier for cache/context"),
    ad_copy: str | None = Form(default=None, description="Optional companion ad copy context"),
    cta: str | None = Form(default=None, description="Optional companion CTA context"),
    segment_hint: str | None = Form(
        default=None,
        description="Optional video segment window hint (plain text or JSON segment list)",
    ),
    force_refresh: bool = Form(default=False, description="Bypass creative cache if true"),
    settings: AppSettings = Depends(get_settings),
    usage_tracker: UsageTracker = Depends(get_usage_tracker),
    inspector_factory: MediaInspectorFactory = Depends(get_media_inspector_factory),
) -> MediaUploadResponse:
    """Validate an uploaded creative asset, persist it under uploads/, and run MediaInspector.inspect()."""
    try:
        cleaned_ad_id = _sanitize_ad_id(ad_id)
        parsed_segment_hint = _parse_segment_hint(segment_hint)
        try:
            normalized_mime, canonical_ext, sanitized_original_name = validate_upload_metadata(
                file.filename,
                file.content_type,
            )
        except MediaValidationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        payload = await _read_upload_bounded(file, MAX_MEDIA_UPLOAD_BYTES)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded media file is empty.",
            )

        if not validate_media_magic_bytes(payload, normalized_mime):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=(
                    f"File header bytes do not match declared MIME type {normalized_mime!r}."
                ),
            )
    finally:
        await file.close()

    cleaned_ad_copy = ad_copy.strip() if ad_copy and ad_copy.strip() else None
    cleaned_cta = cta.strip() if cta and cta.strip() else None
    inspector = await asyncio.to_thread(inspector_factory, settings, usage_tracker)

    return await asyncio.to_thread(
        _save_and_inspect_sync,
        settings=settings,
        usage_tracker=usage_tracker,
        inspector=inspector,
        payload=payload,
        sanitized_original_name=sanitized_original_name,
        canonical_ext=canonical_ext,
        normalized_mime=normalized_mime,
        ad_id=cleaned_ad_id,
        ad_copy=cleaned_ad_copy,
        cta=cleaned_cta,
        segment_hint=parsed_segment_hint,
        force_refresh=force_refresh,
    )


@router.get(
    "/media/{filename:path}",
    summary="Serve local demo or uploaded creative media files safely",
    responses={
        200: {
            "description": "Media asset bytes",
            "content": {
                "image/png": {},
                "image/jpeg": {},
                "image/webp": {},
                "video/mp4": {},
            },
        }
    },
)
async def get_media_file(
    filename: str,
    settings: AppSettings = Depends(get_settings),
) -> FileResponse:
    """Safely serve uploaded or dataset creative files with strict path-traversal protection."""
    resolved = await asyncio.to_thread(_resolve_media_for_serving, filename, settings)
    return FileResponse(
        path=resolved,
        media_type=guess_media_mime_type(resolved),
        headers={"X-Content-Type-Options": "nosniff"},
    )
