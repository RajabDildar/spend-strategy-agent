#!/usr/bin/env python3
"""Offline tests for custom media upload, MediaInspector.inspect(), MIME/size validation, and safe serving."""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.app import create_app  # noqa: E402
from backend.api.deps import AppSettings  # noqa: E402
from scripts.seed_demo_data import _make_synthetic_png, seed_demo_dataset  # noqa: E402
from tools.media_inspector import (  # noqa: E402
    MAX_MEDIA_UPLOAD_BYTES,
    CreativeInspectionResult,
    MediaInspector,
    TimestampedScene,
)
from tools.usage_tracker import UsageTracker  # noqa: E402

_MINIMAL_PNG = _make_synthetic_png(16, 16, bg_rgb=(240, 240, 240), accent_rgb=(30, 80, 200))
_MINIMAL_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
_MINIMAL_WEBP = b"RIFF\x18\x00\x00\x00WEBP" + b"VP8 \x0c\x00\x00\x00" + (b"\x00" * 12)
_MINIMAL_MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"\x00" * 16)


def _make_settings(tmp_path: Path, dataset_dir: Path | None = None) -> AppSettings:
    ds_dir = dataset_dir or (tmp_path / "dataset")
    traces_dir = tmp_path / "traces"
    cache_path = tmp_path / "cache" / "creative_cache.json"
    usage_log = traces_dir / "usage_log.jsonl"
    uploads_dir = tmp_path / "uploads"
    return AppSettings(
        dataset_dir=ds_dir,
        traces_dir=traces_dir,
        cache_path=cache_path,
        usage_log_path=usage_log,
        uploads_dir=uploads_dir,
        rate_limit_enabled=False,
    )


def _hash_sqlite_files(dataset_dir: Path) -> dict[str, str]:
    return {
        db.name: hashlib.sha256(db.read_bytes()).hexdigest()
        for db in sorted(dataset_dir.glob("*.sqlite"))
    }


def _make_fake_media_client(
    *,
    calls_counter: dict[str, int] | None = None,
    files_uploaded: list[str] | None = None,
    files_deleted: list[str] | None = None,
    video_result: bool = False,
) -> SimpleNamespace:
    class _FakeFiles:
        def upload(self, *, file: str, config: object) -> SimpleNamespace:
            if files_uploaded is not None:
                files_uploaded.append(file)
            return SimpleNamespace(
                name="files/uploaded_mock_1",
                state=SimpleNamespace(name="ACTIVE"),
            )

        def get(self, *, name: str) -> SimpleNamespace:
            return SimpleNamespace(name=name, state=SimpleNamespace(name="ACTIVE"))

        def delete(self, *, name: str) -> None:
            if files_deleted is not None:
                files_deleted.append(name)

    class _FakeModels:
        def generate_content(self, *, model: str, contents: list[Any], config: object) -> SimpleNamespace:
            if calls_counter is not None:
                calls_counter["n"] += 1
            prompt_text = str(contents[-1]) if contents else ""
            is_video = video_result or ("Media kind: video" in prompt_text)
            if is_video:
                parsed = CreativeInspectionResult(
                    media_kind="video",
                    visual_elements=["product demo", "mobile app checkout"],
                    visible_headlines_and_text=["Save 20% Today", "Free 2-Day Shipping"],
                    visible_cta="Shop Now",
                    creative_language="English",
                    audio_or_voiceover_summary="Narrator explains the 20% offer.",
                    timestamped_scenes=[
                        TimestampedScene(
                            start_mm_ss="00:00",
                            end_mm_ss="00:03",
                            description="Opening product close-up",
                            on_screen_text=["Save 20% Today"],
                            cta_visible=None,
                        ),
                        TimestampedScene(
                            start_mm_ss="00:03",
                            end_mm_ss="00:06",
                            description="Checkout flow and CTA end-card",
                            on_screen_text=["Free 2-Day Shipping"],
                            cta_visible="Shop Now",
                        ),
                    ],
                    segment_window_analysis=[],
                    concise_summary="Clear product hook followed by offer and CTA at 00:03.",
                )
            else:
                parsed = CreativeInspectionResult(
                    media_kind="image",
                    visual_elements=["hero product shot", "blue accent banner"],
                    visible_headlines_and_text=["Order Ahead in Seconds"],
                    visible_cta="Install Now",
                    creative_language="Spanish",
                    audio_or_voiceover_summary=None,
                    timestamped_scenes=[],
                    segment_window_analysis=[],
                    concise_summary="Clean static banner with clear Install Now CTA.",
                )
            return SimpleNamespace(
                parsed=parsed,
                text=parsed.model_dump_json(),
                usage_metadata=SimpleNamespace(
                    prompt_token_count=320,
                    candidates_token_count=90,
                    cached_content_token_count=0,
                    thoughts_token_count=0,
                    total_token_count=410,
                ),
            )

    return SimpleNamespace(files=_FakeFiles(), models=_FakeModels())


