#!/usr/bin/env python3
"""Generate a self-contained synthetic demo dataset inside dataset/ (or --output-dir).

Creates all 8 SQLite databases matching tools/db_tools.py schemas, 4 markdown
campaign briefs, marketing_requests.csv (demo_01..demo_04), and 2 small synthetic
PNG ad creatives in media/demo/ with zero external data dependencies.
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sqlite3
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

DB_FILES = (
    "ads.sqlite",
    "case_scopes.sqlite",
    "ad_limits.sqlite",
    "delivery_report.sqlite",
    "outcome_reports.sqlite",
    "secondary_reports.sqlite",
    "ab_tests.sqlite",
    "video_segment_metrics.sqlite",
)

REQUEST_COLUMNS = (
    "case_id",
    "campaign_id",
    "question",
    "as_of",
    "decision_deadline",
    "budget_usd",
    "objective",
    "success_event",
    "outcome_value_usd",
    "incentive_cost_usd",
    "secondary_metric",
    "secondary_operator",
    "secondary_limit_pct",
)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    body = chunk_type + data
    return (
        struct.pack(">I", len(data))
        + body
        + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    )


def _make_synthetic_png(
    width: int,
    height: int,
    bg_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    *,
    stripe_banner: bool = False,
) -> bytes:
    """Create a minimal valid RGB PNG in pure stdlib."""
    rows: list[bytes] = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            is_border = x < 4 or x >= width - 4 or y < 4 or y >= height - 4
            is_banner = stripe_banner and (height // 3 <= y < (2 * height) // 3)
            is_badge = not stripe_banner and (
                width // 4 <= x < (3 * width) // 4
                and height // 3 <= y < (2 * height) // 3
            )
            r, g, b = accent_rgb if (is_border or is_banner or is_badge) else bg_rgb
            row.extend((r, g, b))
        rows.append(bytes(row))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _create_db(db_path: Path, ddl: str, insert_sql: str, rows: list[tuple[Any, ...]]) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(ddl)
        if rows:
            conn.executemany(insert_sql, rows)
        conn.commit()
    finally:
        conn.close()


def _seed_briefs(briefs_dir: Path) -> None:
    briefs_dir.mkdir(parents=True, exist_ok=True)
    briefs = {
        "demo_rollout.md": """# Northstar Coffee · Boston App Install Rollout

- **Campaign ID** `campaign_01`

## What the campaign is about

Drive first-time mobile app installs and paid pickup orders in Boston while keeping 7-day uninstall rates at or below 10%.

## Success criteria

- **Primary metric** Cost per first paid pickup order from an attributed install.
- **Qualifying outcome** A new user installs the app and completes a fulfilled pickup order within 72 hours.

## Budget

- **Total budget** USD 200.
- **Decision deadline** Within 48 hours of the reporting cutoff.
""",
        "demo_pending_window.md": """# CloudPulse · Trial Onboarding Safety Hold

- **Campaign ID** `campaign_02`

## What the campaign is about

Promote CloudPulse 7-day workspace trials in Chicago while monitoring 7-day refund rates.

## Success criteria

- **Primary metric** Cost per confirmed subscription.
- **Qualifying outcome** A trial signup converts to a confirmed paid subscription.

## Budget

- **Total budget** USD 150.
- **Decision deadline** Within 24 hours of the reporting cutoff.
""",
        "demo_ab_pooling.md": """# Summit Gear · Multi-Delivery Creative A/B Rollout

- **Campaign ID** `campaign_03`

## What the campaign is about

Compare a lifestyle control creative against a product-callout variant across multiple Seattle deliveries and inspect the creative images before scaling.

## Success criteria

- **Primary metric** Cost per first paid order.
- **Qualifying outcome** A new customer completes an attributed order that stays below the 10% 7-day return guardrail.

## Budget

- **Total budget** USD 160.
- **Decision deadline** Within 48 hours of the reporting cutoff.
""",
        "demo_effective_limits.md": """# LedgerFlow · Effective Spend Cap Schedule

- **Campaign ID** `campaign_04`

## What the campaign is about

Scale profitable Austin bookkeeping ads while strictly honoring active `effective_on <= as_of` spend caps and ignoring scheduled future cap increases.

