#!/usr/bin/env python3
"""Read-only dataset inspection utility for dataset/ SQLite databases, CSVs, and media assets."""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import os
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = Path(os.environ.get("SPEND_DATASET_DIR", str(ROOT / "dataset")))


def _check_dataset_ready(dataset_dir: Path) -> bool:
    if not dataset_dir.is_dir():
        return False
    has_sqlite = any(dataset_dir.glob("*.sqlite"))
    has_requests = (dataset_dir / "marketing_requests.csv").is_file()
    return has_sqlite and has_requests


def inspect_sqlite_dbs() -> None:
    print("=" * 80)
    print("1. SQLITE DATABASES IN dataset/")
    print("=" * 80)
    db_paths = sorted(DATASET_DIR.glob("*.sqlite"))
    print(f"Found {len(db_paths)} SQLite databases: {[p.name for p in db_paths]}\n")

    for db_path in db_paths:
        print("-" * 80)
        print(f"DATABASE: {db_path.name} ({db_path.stat().st_size} bytes)")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        tables = [
            row[0]
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        print(f"Tables ({len(tables)}): {tables}")

        for table in tables:
            ddl_row = cur.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            ddl = ddl_row[0] if ddl_row else ""
            row_count = cur.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            cols_info = cur.execute(f'PRAGMA table_info("{table}")').fetchall()
            fks = cur.execute(f'PRAGMA foreign_key_list("{table}")').fetchall()
            col_names = [c["name"] for c in cols_info]

            print(f"\n  Table: {table} | Row count: {row_count}")
            print(f"  Columns ({len(col_names)}): {col_names}")
            print(f"  DDL: {ddl}")
            if fks:
                print(f"  Declared FKs: {[dict(fk) for fk in fks]}")
            else:
                print("  Declared FKs: []")

            sample_rows = cur.execute(f'SELECT * FROM "{table}" LIMIT 2').fetchall()
            print("  Sample rows (up to 2):")
            for idx, r in enumerate(sample_rows, 1):
                print(f"    Row {idx}: {json.dumps(dict(r), ensure_ascii=False)}")

            # Check date-like columns and null/distinct diagnostics
            date_cols = [
                c
                for c in col_names
                if any(
                    kw in c.lower()
                    for kw in ("date", "as_of", "window", "day", "time", "start", "end", "cutoff")
                )
            ]
            if date_cols:
                print(f"  Date/window-related columns: {date_cols}")
                for dc in date_cols:
                    stats = cur.execute(
                        f'SELECT COUNT(*), COUNT("{dc}"), MIN("{dc}"), MAX("{dc}"), COUNT(DISTINCT "{dc}") FROM "{table}"'
                    ).fetchone()
                    null_cnt = stats[0] - stats[1]
                    distinct_vals = []
                    if stats[4] <= 12:
                        distinct_vals = [
                            x[0]
                            for x in cur.execute(
                                f'SELECT DISTINCT "{dc}" FROM "{table}" ORDER BY "{dc}"'
                            ).fetchall()
                        ]
                    print(
                        f"    - {dc}: non_null={stats[1]}, nulls={null_cnt}, min={stats[2]!r}, max={stats[3]!r}, distinct={stats[4]}"
                        + (f", values={distinct_vals}" if distinct_vals else "")
                    )

        conn.close()
        print()


def inspect_request_csvs() -> None:
    print("=" * 80)
    print("2. MARKETING REQUEST CSVs")
    print("=" * 80)
    for csv_name in ["sample_marketing_requests.csv", "marketing_requests.csv"]:
        path = DATASET_DIR / csv_name
        if not path.is_file():
            print(f"\nFile: {csv_name} (not present, skipping)")
            continue
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            rows = list(reader)

        print(f"\nFile: {csv_name}")
        print(f"Row count: {len(rows)}")
        print(f"Columns ({len(fieldnames)}): {fieldnames}")

        for col in ["objective", "secondary_metric", "secondary_operator"]:
            if col in fieldnames:
                counts = Counter(r[col] for r in rows)
                print(f"  Distinct {col} ({len(counts)}): {dict(sorted(counts.items()))}")
            else:
                print(f"  Column {col} NOT FOUND")

        # Additional diagnostics on dates, nulls, sample rows, and special columns
        for col in fieldnames:
            empty_cnt = sum(1 for r in rows if r[col] == "" or r[col] is None)
            if empty_cnt > 0:
                print(f"  Null/empty count for {col}: {empty_cnt}/{len(rows)}")
        if "as_of" in fieldnames:
            as_of_vals = sorted(set(r["as_of"] for r in rows))
            print(f"  as_of range: min={as_of_vals[0]!r}, max={as_of_vals[-1]!r}, distinct={len(as_of_vals)}")
        for extra_col in ["primary_metric", "primary_unit", "secondary_unit", "secondary_limit", "request_type", "test_budget_usd", "decision_deadline"]:
            if extra_col in fieldnames:
                vals = Counter(r[extra_col] for r in rows)
                if len(vals) <= 15:
                    print(f"  Distinct {extra_col}: {dict(sorted(vals.items()))}")
                else:
                    print(f"  Distinct {extra_col}: count={len(vals)}, sample={list(vals.keys())[:5]}")
        print("  First 2 rows:")
        for i, r in enumerate(rows[:2], 1):
            print(f"    Row {i}: {json.dumps(r, ensure_ascii=False)}")


def inspect_media() -> None:
    print("\n" + "=" * 80)
    print("3. MEDIA FILES IN dataset/media/")
    print("=" * 80)
    media_dir = DATASET_DIR / "media"
    all_files = sorted(p for p in media_dir.rglob("*") if p.is_file())
    ext_counts = Counter(p.suffix.lower() for p in all_files)

    images = []
    videos = []
    others = []

    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
    video_exts = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}

    for p in all_files:
        ext = p.suffix.lower()
        size = p.stat().st_size
        rel = str(p.relative_to(media_dir))
        if ext in image_exts:
            images.append((rel, size))
        elif ext in video_exts:
            videos.append((rel, size))
        else:
            mime, _ = mimetypes.guess_type(str(p))
            others.append((rel, size, mime))

    print(f"Total files in dataset/media/: {len(all_files)}")
    print(f"Extensions breakdown: {dict(sorted(ext_counts.items()))}")
    print(f"Images count: {len(images)} | Total size: {sum(s for _, s in images):,} bytes")
    print(f"Videos count: {len(videos)} | Total size: {sum(s for _, s in videos):,} bytes")
    if others:
        print(f"Other files count: {len(others)}: {others}")

    # Check unique filenames vs relative paths
    unique_basenames = len(set(p.name for p in all_files))
    print(f"Unique relative paths: {len(set(p.relative_to(media_dir) for p in all_files))}, Unique basenames: {unique_basenames}")

    # Check subdirectory distribution
    top_subdirs = Counter(p.relative_to(media_dir).parts[0] if len(p.relative_to(media_dir).parts) > 1 else "." for p in all_files)
    print(f"Subdirectories ({len(top_subdirs)}): {dict(sorted(top_subdirs.items()))}")

    print("\n  All Images:")
    for rel, size in images:
        print(f"    {rel}: {size:,} bytes")

    print("\n  All Videos:")
    for rel, size in videos:
        print(f"    {rel}: {size:,} bytes")


