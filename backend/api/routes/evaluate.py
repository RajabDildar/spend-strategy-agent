"""Trace retrieval and cross-provider evaluation endpoints."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.api.deps import (
    AppSettings,
    EvalLLMFactory,
    ensure_dataset_ready_or_503,
    get_dataset_store,
    get_eval_llm_factory,
    get_settings,
    load_requests_or_503,
    validate_case_id,
)
from backend.api.models import (
    EvaluateCaseVerdict,
    EvaluateJudgeUsageModel,
    EvaluateJudgeVerdictModel,
    EvaluateRequest,
    EvaluateResponse,
    EvaluateSummaryModel,
    TraceResponse,
)
from backend.services.llm_provider import get_configured_agent_provider
from evaluator import evaluate_cases
from tools.db_tools import DatasetStore

router = APIRouter(prefix="/api/v1", tags=["traces", "evaluate"])


def _load_trace_sync(settings: AppSettings, case_id: str) -> TraceResponse:
    validate_case_id(case_id)

    traces_root = settings.traces_dir.resolve()
    trace_path = (traces_root / f"{case_id}.json").resolve()
    if not trace_path.is_relative_to(traces_root):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid trace path for case_id: {case_id!r}",
        )

    if not trace_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trace not found for case_id={case_id!r}.",
        )

    try:
        payload = json.loads(trace_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read trace JSON for {case_id!r}: {exc}",
        ) from exc

    return TraceResponse.model_validate(payload)


def _select_target_requests(
    req: EvaluateRequest,
    settings: AppSettings,
    all_requests: list[dict[str, str]],
) -> list[dict[str, str]]:
    requested_ids: list[str] = []
    seen: set[str] = set()
    if req.case_id is not None:
        cid = validate_case_id(req.case_id)
        requested_ids.append(cid)
        seen.add(cid)
    if req.case_ids:
        for raw_cid in req.case_ids:
            cid = validate_case_id(raw_cid.strip())
            if cid not in seen:
                requested_ids.append(cid)
                seen.add(cid)

    if requested_ids:
        by_id = {row["case_id"]: row for row in all_requests}
        missing = [cid for cid in requested_ids if cid not in by_id]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Case(s) not found in marketing_requests.csv: {missing}",
            )
        return [by_id[cid] for cid in requested_ids]

    selected = [
        row
        for row in all_requests
        if (settings.traces_dir / f"{row['case_id']}.json").is_file()
    ]
    if req.limit is not None:
        selected = selected[: req.limit]
    return selected


def _evaluate_traces_sync(
    req: EvaluateRequest,
    settings: AppSettings,
    store: DatasetStore,
    eval_llm_factory: EvalLLMFactory | None,
) -> EvaluateResponse:
    ensure_dataset_ready_or_503(settings.dataset_dir)
    all_requests = load_requests_or_503(settings.dataset_dir)
    selected_requests = _select_target_requests(req, settings, all_requests)

    llm_client = None
    factory_error: str | None = None
    if req.run_llm_judge and eval_llm_factory is not None:
        try:
            llm_client = eval_llm_factory(settings, req.eval_provider, req.eval_model)
        except Exception as exc:
            factory_error = str(exc)

    if factory_error is not None:
        if req.fail_on_judge_error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"LLM judge initialization failed: {factory_error}",
            )
        eval_result = evaluate_cases(
            requests=selected_requests,
            dataset_dir=settings.dataset_dir,
            traces_dir=settings.traces_dir,
            allow_trace_row_fallback=True,
            run_llm_judge=False,
            eval_provider=req.eval_provider,
            eval_model=req.eval_model,
            store=store,
        )
        eval_result["judge_error"] = factory_error
        for item in eval_result["case_results"]:
            item["judge_status"] = "DET_ONLY"
    else:
        eval_result = evaluate_cases(
            requests=selected_requests,
            dataset_dir=settings.dataset_dir,
            traces_dir=settings.traces_dir,
            allow_trace_row_fallback=True,
            run_llm_judge=req.run_llm_judge,
            batch_size=req.batch_size,
            max_llm_batches=None,
            eval_provider=req.eval_provider,
            eval_model=req.eval_model,
            llm_client=llm_client,
            store=store,
        )

    if req.fail_on_judge_error and eval_result["judge_error"]:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"LLM judge evaluation failed: {eval_result['judge_error']}",
        )

    judge_tracker = eval_result["judge_tracker"]
    usage_summary = judge_tracker.summarize(num_requests=max(1, len(selected_requests)))
    last_model = (
        str(judge_tracker.events[-1].get("model"))
        if judge_tracker.events
        else None
    )

    verdicts: list[EvaluateCaseVerdict] = []
    for item in eval_result["case_results"]:
        jv_raw = item["judge"]
        jv_model = (
            EvaluateJudgeVerdictModel.model_validate(jv_raw.model_dump())
            if jv_raw is not None
            else None
        )
        verdicts.append(
            EvaluateCaseVerdict(
                case_id=item["case_id"],
                campaign_id=item["campaign_id"],
                final_verdict=item["final_verdict"],
                evidence_ok=item["evidence_ok"],
                reasoning_ok=item["reasoning_ok"],
                decision_ok=item["decision_ok"],
                errors=list(item["errors"]),
                warnings=list(item["warnings"]),
                retries_used=int(item["retries_used"]),
                tools_used=list(item["tools_used"]),
                judge=jv_model,
                judge_status=item["judge_status"],
                note=item["note"],
            )
        )

    judge_usage = EvaluateJudgeUsageModel(
        provider=eval_result["eval_provider"],
        model=last_model,
        models_configured=list(eval_result["eval_models"]),
        calls_count=int(usage_summary["total_model_calls"]),
        input_tokens=int(usage_summary["total_input_tokens"]),
        output_tokens=int(usage_summary["total_output_tokens"]),
        total_tokens=int(usage_summary["total_tokens"]),
        estimated_cost_usd=float(usage_summary["estimated_total_cost_usd"]),
    )

    return EvaluateResponse(
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        run_llm_judge=req.run_llm_judge,
        agent_provider=get_configured_agent_provider(),
        eval_provider=eval_result["eval_provider"],
        eval_models=list(eval_result["eval_models"]),
        judge_error=eval_result["judge_error"],
        summary=EvaluateSummaryModel.model_validate(eval_result["summary"]),
        judge_usage=judge_usage,
        verdicts=verdicts,
    )


@router.get(
    "/traces/{case_id}",
    response_model=TraceResponse,
    summary="Get persisted case trace",
)
async def get_case_trace(
    case_id: str,
    settings: AppSettings = Depends(get_settings),
) -> TraceResponse:
    """Return the persisted JSON execution trace, verifier audit, and token usage for case_id."""
    return await asyncio.to_thread(_load_trace_sync, settings, case_id)


@router.post(
    "/evaluate",
    response_model=EvaluateResponse,
    summary="Evaluate single case or batch of traces (deterministic + optional LLM-judge)",
)
async def evaluate_endpoint(
    req: EvaluateRequest,
    settings: AppSettings = Depends(get_settings),
    store: DatasetStore = Depends(get_dataset_store),
    eval_llm_factory: EvalLLMFactory | None = Depends(get_eval_llm_factory),
) -> EvaluateResponse:
    """Run deterministic checks and optional cross-provider LLM-judge evaluation on persisted traces."""
    return await asyncio.to_thread(
        _evaluate_traces_sync,
        req,
        settings,
        store,
        eval_llm_factory,
    )
