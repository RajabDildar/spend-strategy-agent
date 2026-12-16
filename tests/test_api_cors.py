#!/usr/bin/env python3
"""Offline API tests for FastAPI CORS_ORIGINS configuration and preflight enforcement."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.app import create_app  # noqa: E402
from backend.api.deps import AppSettings  # noqa: E402


def _build_env_app(tmp_dir: Path, cors_origins: str | None) -> TestClient:
    saved_cors = os.environ.get("CORS_ORIGINS")
    saved_spend_cors = os.environ.get("SPEND_CORS_ORIGINS")
    saved_dataset = os.environ.get("SPEND_DATASET_DIR")
    saved_traces = os.environ.get("SPEND_TRACES_DIR")
    saved_cache = os.environ.get("SPEND_CACHE_PATH")
    try:
        if cors_origins is None:
            os.environ.pop("CORS_ORIGINS", None)
        else:
            os.environ["CORS_ORIGINS"] = cors_origins
        os.environ.pop("SPEND_CORS_ORIGINS", None)
        os.environ["SPEND_DATASET_DIR"] = str(tmp_dir / "dataset")
        os.environ["SPEND_TRACES_DIR"] = str(tmp_dir / "traces")
        os.environ["SPEND_CACHE_PATH"] = str(tmp_dir / "cache" / "creative_cache.json")

        settings = AppSettings.from_env()
        app = create_app(settings=settings)
        return TestClient(app)
    finally:
        for key, prev in (
            ("CORS_ORIGINS", saved_cors),
            ("SPEND_CORS_ORIGINS", saved_spend_cors),
            ("SPEND_DATASET_DIR", saved_dataset),
            ("SPEND_TRACES_DIR", saved_traces),
            ("SPEND_CACHE_PATH", saved_cache),
        ):
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev


def test_default_cors_accepts_localhost_3000_and_rejects_unconfigured() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        with _build_env_app(Path(tmp), cors_origins=None) as client:
            # Allowed default origin: GET
            ok_get = client.get(
                "/api/v1/health",
                headers={"Origin": "http://localhost:3000"},
            )
            assert ok_get.status_code == 200
            assert ok_get.headers.get("access-control-allow-origin") == "http://localhost:3000"

            # Allowed default origin: OPTIONS preflight for POST + Content-Type
            ok_preflight = client.options(
                "/api/v1/allocate/stream",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert ok_preflight.status_code == 200
            assert ok_preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"
            allow_methods = ok_preflight.headers.get("access-control-allow-methods", "")
            for method in ("GET", "POST", "OPTIONS"):
                assert method in allow_methods

            # Rejected unconfigured origin: GET omits allow-origin header
            bad_get = client.get(
                "/api/v1/health",
                headers={"Origin": "https://untrusted.example.com"},
            )
            assert bad_get.status_code == 200
            assert "access-control-allow-origin" not in bad_get.headers

            # Rejected unconfigured origin: OPTIONS preflight fails with 400
            bad_preflight = client.options(
                "/api/v1/allocate/stream",
                headers={
                    "Origin": "https://untrusted.example.com",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert bad_preflight.status_code == 400
            assert "access-control-allow-origin" not in bad_preflight.headers

            # Allowed default origin: OPTIONS preflight for POST /api/v1/media/upload
            media_preflight = client.options(
                "/api/v1/media/upload",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert media_preflight.status_code == 200
            assert media_preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"

            # Disallowed HTTP method on preflight (DELETE)
            bad_method = client.options(
                "/api/v1/allocate/stream",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "DELETE",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert bad_method.status_code == 400

            # Disallowed header on preflight
            bad_header = client.options(
                "/api/v1/allocate/stream",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "X-Custom-Forbidden",
                },
            )
            assert bad_header.status_code == 400

    print("[PASS] Default CORS_ORIGINS accepts http://localhost:3000 and rejects untrusted origins.")


def test_comma_separated_cors_origins_env() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        configured = "http://localhost:3000, https://spend-strategy-ui.vercel.app/"
        with _build_env_app(Path(tmp), cors_origins=configured) as client:
            for allowed_origin in (
                "http://localhost:3000",
                "https://spend-strategy-ui.vercel.app",
            ):
                resp = client.get(
                    "/api/v1/health",
                    headers={"Origin": allowed_origin},
                )
                assert resp.status_code == 200
                assert resp.headers.get("access-control-allow-origin") == allowed_origin

            rejected = client.options(
                "/api/v1/health",
                headers={
                    "Origin": "https://other-preview.vercel.app",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert rejected.status_code == 400
            assert "access-control-allow-origin" not in rejected.headers

    print("[PASS] Comma-separated CORS_ORIGINS parsing and origin enforcement passed.")


if __name__ == "__main__":
    test_default_cors_accepts_localhost_3000_and_rejects_unconfigured()
    test_comma_separated_cors_origins_env()