def inspect_sample_output() -> None:
    print("\n" + "=" * 80)
    print("4. SAMPLE OUTPUT (3 FULL PARSED ROWS FROM dataset/sample_output.csv)")
    print("=" * 80)
    out_header_path = DATASET_DIR / "output.csv"
    if out_header_path.is_file():
        print(f"dataset/output.csv raw content:\n{out_header_path.read_text(encoding='utf-8')}")
    else:
        print("dataset/output.csv (not present, skipping)")

    sample_out_path = DATASET_DIR / "sample_output.csv"
    if not sample_out_path.is_file():
        print("dataset/sample_output.csv (not present, skipping)\n")
        return
    with sample_out_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    print(f"sample_output.csv row count: {len(rows)}")
    print(f"sample_output.csv columns ({len(fieldnames)}): {fieldnames}\n")

    for idx, row in enumerate(rows[:3], 1):
        print(f"--- Sample Output Row {idx} (case_id={row.get('case_id')}) ---")
        for col in fieldnames:
            val = row[col]
            if col.endswith("_json"):
                try:
                    parsed = json.loads(val)
                    print(f"  {col}:")
                    print(json.dumps(parsed, indent=4, ensure_ascii=False))
                except json.JSONDecodeError as e:
                    print(f"  {col}: [INVALID JSON: {e}] {val!r}")
            else:
                print(f"  {col}: {val!r}")
        print()


