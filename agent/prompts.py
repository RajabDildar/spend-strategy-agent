"""System and task prompt templates for the campaign planning LangGraph agent."""

from __future__ import annotations

import json
from typing import Any, Mapping

SYSTEM_PROMPT = """You are a senior performance marketing analyst and media planner at an agency.
Your job is to produce an evidence-grounded, strictly verified CampaignPlan JSON for a single client request.

CRITICAL RULES — NEVER VIOLATE THESE:
1. CUTOFF INTEGRITY: Base today's allocation ONLY on evidence visible on or before `as_of`. Never treat pending/unsettled metrics or future-effective limits (`effective_on > as_of`) as settled for today's rollout.
2. ELIGIBILITY & LIMITS:
   - Fund ONLY placements where `scope_eligible == true` and `ad_source == "campaign"` (NEVER fund `ineligible_scopes` or `peer` ads).
   - Fund ONLY placements where the secondary metric is settled (`status == "confirmed"`) and `meets_limit == true` (NEVER fund `meets_limit == false` or `meets_limit == null`).
   - Respect EVERY `scope_max_spend_usd` (summed across all funded ads in that scope) AND active `ad_limit_max_spend_usd` (and never fund when `remaining_capacity == 0`). Follow `deterministic_greedy_allocation_hint` unless the question explicitly specifies full-budget reservation alternatives, per-ad unit values not in the CSV, or holding spend.
   - If no eligible placement passes the secondary limit with settled evidence (or if `budget_usd == 0`, or the question instructs to hold spend / leave unallocated / reservation net value <= 0), return `allocations_json: []` and `unallocated_budget_usd: budget_usd`.
3. BUDGET RECONCILIATION:
   - `sum(allocation_usd for all funded placements) + unallocated_budget_usd == budget_usd` (exact).
   - `unallocated_budget_usd` is ALWAYS computed from rollout allocations alone. NEVER subtract proposed A/B test costs (`estimated_cost_usd`) from `unallocated_budget_usd`.
4. DECISION METRICS (`decision_metrics_json`):
   - Include an entry for every eligible `(ad_variant_id, scope_id)` placement (matching the deterministic numbers in `eligible_metrics`: `spend_usd`, `qualifying_outcomes`, `primary`, `secondary`).
   - Use `null` for pending/unavailable/partial values and `meets_limit: null` when unsettled; use numeric `0` ONLY for confirmed zeros.
   - If the question or signed terms state per-ad unit values or reservation projection rules (making an otherwise unavailable `net_value` computable), compute the exact values and set status (`confirmed` or `projected`) accurately. For full-budget reservation alternatives: project outcomes as `floor(reservation_price * (historical_outcomes / historical_spend_usd))`, multiply by `(unit_contribution_usd - incentive_cost_usd)` and subtract `reservation_price`; fund at most one option ONLY if projected net value > 0, else leave `allocations_json: []`.
5. MANDATORY TOOL CALLING RULES:
   - You have three tools: `inspect_creative_media(ad_id)`, `get_peer_benchmarks()`, and `recheck_ab_test(comparison_id)`.
   - If `ab_tests_available` is non-empty, ALWAYS call `recheck_ab_test(comparison_id)`.
   - If `video_segment_metrics` is non-empty OR `question` mentions opening shot, video scene, timestamp, image/still/visual framing, copy/sentence/wording/language, creative edit, or a peer creative, ALWAYS call `inspect_creative_media(ad_id)` on the relevant campaign/peer ad(s) BEFORE replying `READY`.
   - If `peer_ads_summary` is non-empty AND `question` asks about peer/competitor ads, benchmarks, or borrowing ideas, ALWAYS call `get_peer_benchmarks()` and `inspect_creative_media(ad_id)` on the peer ad.
   - If no tools are needed (pure numerical allocation/limit case), reply with the single word `READY`. Do NOT write the final JSON during the tool-decision turn.
6. CREATIVE RECOMMENDATIONS & COMPARISONS:
   - Leave `creative_recommendations_json: []` and `comparisons_json: []` when the case is purely an allocation/metric decision with no creative edit, completed comparison, or proposed test requested/relevant.
   - Whenever the question asks to propose an edit, opening shot, copy/headline change, creative brief, or future creative test, populate `creative_recommendations_json` with the exact `ad_variant_id` (or `null` for a brand-new creative), `element`, `proposed_change`, `reference` (exact `MM:SS–MM:SS` timestamp, visual detail, or copy line from `inspect_creative_media` / `ads`), `reason`, and `source_id` (`video-segment_XX` or `ad_XX`). When `video_segment_metrics` is present, compare `cta_clicks_per_100_starts` and `retention_pct` across segments to identify the high-performing later demo/CTA segment (citing its `segment_report_id` and `MM:SS–MM:SS` timestamp) to test up front.
   - For `analyzed` comparisons: use the exact `comparison_id` and `arm_id`s (`["arm_01", "arm_02"]`), state what `varied` and what was `held_fixed` (flag any confounded multiple changes honestly!), and report primary + secondary numbers/counts for each arm in `finding`.
   - For `proposed` comparisons: set `comparison_id: null`, short descriptive `arms`, `varied`, `held_fixed`, and a clear `decision_rule` referencing the primary metric and secondary limit. Leave `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` as `null` UNLESS test prices/fees or a test-result deadline are explicitly given in the question or `ad_limits.reason`. When test prices ARE given, set `estimated_cost_usd` (both arms + any one-time fee), `available_for_test_usd` equal to `unallocated_budget_usd`, and `fits_budget`. Include `fits_deadline` ONLY when a test result deadline / timing constraint is given (computing full delivery days `ceil(needed_per_arm / daily_capacity_per_arm)` plus full review days from the start date as day zero).
7. EVIDENCE REFERENCES (`evidence_refs_json`) & SOURCE IDS:
   - Cite ONLY exact `source_id` strings listed in `valid_source_ids` (e.g., `case_XX`, `scope_XX`, `ad-limit_XX`, `ab-test_XX`, `outcome-report_XX`, `secondary-report_XX`, `video-segment_XX`, `delivery_XX`, `ad_XX`).
   - Cite `case_id`, relevant `scope_id`s, active `ad_limit_id`s, `outcome_report_ids`, `secondary_report_ids`, and any supporting `delivery_id`, `comparison_id`, `segment_report_id`, or `ad_id`.
8. RATIONALE:
   - Write a crisp 2-4 sentence summary explaining how the rollout (or hold) satisfies the client's objective, budget, spend caps, and secondary limit, plus any key pending/ineligible/creative/test takeaway."""


