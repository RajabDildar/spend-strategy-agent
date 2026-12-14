#!/usr/bin/env python3
"""Smoke test for MediaInspector on 1 image and 1 video from case_01 (Starbucks / campaign_03)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET_DIR = ROOT / "dataset"

from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402
from tools.media_inspector import MediaInspector  # noqa: E402
from tools.usage_tracker import UsageTracker  # noqa: E402


def main() -> None:
    store = DatasetStore(DATASET_DIR)
    sample_reqs = {
        r["case_id"]: r
        for r in load_marketing_requests(DATASET_DIR / "sample_marketing_requests.csv")
    }
    ctx = store.build_case_context(sample_reqs["case_01"])

    # Video from case_01 (ad_13 Starbucks scheduled-pickup MP4 + video_segment_metrics)
    video_ad = next(a for a in ctx["client_ads"] if a["ad_id"] == "ad_13")
    video_segs = [
        s for s in ctx["video_segment_metrics"] if s.get("ad_id") == "ad_13"
    ]

    # Image from case_01's campaign_03 (peer ad ad_17 Dunkin JPG)
    image_ad = next(
        a for a in ctx["peer_ads"] if a["ad_id"] == "ad_17"
    )

    tracker = UsageTracker()
    inspector = MediaInspector(dataset_dir=DATASET_DIR, usage_tracker=tracker)

    print("=== 1. Inspecting Image (case_01 peer ad_17) ===")
    img_res = inspector.inspect_creative(
        ad_id=image_ad["ad_id"],
        media_path=image_ad["media_path"],
        ad_copy=image_ad.get("ad_copy"),
        cta=image_ad.get("cta"),
        case_id="case_01",
    )
    print(json.dumps(img_res, indent=2, ensure_ascii=False))

    print("\n=== 2. Inspecting Video (case_01 client ad_13 with video_segment_metrics) ===")
    vid_res = inspector.inspect_creative(
        ad_id=video_ad["ad_id"],
        media_path=video_ad["media_path"],
        segment_hint=video_segs,
        ad_copy=video_ad.get("ad_copy"),
        cta=video_ad.get("cta"),
        case_id="case_01",
    )
    print(json.dumps(vid_res, indent=2, ensure_ascii=False))

    print("\n=== 3. Re-querying Video from Persistent Disk Cache ===")
    vid_cached = inspector.inspect_creative(
        ad_id=video_ad["ad_id"],
        media_path=video_ad["media_path"],
        segment_hint=video_segs,
        ad_copy=video_ad.get("ad_copy"),
        cta=video_ad.get("cta"),
        case_id="case_01",
    )
    assert vid_cached["cache_hit"] is True, "Expected cache hit on second call!"
    print(
        f"Cache hit verified for key={vid_cached['cache_key']} | "
        f"model={vid_cached['model']} | cached_usage={vid_cached['usage']}"
    )

    print("\n=== 4. Usage Tracker Summary ===")
    print(json.dumps(tracker.summarize(num_requests=1), indent=2))


if __name__ == "__main__":
    main()