def test_media_inspector_inspect_method_and_caching() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        dataset_dir.mkdir(parents=True)
        cache_path = tmp_path / "cache" / "creative_cache.json"
        tracker = UsageTracker(log_path=tmp_path / "usage_log.jsonl")

        vid_a = tmp_path / "clip_a.mp4"
        vid_b = tmp_path / "clip_b_renamed.mp4"
        vid_a.write_bytes(_MINIMAL_MP4)
        vid_b.write_bytes(_MINIMAL_MP4)

        calls = {"n": 0}
        inspector = MediaInspector(
            dataset_dir=dataset_dir,
            cache_path=cache_path,
            usage_tracker=tracker,
            models=["gemini-2.5-flash"],
            api_key="dummy-key",
        )
        inspector._client = _make_fake_media_client(calls_counter=calls, video_result=True)

        first = inspector.inspect(vid_a, ad_copy="Winter trail pack", cta="Shop Now")
        assert calls["n"] == 1
        assert first["cache_hit"] is False
        assert first["model"] == "gemini-2.5-flash"
        assert first["sha256"] == hashlib.sha256(_MINIMAL_MP4).hexdigest()
        assert first["inspection"]["media_kind"] == "video"
        assert len(first["inspection"]["timestamped_scenes"]) == 2
        assert first["inspection"]["visible_cta"] == "Shop Now"
        assert first["inspection"]["visible_headlines_and_text"] == [
            "Save 20% Today",
            "Free 2-Day Shipping",
        ]
        assert first["inspection"]["creative_language"] == "English"

        # Identical content uploaded under a different path hits disk cache with 0 API calls
        inspector2 = MediaInspector(
            dataset_dir=dataset_dir,
            cache_path=cache_path,
            usage_tracker=tracker,
            models=["gemini-2.5-flash"],
            api_key="dummy-key",
        )
        inspector2._client = _make_fake_media_client(calls_counter=calls, video_result=True)
        second = inspector2.inspect(vid_b)
        assert calls["n"] == 1
        assert second["cache_hit"] is True
        assert second["inspection"]["timestamped_scenes"][1]["start_mm_ss"] == "00:03"

        # force_refresh=True bypasses disk cache
        refreshed = inspector2.inspect(vid_b, force_refresh=True)
        assert calls["n"] == 2
        assert refreshed["cache_hit"] is False

        # use_cache=False neither reads nor writes cache
        nocache = inspector2.inspect(vid_b, use_cache=False)
        assert calls["n"] == 3
        assert nocache["cache_hit"] is False

        try:
            inspector.inspect(tmp_path / "missing_file.mp4")
            raise AssertionError("Expected FileNotFoundError for missing file")
        except FileNotFoundError:
            pass

    print("[PASS] MediaInspector.inspect() and content-hash cache tests passed.")


