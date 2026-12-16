"""Pydantic v2 request and response schemas for the Spend Strategy Agent API."""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas import CampaignPlan, PrimaryMetric, ScopeRef, SecondaryMetric
from tools.media_inspector import CreativeInspectionResult


class ModelsInfo(BaseModel):
    agent_provider: Literal["gemini", "openai"] = "gemini"
    agent_models: list[str]
    media_models: list[str]
    eval_provider: Literal["gemini", "openai"] = "gemini"
    eval_models: list[str]
    gemini_api_key_configured: bool
    openai_api_key_configured: bool = False
    openai_base_url: str | None = None


class DatasetHealthInfo(BaseModel):
    available: bool
    dataset_dir: str
    requests_count: int
    campaign_briefs_count: int
    sqlite_dbs_present: list[str]
    missing_files: list[str]


class ModelUsageBreakdown(BaseModel):
    model: str
    provider: str = "gemini"
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class CacheStatsInfo(BaseModel):
    creative_cache_exists: bool
    creative_cache_entries: int
    completed_traces_count: int
    usage_events_count: int
    usage_total_tokens: int
    usage_estimated_cost_usd: float
    session_model_calls: int
    usage_input_tokens: int = 0
    usage_output_tokens: int = 0
    usage_cached_tokens: int = 0
    usage_cache_hits_count: int = 0
    usage_by_model: list[ModelUsageBreakdown] = Field(default_factory=list)


class RateLimitErrorResponse(BaseModel):
    """HTTP 429 payload returned when public-demo per-IP quota is exceeded."""

    error_code: Literal["RATE_LIMIT_EXCEEDED"] = "RATE_LIMIT_EXCEEDED"
    detail: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    timestamp: str
    models: ModelsInfo
    dataset: DatasetHealthInfo
    cache: CacheStatsInfo


class CampaignSummary(BaseModel):
    campaign_id: str
    title: str | None = None
    brief_file: str | None = None
    total_cases: int
    completed_cases: int
    unrun_cases: int
    objectives: list[str] = Field(default_factory=list)
    case_ids: list[str] = Field(default_factory=list)


class CampaignListResponse(BaseModel):
    total: int
    items: list[CampaignSummary]


class CaseSummary(BaseModel):
    case_id: str
    campaign_id: str
    campaign_title: str | None = None
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float
    status: Literal["unrun", "completed"]
    verifier_passed: bool | None = None
    retries_used: int | None = None
    saved_at: str | None = None


class CaseListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    completed_count: int
    unrun_count: int
    items: list[CaseSummary]


class CaseRequestModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float


class CampaignBriefModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    campaign_id: str
    brief_file: str
    title: str
    content: str


class CaseScopeModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    scope_id: str
    case_id: str | None = None
    country: str
    region: str | None = None
    audience: str
    platform: str
    channel: str
    device: str | None = None
    os: str | None = None
    language: str | None = None
    age_band: str | None = None
    eligible: bool | None = None
    max_spend_usd: float | None = None
    is_peer: bool | None = None


class AdModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    ad_id: str
    campaign_id: str
    ad_copy: str | None = None
    cta: str | None = None
    media_path: str
    ad_source: Literal["campaign", "peer"]
    brand: str
    is_peer: bool
    media_paths: list[str] = Field(default_factory=list)


class AdLimitModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: float | None = None
    remaining_capacity: int | None = None
    effective_on: str
    reported_on: str
    reason: str


class AdLimitsCollectionModel(BaseModel):
    active: dict[str, AdLimitModel] = Field(default_factory=dict)
    active_list: list[AdLimitModel] = Field(default_factory=list)
    upcoming: list[AdLimitModel] = Field(default_factory=list)
    all_visible: list[AdLimitModel] = Field(default_factory=list)


class OutcomeReportModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: int | None = None
    reported_on: str
    settles_on: str | None = None
    measurement_definition: str | None = None


class SecondaryReportModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None = None
    denominator: int | None = None
    window_days: int
    reported_on: str
    settles_on: str | None = None


class ClientDeliveryModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    delivery_id: str
    scope_id: str
    delivery_date: str
    impressions: int
    clicks: int
    interactions: int | None = None
    video_starts: int | None = None
    spend_usd: float
    ad_id: str
    ad_source: str
    is_peer: bool = False
    outcome_reports: list[OutcomeReportModel] = Field(default_factory=list)
    secondary_reports: list[SecondaryReportModel] = Field(default_factory=list)


class PeerDeliveryModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    delivery_id: str
    ad_id: str
    brand: str | None = None
    ad_source: Literal["peer"] = "peer"
    is_peer: bool = True
    scope_id: str
    scope: CaseScopeModel | None = None
    delivery_date: str
    spend_usd: float
    impressions: int
    clicks: int
    ad_copy: str | None = None
    cta: str | None = None
    media_paths: list[str] = Field(default_factory=list)
    outcome_reports: list[OutcomeReportModel] = Field(default_factory=list)
    secondary_reports: list[SecondaryReportModel] = Field(default_factory=list)


class SecondaryCountsModel(BaseModel):
    numerator: int | None = None
    denominator: int | None = None


class PlacementMetricModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    ad_variant_id: str
    scope: ScopeRef
    scope_eligible: bool
    region: str | None = None
    country: str | None = None
    platform: str | None = None
    channel: str | None = None
    audience: str | None = None
    delivery_ids: list[str] = Field(default_factory=list)
    spend_usd: float
    qualifying_outcomes: int | None = None
    impressions: int
    clicks: int
    primary: PrimaryMetric
    secondary: SecondaryMetric
    secondary_counts: SecondaryCountsModel
    scope_max_spend_usd: float | None = None
    ad_limit_max_spend_usd: float | None = None
    remaining_capacity: int | None = None
    effective_max_spend_usd: float
    outcome_report_ids: list[str] = Field(default_factory=list)
    secondary_report_ids: list[str] = Field(default_factory=list)
    ad_limit_id: str | None = None


class ABTestSecondaryMetric(SecondaryMetric):
    numerator: int | None = None
    denominator: int | None = None


class ABTestArmModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    arm_id: str
    delivery_ids: list[str] = Field(default_factory=list)
    ad_ids: list[str] = Field(default_factory=list)
    scope_ids: list[str] = Field(default_factory=list)
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: str
    spend_usd: float
    qualifying_outcomes: int | None = None
    primary: PrimaryMetric
    secondary: ABTestSecondaryMetric
    outcome_report_ids: list[str] = Field(default_factory=list)
    secondary_report_ids: list[str] = Field(default_factory=list)


class ABTestModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    comparison_id: str
    reported_on: str
    arms: list[ABTestArmModel] = Field(default_factory=list)


class VideoSegmentMetricModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None = None
    reported_on: str
    ad_id: str | None = None
    scope_id: str | None = None
    is_peer: bool = False
    retention_pct: float | None = None
    cta_clicks_per_100_starts: float | None = None


class CaseContextResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    default_as_of: str
    effective_as_of: str
    as_of_overridden: bool
    request: CaseRequestModel
    campaign_brief: CampaignBriefModel
    eligible_scopes: list[CaseScopeModel] = Field(default_factory=list)
    ineligible_scopes: list[CaseScopeModel] = Field(default_factory=list)
    scope_spend_caps: dict[str, float | None] = Field(default_factory=dict)
    client_ads: list[AdModel] = Field(default_factory=list)
    peer_ads: list[AdModel] = Field(default_factory=list)
    ad_limits: AdLimitsCollectionModel
    client_deliveries: list[ClientDeliveryModel] = Field(default_factory=list)
    peer_deliveries: list[PeerDeliveryModel] = Field(default_factory=list)
    eligible_metrics: list[PlacementMetricModel] = Field(default_factory=list)
    ineligible_metrics: list[PlacementMetricModel] = Field(default_factory=list)
    settled_metrics: list[PlacementMetricModel] = Field(default_factory=list)
    pending_or_unsettled_metrics: list[PlacementMetricModel] = Field(default_factory=list)
    ab_tests: list[ABTestModel] = Field(default_factory=list)
    video_segment_metrics: list[VideoSegmentMetricModel] = Field(default_factory=list)
    valid_source_ids: list[str] = Field(default_factory=list)


class TraceContextSummary(BaseModel):
    model_config = ConfigDict(extra="allow")

    objective: str
    budget_usd: float
    eligible_scopes: int
    ineligible_scopes: int
    client_ads: int
    peer_ads: int
    active_ad_limits: int
    ab_tests: int
    video_segment_metrics: int
    valid_source_ids_count: int


class VerifierAuditModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    case_id: str
    passed: bool
    checks: dict[str, bool] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TraceTokenUsage(BaseModel):
    model_config = ConfigDict(extra="allow")

    calls: list[dict[str, Any]] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class TraceResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    case_id: str
    campaign_id: str
    as_of: str
    saved_at: str
    context_summary: TraceContextSummary
    allocation_hint: dict[str, Any] | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    retries_used: int = 0
    verification_history: list[VerifierAuditModel] = Field(default_factory=list)
    verifier_result: VerifierAuditModel | None = None
    final_plan: CampaignPlan | None = None
    csv_row: dict[str, Any] | None = None
    token_usage: TraceTokenUsage


class AllocateRequest(BaseModel):
    """Request body for POST /api/v1/allocate and POST /api/v1/allocate/stream."""

    case_id: str = Field(..., min_length=1, description="Target case_id from marketing_requests.csv")
    as_of_override: date | None = Field(
        default=None,
        description="Optional cutoff date override (YYYY-MM-DD) for live what-if evaluation",
    )
    budget_override_usd: float | None = Field(
        default=None,
        ge=0.0,
        description="Optional budget override in USD (>= 0) for live what-if evaluation",
    )
    max_verify_retries: int | None = Field(
        default=None,
        ge=0,
        le=5,
        description="Optional override for maximum deterministic verifier retries",
    )
    require_approval_above_usd: float | None = Field(
        default=None,
        ge=0.0,
        description=(
            "Optional spend threshold in USD; pause before saving trace for human approval "
            "when total allocated spend exceeds this amount or verifier warnings occur."
        ),
    )

    @field_validator("case_id")
    @classmethod
    def _strip_non_empty_case_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("case_id must be a non-empty string")
        return cleaned

    @field_validator("budget_override_usd", "require_approval_above_usd")
    @classmethod
    def _check_finite_budget(cls, value: float | None, info: Any) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{info.field_name} must be a finite number")
        return value


class AllocateUsageSummary(BaseModel):
    model: str | None = None
    models: list[str] = Field(default_factory=list)
    calls_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class AllocateTraceSummary(BaseModel):
    run_id: str
    case_id: str
    campaign_id: str
    default_as_of: str
    effective_as_of: str
    as_of_overridden: bool
    default_budget_usd: float
    effective_budget_usd: float
    budget_overridden: bool
    retries_used: int = 0
    tool_calls_count: int = 0
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    verifier_result: VerifierAuditModel
    verification_history: list[VerifierAuditModel] = Field(default_factory=list)
    fallback_used: bool = False
    saved_at: str | None = None
    trace_file: str | None = None


class AllocateResponse(BaseModel):
    """Synchronous allocation result returned by POST /api/v1/allocate."""

    run_id: str
    case_id: str
    plan: CampaignPlan
    usage: AllocateUsageSummary
    fallback_used: bool
    trace_summary: AllocateTraceSummary


class SSERunStartedPayload(BaseModel):
    run_id: str
    case_id: str
    as_of: str
    budget_usd: float
    timestamp: str


class SSENodeCompletedPayload(BaseModel):
    node: str
    duration_ms: float
    summary: dict[str, Any] = Field(default_factory=dict)


class SSEToolCalledPayload(BaseModel):
    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    cache_hit: bool = False
    result_preview: str = ""


class SSEVerifierResultPayload(BaseModel):
    passed: bool
    retry_count: int
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    checks: dict[str, bool] = Field(default_factory=dict)


class SSERunCompletedPayload(BaseModel):
    run_id: str
    case_id: str
    plan: CampaignPlan
    usage: AllocateUsageSummary
    fallback_used: bool
    retries_used: int = 0
    verifier_result: VerifierAuditModel | None = None


class SSERunErrorPayload(BaseModel):
    error_code: str
    message: str
    run_id: str | None = None
    case_id: str | None = None


class SSEApprovalRequiredPayload(BaseModel):
    run_id: str
    thread_id: str
    case_id: str
    as_of: str
    budget_usd: float
    require_approval_above_usd: float | None = None
    total_allocated_usd: float
    trigger_reasons: list[str] = Field(default_factory=list)
    plan: CampaignPlan
    verifier_result: VerifierAuditModel | None = None
    usage: AllocateUsageSummary
    fallback_used: bool = False
    retries_used: int = 0


