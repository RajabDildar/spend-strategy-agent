#!/usr/bin/env python3
"""Offline unit tests for media_inspector fallback/backoff, >15MB upload branch, and usage tracking."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.media_inspector import (  # noqa: E402
    CreativeInspectionResult,
    MediaInspector,
    TimestampedScene,
    make_cache_key,
    normalize_segment_hint,
)
from tools.usage_tracker import UsageTracker  # noqa: E402


class _FakeRateLimitError(Exception):
    def __init__(self, msg: str = "429 RESOURCE_EXHAUSTED") -> None:
        super().__init__(msg)
        self.code = 429
        self.status = "RESOURCE_EXHAUSTED"


def test_segment_hint_and_cache_key() -> None:
    segs = [
        {"segment_start_ms": 3000, "segment_end_ms": 4000, "playbacks_at_start": 690, "playbacks_at_end": 580, "cta_clicks": 36},
        {"segment_start_ms": 0, "segment_end_ms": 3000, "playbacks_at_start": 1180, "playbacks_at_end": 690, "cta_clicks": 14},
    ]
    k1, hint1 = normalize_segment_hint(segs)
    k2, _ = normalize_segment_hint(list(reversed(segs)))
    assert k1 == "00:00-00:03|00:03-00:04"
    assert k1 == k2
    assert "3000ms–4000ms" in hint1
    assert make_cache_key("ad_13", "media/a.mp4", k1) == '["ad_13","media/a.mp4","00:00-00:03|00:03-00:04"]'


def test_fallback_backoff_and_large_upload_branch() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        dataset_dir = tmp_path / "dataset"
        (dataset_dir / "media" / "test").mkdir(parents=True)
        img_file = dataset_dir / "media" / "test" / "large.mp4"
        img_file.write_bytes(b"0" * 64)

        cache_path = tmp_path / "creative_cache.json"
        usage_path = tmp_path / "usage_log.jsonl"
        tracker = UsageTracker(log_path=usage_path)

        calls: list[str] = []
        deleted: list[str] = []
        poll_count = {"n": 0}

        class _FakeFiles:
            def upload(self, *, file: str, config: object) -> SimpleNamespace:
                return SimpleNamespace(name="files/fake123", state=SimpleNamespace(name="PROCESSING"))

            def get(self, *, name: str) -> SimpleNamespace:
                poll_count["n"] += 1
                state = "ACTIVE" if poll_count["n"] >= 2 else "PROCESSING"
                return SimpleNamespace(name=name, state=SimpleNamespace(name=state))

            def delete(self, *, name: str) -> None:
                deleted.append(name)

        class _FakeModels:
            def generate_content(self, *, model: str, contents: list, config: object) -> SimpleNamespace:
                calls.append(model)
                if model == "model-a":
                    raise _FakeRateLimitError("429 RESOURCE_EXHAUSTED retry in 0.01s")
                parsed = CreativeInspectionResult(
                    media_kind="video",
                    visual_elements=["phone app screen"],
                    visible_headlines_and_text=["Order ahead"],
                    visible_cta="Install Now",
                    creative_language="English",
                    audio_or_voiceover_summary="Upbeat background music",
                    timestamped_scenes=[
                        TimestampedScene(
                            start_mm_ss="00:00",
                            end_mm_ss="00:03",
                            description="Barista pours iced coffee",
                            on_screen_text=[],
                            cta_visible=None,
                        )
                    ],
                    segment_window_analysis=["00:00-00:03 shows barista prep"],
                    concise_summary="Product demo appears after 3s.",
                )
                return SimpleNamespace(
                    parsed=parsed,
                    text=parsed.model_dump_json(),
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=1200,
                        candidates_token_count=150,
                        cached_content_token_count=0,
                        thoughts_token_count=0,
                        total_token_count=1350,
                    ),
                )

        fake_client = SimpleNamespace(files=_FakeFiles(), models=_FakeModels())
        inspector = MediaInspector(
            dataset_dir=dataset_dir,
            cache_path=cache_path,
            usage_tracker=tracker,
            models=["model-a", "model-b"],
            max_retries_per_model=2,
            base_backoff_sec=0.001,
            max_backoff_sec=0.01,
            api_key="dummy-key",
        )
        inspector._client = fake_client

        with patch("tools.media_inspector._INLINE_SIZE_LIMIT_BYTES", 10), patch(
            "tools.media_inspector.time.sleep", return_value=None
        ):
            res = inspector.inspect_creative(
                ad_id="ad_999",
                media_path="media/test/large.mp4",
                segment_hint=[{"segment_start_ms": 0, "segment_end_ms": 3000}],
            )

        assert calls == ["model-a", "model-a", "model-b"]
        assert poll_count["n"] == 2
        assert deleted == ["files/fake123"]
        assert res["model"] == "model-b"
        assert res["cache_hit"] is False
        assert res["usage"] == {"input_tokens": 1200, "output_tokens": 150, "total_tokens": 1350}

        # Reload from disk in fresh instance -> must hit disk cache with 0 API calls
        inspector2 = MediaInspector(
            dataset_dir=dataset_dir,
            cache_path=cache_path,
            usage_tracker=tracker,
            models=["model-a", "model-b"],
            api_key="dummy-key",
        )
        res2 = inspector2.inspect_creative(
            ad_id="ad_999",
            media_path="media/test/large.mp4",
            segment_hint=[{"segment_start_ms": 0, "segment_end_ms": 3000}],
        )
        assert res2["cache_hit"] is True
        assert res2["inspection"]["visible_cta"] == "Install Now"
        summary = tracker.summarize(num_requests=1)
        assert summary["total_model_calls"] == 1
        assert summary["total_tokens"] == 1350
        print("[PASS] Offline media_inspector unit tests passed.")


if __name__ == "__main__":
    test_segment_hint_and_cache_key()
    test_fallback_backoff_and_large_upload_branch()