def test_media_upload_formats_inspection_and_safe_serving() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        before_hashes = _hash_sqlite_files(dataset_dir)

        calls = {"n": 0}
        remote_uploads: list[str] = []
        remote_deletes: list[str] = []

        def inspector_factory(cfg: AppSettings, tracker: UsageTracker) -> MediaInspector:
            insp = MediaInspector(
                dataset_dir=cfg.dataset_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                models=["gemini-2.5-flash"],
                api_key="dummy-key",
            )
            insp._client = _make_fake_media_client(
                calls_counter=calls,
                files_uploaded=remote_uploads,
                files_deleted=remote_deletes,
            )
            return insp

        test_app = create_app(settings, media_inspector_factory=inspector_factory)
        with TestClient(test_app) as client:
            # 1. OpenAPI 3.1 contract includes media routes and schema
            spec = client.get("/openapi.json").json()
            assert "/api/v1/media/upload" in spec["paths"]
            assert "/api/v1/media/{filename}" in spec["paths"]
            assert "MediaUploadResponse" in spec["components"]["schemas"]

            # 2. Upload PNG, JPG (both image/jpeg and image/jpg), WEBP, and MP4
            cases = [
                ("banner.png", _MINIMAL_PNG, "image/png", "image/png", "image"),
                ("photo.jpg", _MINIMAL_JPEG, "image/jpeg", "image/jpeg", "image"),
                ("alias.jpg", _MINIMAL_JPEG + b"\x00", "image/jpg", "image/jpeg", "image"),
                ("hero.webp", _MINIMAL_WEBP, "image/webp", "image/webp", "image"),
                ("promo.mp4", _MINIMAL_MP4, "video/mp4", "video/mp4", "video"),
            ]
            for orig_name, payload, sent_mime, expected_mime, expected_kind in cases:
                resp = client.post(
                    "/api/v1/media/upload",
                    files={"file": (orig_name, payload, sent_mime)},
                    data={"ad_copy": "Limited time offer", "cta": "Shop Now"},
                )
                assert resp.status_code == 200, f"Upload failed for {orig_name}: {resp.text}"
                body = resp.json()
                assert body["mime_type"] == expected_mime
                assert body["size_bytes"] == len(payload)
                assert body["sha256"] == hashlib.sha256(payload).hexdigest()
                assert body["media_url"] == f"/api/v1/media/{body['filename']}"
                assert (settings.uploads_dir / body["filename"]).is_file()

                insp = body["inspection"]
                assert insp["media_kind"] == expected_kind
                assert insp["visible_cta"]
                assert isinstance(insp["visible_headlines_and_text"], list)
                assert len(insp["visible_headlines_and_text"]) >= 1
                assert insp["creative_language"] in ("English", "Spanish")
                if expected_kind == "video":
                    assert len(insp["timestamped_scenes"]) == 2
                    assert insp["timestamped_scenes"][1]["start_mm_ss"] == "00:03"

                # Serve uploaded file via GET /api/v1/media/{filename}
                served = client.get(body["media_url"])
                assert served.status_code == 200
                assert served.headers.get("content-type", "").startswith(expected_mime)
                assert served.headers.get("x-content-type-options") == "nosniff"
                assert served.content == payload

                if expected_kind == "video":
                    ranged = client.get(body["media_url"], headers={"Range": "bytes=0-7"})
                    assert ranged.status_code == 206
                    assert ranged.headers.get("accept-ranges") == "bytes"
                    assert ranged.content == payload[:8]

            # 3. Upload >15MB & <=20MB MP4 -> accepted and uses Gemini Files API upload branch
            large_mp4 = _MINIMAL_MP4 + (b"\x00" * (16 * 1024 * 1024))
            assert len(large_mp4) <= MAX_MEDIA_UPLOAD_BYTES
            large_resp = client.post(
                "/api/v1/media/upload",
                files={"file": ("large_promo.mp4", large_mp4, "video/mp4")},
            )
            assert large_resp.status_code == 200
            assert len(remote_uploads) == 1
            assert remote_deletes == ["files/uploaded_mock_1"]

            # 4. Serve seeded demo media files via basename, relative subpath, or media/ prefix
            expected_demo_bytes = (dataset_dir / "media" / "demo" / "creative_control.png").read_bytes()
            for demo_url in (
                "/api/v1/media/creative_control.png",
                "/api/v1/media/demo/creative_control.png",
                "/api/v1/media/media/demo/creative_control.png",
            ):
                demo_resp = client.get(demo_url)
                assert demo_resp.status_code == 200, f"Failed serving {demo_url}: {demo_resp.text}"
                assert demo_resp.headers.get("content-type", "").startswith("image/png")
                assert demo_resp.content == expected_demo_bytes

        assert before_hashes == _hash_sqlite_files(dataset_dir)

    print("[PASS] Media upload (png/jpg/webp/mp4, >15MB Files branch) and safe serving tests passed.")