## Success criteria

- **Primary metric** Cost per first paid order.
- **Qualifying outcome** A founder completes an attributed paid subscription with early cancellations at or below 10%.

## Budget

- **Total budget** USD 200.
- **Decision deadline** Within 48 hours of the reporting cutoff.
""",
    }
    for filename, content in briefs.items():
        (briefs_dir / filename).write_text(content, encoding="utf-8")


def _seed_media(media_dir: Path) -> None:
    demo_media = media_dir / "demo"
    demo_media.mkdir(parents=True, exist_ok=True)
    # 2 small synthetic PNG creatives for demo_03
    control_png = _make_synthetic_png(
        96, 64, bg_rgb=(235, 240, 245), accent_rgb=(60, 90, 120), stripe_banner=False
    )
    variant_png = _make_synthetic_png(
        96, 64, bg_rgb=(20, 35, 55), accent_rgb=(245, 165, 35), stripe_banner=True
    )
    (demo_media / "creative_control.png").write_bytes(control_png)
    (demo_media / "creative_variant.png").write_bytes(variant_png)


def _seed_requests_csv(csv_path: Path) -> None:
    rows = [
        {
            "case_id": "demo_01",
            "campaign_id": "campaign_01",
            "question": (
                "Compare the Boston ad variants visible at cutoff. Allocate the $200 budget "
                "respecting the 10% seven-day uninstall rate guardrail and scope spend cap, "
                "leaving any remainder unallocated."
            ),
            "as_of": "2026-06-10",
            "decision_deadline": "2026-06-12",
            "budget_usd": "200.0",
            "objective": "cost_per_outcome",
            "success_event": "first_paid_order",
            "outcome_value_usd": "",
            "incentive_cost_usd": "",
            "secondary_metric": "seven_day_uninstall_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": "10.0",
        },
        {
            "case_id": "demo_02",
            "campaign_id": "campaign_02",
            "question": (
                "Decide how much of the $150 budget can be booked on 2026-07-10 given the "
                "seven-day refund rate window status. Ignore any reports arriving after cutoff."
            ),
            "as_of": "2026-07-10",
            "decision_deadline": "2026-07-11",
            "budget_usd": "150.0",
            "objective": "cost_per_outcome",
            "success_event": "confirmed_subscription",
            "outcome_value_usd": "",
            "incentive_cost_usd": "",
            "secondary_metric": "seven_day_refund_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": "8.0",
        },
        {
            "case_id": "demo_03",
            "campaign_id": "campaign_03",
            "question": (
                "Analyze the completed multi-delivery A/B test by pooling raw spend, outcomes, "
                "and seven-day return counts across deliveries per arm. Inspect the attached "
                "creative images for both ads and allocate the $160 budget."
            ),
            "as_of": "2026-08-12",
            "decision_deadline": "2026-08-14",
            "budget_usd": "160.0",
            "objective": "cost_per_outcome",
            "success_event": "first_paid_order",
            "outcome_value_usd": "",
            "incentive_cost_usd": "",
            "secondary_metric": "seven_day_return_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": "10.0",
        },
        {
            "case_id": "demo_04",
            "campaign_id": "campaign_04",
            "question": (
                "Allocate the $200 Austin budget using only ad limits effective on or before "
                "2026-09-10, keeping future-dated cap increases separate."
            ),
            "as_of": "2026-09-10",
            "decision_deadline": "2026-09-12",
            "budget_usd": "200.0",
            "objective": "cost_per_outcome",
            "success_event": "first_paid_order",
            "outcome_value_usd": "",
            "incentive_cost_usd": "",
            "secondary_metric": "early_cancellation_rate",
            "secondary_operator": "<=",
            "secondary_limit_pct": "10.0",
        },
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(REQUEST_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _seed_databases(output_dir: Path) -> None:
    # 1. ads.sqlite
    _create_db(
        output_dir / "ads.sqlite",
        """
        CREATE TABLE "ads" (
            ad_id TEXT PRIMARY KEY NOT NULL,
            campaign_id TEXT NOT NULL,
            ad_copy TEXT,
            cta TEXT,
            media_path TEXT NOT NULL DEFAULT '',
            ad_source TEXT NOT NULL CHECK (ad_source IN ('campaign','peer')),
            brand TEXT NOT NULL,
            UNIQUE (campaign_id, ad_id)
        );
        """,
        "INSERT INTO ads VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("ad_demo_01", "campaign_01", "Skip the morning line—order ahead in seconds.", "Install Now", "", "campaign", "Northstar Coffee"),
            ("ad_demo_02", "campaign_01", "Freshly brewed coffee ready when you arrive.", "Install Now", "", "campaign", "Northstar Coffee"),
            ("ad_demo_peer_01", "campaign_01", "2x rewards on every weekday espresso.", "Order Now", "", "peer", "Rival Roasters"),
            ("ad_demo_03", "campaign_02", "Start your 7-day workspace trial with guided setup.", "Start Trial", "", "campaign", "CloudPulse"),
            ("ad_demo_04", "campaign_03", "Trail-ready packs built for daily commutes.", "Shop Now", "media/demo/creative_control.png", "campaign", "Summit Gear"),
            ("ad_demo_05", "campaign_03", "Save 20% on waterproof trail packs—free 2-day shipping.", "Shop Now", "media/demo/creative_variant.png", "campaign", "Summit Gear"),
            ("ad_demo_06", "campaign_04", "Automate monthly bookkeeping in 5 minutes.", "Get Started", "", "campaign", "LedgerFlow"),
            ("ad_demo_07", "campaign_04", "Tax-ready expense tracking for solo founders.", "Get Started", "", "campaign", "LedgerFlow"),
        ],
    )

    # 2. case_scopes.sqlite
    _create_db(
        output_dir / "case_scopes.sqlite",
        """
        CREATE TABLE case_scopes (
            scope_id TEXT PRIMARY KEY NOT NULL,
            case_id TEXT,
            country TEXT NOT NULL,
            region TEXT,
            audience TEXT NOT NULL,
            platform TEXT NOT NULL,
            channel TEXT NOT NULL,
            device TEXT,
            os TEXT,
            language TEXT,
            age_band TEXT,
            eligible INTEGER CHECK (eligible IN (0,1)),
            max_spend_usd REAL CHECK (max_spend_usd >= 0),
            CHECK (case_id IS NOT NULL AND eligible IS NOT NULL
                OR case_id IS NULL AND eligible IS NULL AND max_spend_usd IS NULL)
        );
        """,
        "INSERT INTO case_scopes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("scope_demo_01_a", "demo_01", "US", "Boston", "new mobile app prospects", "Meta", "instagram_feed", "mobile", "iOS", "en-US", "25-44", 1, 140.0),
            ("scope_demo_01_b", "demo_01", "US", "Seattle", "legacy unapproved retargeting", "Meta", "facebook_feed", "mobile", "iOS", "en-US", "25-44", 0, None),
            ("scope_demo_peer_01", None, "US", "Boston", "coffee commuters", "Meta", "instagram_feed", "mobile", "iOS", "en-US", "25-44", None, None),
            ("scope_demo_02_a", "demo_02", "US", "Chicago", "trial starters", "Meta", "facebook_feed", "desktop", "macOS", "en-US", "25-54", 1, 150.0),
            ("scope_demo_03_a", "demo_03", "US", "Seattle", "outdoor commuters", "Meta", "instagram_feed", "mobile", "iOS", "en-US", "25-44", 1, 160.0),
            ("scope_demo_04_a", "demo_04", "US", "Austin", "small business owners", "Meta", "instagram_feed", "mobile", "iOS", "en-US", "25-54", 1, 150.0),
        ],
    )

    # 3. ad_limits.sqlite
    _create_db(
        output_dir / "ad_limits.sqlite",
        """
        CREATE TABLE ad_limits (
            limit_id TEXT PRIMARY KEY NOT NULL,
            scope_id TEXT NOT NULL,
            ad_id TEXT NOT NULL,
            max_spend_usd REAL CHECK (max_spend_usd >= 0),
            remaining_capacity INTEGER CHECK (remaining_capacity >= 0),
            effective_on TEXT NOT NULL,
            reported_on TEXT NOT NULL,
            reason TEXT NOT NULL,
            CHECK (max_spend_usd IS NOT NULL OR remaining_capacity IS NOT NULL)
        );
        """,
        "INSERT INTO ad_limits VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("ad-limit_demo_01", "scope_demo_04_a", "ad_demo_06", 60.0, 15, "2026-09-08", "2026-09-08", "Active spend cap of $60 effective 2026-09-08."),
            ("ad-limit_demo_02", "scope_demo_04_a", "ad_demo_06", 150.0, 30, "2026-09-15", "2026-09-09", "Scheduled cap increase to $150 effective 2026-09-15 (future-dated at cutoff)."),
        ],
    )

    # 4. delivery_report.sqlite
    _create_db(
        output_dir / "delivery_report.sqlite",
        """
        CREATE TABLE delivery_report (
            delivery_id TEXT PRIMARY KEY NOT NULL,
            scope_id TEXT NOT NULL,
            delivery_date TEXT NOT NULL,
            impressions INTEGER NOT NULL CHECK (impressions >= 0),
            clicks INTEGER NOT NULL CHECK (clicks >= 0),
            interactions INTEGER CHECK (interactions >= 0),
            video_starts INTEGER CHECK (video_starts >= 0),
            spend_usd REAL NOT NULL CHECK (spend_usd >= 0),
            ad_id TEXT NOT NULL
        );
        """,
        "INSERT INTO delivery_report VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # demo_01: ad_demo_01 is cheaper ($4/order) but fails safety (15% > 10%); ad_demo_02 passes ($6.25/order, 5% <= 10%)
            ("deliv_demo_01", "scope_demo_01_a", "2026-06-01", 8000, 200, 260, None, 100.0, "ad_demo_01"),
            ("deliv_demo_02", "scope_demo_01_a", "2026-06-01", 7500, 180, 220, None, 100.0, "ad_demo_02"),
            ("deliv_demo_peer_01", "scope_demo_peer_01", "2026-06-01", 6200, 140, 175, None, 80.0, "ad_demo_peer_01"),
            # demo_02: pending observation window at as_of=2026-07-10
            ("deliv_demo_03", "scope_demo_02_a", "2026-07-05", 6000, 150, 190, None, 90.0, "ad_demo_03"),
            # demo_03: multi-delivery A/B test (Simpson's paradox pooling check)
            ("deliv_demo_04a", "scope_demo_03_a", "2026-08-01", 3000, 75, 95, None, 40.0, "ad_demo_04"),
            ("deliv_demo_04b", "scope_demo_03_a", "2026-08-02", 5500, 145, 180, None, 80.0, "ad_demo_04"),
            ("deliv_demo_05a", "scope_demo_03_a", "2026-08-01", 1800, 48, 62, None, 20.0, "ad_demo_05"),
            ("deliv_demo_05b", "scope_demo_03_a", "2026-08-02", 7200, 210, 265, None, 100.0, "ad_demo_05"),
            # demo_04: active vs future-dated effective_on ad_limits
            ("deliv_demo_06", "scope_demo_04_a", "2026-09-01", 6400, 165, 210, None, 80.0, "ad_demo_06"),
            ("deliv_demo_07", "scope_demo_04_a", "2026-09-01", 6800, 170, 215, None, 90.0, "ad_demo_07"),
        ],
    )

    # 5. outcome_reports.sqlite
    _create_db(
        output_dir / "outcome_reports.sqlite",
        """
        CREATE TABLE outcome_reports (
            report_id TEXT PRIMARY KEY NOT NULL,
            delivery_id TEXT NOT NULL,
            event TEXT NOT NULL,
            stage TEXT NOT NULL CHECK (stage IN ('funnel','outcome')),
            count INTEGER CHECK (count >= 0),
            reported_on TEXT NOT NULL,
            settles_on TEXT,
            measurement_definition TEXT,
            CHECK (settles_on IS NULL OR (count IS NULL AND settles_on >= reported_on)),
            UNIQUE (delivery_id,event,reported_on)
        );
        """,
        "INSERT INTO outcome_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("out_demo_01", "deliv_demo_01", "first_paid_order", "outcome", 25, "2026-06-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_02", "deliv_demo_02", "first_paid_order", "outcome", 16, "2026-06-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_peer_01", "deliv_demo_peer_01", "first_paid_order", "outcome", 14, "2026-06-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_03", "deliv_demo_03", "confirmed_subscription", "outcome", 18, "2026-07-08", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_04a", "deliv_demo_04a", "first_paid_order", "outcome", 5, "2026-08-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_04b", "deliv_demo_04b", "first_paid_order", "outcome", 15, "2026-08-05", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_05a", "deliv_demo_05a", "first_paid_order", "outcome", 4, "2026-08-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_05b", "deliv_demo_05b", "first_paid_order", "outcome", 26, "2026-08-05", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_06", "deliv_demo_06", "first_paid_order", "outcome", 20, "2026-09-04", None, "Signed 72-hour attribution reconciliation"),
            ("out_demo_07", "deliv_demo_07", "first_paid_order", "outcome", 15, "2026-09-04", None, "Signed 72-hour attribution reconciliation"),
        ],
    )

    # 6. secondary_reports.sqlite
    _create_db(
        output_dir / "secondary_reports.sqlite",
        """
        CREATE TABLE secondary_reports (
            report_id TEXT PRIMARY KEY NOT NULL,
            delivery_id TEXT NOT NULL,
            metric TEXT NOT NULL,
            numerator INTEGER CHECK (numerator BETWEEN 0 AND denominator),
            denominator INTEGER CHECK (denominator >= 0),
            window_days INTEGER NOT NULL CHECK (window_days >= 0),
            reported_on TEXT NOT NULL,
            settles_on TEXT,
            CHECK (numerator IS NULL OR denominator IS NOT NULL),
            CHECK (settles_on IS NULL OR (numerator IS NULL AND settles_on >= reported_on)),
            UNIQUE (delivery_id,metric,reported_on)
        );
        """,
        "INSERT INTO secondary_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("sec_demo_01", "deliv_demo_01", "seven_day_uninstall_rate", 6, 40, 7, "2026-06-09", None),
            ("sec_demo_02", "deliv_demo_02", "seven_day_uninstall_rate", 2, 40, 7, "2026-06-09", None),
            ("sec_demo_peer_01", "deliv_demo_peer_01", "seven_day_uninstall_rate", 2, 30, 7, "2026-06-09", None),
            # demo_02: visible report settles_on=2026-07-12 (> as_of=2026-07-10), plus post-cutoff report excluded by reported_on <= as_of
            ("sec_demo_03", "deliv_demo_03", "seven_day_refund_rate", None, 25, 7, "2026-07-08", "2026-07-12"),
            ("sec_demo_03_post", "deliv_demo_03", "seven_day_refund_rate", 1, 25, 7, "2026-07-12", None),
            # demo_03: arm_01 pooled = (1+2)/(10+40)=6.0%; arm_02 pooled = (2+2)/(10+40)=8.0% (vs naive avg 12.5%)
            ("sec_demo_04a", "deliv_demo_04a", "seven_day_return_rate", 1, 10, 7, "2026-08-10", None),
            ("sec_demo_04b", "deliv_demo_04b", "seven_day_return_rate", 2, 40, 7, "2026-08-10", None),
            ("sec_demo_05a", "deliv_demo_05a", "seven_day_return_rate", 2, 10, 7, "2026-08-10", None),
            ("sec_demo_05b", "deliv_demo_05b", "seven_day_return_rate", 2, 40, 7, "2026-08-10", None),
            # demo_04
            ("sec_demo_06", "deliv_demo_06", "early_cancellation_rate", 2, 40, 7, "2026-09-09", None),
            ("sec_demo_07", "deliv_demo_07", "early_cancellation_rate", 2, 50, 7, "2026-09-09", None),
        ],
    )

    # 7. ab_tests.sqlite
    _create_db(
        output_dir / "ab_tests.sqlite",
        """
        CREATE TABLE "ab_tests" (
            comparison_id TEXT NOT NULL,
            arm_id TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            assignment_method TEXT NOT NULL,
            changed_element TEXT NOT NULL,
            held_fixed TEXT NOT NULL,
            reported_on TEXT NOT NULL,
            PRIMARY KEY (comparison_id,arm_id,delivery_id)
        );
        """,
        "INSERT INTO ab_tests VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "ab-test_demo_01",
                "arm_01",
                "deliv_demo_04a",
                "50/50 randomized auction split across Seattle outdoor commuters.",
                "Lifestyle creative image (creative_control.png) vs product-callout banner (creative_variant.png).",
                "Audience, CTA, placement, and total arm spend ($120 per arm).",
                "2026-08-10",
            ),
            (
                "ab-test_demo_01",
                "arm_01",
                "deliv_demo_04b",
                "50/50 randomized auction split across Seattle outdoor commuters.",
                "Lifestyle creative image (creative_control.png) vs product-callout banner (creative_variant.png).",
                "Audience, CTA, placement, and total arm spend ($120 per arm).",
                "2026-08-10",
            ),
            (
                "ab-test_demo_01",
                "arm_02",
                "deliv_demo_05a",
                "50/50 randomized auction split across Seattle outdoor commuters.",
                "Lifestyle creative image (creative_control.png) vs product-callout banner (creative_variant.png).",
                "Audience, CTA, placement, and total arm spend ($120 per arm).",
                "2026-08-10",
            ),
            (
                "ab-test_demo_01",
                "arm_02",
                "deliv_demo_05b",
                "50/50 randomized auction split across Seattle outdoor commuters.",
                "Lifestyle creative image (creative_control.png) vs product-callout banner (creative_variant.png).",
                "Audience, CTA, placement, and total arm spend ($120 per arm).",
                "2026-08-10",
            ),
        ],
    )

    # 8. video_segment_metrics.sqlite (schema matching tools/db_tools.py)
    _create_db(
        output_dir / "video_segment_metrics.sqlite",
        """
        CREATE TABLE video_segment_metrics (
            segment_report_id TEXT PRIMARY KEY NOT NULL,
            delivery_id TEXT NOT NULL,
            segment_start_ms INTEGER NOT NULL CHECK (segment_start_ms >= 0),
            segment_end_ms INTEGER NOT NULL CHECK (segment_end_ms > segment_start_ms),
            playbacks_at_start INTEGER NOT NULL CHECK (playbacks_at_start >= 0),
            playbacks_at_end INTEGER NOT NULL CHECK (playbacks_at_end BETWEEN 0 AND playbacks_at_start),
            cta_clicks INTEGER CHECK (cta_clicks >= 0),
            reported_on TEXT NOT NULL
        );
        """,
        "INSERT INTO video_segment_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [],
    )


def seed_demo_dataset(output_dir: Path, *, force: bool = False) -> int:
    """Seed the synthetic demo dataset into output_dir."""
    if output_dir.exists():
        if not output_dir.is_dir():
            print(
                f"Error: target path {output_dir} exists and is not a directory.",
                file=sys.stderr,
            )
            return 1
        if any(output_dir.iterdir()):
            if not force:
                print(
                    f"Refusing to overwrite non-empty directory {output_dir}. "
                    "Pass --force to overwrite existing contents.",
                    file=sys.stderr,
                )
                return 1
            for db_name in DB_FILES:
                db_file = output_dir / db_name
                if db_file.exists():
                    db_file.unlink()
            req_file = output_dir / "marketing_requests.csv"
            if req_file.exists():
                req_file.unlink()
            for subdir in ("campaign_briefs", "media"):
                sub_path = output_dir / subdir
                if sub_path.exists():
                    shutil.rmtree(sub_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    _seed_briefs(output_dir / "campaign_briefs")
    _seed_media(output_dir / "media")
    _seed_requests_csv(output_dir / "marketing_requests.csv")
    _seed_databases(output_dir)

    print(
        f"Seeded synthetic demo dataset in {output_dir} "
        "(4 cases: demo_01..demo_04, 8 SQLite DBs, 4 briefs, 2 PNG creatives)."
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed a self-contained synthetic demo dataset for spend-strategy-agent."
    )
    parser.add_argument(
        "--output-dir",
        default=str(REPO_ROOT / "dataset"),
        help="Target dataset directory (default: dataset/).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing non-empty target directory.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return seed_demo_dataset(Path(args.output_dir), force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