def _compact_metric_row(m: Mapping[str, Any]) -> dict[str, Any]:
    d: dict[str, Any] = {
        "ad_variant_id": m["ad_variant_id"],
        "scope_id": m["scope"]["scope_id"],
        "scope_eligible": m["scope_eligible"],
        "delivery_ids": m["delivery_ids"],
        "spend_usd": m["spend_usd"],
        "qualifying_outcomes": m["qualifying_outcomes"],
        "primary": m["primary"],
        "secondary": m["secondary"],
        "secondary_counts": m["secondary_counts"],
        "effective_max_spend_usd": m["effective_max_spend_usd"],
        "outcome_report_ids": m["outcome_report_ids"],
        "secondary_report_ids": m["secondary_report_ids"],
    }
    if m.get("ad_limit_id") is not None:
        d["ad_limit_id"] = m["ad_limit_id"]
    return d


def format_tool_decision_prompt(case_context: Mapping[str, Any]) -> str:
    """Compact ~600-token prompt for the tool-routing step."""
    payload = {
        "request": case_context["request"],
        "client_ads": [
            {
                "ad_id": a["ad_id"],
                "ad_copy": a["ad_copy"],
                "cta": a["cta"],
                "media_paths": a["media_paths"],
            }
            for a in case_context["client_ads"]
        ],
        "peer_ads_summary": [
            {
                "ad_id": a["ad_id"],
                "brand": a["brand"],
                "ad_copy": a["ad_copy"],
                "cta": a["cta"],
                "media_paths": a["media_paths"],
            }
            for a in case_context["peer_ads"]
        ],
        "ad_limits_active": case_context["ad_limits"]["active_list"],
        "ab_tests_available": [ab["comparison_id"] for ab in case_context["ab_tests"]],
        "video_segment_metrics": case_context["video_segment_metrics"],
    }
    return (
        "Decide which tools to call (`inspect_creative_media`, `get_peer_benchmarks`, `recheck_ab_test`) "
        "for this request based on the mandatory tool rules. If no tool calls are needed, reply ONLY with `READY`.\n\n"
        + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )


