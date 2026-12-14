"""Strict Pydantic v2 schemas matching dataset/output_json.md and output.csv."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

OUTPUT_CSV_COLUMNS = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

MetricStatus = Literal[
    "confirmed",
    "pending",
    "unavailable",
    "partial_window",
    "projected",
]


def _clean_number(val: float) -> int | float:
    rounded = round(float(val), 2)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def compact_json(data: list[dict[str, Any]]) -> str:
    """Serialize a list of objects as compact single-line JSON."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _require_non_empty(v: str, field_name: str) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return v


class ScopeRef(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scope_id: str

    @field_validator("scope_id")
    @classmethod
    def _check_scope_id(cls, v: str) -> str:
        return _require_non_empty(v, "scope_id")


class AllocationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float

    @field_validator("ad_variant_id")
    @classmethod
    def _check_ad_variant_id(cls, v: str) -> str:
        return _require_non_empty(v, "ad_variant_id")

    @field_validator("allocation_usd")
    @classmethod
    def _check_allocation_usd(cls, v: float) -> float:
        if v <= 0:
            raise ValueError(f"allocation_usd must be > 0, got {v}")
        return float(v)

    def to_output_dict(self) -> dict[str, Any]:
        return {
            "ad_variant_id": self.ad_variant_id,
            "scope": {"scope_id": self.scope.scope_id},
            "allocation_usd": _clean_number(self.allocation_usd),
        }


class PrimaryMetric(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    value: float | None = None
    unit: str
    status: MetricStatus

    @field_validator("name", "unit")
    @classmethod
    def _check_non_empty(cls, v: str, info: Any) -> str:
        return _require_non_empty(v, info.field_name)

    def to_output_dict(self) -> dict[str, Any]:
        val: int | float | None = None
        if self.value is not None:
            val = (
                int(round(self.value))
                if self.unit == "count" and float(self.value).is_integer()
                else round(float(self.value), 2)
            )
        return {
            "name": self.name,
            "value": val,
            "unit": self.unit,
            "status": self.status,
        }


class SecondaryMetric(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    value: float | None = None
    unit: str
    status: MetricStatus
    operator: Literal["<=", ">="]
    limit: float
    meets_limit: bool | None = None

    @field_validator("name", "unit")
    @classmethod
    def _check_non_empty(cls, v: str, info: Any) -> str:
        return _require_non_empty(v, info.field_name)

    def to_output_dict(self) -> dict[str, Any]:
        val = round(float(self.value), 2) if self.value is not None else None
        return {
            "name": self.name,
            "value": val,
            "unit": self.unit,
            "status": self.status,
            "operator": self.operator,
            "limit": _clean_number(self.limit),
            "meets_limit": self.meets_limit,
        }


class DecisionMetricItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ad_variant_id: str
    scope: ScopeRef
    spend_usd: float | None = None
    qualifying_outcomes: int | None = None
    primary: PrimaryMetric
    secondary: SecondaryMetric

    @field_validator("ad_variant_id")
    @classmethod
    def _check_ad_variant_id(cls, v: str) -> str:
        return _require_non_empty(v, "ad_variant_id")

    def to_output_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "ad_variant_id": self.ad_variant_id,
            "scope": {"scope_id": self.scope.scope_id},
        }
        if self.spend_usd is not None:
            d["spend_usd"] = round(float(self.spend_usd), 2)
        if self.qualifying_outcomes is not None:
            d["qualifying_outcomes"] = int(self.qualifying_outcomes)
        d["primary"] = self.primary.to_output_dict()
        d["secondary"] = self.secondary.to_output_dict()
        return d


class CreativeRecommendationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ad_variant_id: str | None = None
    element: str
    proposed_change: str
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None

    @field_validator("element", "proposed_change")
    @classmethod
    def _check_non_empty(cls, v: str, info: Any) -> str:
        return _require_non_empty(v, info.field_name)

    def to_output_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "ad_variant_id": self.ad_variant_id,
            "element": self.element,
            "proposed_change": self.proposed_change,
        }
        if self.reference is not None:
            d["reference"] = self.reference
        if self.reason is not None:
            d["reason"] = self.reason
        if self.source_id is not None:
            d["source_id"] = self.source_id
        return d


class ComparisonItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["analyzed", "proposed"]
    comparison_id: str | None = None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | None = None
    available_for_test_usd: float | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None

    @model_validator(mode="after")
    def _validate_comparison_status_fields(self) -> "ComparisonItem":
        if self.status == "analyzed":
            if not self.comparison_id:
                raise ValueError("analyzed comparison requires comparison_id")
            if not self.finding:
                raise ValueError("analyzed comparison requires finding")
        else:
            if self.comparison_id is not None:
                raise ValueError("proposed comparison must have comparison_id=None")
            if not self.decision_rule:
                raise ValueError("proposed comparison requires decision_rule")
        return self

    def to_output_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "status": self.status,
            "comparison_id": self.comparison_id,
            "arms": list(self.arms),
            "varied": list(self.varied),
            "held_fixed": list(self.held_fixed),
        }
        if self.finding is not None:
            d["finding"] = self.finding
        if self.decision_rule is not None:
            d["decision_rule"] = self.decision_rule
        if self.estimated_cost_usd is not None:
            d["estimated_cost_usd"] = _clean_number(self.estimated_cost_usd)
        if self.available_for_test_usd is not None:
            d["available_for_test_usd"] = _clean_number(self.available_for_test_usd)
        if self.fits_budget is not None:
            d["fits_budget"] = self.fits_budget
        if self.fits_deadline is not None:
            d["fits_deadline"] = self.fits_deadline
        return d


class EvidenceRefItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source_id: str
    detail: str

    @field_validator("source_id", "detail")
    @classmethod
    def _check_non_empty(cls, v: str, info: Any) -> str:
        return _require_non_empty(v, info.field_name)

    def to_output_dict(self) -> dict[str, Any]:
        return {"source_id": self.source_id, "detail": self.detail}


class CampaignPlan(BaseModel):
    """Complete plan matching all 8 columns of output.csv."""

    model_config = ConfigDict(extra="ignore")

    case_id: str
    allocations_json: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float
    decision_metrics_json: list[DecisionMetricItem] = Field(default_factory=list)
    creative_recommendations_json: list[CreativeRecommendationItem] = Field(
        default_factory=list
    )
    comparisons_json: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs_json: list[EvidenceRefItem] = Field(default_factory=list)
    rationale: str

    @field_validator("case_id", "rationale")
    @classmethod
    def _check_non_empty(cls, v: str, info: Any) -> str:
        return _require_non_empty(v, info.field_name)

    @field_validator("unallocated_budget_usd")
    @classmethod
    def _check_unalloc(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"unallocated_budget_usd must be >= 0, got {v}")
        return float(v)

    def to_parsed_dict(self) -> dict[str, Any]:
        """Return Python-dict form compatible with verify_campaign_plan."""
        return {
            "case_id": self.case_id,
            "allocations_json": [a.to_output_dict() for a in self.allocations_json],
            "unallocated_budget_usd": _clean_number(self.unallocated_budget_usd),
            "decision_metrics_json": [
                m.to_output_dict() for m in self.decision_metrics_json
            ],
            "creative_recommendations_json": [
                c.to_output_dict() for c in self.creative_recommendations_json
            ],
            "comparisons_json": [c.to_output_dict() for c in self.comparisons_json],
            "evidence_refs_json": [e.to_output_dict() for e in self.evidence_refs_json],
            "rationale": self.rationale.strip(),
        }

    def to_csv_row(self) -> dict[str, Any]:
        """Serialize all 8 columns for output.csv with compact single-line JSON."""
        parsed = self.to_parsed_dict()
        return {
            "case_id": parsed["case_id"],
            "allocations_json": compact_json(parsed["allocations_json"]),
            "unallocated_budget_usd": parsed["unallocated_budget_usd"],
            "decision_metrics_json": compact_json(parsed["decision_metrics_json"]),
            "creative_recommendations_json": compact_json(
                parsed["creative_recommendations_json"]
            ),
            "comparisons_json": compact_json(parsed["comparisons_json"]),
            "evidence_refs_json": compact_json(parsed["evidence_refs_json"]),
            "rationale": parsed["rationale"],
        }