def test_media_upload_mime_validation_and_size_cap_413() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = _make_settings(tmp_path)
        calls = {"n": 0}

        def inspector_factory(cfg: AppSettings, tracker: UsageTracker) -> MediaInspector:
            insp = MediaInspector(
                dataset_dir=cfg.dataset_dir,
                cache_path=cfg.cache_path,
                usage_tracker=tracker,
                models=["gemini-2.5-flash"],
                api_key="dummy-key",
            )
            insp._client = _make_fake_media_client(calls_counter=calls)
            return insp

        test_app = create_app(settings, media_inspector_factory=inspector_factory)
        with TestClient(test_app) as client:
            # 1. Disallowed MIME types -> HTTP 415
            disallowed_mime_cases = [
                ("notes.txt", b"hello world", "text/plain"),
                ("doc.pdf", b"%PDF-1.4\n", "application/pdf"),
                ("anim.gif", b"GIF89a", "image/gif"),
                ("vector.svg", b"<svg></svg>", "image/svg+xml"),
                ("blob.bin", _MINIMAL_PNG, "application/octet-stream"),
                ("clip.mov", _MINIMAL_MP4, "video/quicktime"),
            ]
            for name, content, mime in disallowed_mime_cases:
                r = client.post("/api/v1/media/upload", files={"file": (name, content, mime)})
                assert r.status_code == 415, f"Expected 415 for {name} ({mime}), got {r.status_code}"

            # 2. Extension vs MIME mismatch / disallowed extension -> HTTP 415 / 400
            r_mismatch = client.post(
                "/api/v1/media/upload",
                files={"file": ("clip.mp4", _MINIMAL_PNG, "image/png")},
            )
            assert r_mismatch.status_code == 415

            r_exe = client.post(
                "/api/v1/media/upload",
                files={"file": ("payload.exe", _MINIMAL_PNG, "image/png")},
            )
            assert r_exe.status_code == 415

            r_dotfile = client.post(
                "/api/v1/media/upload",
                files={"file": (".env", _MINIMAL_PNG, "image/png")},
            )
            assert r_dotfile.status_code == 400

            # 3. Spoofed magic bytes (text/HTML disguised as .png + image/png) -> HTTP 415
            r_spoof = client.post(
                "/api/v1/media/upload",
                files={"file": ("fake.png", b"GEMINI_API_KEY=not_an_image", "image/png")},
            )
            assert r_spoof.status_code == 415

            # 4. Empty payload -> HTTP 400
            r_empty = client.post(
                "/api/v1/media/upload",
                files={"file": ("empty.png", b"", "image/png")},
            )
            assert r_empty.status_code == 400

            # 4b. Invalid ad_id or malformed JSON segment_hint -> HTTP 400
            r_bad_ad = client.post(
                "/api/v1/media/upload",
                files={"file": ("banner.png", _MINIMAL_PNG, "image/png")},
                data={"ad_id": "../bad_ad"},
            )
            assert r_bad_ad.status_code == 400

            r_bad_seg = client.post(
                "/api/v1/media/upload",
                files={"file": ("banner.png", _MINIMAL_PNG, "image/png")},
                data={"segment_hint": "[not valid json"},
            )
            assert r_bad_seg.status_code == 400

            # 5. Oversized payload (> 20 MB) -> HTTP 413
            oversized = _MINIMAL_MP4 + (b"\x00" * (MAX_MEDIA_UPLOAD_BYTES + 1 - len(_MINIMAL_MP4)))
            assert len(oversized) == MAX_MEDIA_UPLOAD_BYTES + 1
            r_413 = client.post(
                "/api/v1/media/upload",
                files={"file": ("too_big.mp4", oversized, "video/mp4")},
            )
            assert r_413.status_code == 413
            assert "20 MB" in r_413.json()["detail"]

            assert calls["n"] == 0
            assert not settings.uploads_dir.exists() or not any(settings.uploads_dir.iterdir())

        # 6. Missing GEMINI_API_KEY returns HTTP 503 and cleans up orphan upload file
        no_key_app = create_app(settings)
        clean_env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
        with patch("tools.media_inspector._load_env_vars", return_value=None), patch.dict(
            os.environ, clean_env, clear=True
        ):
            with TestClient(no_key_app) as client:
                r_503 = client.post(
                    "/api/v1/media/upload",
                    files={"file": ("banner.png", _MINIMAL_PNG, "image/png")},
                )
                assert r_503.status_code == 503
                assert "GEMINI_API_KEY" in r_503.json()["detail"]
                assert not any(settings.uploads_dir.iterdir())

    print("[PASS] MIME validation, magic-byte check, HTTP 413 size cap, and cleanup tests passed.")