def inspect_cross_table_relationships_and_edge_cases() -> None:
    print("=" * 80)
    print("5. CAMPAIGN BRIEFS, RELATIONSHIPS & EDGE CASE CHECKS")
    print("=" * 80)

    briefs_dir = DATASET_DIR / "campaign_briefs"
    brief_files = sorted(briefs_dir.iterdir())
    print(f"campaign_briefs/ count: {len(brief_files)} | sample names: {[p.name for p in brief_files[:5]]}")
    if brief_files:
        print(f"\nSample brief ({brief_files[0].name}):")
        print(brief_files[0].read_text(encoding="utf-8"))

    # Inspect ad_source, ID relationships, status flags, unallocated cases, pending reports, etc.
    def open_ro(name: str) -> sqlite3.Connection:
        c = sqlite3.connect(f"file:{DATASET_DIR / name}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c

    conns = {
        name: open_ro(name)
        for name in [
            "ads.sqlite",
            "case_scopes.sqlite",
            "ad_limits.sqlite",
            "delivery_report.sqlite",
            "outcome_reports.sqlite",
            "secondary_reports.sqlite",
            "ab_tests.sqlite",
            "video_segment_metrics.sqlite",
        ]
    }

    # Check distinct values for categorical / status / limit columns across DBs
    print("\n--- Key Categorical / Status Distributions Across DBs ---")
    checks = [
        ("ads.sqlite", "ads", ["ad_source", "media_type", "format", "language", "cta"]),
        ("case_scopes.sqlite", None, None),
        ("ad_limits.sqlite", None, None),
        ("delivery_report.sqlite", None, None),
        ("outcome_reports.sqlite", None, None),
        ("secondary_reports.sqlite", None, None),
        ("ab_tests.sqlite", None, None),
        ("video_segment_metrics.sqlite", None, None),
    ]
    for db_name, _, _ in checks:
        conn = conns[db_name]
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        for t in tables:
            cols = [r["name"] for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()]
            print(f"\n[{db_name} :: {t}] columns={cols}")
            for col in cols:
                cnt_distinct = conn.execute(f'SELECT COUNT(DISTINCT "{col}") FROM "{t}"').fetchone()[0]
                nulls = conn.execute(f'SELECT COUNT(*) FROM "{t}" WHERE "{col}" IS NULL').fetchone()[0]
                if cnt_distinct <= 12 or nulls > 0:
                    msg = f"  {col}: distinct={cnt_distinct}, nulls={nulls}"
                    if cnt_distinct <= 12:
                        vals = [x[0] for x in conn.execute(f'SELECT DISTINCT "{col}" FROM "{t}" ORDER BY "{col}"').fetchall()]
                        msg += f", vals={vals}"
                    print(msg)

    # Check sample_output edge cases (empty allocations, null values, statuses, etc.)
    sample_out_path = DATASET_DIR / "sample_output.csv"
    if sample_out_path.is_file():
        with sample_out_path.open("r", encoding="utf-8", newline="") as f:
            s_out = list(csv.DictReader(f))
        statuses = Counter()
        meets_limits = Counter()
        comp_statuses = Counter()
        empty_allocs = 0
        for r in s_out:
            allocs = json.loads(r["allocations_json"])
            if not allocs:
                empty_allocs += 1
            for dm in json.loads(r["decision_metrics_json"]):
                if "primary" in dm:
                    statuses[("primary", dm["primary"].get("status"))] += 1
                if "secondary" in dm:
                    statuses[("secondary", dm["secondary"].get("status"))] += 1
                    meets_limits[dm["secondary"].get("meets_limit")] += 1
            for cp in json.loads(r["comparisons_json"]):
                comp_statuses[cp.get("status")] += 1
        print("\n--- sample_output.csv summary ---")
        print(f"Rows with empty allocations_json: {empty_allocs}/{len(s_out)}")
        print(f"Decision metric statuses: {dict(statuses)}")
        print(f"Secondary meets_limit values: {dict(meets_limits)}")
        print(f"Comparison statuses: {dict(comp_statuses)}")

    # Check ID linkage & media path alignment
    ads_conn = conns["ads.sqlite"]
    ads_tables = [r[0] for r in ads_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    print(f"\nChecking media paths in ads.sqlite ({ads_tables}):")
    for t in ads_tables:
        cols = [r["name"] for r in ads_conn.execute(f'PRAGMA table_info("{t}")').fetchall()]
        media_cols = [c for c in cols if "media" in c.lower() or "path" in c.lower() or "file" in c.lower()]
        if media_cols:
            for mc in media_cols:
                vals = [x[0] for x in ads_conn.execute(f'SELECT DISTINCT "{mc}" FROM "{t}" WHERE "{mc}" IS NOT NULL AND "{mc}" != ""').fetchall()]
                missing = [v for v in vals if not (DATASET_DIR / v).exists() and not (DATASET_DIR / "media" / v).exists() and not (ROOT / v).exists()]
                print(f"  {t}.{mc}: {len(vals)} distinct non-null paths, sample={vals[:5]}, missing_on_disk={len(missing)} {missing[:5]}")

    for c in conns.values():
        c.close()


def main(argv: list[str] | None = None) -> int:
    global DATASET_DIR
    parser = argparse.ArgumentParser(
        description="Inspect SQLite databases, CSVs, briefs, and media in dataset/."
    )
    parser.add_argument(
        "--dataset-dir",
        default=str(DATASET_DIR),
        help="Path to dataset directory (default: dataset/).",
    )
    args = parser.parse_args(argv)
    DATASET_DIR = Path(args.dataset_dir)

    if not _check_dataset_ready(DATASET_DIR):
        print(
            f"Dataset not found or incomplete at {DATASET_DIR}.\n"
            "Run `python3 scripts/seed_demo_data.py` first to generate a synthetic demo dataset.",
            file=sys.stderr,
        )
        return 1

    inspect_sqlite_dbs()
    inspect_request_csvs()
    inspect_media()
    inspect_sample_output()
    inspect_cross_table_relationships_and_edge_cases()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