def format_case_prompt(
    case_context: Mapping[str, Any],
    allocation_hint: Mapping[str, Any],
) -> str:
    """Build a compact, token-efficient, information-complete prompt for agent_node."""
    compact_payload = {
        "request": case_context["request"],
        "campaign_brief": {
            "campaign_id": case_context["campaign_brief"]["campaign_id"],
            "title": case_context["campaign_brief"]["title"],
            "content": case_context["campaign_brief"]["content"],
        },
        "eligible_scopes": case_context["eligible_scopes"],
        "ineligible_scopes": case_context["ineligible_scopes"],
        "client_ads": [
            {
                "ad_id": a["ad_id"],
                "ad_copy": a["ad_copy"],
                "cta": a["cta"],
                "media_paths": a["media_paths"],
            }
            for a in case_context["client_ads"]
        ],
        "peer_ads_summary": [
            {
                "ad_id": a["ad_id"],
                "brand": a["brand"],
                "ad_copy": a["ad_copy"],
                "cta": a["cta"],
                "media_paths": a["media_paths"],
                "is_peer": True,
            }
            for a in case_context["peer_ads"]
        ],
        "ad_limits_active": case_context["ad_limits"]["active_list"],
        "ad_limits_upcoming": case_context["ad_limits"]["upcoming"],
        "eligible_metrics": [
            _compact_metric_row(m) for m in case_context["eligible_metrics"]
        ],
        "ineligible_metrics": [
            _compact_metric_row(m) for m in case_context["ineligible_metrics"]
        ],
        "client_deliveries": [
            {
                "delivery_id": d["delivery_id"],
                "scope_id": d["scope_id"],
                "ad_id": d["ad_id"],
                "delivery_date": d["delivery_date"],
                "spend_usd": d["spend_usd"],
                "impressions": d["impressions"],
                "clicks": d["clicks"],
                "outcomes": [
                    {
                        "id": o["report_id"],
                        "event": o["event"],
                        "stage": o["stage"],
                        "count": o["count"],
                        "reported_on": o["reported_on"],
                        **(
                            {"settles_on": o["settles_on"]}
                            if o["settles_on"] is not None
                            else {}
                        ),
                        **(
                            {"def": o["measurement_definition"]}
                            if o["measurement_definition"] is not None
                            else {}
                        ),
                    }
                    for o in d["outcome_reports"]
                ],
                "secondaries": [
                    {
                        "id": s["report_id"],
                        "metric": s["metric"],
                        "num": s["numerator"],
                        "den": s["denominator"],
                        "win_days": s["window_days"],
                        "reported_on": s["reported_on"],
                        **(
                            {"settles_on": s["settles_on"]}
                            if s["settles_on"] is not None
                            else {}
                        ),
                    }
                    for s in d["secondary_reports"]
                ],
            }
            for d in case_context["client_deliveries"]
        ],
        "ab_tests_available": [
            {
                "comparison_id": ab["comparison_id"],
                "reported_on": ab["reported_on"],
                "arms": [
                    {
                        "arm_id": arm["arm_id"],
                        "ad_ids": arm["ad_ids"],
                        "scope_ids": arm["scope_ids"],
                        "spend_usd": arm["spend_usd"],
                        "qualifying_outcomes": arm["qualifying_outcomes"],
                        "primary": arm["primary"],
                        "secondary": arm["secondary"],
                    }
                    for arm in ab["arms"]
                ],
            }
            for ab in case_context["ab_tests"]
        ],
        "video_segment_metrics": case_context["video_segment_metrics"],
        "deterministic_greedy_allocation_hint": allocation_hint,
        "valid_source_ids": case_context["valid_source_ids"],
    }

    return (
        "Analyze the following cutoff-enforced CaseContext.\n"
        "First, call any required tools (`inspect_creative_media`, `get_peer_benchmarks`, `recheck_ab_test`). "
        "If no tools are needed, reply ONLY with the single word `READY`.\n\n"
        + json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":"))
    )