class ResumeAllocationRequest(BaseModel):
    """Request body for POST /api/v1/allocate/{thread_id}/resume."""

    approved: bool = Field(..., description="True to approve and persist trace, False to reject with feedback")
    feedback: str | None = Field(
        default=None,
        max_length=2000,
        description="Optional reviewer feedback (used by agent_node when approved=False)",
    )
    stream: bool = Field(
        default=True,
        description="Stream resumed LangGraph updates as SSE (true) or return JSON (false)",
    )

    @field_validator("feedback")
    @classmethod
    def _normalize_feedback(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ResumeAllocationResponse(BaseModel):
    """Synchronous JSON response for POST /api/v1/allocate/{thread_id}/resume when stream=false."""

    status: Literal["completed", "approval_required"]
    thread_id: str
    run_id: str
    case_id: str
    plan: CampaignPlan
    usage: AllocateUsageSummary
    fallback_used: bool = False
    trace_summary: AllocateTraceSummary | None = None
    approval_required: SSEApprovalRequiredPayload | None = None


class SessionExpiredErrorResponse(BaseModel):
    """HTTP 404 payload when a checkpointed thread_id is missing (e.g. ephemeral disk reset)."""

    error_code: Literal["SESSION_EXPIRED"] = "SESSION_EXPIRED"
    detail: str


class EvaluateRequest(BaseModel):
    """Request body for POST /api/v1/evaluate (single case_id or batch of traces)."""

    case_id: str | None = Field(
        default=None,
        description="Evaluate a single case_id from marketing_requests.csv",
    )
    case_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Optional explicit batch of case_ids to evaluate",
    )
    run_llm_judge: bool = Field(
        default=False,
        description="Run configured LLM-as-a-Judge evaluator alongside deterministic checks",
    )
    eval_provider: Literal["gemini", "openai"] | None = Field(
        default=None,
        description="Optional override for EVAL_PROVIDER ('gemini' or 'openai')",
    )
    eval_model: str | None = Field(
        default=None,
        description="Optional override for EVAL_MODEL (single model or comma-separated list)",
    )
    batch_size: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of cases per LLM-judge batch call",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=500,
        description="Optional cap when auto-discovering completed traces",
    )
    fail_on_judge_error: bool = Field(
        default=False,
        description="If true, fail with HTTP 502 when the LLM judge encounters an error",
    )

    @field_validator("case_id", "eval_model")
    @classmethod
    def _strip_non_empty_optional(cls, value: str | None, info: Any) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} must not be empty when provided")
        return cleaned


class EvaluateJudgeVerdictModel(BaseModel):
    case_id: str
    reasoning_quality: Literal["PASS", "WARN", "FAIL"]
    creative_grounding: Literal["PASS", "WARN", "FAIL", "N/A"]
    test_feasibility: Literal["PASS", "WARN", "FAIL", "N/A"]
    judge_verdict: Literal["PASS", "WARN", "FAIL"]
    note: str


class EvaluateCaseVerdict(BaseModel):
    case_id: str
    campaign_id: str
    final_verdict: Literal["PASS", "PASS_WITH_WARNINGS", "FAIL"]
    evidence_ok: bool
    reasoning_ok: bool
    decision_ok: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    retries_used: int = 0
    tools_used: list[str] = Field(default_factory=list)
    judge: EvaluateJudgeVerdictModel | None = None
    judge_status: Literal["SKIPPED", "DET_ONLY", "EVALUATED"] = "SKIPPED"
    note: str


class EvaluateSummaryModel(BaseModel):
    total_cases: int
    evidence_pass_count: int
    reasoning_pass_count: int
    decision_pass_count: int
    judge_pass_count: int
    judge_warn_count: int
    judge_fail_count: int
    pass_count: int
    pass_with_warnings_count: int
    fail_count: int
    retry_distribution: dict[str, int] = Field(default_factory=dict)


class EvaluateJudgeUsageModel(BaseModel):
    provider: str | None = None
    model: str | None = None
    models_configured: list[str] = Field(default_factory=list)
    calls_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class EvaluateResponse(BaseModel):
    """Structured deterministic + optional LLM-judge verdict report."""

    evaluated_at: str
    run_llm_judge: bool
    agent_provider: Literal["gemini", "openai"]
    eval_provider: Literal["gemini", "openai"]
    eval_models: list[str] = Field(default_factory=list)
    judge_error: str | None = None
    summary: EvaluateSummaryModel
    judge_usage: EvaluateJudgeUsageModel
    verdicts: list[EvaluateCaseVerdict] = Field(default_factory=list)


class MediaUsageModel(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class MediaUploadResponse(BaseModel):
    """Structured multimodal inspection result for an uploaded creative asset."""

    filename: str
    original_filename: str
    media_url: str
    mime_type: str
    size_bytes: int
    sha256: str
    ad_id: str | None = None
    model: str | None = None
    cache_hit: bool = False
    usage: MediaUsageModel
    inspection: CreativeInspectionResult
