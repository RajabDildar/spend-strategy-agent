"""Deterministic verifier for campaign allocation plans against CaseContext and output_json.md."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Mapping

from .db_tools import VALID_STATUSES

JSON_ARRAY_COLUMNS = (
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
)


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _parse_json_array_field(
    raw_val: Any, field_name: str, errors: list[str]
) -> list[dict[str, Any]] | None:
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
        except json.JSONDecodeError as exc:
            errors.append(f"{field_name}: invalid JSON ({exc})")
            return None
    else:
        parsed = raw_val

    if not isinstance(parsed, list):
        errors.append(f"{field_name}: must be a JSON array, got {type(parsed).__name__}")
        return None

    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            errors.append(
                f"{field_name}[{idx}]: each element must be a JSON object, got {type(item).__name__}"
            )
            return None

    return parsed


def _validate_output_json_schemas(
    parsed_fields: dict[str, list[dict[str, Any]] | None], errors: list[str]
) -> bool:
    start_err_len = len(errors)

    allocs = parsed_fields.get("allocations_json")
    if allocs is not None:
        for i, item in enumerate(allocs):
            if not isinstance(item.get("ad_variant_id"), str) or not item["ad_variant_id"]:
                errors.append(f"allocations_json[{i}]: missing non-empty 'ad_variant_id'")
            scope = item.get("scope")
            if not isinstance(scope, dict) or not isinstance(scope.get("scope_id"), str) or not scope["scope_id"]:
                errors.append(f"allocations_json[{i}]: 'scope.scope_id' must be a non-empty string")
            amt = item.get("allocation_usd")
            if not _is_number(amt) or amt < 0:
                errors.append(f"allocations_json[{i}]: 'allocation_usd' must be a non-negative number")

    dms = parsed_fields.get("decision_metrics_json")
    if dms is not None:
        for i, item in enumerate(dms):
            if not isinstance(item.get("ad_variant_id"), str) or not item["ad_variant_id"]:
                errors.append(f"decision_metrics_json[{i}]: missing non-empty 'ad_variant_id'")
            scope = item.get("scope")
            if not isinstance(scope, dict) or not isinstance(scope.get("scope_id"), str) or not scope["scope_id"]:
                errors.append(f"decision_metrics_json[{i}]: missing 'scope.scope_id'")

            primary = item.get("primary")
            if not isinstance(primary, dict):
                errors.append(f"decision_metrics_json[{i}]: missing 'primary' object")
            else:
                for req_k in ("name", "unit", "status"):
                    if not isinstance(primary.get(req_k), str) or not primary[req_k]:
                        errors.append(f"decision_metrics_json[{i}].primary: missing '{req_k}'")
                if primary.get("status") not in VALID_STATUSES:
                    errors.append(
                        f"decision_metrics_json[{i}].primary: invalid status {primary.get('status')!r}"
                    )
                if "value" not in primary or (
                    primary["value"] is not None and not _is_number(primary["value"])
                ):
                    errors.append(
                        f"decision_metrics_json[{i}].primary: 'value' must be number or null"
                    )

            secondary = item.get("secondary")
            if not isinstance(secondary, dict):
                errors.append(f"decision_metrics_json[{i}]: missing 'secondary' object")
            else:
                for req_k in ("name", "unit", "status", "operator"):
                    if not isinstance(secondary.get(req_k), str) or not secondary[req_k]:
                        errors.append(f"decision_metrics_json[{i}].secondary: missing '{req_k}'")
                if secondary.get("status") not in VALID_STATUSES:
                    errors.append(
                        f"decision_metrics_json[{i}].secondary: invalid status {secondary.get('status')!r}"
                    )
                if secondary.get("operator") not in ("<=", ">="):
                    errors.append(
                        f"decision_metrics_json[{i}].secondary: invalid operator {secondary.get('operator')!r}"
                    )
                if not _is_number(secondary.get("limit")):
                    errors.append(
                        f"decision_metrics_json[{i}].secondary: 'limit' must be numeric"
                    )
                if "value" not in secondary or (
                    secondary["value"] is not None and not _is_number(secondary["value"])
                ):
                    errors.append(
                        f"decision_metrics_json[{i}].secondary: 'value' must be number or null"
                    )
                ml = secondary.get("meets_limit")
                if "meets_limit" not in secondary or (
                    ml is not None and not isinstance(ml, bool)
                ):
                    errors.append(
                        f"decision_metrics_json[{i}].secondary: 'meets_limit' must be bool or null"
                    )

    creatives = parsed_fields.get("creative_recommendations_json")
    if creatives is not None:
        for i, item in enumerate(creatives):
            if "ad_variant_id" not in item or (
                item["ad_variant_id"] is not None
                and not isinstance(item["ad_variant_id"], str)
            ):
                errors.append(
                    f"creative_recommendations_json[{i}]: 'ad_variant_id' must be string or null"
                )
            if not isinstance(item.get("element"), str) or not item["element"]:
                errors.append(
                    f"creative_recommendations_json[{i}]: missing non-empty 'element'"
                )
            if not isinstance(item.get("proposed_change"), str) or not item["proposed_change"]:
                errors.append(
                    f"creative_recommendations_json[{i}]: missing non-empty 'proposed_change'"
                )

    comps = parsed_fields.get("comparisons_json")
    if comps is not None:
        for i, item in enumerate(comps):
            status = item.get("status")
            if status not in ("analyzed", "proposed"):
                errors.append(
                    f"comparisons_json[{i}]: 'status' must be 'analyzed' or 'proposed', got {status!r}"
                )
            if "comparison_id" not in item:
                errors.append(f"comparisons_json[{i}]: missing 'comparison_id'")
            elif status == "analyzed" and (
                not isinstance(item["comparison_id"], str) or not item["comparison_id"]
            ):
                errors.append(
                    f"comparisons_json[{i}]: analyzed comparison requires non-empty string 'comparison_id'"
                )
            elif status == "proposed" and item["comparison_id"] is not None:
                errors.append(
                    f"comparisons_json[{i}]: proposed comparison must have comparison_id=null"
                )
            for list_field in ("arms", "varied", "held_fixed"):
                val = item.get(list_field)
                if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                    errors.append(
                        f"comparisons_json[{i}]: '{list_field}' must be a list of strings"
                    )
            if status == "analyzed" and (
                not isinstance(item.get("finding"), str) or not item["finding"]
            ):
                errors.append(
                    f"comparisons_json[{i}]: analyzed comparison requires non-empty 'finding'"
                )
            if status == "proposed" and (
                not isinstance(item.get("decision_rule"), str) or not item["decision_rule"]
            ):
                errors.append(
                    f"comparisons_json[{i}]: proposed comparison requires non-empty 'decision_rule'"
                )

    refs = parsed_fields.get("evidence_refs_json")
    if refs is not None:
        for i, item in enumerate(refs):
            if not isinstance(item.get("source_id"), str) or not item["source_id"]:
                errors.append(f"evidence_refs_json[{i}]: missing non-empty 'source_id'")
            if not isinstance(item.get("detail"), str) or not item["detail"]:
                errors.append(f"evidence_refs_json[{i}]: missing non-empty 'detail'")

    return len(errors) == start_err_len and all(
        parsed_fields.get(col) is not None for col in JSON_ARRAY_COLUMNS
    )


def verify_campaign_plan(
    plan: Mapping[str, Any],
    case_context: Mapping[str, Any],
    *,
    require_settled_secondary: bool = True,
) -> dict[str, Any]:
    """Verify a candidate campaign plan deterministically against CaseContext."""
    errors: list[str] = []
    warnings: list[str] = []

    req = case_context["request"]
    expected_case_id = req["case_id"]
    if str(plan.get("case_id", "")) != expected_case_id:
        errors.append(
            f"case_id mismatch: plan has {plan.get('case_id')!r}, expected {expected_case_id!r}"
        )

    rationale = plan.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        errors.append("rationale must be a non-empty string")

    # (f) Parse and validate all 5 _json array columns
    parsed_fields: dict[str, list[dict[str, Any]] | None] = {}
    for col in JSON_ARRAY_COLUMNS:
        if col not in plan:
            errors.append(f"Missing required column: {col}")
            parsed_fields[col] = None
        else:
            parsed_fields[col] = _parse_json_array_field(plan[col], col, errors)

    valid_json_schema = _validate_output_json_schemas(parsed_fields, errors)

    allocs = parsed_fields["allocations_json"] or []
    dms = parsed_fields["decision_metrics_json"] or []
    creatives = parsed_fields["creative_recommendations_json"] or []
    comps = parsed_fields["comparisons_json"] or []
    refs = parsed_fields["evidence_refs_json"] or []

    # Lookup maps from CaseContext
    eligible_scope_ids = {sc["scope_id"] for sc in case_context["eligible_scopes"]}
    ineligible_scope_ids = {sc["scope_id"] for sc in case_context["ineligible_scopes"]}
    client_ad_ids = {ad["ad_id"] for ad in case_context["client_ads"]}
    peer_ad_ids = {ad["ad_id"] for ad in case_context["peer_ads"]}
    scope_caps: dict[str, float | None] = case_context["scope_spend_caps"]
    active_limits: dict[tuple[str, str], dict[str, Any]] = {
        (lim["scope_id"], lim["ad_id"]): lim
        for lim in case_context["ad_limits"]["active_list"]
    }
    ctx_metrics: dict[tuple[str, str], dict[str, Any]] = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m
        for m in case_context["eligible_metrics"] + case_context["ineligible_metrics"]
    }
    plan_dm_map: dict[tuple[str, str], dict[str, Any]] = {}
    for dm in dms:
        ad_id = dm.get("ad_variant_id")
        sid = (dm.get("scope") or {}).get("scope_id")
        if isinstance(ad_id, str) and isinstance(sid, str):
            plan_dm_map[(ad_id, sid)] = dm

    # (a) Eligible placement check
    elig_ok = True
    seen_funded: set[tuple[str, str]] = set()
    for i, a in enumerate(allocs):
        ad_id = a.get("ad_variant_id")
        sid = (a.get("scope") or {}).get("scope_id")
        amt = a.get("allocation_usd")
        if not isinstance(ad_id, str) or not isinstance(sid, str):
            elig_ok = False
            continue
        if (ad_id, sid) in seen_funded:
            elig_ok = False
            errors.append(
                f"allocations_json[{i}]: duplicate funded placement ({ad_id}, {sid})"
            )
        seen_funded.add((ad_id, sid))

        if sid not in eligible_scope_ids:
            elig_ok = False
            if sid in ineligible_scope_ids:
                errors.append(
                    f"allocations_json[{i}]: scope {sid!r} is ineligible in case_scopes.sqlite"
                )
            else:
                errors.append(
                    f"allocations_json[{i}]: scope {sid!r} does not belong to {expected_case_id}"
                )
        if ad_id in peer_ad_ids:
            elig_ok = False
            errors.append(
                f"allocations_json[{i}]: ad {ad_id!r} is a peer ad and cannot be funded"
            )
        elif ad_id not in client_ad_ids:
            elig_ok = False
            errors.append(
                f"allocations_json[{i}]: ad {ad_id!r} is not a client ad for {req['campaign_id']}"
            )
        if _is_number(amt) and amt <= 0:
            elig_ok = False
            errors.append(
                f"allocations_json[{i}]: funded placement must have positive allocation_usd, got {amt}"
            )

    # (b) Spend cap check (scope_caps + active ad_limits)
    caps_ok = True
    spend_by_scope: dict[str, float] = defaultdict(float)
    for i, a in enumerate(allocs):
        ad_id = a.get("ad_variant_id")
        sid = (a.get("scope") or {}).get("scope_id")
        amt = a.get("allocation_usd")
        if not isinstance(ad_id, str) or not isinstance(sid, str) or not _is_number(amt):
            continue
        spend_by_scope[sid] += float(amt)

        lim = active_limits.get((sid, ad_id))
        if lim is not None:
            if lim["max_spend_usd"] is not None and float(amt) > float(lim["max_spend_usd"]) + 1e-9:
                caps_ok = False
                errors.append(
                    f"allocations_json[{i}]: ({ad_id}, {sid}) allocation {amt} exceeds active ad_limit {lim['limit_id']} cap {lim['max_spend_usd']}"
                )
            if lim["remaining_capacity"] == 0 and float(amt) > 0:
                caps_ok = False
                errors.append(
                    f"allocations_json[{i}]: ({ad_id}, {sid}) has remaining_capacity=0 in {lim['limit_id']}"
                )

    for sid, total_scope_spend in spend_by_scope.items():
        cap = scope_caps.get(sid)
        if cap is not None and total_scope_spend > float(cap) + 1e-9:
            caps_ok = False
            errors.append(
                f"scope {sid!r}: total funded spend {round(total_scope_spend, 2)} exceeds scope max_spend_usd {cap}"
            )

    # (c) Budget reconciliation check (rollout allocations alone, NOT test costs)
    budget_ok = True
    raw_unalloc = plan.get("unallocated_budget_usd")
    try:
        unalloc_usd = float(raw_unalloc) if raw_unalloc is not None and raw_unalloc != "" else None
    except (TypeError, ValueError):
        unalloc_usd = None

    if unalloc_usd is None or isinstance(raw_unalloc, bool):
        budget_ok = False
        errors.append(
            f"unallocated_budget_usd must be numeric, got {raw_unalloc!r}"
        )
    else:
        if unalloc_usd < -1e-9:
            budget_ok = False
            errors.append(f"unallocated_budget_usd cannot be negative: {unalloc_usd}")
        total_alloc = sum(
            float(a["allocation_usd"])
            for a in allocs
            if _is_number(a.get("allocation_usd"))
        )
        budget_usd = float(req["budget_usd"])
        if round(total_alloc + unalloc_usd, 2) != round(budget_usd, 2):
            budget_ok = False
            errors.append(
                f"Budget mismatch: round({total_alloc} + {unalloc_usd}, 2) != round({budget_usd}, 2)"
            )
        for j, comp in enumerate(comps):
            if comp.get("status") == "proposed" and comp.get("available_for_test_usd") is not None:
                avail = comp["available_for_test_usd"]
                if not _is_number(avail) or round(float(avail), 2) != round(unalloc_usd, 2):
                    budget_ok = False
                    errors.append(
                        f"comparisons_json[{j}]: available_for_test_usd ({avail}) must equal unallocated_budget_usd ({unalloc_usd})"
                    )

    # (d) Secondary limit satisfaction on every funded placement
    sec_ok = True
    for i, a in enumerate(allocs):
        ad_id = a.get("ad_variant_id")
        sid = (a.get("scope") or {}).get("scope_id")
        if not isinstance(ad_id, str) or not isinstance(sid, str):
            continue
        key = (ad_id, sid)

        plan_dm = plan_dm_map.get(key)
        if plan_dm is not None:
            sec_block = plan_dm.get("secondary") or {}
            ml = sec_block.get("meets_limit")
            if ml is False:
                sec_ok = False
                errors.append(
                    f"allocations_json[{i}]: funded ({ad_id}, {sid}) has meets_limit=False in decision_metrics_json"
                )
            elif ml is None and require_settled_secondary:
                sec_ok = False
                errors.append(
                    f"allocations_json[{i}]: funded ({ad_id}, {sid}) has unsettled meets_limit=None in decision_metrics_json"
                )

        ctx_dm = ctx_metrics.get(key)
        if ctx_dm is None:
            warnings.append(
                f"allocations_json[{i}]: funded ({ad_id}, {sid}) has no historical delivery metrics in CaseContext"
            )
            if require_settled_secondary:
                sec_ok = False
                errors.append(
                    f"allocations_json[{i}]: funded ({ad_id}, {sid}) lacks settled secondary metric evidence"
                )
        else:
            ctx_ml = ctx_dm["secondary"]["meets_limit"]
            if ctx_ml is False:
                sec_ok = False
                errors.append(
                    f"allocations_json[{i}]: funded ({ad_id}, {sid}) fails secondary limit in DB ({ctx_dm['secondary']['value']}% {ctx_dm['secondary']['operator']} {ctx_dm['secondary']['limit']}%)"
                )
            elif ctx_ml is None and require_settled_secondary:
                sec_ok = False
                errors.append(
                    f"allocations_json[{i}]: funded ({ad_id}, {sid}) has unsettled secondary metric status={ctx_dm['secondary']['status']!r} in DB"
                )

    # Check exact metric value alignment for any confirmed DB metrics reported in decision_metrics_json
    for key, plan_dm in plan_dm_map.items():
        ctx_dm = ctx_metrics.get(key)
        if ctx_dm is None:
            continue
        p_plan = plan_dm.get("primary") or {}
        p_ctx = ctx_dm["primary"]
        if (
            p_ctx["status"] == "confirmed"
            and p_ctx["value"] is not None
            and p_plan.get("status") == "confirmed"
            and _is_number(p_plan.get("value"))
            and abs(float(p_plan["value"]) - float(p_ctx["value"])) > 0.05
        ):
            sec_ok = False
            errors.append(
                f"decision_metrics_json {key}: primary value {p_plan['value']} != DB value {p_ctx['value']}"
            )
        s_plan = plan_dm.get("secondary") or {}
        s_ctx = ctx_dm["secondary"]
        if (
            s_ctx["status"] == "confirmed"
            and s_ctx["value"] is not None
            and s_plan.get("status") == "confirmed"
            and _is_number(s_plan.get("value"))
            and abs(float(s_plan["value"]) - float(s_ctx["value"])) > 0.05
        ):
            sec_ok = False
            errors.append(
                f"decision_metrics_json {key}: secondary value {s_plan['value']} != DB value {s_ctx['value']}"
            )

    # (e) Every source_id exists in CaseContext
    refs_ok = True
    valid_source_ids = set(case_context["valid_source_ids"])
    for i, ref in enumerate(refs):
        sid = ref.get("source_id")
        if isinstance(sid, str) and sid and sid not in valid_source_ids:
            refs_ok = False
            errors.append(
                f"evidence_refs_json[{i}]: source_id {sid!r} not found in CaseContext valid_source_ids"
            )
    for i, cr in enumerate(creatives):
        sid = cr.get("source_id")
        if isinstance(sid, str) and sid and sid not in valid_source_ids:
            refs_ok = False
            errors.append(
                f"creative_recommendations_json[{i}]: source_id {sid!r} not found in CaseContext valid_source_ids"
            )
    for i, comp in enumerate(comps):
        cid = comp.get("comparison_id")
        if isinstance(cid, str) and cid and cid not in valid_source_ids:
            refs_ok = False
            errors.append(
                f"comparisons_json[{i}]: comparison_id {cid!r} not found in CaseContext valid_source_ids"
            )

    checks = {
        "valid_json_schema": valid_json_schema,
        "eligible_placements": elig_ok,
        "spend_limits_respected": caps_ok,
        "budget_reconciliation": budget_ok,
        "secondary_limit_satisfied": sec_ok,
        "valid_evidence_refs": refs_ok,
    }
    return {
        "case_id": expected_case_id,
        "passed": len(errors) == 0 and all(checks.values()),
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }
