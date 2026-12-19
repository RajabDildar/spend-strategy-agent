# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Performance marketing leads and media buyers allocating remaining campaign budgets across placements, ads, and experiments under strict guardrail limits and decision cutoff dates (`as_of`).

## Product Purpose

`spend-strategy-agent` synthesizes read-only SQLite delivery/attribution evidence, markdown campaign briefs, and creative images/videos into a strictly verified, citation-grounded budget allocation plan—exposing real-time LangGraph SSE streaming, interactive `as_of` time-travel, Human-in-the-Loop (`interrupt`) approval gates, and cross-provider evaluation.

## Positioning

Strict `as_of` temporal isolation and deterministic verification: all data retrieval, pooled numerator/denominator metric math (avoiding Simpson's Paradox), unsettled-window checks, and constraint/citation enforcement live in deterministic Python/SQLite layers rather than LLM outputs.

## Operating Context

Agency and performance-marketing campaign allocation workflows on desktop/web:
- `/` — Main allocation dashboard with live SSE LangGraph stream, `as_of` time-travel slider, allocation charts, guardrail badges, creative inspector, and HITL approval gate modal.
- `/cases/[id]` — Case-level inspection view.
- `/evaluate` — Two-tier deterministic + cross-provider LLM-as-a-Judge evaluation view.

## Capabilities and Constraints

- Preserve the Next.js App Router + Tailwind + Recharts frontend stack (`frontend/`) and existing routes (`/`, `/cases/[id]`, `/evaluate`).
- Preserve the FastAPI SSE/REST backend contract (`backend/`), read-only SQLite dataset guarantees (`?mode=ro`), and deterministic verifier rules (`tools/verifier.py`).
- Never trust LLM outputs for dates, pooled metric math, or policy/guardrail enforcement.
- Key domain concepts that must remain clear in UI copy: `as_of` temporal cutoff, unsettled vs. settled secondary metric windows, pooled metrics, per-scope/per-ad caps, and `source_id` citations.

## Evidence on Hand

- Evaluated benchmark results in `README.md` and `evaluation/` (37 worked sample cases at 100% exact allocation/placement match; 500-case evaluation suite at 100% deterministic evidence/reasoning/decision invariants).
- Live frontend components in `frontend/src/components/` (`AllocationChart.tsx`, `ApprovalGateModal.tsx`, `CreativeInspector.tsx`, `GuardrailBadges.tsx`, `LiveTraceStream.tsx`, `TimeTravelSlider.tsx`, etc.).

## Product Principles

- **Verifiable over plausible:** Every allocation, metric, and guardrail status must trace back to deterministic SQLite evidence and `source_id` citations.
- **Temporal honesty:** Never leak post-`as_of` data or present unsettled secondary metric windows as finalized.
- **Human-in-the-loop control:** High-impact or gated allocations pause cleanly for explicit human review and feedback.
- **Scanability under density:** Complex budget, cap, and experiment data must remain legible and decisive for media buyers.
