#!/usr/bin/env python3
"""Smoke test for MediaInspector on sample or synthetic demo creative assets."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATASET_DIR = Path(os.environ.get("SPEND_DATASET_DIR", str(ROOT / "dataset")))

from tools.db_tools import DatasetStore, load_marketing_requests  # noqa: E402
from tools.media_inspector import MediaInspector  # noqa: E402
from tools.usage_tracker import UsageTracker  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Smoke check MediaInspector against sample or synthetic demo creatives."
    )
    parser.add_argument(
        "--dataset-dir",
        default=str(DATASET_DIR),
        help="Path to dataset directory (default: dataset/).",
    )
    args = parser.parse_args(argv)
    dataset_dir = Path(args.dataset_dir)

    if not dataset_dir.is_dir() or not (dataset_dir / "ads.sqlite").is_file():
        print(
            f"Dataset not found or incomplete at {dataset_dir}.\n"
            "Run `python3 scripts/seed_demo_data.py` first to generate a synthetic demo dataset.",
            file=sys.stderr,
        )
        return 1

    store = DatasetStore(dataset_dir)
    sample_csv = dataset_dir / "sample_marketing_requests.csv"
    demo_csv = dataset_dir / "marketing_requests.csv"

    if sample_csv.is_file():
        sample_reqs = {r["case_id"]: r for r in load_marketing_requests(sample_csv)}
        if "case_01" in sample_reqs:
            ctx = store.build_case_context(sample_reqs["case_01"])
            video_ad = next(a for a in ctx["client_ads"] if a["ad_id"] == "ad_13")
            video_segs = [
                s for s in ctx["video_segment_metrics"] if s.get("ad_id") == "ad_13"
            ]
            image_ad = next(a for a in ctx["peer_ads"] if a["ad_id"] == "ad_17")

            tracker = UsageTracker()
            inspector = MediaInspector(dataset_dir=dataset_dir, usage_tracker=tracker)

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
            return 0

    if not demo_csv.is_file():
        print(
            f"Requests CSV not found in {dataset_dir}.\n"
            "Run `python3 scripts/seed_demo_data.py` first to generate a synthetic demo dataset.",
            file=sys.stderr,
        )
        return 1

    demo_reqs = {r["case_id"]: r for r in load_marketing_requests(demo_csv)}
    if "demo_03" not in demo_reqs:
        print(
            f"Neither sample case_01 nor demo_03 found in {dataset_dir}.\n"
            "Run `python3 scripts/seed_demo_data.py` first to generate a synthetic demo dataset.",
            file=sys.stderr,
        )
        return 1

    ctx = store.build_case_context(demo_reqs["demo_03"])
    media_ads = [a for a in ctx["client_ads"] if a.get("media_paths")]
    if not media_ads:
        print(
            f"No attached creatives found for demo_03 in {dataset_dir}.\n"
            "Run `python3 scripts/seed_demo_data.py --force` to regenerate demo media.",
            file=sys.stderr,
        )
        return 1

    tracker = UsageTracker()
    inspector = MediaInspector(dataset_dir=dataset_dir, usage_tracker=tracker)
    for idx, ad in enumerate(media_ads[:2], 1):
        print(f"=== {idx}. Inspecting Demo Creative (demo_03 {ad['ad_id']}) ===")
        res = inspector.inspect_creative(
            ad_id=ad["ad_id"],
            media_path=ad["media_path"],
            ad_copy=ad.get("ad_copy"),
            cta=ad.get("cta"),
            case_id="demo_03",
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))

    first_ad = media_ads[0]
    print("\n=== 3. Re-querying Creative from Persistent Disk Cache ===")
    cached_res = inspector.inspect_creative(
        ad_id=first_ad["ad_id"],
        media_path=first_ad["media_path"],
        ad_copy=first_ad.get("ad_copy"),
        cta=first_ad.get("cta"),
        case_id="demo_03",
    )
    assert cached_res["cache_hit"] is True, "Expected cache hit on second call!"
    print(
        f"Cache hit verified for key={cached_res['cache_key']} | "
        f"model={cached_res['model']} | cached_usage={cached_res['usage']}"
    )
    print("\n=== 4. Usage Tracker Summary ===")
    print(json.dumps(tracker.summarize(num_requests=1), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
