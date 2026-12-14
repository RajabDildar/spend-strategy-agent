"""Deterministic SQLite + campaign brief retrieval with strict as_of cutoff enforcement."""

from __future__ import annotations

import csv
import math
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

VALID_STATUSES = frozenset(
    {"confirmed", "pending", "unavailable", "partial_window", "projected"}
)

_OPERATIONAL_MARKERS = (
    "operational dashboard export",
    "rolling 14-day",
    "pending model checks",
    "provisional",
)

_DEFAULT_DATASET_DIR = Path(__file__).resolve().parent.parent / "dataset"


def _parse_date(date_str: str) -> date:
    return datetime.strptime(date_str, "%Y-%m-%d").date()


def _opt_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    return float(val)


def _is_operational_or_provisional(row: Mapping[str, Any]) -> bool:
    md = (row.get("measurement_definition") or "").lower()
    return any(marker in md for marker in _OPERATIONAL_MARKERS)


def _select_authoritative_outcome(
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Select the authoritative outcome report snapshot visible by as_of.

    Latest signed/reconciled report replaces earlier snapshots; operational or
    provisional dashboard exports do not override signed reconciliations.
    """
    if not rows:
        return None
    signed_rows = [r for r in rows if not _is_operational_or_provisional(r)]
    pool = signed_rows if signed_rows else rows
    return max(pool, key=lambda r: (r["reported_on"], r["report_id"]))


def _select_latest_secondary(
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not rows:
        return None
    return max(rows, key=lambda r: (r["reported_on"], r["report_id"]))


def _parse_media_paths(raw_media_path: str) -> list[str]:
    if not raw_media_path:
        return []
    return [line.strip() for line in raw_media_path.splitlines() if line.strip()]


def _check_meets_limit(
    value: float | None, operator: str, limit_pct: float
) -> bool | None:
    if value is None:
        return None
    if operator == "<=":
        return value <= limit_pct
    if operator == ">=":
        return value >= limit_pct
    raise ValueError(f"Unsupported secondary_operator: {operator!r}")


def compute_secondary_status(
    reports_with_dates: list[tuple[dict[str, Any] | None, str]],
    as_of: str,
    metric_name: str,
    operator: str,
    limit_pct: float,
) -> dict[str, Any]:
    """Deterministically aggregate secondary metrics from raw numerator/denominator sums.

    Never averages percentages across deliveries; sums numerators and denominators first.
    """
    as_of_date = _parse_date(as_of)

    if not reports_with_dates:
        return {
            "name": metric_name,
            "value": None,
            "unit": "percent",
            "status": "unavailable",
            "operator": operator,
            "limit": limit_pct,
            "meets_limit": None,
            "numerator": None,
            "denominator": None,
            "report_ids": [],
        }

    missing = any(rep is None for rep, _ in reports_with_dates)
    if missing:
        return {
            "name": metric_name,
            "value": None,
            "unit": "percent",
            "status": "unavailable",
            "operator": operator,
            "limit": limit_pct,
            "meets_limit": None,
            "numerator": None,
            "denominator": None,
            "report_ids": [
                rep["report_id"] for rep, _ in reports_with_dates if rep is not None
            ],
        }

    report_ids = [rep["report_id"] for rep, _ in reports_with_dates if rep is not None]

    # Check if any delivery's report is still pending settlement
    for rep, _ in reports_with_dates:
        assert rep is not None
        if rep["numerator"] is None or (
            rep["settles_on"] is not None and rep["settles_on"] > as_of
        ):
            return {
                "name": metric_name,
                "value": None,
                "unit": "percent",
                "status": "pending",
                "operator": operator,
                "limit": limit_pct,
                "meets_limit": None,
                "numerator": None,
                "denominator": sum(
                    r["denominator"]
                    for r, _ in reports_with_dates
                    if r is not None and r["denominator"] is not None
                ),
                "report_ids": report_ids,
                "settles_on": max(
                    (
                        r["settles_on"]
                        for r, _ in reports_with_dates
                        if r is not None and r["settles_on"] is not None
                    ),
                    default=None,
                ),
            }

    # Check if observation/review window has settled by as_of
    for rep, delivery_date_str in reports_with_dates:
        assert rep is not None
        win_end = _parse_date(delivery_date_str) + timedelta(
            days=int(rep["window_days"])
        )
        if win_end > as_of_date:
            return {
                "name": metric_name,
                "value": None,
                "unit": "percent",
                "status": "partial_window",
                "operator": operator,
                "limit": limit_pct,
                "meets_limit": None,
                "numerator": sum(int(r["numerator"]) for r, _ in reports_with_dates if r is not None),
                "denominator": sum(int(r["denominator"]) for r, _ in reports_with_dates if r is not None),
                "report_ids": report_ids,
                "window_end_date": win_end.isoformat(),
            }

    total_num = sum(int(r["numerator"]) for r, _ in reports_with_dates if r is not None)
    total_den = sum(int(r["denominator"]) for r, _ in reports_with_dates if r is not None)

    if total_den == 0:
        return {
            "name": metric_name,
            "value": None,
            "unit": "percent",
            "status": "unavailable",
            "operator": operator,
            "limit": limit_pct,
            "meets_limit": None,
            "numerator": total_num,
            "denominator": 0,
            "report_ids": report_ids,
        }

    pct_val = round(100.0 * total_num / total_den, 2)
    meets = _check_meets_limit(pct_val, operator, limit_pct)
    return {
        "name": metric_name,
        "value": pct_val,
        "unit": "percent",
        "status": "confirmed",
        "operator": operator,
        "limit": limit_pct,
        "meets_limit": meets,
        "numerator": total_num,
        "denominator": total_den,
        "report_ids": report_ids,
    }


def _compute_primary_from_reports(
    deliveries: list[dict[str, Any]],
    outcome_by_deliv_event: dict[tuple[str, str], list[dict[str, Any]]],
    objective: str,
    success_event: str,
    outcome_value_usd: float | None,
    incentive_cost_usd: float | None,
) -> tuple[dict[str, Any], int | None, float, list[str]]:
    """Compute primary metric deterministically from summed raw spend and outcomes."""
    total_spend = round(sum(float(d["spend_usd"]) for d in deliveries), 2)
    unit = "count" if objective == "max_confirmed_outcomes" else "USD"

    if not deliveries:
        return (
            {
                "name": objective,
                "value": None,
                "unit": unit,
                "status": "unavailable",
            },
            None,
            0.0,
            [],
        )

    selected_reports: list[dict[str, Any] | None] = []
    for d in deliveries:
        rows = outcome_by_deliv_event.get((d["delivery_id"], success_event), [])
        selected_reports.append(_select_authoritative_outcome(rows))

    report_ids = [r["report_id"] for r in selected_reports if r is not None]

    if any(r is None for r in selected_reports):
        return (
            {
                "name": objective,
                "value": None,
                "unit": unit,
                "status": "unavailable",
            },
            None,
            total_spend,
            report_ids,
        )

    non_null_reports = [r for r in selected_reports if r is not None]
    if any(r["count"] is None for r in non_null_reports):
        return (
            {
                "name": objective,
                "value": None,
                "unit": unit,
                "status": "pending",
            },
            None,
            total_spend,
            report_ids,
        )

    total_outcomes = sum(int(r["count"]) for r in non_null_reports)

    if any(_is_operational_or_provisional(r) for r in non_null_reports):
        return (
            {
                "name": objective,
                "value": None,
                "unit": unit,
                "status": "partial_window",
            },
            total_outcomes,
            total_spend,
            report_ids,
        )

    if objective == "cost_per_outcome":
        if total_outcomes == 0:
            return (
                {
                    "name": objective,
                    "value": None,
                    "unit": "USD",
                    "status": "unavailable",
                },
                0,
                total_spend,
                report_ids,
            )
        return (
            {
                "name": objective,
                "value": round(total_spend / total_outcomes, 2),
                "unit": "USD",
                "status": "confirmed",
            },
            total_outcomes,
            total_spend,
            report_ids,
        )

    if objective == "max_confirmed_outcomes":
        return (
            {
                "name": objective,
                "value": total_outcomes,
                "unit": "count",
                "status": "confirmed",
            },
            total_outcomes,
            total_spend,
            report_ids,
        )

    if objective == "net_value":
        if outcome_value_usd is None:
            return (
                {
                    "name": objective,
                    "value": None,
                    "unit": "USD",
                    "status": "unavailable",
                },
                total_outcomes,
                total_spend,
                report_ids,
            )
        net_unit_val = outcome_value_usd - (incentive_cost_usd or 0.0)
        net_val = round(total_outcomes * net_unit_val - total_spend, 2)
        return (
            {
                "name": objective,
                "value": net_val,
                "unit": "USD",
                "status": "confirmed",
            },
            total_outcomes,
            total_spend,
            report_ids,
        )

    raise ValueError(f"Unsupported objective: {objective!r}")


def project_reservation_net_value(
    historical_spend_usd: float,
    historical_outcomes: int,
    reservation_price_usd: float,
    unit_contribution_usd: float,
    incentive_cost_usd: float = 0.0,
) -> dict[str, Any]:
    """Compute projected outcomes and net value for a fixed reservation block."""
    if historical_spend_usd <= 0:
        return {
            "projected_outcomes": None,
            "projected_net_value_usd": None,
            "status": "unavailable",
        }
    projected_outcomes = math.floor(
        reservation_price_usd * (historical_outcomes / historical_spend_usd)
    )
    projected_net = round(
        projected_outcomes * (unit_contribution_usd - incentive_cost_usd)
        - reservation_price_usd,
        2,
    )
    return {
        "projected_outcomes": projected_outcomes,
        "projected_net_value_usd": projected_net,
        "status": "projected",
    }


def load_marketing_requests(csv_path: str | Path) -> list[dict[str, str]]:
    """Read marketing request rows from CSV."""
    with Path(csv_path).open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_campaign_brief(
    campaign_id: str, dataset_dir: str | Path = _DEFAULT_DATASET_DIR
) -> dict[str, Any]:
    """Load the markdown campaign brief matching campaign_id."""
    briefs_dir = Path(dataset_dir) / "campaign_briefs"
    for path in sorted(briefs_dir.glob("*.md")):
        content = path.read_text(encoding="utf-8")
        m = re.search(r"Campaign ID[`:\s\*]+(campaign_\d+)", content)
        if m and m.group(1) == campaign_id:
            first_line = content.splitlines()[0].lstrip("# ").strip() if content else ""
            return {
                "campaign_id": campaign_id,
                "brief_file": str(path.relative_to(Path(dataset_dir))),
                "title": first_line,
                "content": content,
            }
    raise FileNotFoundError(
        f"Campaign brief not found for campaign_id={campaign_id!r} in {briefs_dir}"
    )


class DatasetStore:
    """Read-only accessor over the 8 SQLite databases and campaign briefs."""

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

    def __init__(self, dataset_dir: str | Path = _DEFAULT_DATASET_DIR) -> None:
        self.dataset_dir = Path(dataset_dir)
        self._brief_cache: dict[str, dict[str, Any]] = {}
        self._index_briefs()

    def _index_briefs(self) -> None:
        briefs_dir = self.dataset_dir / "campaign_briefs"
        for path in sorted(briefs_dir.glob("*.md")):
            content = path.read_text(encoding="utf-8")
            m = re.search(r"Campaign ID[`:\s\*]+(campaign_\d+)", content)
            if m:
                cid = m.group(1)
                first_line = (
                    content.splitlines()[0].lstrip("# ").strip() if content else ""
                )
                self._brief_cache[cid] = {
                    "campaign_id": cid,
                    "brief_file": str(path.relative_to(self.dataset_dir)),
                    "title": first_line,
                    "content": content,
                }

    def _connect(self, db_filename: str) -> sqlite3.Connection:
        db_path = self.dataset_dir / db_filename
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _query(
        self, db_filename: str, sql: str, params: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        conn = self._connect(db_filename)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_campaign_brief(self, campaign_id: str) -> dict[str, Any]:
        if campaign_id in self._brief_cache:
            return dict(self._brief_cache[campaign_id])
        return load_campaign_brief(campaign_id, self.dataset_dir)

    def build_case_context(self, request_row: Mapping[str, Any]) -> dict[str, Any]:
        """Build a complete, cutoff-enforced CaseContext for one marketing request."""
        case_id = str(request_row["case_id"])
        campaign_id = str(request_row["campaign_id"])
        as_of = str(request_row["as_of"])
        decision_deadline = str(request_row["decision_deadline"])
        budget_usd = float(request_row["budget_usd"])
        objective = str(request_row["objective"])
        success_event = str(request_row["success_event"])
        outcome_value_usd = _opt_float(request_row.get("outcome_value_usd"))
        incentive_cost_usd = _opt_float(request_row.get("incentive_cost_usd"))
        secondary_metric = str(request_row["secondary_metric"])
        secondary_operator = str(request_row["secondary_operator"])
        secondary_limit_pct = float(request_row["secondary_limit_pct"])

        normalized_request = {
            "case_id": case_id,
            "campaign_id": campaign_id,
            "question": str(request_row["question"]),
            "as_of": as_of,
            "decision_deadline": decision_deadline,
            "budget_usd": budget_usd,
            "objective": objective,
            "success_event": success_event,
            "outcome_value_usd": outcome_value_usd,
            "incentive_cost_usd": incentive_cost_usd,
            "secondary_metric": secondary_metric,
            "secondary_operator": secondary_operator,
            "secondary_limit_pct": secondary_limit_pct,
        }

        campaign_brief = self.get_campaign_brief(campaign_id)

        # 1. Scopes for this case_id
        raw_scopes = self._query(
            "case_scopes.sqlite",
            "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id,),
        )
        scopes_by_id: dict[str, dict[str, Any]] = {}
        eligible_scopes: list[dict[str, Any]] = []
        ineligible_scopes: list[dict[str, Any]] = []
        scope_spend_caps: dict[str, float | None] = {}
        for sc in raw_scopes:
            sc_clean = dict(sc)
            sc_clean["eligible"] = bool(sc["eligible"]) if sc["eligible"] is not None else False
            scopes_by_id[sc["scope_id"]] = sc_clean
            scope_spend_caps[sc["scope_id"]] = (
                float(sc["max_spend_usd"]) if sc["max_spend_usd"] is not None else None
            )
            if sc_clean["eligible"]:
                eligible_scopes.append(sc_clean)
            else:
                ineligible_scopes.append(sc_clean)

        case_scope_ids = list(scopes_by_id.keys())

        # 2. Ads for this campaign (client vs peer)
        raw_ads = self._query(
            "ads.sqlite",
            "SELECT * FROM ads WHERE campaign_id = ? ORDER BY ad_id",
            (campaign_id,),
        )
        ads_by_id: dict[str, dict[str, Any]] = {}
        client_ads: list[dict[str, Any]] = []
        peer_ads: list[dict[str, Any]] = []
        for ad in raw_ads:
            ad_clean = dict(ad)
            ad_clean["is_peer"] = ad["ad_source"] == "peer"
            ad_clean["media_paths"] = _parse_media_paths(ad["media_path"])
            ads_by_id[ad["ad_id"]] = ad_clean
            if ad_clean["is_peer"]:
                peer_ads.append(ad_clean)
            else:
                client_ads.append(ad_clean)

        peer_ad_ids = [a["ad_id"] for a in peer_ads]

        # 3. Ad limits (strictly reported_on <= as_of)
        all_visible_limits: list[dict[str, Any]] = []
        active_limits_map: dict[tuple[str, str], dict[str, Any]] = {}
        upcoming_limits: list[dict[str, Any]] = []
        if case_scope_ids:
            placeholders = ",".join("?" for _ in case_scope_ids)
            all_visible_limits = self._query(
                "ad_limits.sqlite",
                f"""
                SELECT * FROM ad_limits
                WHERE scope_id IN ({placeholders}) AND reported_on <= ?
                ORDER BY effective_on ASC, reported_on ASC, limit_id ASC
                """,
                (*case_scope_ids, as_of),
            )
            for lim in all_visible_limits:
                if lim["effective_on"] <= as_of:
                    key = (lim["scope_id"], lim["ad_id"])
                    prev = active_limits_map.get(key)
                    if prev is None or (
                        lim["effective_on"],
                        lim["reported_on"],
                        lim["limit_id"],
                    ) >= (
                        prev["effective_on"],
                        prev["reported_on"],
                        prev["limit_id"],
                    ):
                        active_limits_map[key] = lim
                else:
                    upcoming_limits.append(lim)

        # 4. Deliveries (strictly delivery_date <= as_of)
        client_deliveries: list[dict[str, Any]] = []
        if case_scope_ids:
            placeholders = ",".join("?" for _ in case_scope_ids)
            client_deliveries = self._query(
                "delivery_report.sqlite",
                f"""
                SELECT * FROM delivery_report
                WHERE scope_id IN ({placeholders}) AND delivery_date <= ?
                ORDER BY delivery_date ASC, delivery_id ASC
                """,
                (*case_scope_ids, as_of),
            )

        peer_deliveries: list[dict[str, Any]] = []
        peer_scopes_by_id: dict[str, dict[str, Any]] = {}
        if peer_ad_ids:
            placeholders = ",".join("?" for _ in peer_ad_ids)
            raw_peer_delivs = self._query(
                "delivery_report.sqlite",
                f"""
                SELECT * FROM delivery_report
                WHERE ad_id IN ({placeholders}) AND delivery_date <= ?
                ORDER BY delivery_date ASC, delivery_id ASC
                """,
                (*peer_ad_ids, as_of),
            )
            peer_scope_ids = sorted({d["scope_id"] for d in raw_peer_delivs})
            if peer_scope_ids:
                sc_ph = ",".join("?" for _ in peer_scope_ids)
                for psc in self._query(
                    "case_scopes.sqlite",
                    f"SELECT * FROM case_scopes WHERE scope_id IN ({sc_ph})",
                    tuple(peer_scope_ids),
                ):
                    psc_clean = dict(psc)
                    psc_clean["is_peer"] = psc["case_id"] is None
                    peer_scopes_by_id[psc["scope_id"]] = psc_clean
            for pd in raw_peer_delivs:
                pd_clean = dict(pd)
                pd_clean["ad_source"] = "peer"
                pd_clean["is_peer"] = True
                pd_clean["scope"] = peer_scopes_by_id.get(pd["scope_id"])
                peer_deliveries.append(pd_clean)

        all_deliveries_by_id: dict[str, dict[str, Any]] = {}
        for d in client_deliveries:
            d_clean = dict(d)
            d_clean["ad_source"] = ads_by_id.get(d["ad_id"], {}).get(
                "ad_source", "campaign"
            )
            d_clean["is_peer"] = False
            all_deliveries_by_id[d["delivery_id"]] = d_clean
        for d in peer_deliveries:
            all_deliveries_by_id[d["delivery_id"]] = d

        all_deliv_ids = list(all_deliveries_by_id.keys())

        # 5. Outcome reports, secondary reports, video segments, A/B tests (all <= as_of)
        visible_outcomes: list[dict[str, Any]] = []
        visible_secondaries: list[dict[str, Any]] = []
        visible_video_segments: list[dict[str, Any]] = []
        visible_ab_rows: list[dict[str, Any]] = []

        if all_deliv_ids:
            d_ph = ",".join("?" for _ in all_deliv_ids)
            visible_outcomes = self._query(
                "outcome_reports.sqlite",
                f"""
                SELECT * FROM outcome_reports
                WHERE delivery_id IN ({d_ph}) AND reported_on <= ?
                ORDER BY reported_on ASC, report_id ASC
                """,
                (*all_deliv_ids, as_of),
            )
            visible_secondaries = self._query(
                "secondary_reports.sqlite",
                f"""
                SELECT * FROM secondary_reports
                WHERE delivery_id IN ({d_ph}) AND reported_on <= ?
                ORDER BY reported_on ASC, report_id ASC
                """,
                (*all_deliv_ids, as_of),
            )
            visible_video_segments = self._query(
                "video_segment_metrics.sqlite",
                f"""
                SELECT * FROM video_segment_metrics
                WHERE delivery_id IN ({d_ph}) AND reported_on <= ?
                ORDER BY delivery_id ASC, segment_start_ms ASC, segment_report_id ASC
                """,
                (*all_deliv_ids, as_of),
            )
            visible_ab_rows = self._query(
                "ab_tests.sqlite",
                f"""
                SELECT * FROM ab_tests
                WHERE delivery_id IN ({d_ph}) AND reported_on <= ?
                ORDER BY comparison_id ASC, arm_id ASC, delivery_id ASC
                """,
                (*all_deliv_ids, as_of),
            )

        outcome_by_de: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        outcomes_by_deliv: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for o in visible_outcomes:
            outcome_by_de[(o["delivery_id"], o["event"])].append(o)
            outcomes_by_deliv[o["delivery_id"]].append(o)

        sec_by_dm: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        secs_by_deliv: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for s in visible_secondaries:
            sec_by_dm[(s["delivery_id"], s["metric"])].append(s)
            secs_by_deliv[s["delivery_id"]].append(s)

        # Attach visible reports onto client & peer delivery records
        client_delivs_enriched: list[dict[str, Any]] = []
        for d in client_deliveries:
            did = d["delivery_id"]
            d_enr = dict(d)
            d_enr["ad_source"] = "campaign"
            d_enr["is_peer"] = False
            d_enr["outcome_reports"] = outcomes_by_deliv.get(did, [])
            d_enr["secondary_reports"] = secs_by_deliv.get(did, [])
            client_delivs_enriched.append(d_enr)

        peer_delivs_enriched: list[dict[str, Any]] = []
        for d in peer_deliveries:
            did = d["delivery_id"]
            d_enr = dict(d)
            d_enr["outcome_reports"] = outcomes_by_deliv.get(did, [])
            d_enr["secondary_reports"] = secs_by_deliv.get(did, [])
            peer_delivs_enriched.append(d_enr)

        # 6. Aggregated metrics per (scope_id, ad_variant_id) for client deliveries
        grouped_client: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for d in client_deliveries:
            grouped_client[(d["scope_id"], d["ad_id"])].append(d)

        eligible_metrics: list[dict[str, Any]] = []
        ineligible_metrics: list[dict[str, Any]] = []
        settled_metrics: list[dict[str, Any]] = []
        pending_or_unsettled_metrics: list[dict[str, Any]] = []

        for (sid, ad_id), deliv_list in sorted(grouped_client.items()):
            sc = scopes_by_id[sid]
            primary_res, outcomes_cnt, spend_usd, out_rids = (
                _compute_primary_from_reports(
                    deliveries=deliv_list,
                    outcome_by_deliv_event=outcome_by_de,
                    objective=objective,
                    success_event=success_event,
                    outcome_value_usd=outcome_value_usd,
                    incentive_cost_usd=incentive_cost_usd,
                )
            )
            sec_inputs: list[tuple[dict[str, Any] | None, str]] = [
                (
                    _select_latest_secondary(
                        sec_by_dm.get((d["delivery_id"], secondary_metric), [])
                    ),
                    d["delivery_date"],
                )
                for d in deliv_list
            ]
            secondary_res = compute_secondary_status(
                reports_with_dates=sec_inputs,
                as_of=as_of,
                metric_name=secondary_metric,
                operator=secondary_operator,
                limit_pct=secondary_limit_pct,
            )

            active_lim = active_limits_map.get((sid, ad_id))
            scope_cap = scope_spend_caps.get(sid)
            ad_cap = (
                float(active_lim["max_spend_usd"])
                if active_lim and active_lim["max_spend_usd"] is not None
                else None
            )
            rem_cap = (
                int(active_lim["remaining_capacity"])
                if active_lim and active_lim["remaining_capacity"] is not None
                else None
            )
            caps_to_min = [c for c in (scope_cap, ad_cap, budget_usd) if c is not None]
            if not sc["eligible"] or rem_cap == 0:
                effective_cap = 0.0
            else:
                effective_cap = min(caps_to_min) if caps_to_min else budget_usd

            metric_entry = {
                "ad_variant_id": ad_id,
                "scope": {"scope_id": sid},
                "scope_eligible": sc["eligible"],
                "region": sc.get("region"),
                "country": sc.get("country"),
                "platform": sc.get("platform"),
                "channel": sc.get("channel"),
                "audience": sc.get("audience"),
                "delivery_ids": [d["delivery_id"] for d in deliv_list],
                "spend_usd": spend_usd,
                "qualifying_outcomes": outcomes_cnt,
                "impressions": sum(int(d["impressions"]) for d in deliv_list),
                "clicks": sum(int(d["clicks"]) for d in deliv_list),
                "primary": primary_res,
                "secondary": {
                    "name": secondary_res["name"],
                    "value": secondary_res["value"],
                    "unit": secondary_res["unit"],
                    "status": secondary_res["status"],
                    "operator": secondary_res["operator"],
                    "limit": secondary_res["limit"],
                    "meets_limit": secondary_res["meets_limit"],
                },
                "secondary_counts": {
                    "numerator": secondary_res.get("numerator"),
                    "denominator": secondary_res.get("denominator"),
                },
                "scope_max_spend_usd": scope_cap,
                "ad_limit_max_spend_usd": ad_cap,
                "remaining_capacity": rem_cap,
                "effective_max_spend_usd": effective_cap,
                "outcome_report_ids": out_rids,
                "secondary_report_ids": secondary_res.get("report_ids", []),
                "ad_limit_id": active_lim["limit_id"] if active_lim else None,
            }
            if sc["eligible"]:
                eligible_metrics.append(metric_entry)
                if (
                    primary_res["status"] == "confirmed"
                    and secondary_res["status"] == "confirmed"
                ):
                    settled_metrics.append(metric_entry)
                else:
                    pending_or_unsettled_metrics.append(metric_entry)
            else:
                ineligible_metrics.append(metric_entry)

        # 7. Completed A/B tests visible by as_of
        ab_by_comp: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for row in visible_ab_rows:
            ab_by_comp[row["comparison_id"]][row["arm_id"]].append(row)

        ab_tests: list[dict[str, Any]] = []
        for comp_id, arms_dict in sorted(ab_by_comp.items()):
            arms_summary: list[dict[str, Any]] = []
            for arm_id, arm_rows in sorted(arms_dict.items()):
                arm_deliv_ids = [r["delivery_id"] for r in arm_rows]
                arm_delivs = [
                    all_deliveries_by_id[did]
                    for did in arm_deliv_ids
                    if did in all_deliveries_by_id
                ]
                primary_res, outcomes_cnt, spend_usd, out_rids = (
                    _compute_primary_from_reports(
                        deliveries=arm_delivs,
                        outcome_by_deliv_event=outcome_by_de,
                        objective=objective,
                        success_event=success_event,
                        outcome_value_usd=outcome_value_usd,
                        incentive_cost_usd=incentive_cost_usd,
                    )
                )
                sec_inputs = [
                    (
                        _select_latest_secondary(
                            sec_by_dm.get((d["delivery_id"], secondary_metric), [])
                        ),
                        d["delivery_date"],
                    )
                    for d in arm_delivs
                ]
                sec_res = compute_secondary_status(
                    reports_with_dates=sec_inputs,
                    as_of=as_of,
                    metric_name=secondary_metric,
                    operator=secondary_operator,
                    limit_pct=secondary_limit_pct,
                )
                ad_ids_in_arm = sorted({d["ad_id"] for d in arm_delivs})
                scope_ids_in_arm = sorted({d["scope_id"] for d in arm_delivs})
                arms_summary.append(
                    {
                        "arm_id": arm_id,
                        "delivery_ids": arm_deliv_ids,
                        "ad_ids": ad_ids_in_arm,
                        "scope_ids": scope_ids_in_arm,
                        "assignment_method": arm_rows[0]["assignment_method"],
                        "changed_element": arm_rows[0]["changed_element"],
                        "held_fixed": arm_rows[0]["held_fixed"],
                        "reported_on": max(r["reported_on"] for r in arm_rows),
                        "spend_usd": spend_usd,
                        "qualifying_outcomes": outcomes_cnt,
                        "primary": primary_res,
                        "secondary": {
                            "name": sec_res["name"],
                            "value": sec_res["value"],
                            "unit": sec_res["unit"],
                            "status": sec_res["status"],
                            "operator": sec_res["operator"],
                            "limit": sec_res["limit"],
                            "meets_limit": sec_res["meets_limit"],
                            "numerator": sec_res.get("numerator"),
                            "denominator": sec_res.get("denominator"),
                        },
                        "outcome_report_ids": out_rids,
                        "secondary_report_ids": sec_res.get("report_ids", []),
                    }
                )
            ab_tests.append(
                {
                    "comparison_id": comp_id,
                    "reported_on": max(
                        a["reported_on"] for a in arms_summary
                    ),
                    "arms": arms_summary,
                }
            )

        # 8. Video segment metrics enriched with ad_id and rate per 100 starts
        video_segments: list[dict[str, Any]] = []
        for vs in visible_video_segments:
            d = all_deliveries_by_id.get(vs["delivery_id"])
            starts = int(vs["playbacks_at_start"])
            ends = int(vs["playbacks_at_end"])
            cta_clicks = vs["cta_clicks"]
            vs_enr = dict(vs)
            vs_enr["ad_id"] = d["ad_id"] if d else None
            vs_enr["scope_id"] = d["scope_id"] if d else None
            vs_enr["is_peer"] = d["is_peer"] if d else False
            vs_enr["retention_pct"] = (
                round(100.0 * ends / starts, 2) if starts > 0 else None
            )
            vs_enr["cta_clicks_per_100_starts"] = (
                round(100.0 * int(cta_clicks) / starts, 2)
                if starts > 0 and cta_clicks is not None
                else None
            )
            video_segments.append(vs_enr)

        # 9. Peer benchmarks summary (flagged clearly as peer vs client)
        peer_benchmarks: list[dict[str, Any]] = []
        for pd in peer_delivs_enriched:
            ad_info = ads_by_id.get(pd["ad_id"], {})
            peer_benchmarks.append(
                {
                    "delivery_id": pd["delivery_id"],
                    "ad_id": pd["ad_id"],
                    "brand": ad_info.get("brand"),
                    "ad_source": "peer",
                    "is_peer": True,
                    "scope_id": pd["scope_id"],
                    "scope": pd["scope"],
                    "delivery_date": pd["delivery_date"],
                    "spend_usd": float(pd["spend_usd"]),
                    "impressions": int(pd["impressions"]),
                    "clicks": int(pd["clicks"]),
                    "ad_copy": ad_info.get("ad_copy"),
                    "cta": ad_info.get("cta"),
                    "media_paths": ad_info.get("media_paths", []),
                    "outcome_reports": pd["outcome_reports"],
                    "secondary_reports": pd["secondary_reports"],
                }
            )

        # 10. All valid source_ids strictly from cutoff-filtered case records
        valid_source_ids: set[str] = {case_id, campaign_id}
        valid_source_ids.update(case_scope_ids)
        valid_source_ids.update(peer_scopes_by_id.keys())
        valid_source_ids.update(ads_by_id.keys())
        valid_source_ids.update(lim["limit_id"] for lim in all_visible_limits)
        valid_source_ids.update(all_deliv_ids)
        valid_source_ids.update(o["report_id"] for o in visible_outcomes)
        valid_source_ids.update(s["report_id"] for s in visible_secondaries)
        valid_source_ids.update(v["segment_report_id"] for v in visible_video_segments)
        valid_source_ids.update(c["comparison_id"] for c in ab_tests)

        return {
            "request": normalized_request,
            "campaign_brief": campaign_brief,
            "eligible_scopes": eligible_scopes,
            "ineligible_scopes": ineligible_scopes,
            "scope_spend_caps": scope_spend_caps,
            "client_ads": client_ads,
            "peer_ads": peer_ads,
            "ad_limits": {
                "active": {
                    f"{k[0]}::{k[1]}": v for k, v in sorted(active_limits_map.items())
                },
                "active_list": [
                    active_limits_map[k] for k in sorted(active_limits_map.keys())
                ],
                "upcoming": upcoming_limits,
                "all_visible": all_visible_limits,
            },
            "client_deliveries": client_delivs_enriched,
            "peer_deliveries": peer_benchmarks,
            "eligible_metrics": eligible_metrics,
            "ineligible_metrics": ineligible_metrics,
            "settled_metrics": settled_metrics,
            "pending_or_unsettled_metrics": pending_or_unsettled_metrics,
            "ab_tests": ab_tests,
            "video_segment_metrics": video_segments,
            "valid_source_ids": sorted(valid_source_ids),
        }


def load_case_context(
    request_row: Mapping[str, Any],
    dataset_dir: str | Path = _DEFAULT_DATASET_DIR,
) -> dict[str, Any]:
    """Convenience wrapper to build a CaseContext for a request row."""
    store = DatasetStore(dataset_dir=dataset_dir)
    return store.build_case_context(request_row)