def test_media_get_path_traversal_protection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        assert seed_demo_dataset(dataset_dir) == 0
        settings = _make_settings(tmp_path, dataset_dir=dataset_dir)
        settings.uploads_dir.mkdir(parents=True, exist_ok=True)

        # Create a secret file outside uploads/ & dataset/media/ plus a symlink inside uploads/
        secret_file = tmp_path / "secret.png"
        secret_file.write_bytes(_MINIMAL_PNG)
        (tmp_path / ".env").write_text("GEMINI_API_KEY=secret\n", encoding="utf-8")
        (settings.uploads_dir / "notes.txt").write_text("not media", encoding="utf-8")

        symlink_target = settings.uploads_dir / "escape_symlink.png"
        symlink_target.symlink_to(secret_file)

        test_app = create_app(settings)
        with TestClient(test_app) as client:
            # 1. URL-normalized and percent-encoded traversal payloads -> HTTP 400 or 404
            traversal_urls = [
                "/api/v1/media/../../.env",
                "/api/v1/media/..%2F..%2F.env",
                "/api/v1/media/%2e%2e/%2e%2e/.env",
                "/api/v1/media/demo/..%2F..%2F..%2F.env",
                "/api/v1/media/..%5c..%5c.env",
                "/api/v1/media/..%252F..%252F.env",
                "/api/v1/media/secret.png",  # exists in tmp_path parent, not uploads/
                "/api/v1/media/escape_symlink.png",  # symlink resolving outside uploads/
                "/api/v1/media/notes.txt",  # non-media extension inside uploads/
                "/api/v1/media/.env",
                "/api/v1/media/nonexistent.png",
            ]
            for url in traversal_urls:
                resp = client.get(url)
                assert resp.status_code in (400, 404), (
                    f"Expected 400/404 for {url!r}, got {resp.status_code}"
                )
                assert "GEMINI_API_KEY" not in resp.text

            # Specifically assert encoded traversal & symlink escape return 400
            assert client.get("/api/v1/media/..%2F..%2F.env").status_code == 400
            assert client.get("/api/v1/media/escape_symlink.png").status_code == 400
            assert client.get("/api/v1/media/nonexistent.png").status_code == 404

        # 2. Raw ASGI check simulating unnormalized `curl --path-as-is /api/v1/media/../../.env`
        async def _call_raw_asgi(raw_path: str) -> int:
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": raw_path,
                "raw_path": raw_path.encode("utf-8"),
                "query_string": b"",
                "headers": [],
            }
            status_holder: list[int] = []

            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    status_holder.append(int(message["status"]))

            await test_app(scope, receive, send)
            return status_holder[0]

        assert asyncio.run(_call_raw_asgi("/api/v1/media/../../.env")) == 400
        assert asyncio.run(_call_raw_asgi("/api/v1/media/..%2F..%2F.env")) == 400

    print("[PASS] Media path traversal (../../.env, encoded, symlink) protection tests passed.")


if __name__ == "__main__":
    test_media_inspector_inspect_method_and_caching()
    test_media_upload_formats_inspection_and_safe_serving()
    test_media_upload_mime_validation_and_size_cap_413()
    test_media_get_path_traversal_protection()
