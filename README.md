# spend-strategy-agent

[![CI](https://github.com/RajabDildar/spend-strategy-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/RajabDildar/spend-strategy-agent/actions/workflows/ci.yml)

**spend-strategy-agent** is an evidence-grounded, multimodal marketing budget allocation platform built with **LangGraph**, **FastAPI (SSE)**, **Next.js 15**, **Pydantic v2**, and **read-only SQLite**. Given a campaign allocation request with a decision cutoff date (`as_of`), remaining budget, optimization objective, and safety guardrail threshold, the agent synthesizes SQLite delivery/outcome logs, markdown campaign briefs, and creative images or videos into a verified, citation-backed spending plan.

- **Live Web Dashboard (Vercel):** https://spend-strategy-agent.vercel.app
- **Live Backend API (Render):** https://spend-strategy-api.onrender.com (Interactive OpenAPI docs at [`/docs`](https://spend-strategy-api.onrender.com/docs), service health at [`/api/v1/health`](https://spend-strategy-api.onrender.com/api/v1/health))

> **Demo Environment Note:** The live API runs on Render's free Docker tier. Cold starts can take ~30–60 seconds after inactivity, and when `/app/dataset` is empty on an ephemeral filesystem reset, `backend/start.sh` automatically seeds a self-contained 4-case synthetic demo dataset (`demo_01`–`demo_04`) so the dashboard works out of the box.

---

## Table of Contents

1. [What Problem This Agent Solves](#what-problem-this-agent-solves)
2. [How the Agent Works](#how-the-agent-works)
3. [Dashboard Walkthrough](#dashboard-walkthrough)
4. [System Components & Repository Layout](#system-components--repository-layout)
5. [Production Architecture](#production-architecture)
6. [REST & SSE API Reference](#rest--sse-api-reference)
7. [LLM Providers & Configuration](#llm-providers--configuration)
8. [Local Setup & Quickstart](#local-setup--quickstart)
9. [CLI Batch Runner & Evaluator](#cli-batch-runner--evaluator)
10. [Benchmark Results & Dataset Schema](#benchmark-results--dataset-schema)
11. [Testing & Utility Scripts](#testing--utility-scripts)
12. [License](#license)

---

## What Problem This Agent Solves

Automated performance-marketing budget allocators frequently fail in production due to subtle data-integrity hazards that LLMs are poorly suited to catch on their own:

1. **Temporal Leakage:** Reading ad delivery or attribution rows reported after the decision cutoff (`as_of`), or enforcing spend caps whose `effective_on` date is still in the future.
2. **Unsettled Windows & Provisional Exports:** Treating `pending` or `partial_window` secondary safety metrics (for example, a 7-day uninstall or return rate whose observation window `delivery_date + window_days <= as_of` has not closed yet) or operational dashboard exports as settled truth.
3. **Simpson's Paradox in Aggregations:** Averaging per-row percentages or conversion rates instead of pooling raw numerators and denominators (`sum(spend) / sum(outcomes)` and `100 * sum(numerator) / sum(denominator)`).
4. **Hard Constraint & Citation Violations:** Exceeding per-scope or per-ad caps, allocating spend to ineligible placements or competitor (`peer`) creatives, deducting proposed A/B test budgets from rollout unallocated funds, or citing fabricated `source_id` references.

**Design Principle:** Deterministic Python and read-only SQLite queries (`?mode=ro`) own all cutoff filtering, pooled numerator/denominator arithmetic, and guardrail checks (`tools/db_tools.py`, `tools/verifier.py`). The LLM focuses strictly on tool routing, multimodal creative inspection, A/B test design, and structured rationale synthesis.

---

## How the Agent Works

The core workflow is a compiled LangGraph `StateGraph` ([`agent/graph.py`](agent/graph.py)) with deterministic verification, bounded self-repair retries, and optional Human-in-the-Loop (HITL) approval checkpoints:

```mermaid
flowchart LR
    DB[("Read-Only SQLite (?mode=ro)\n+ Campaign Briefs")] --> Load["load_context_node\n(as_of cutoff + pooled math)"]
    Load --> Agent["agent_node\n(Gemini / OpenAI-compatible)"]
    Tools["Agent Tools\ninspect_creative_media\nget_peer_benchmarks\nrecheck_ab_test"] <--> Agent
    Cache[("cache/creative_cache.json")] <--> Tools
    Agent --> Verify["verify_node\n(Deterministic Verifier)"]
    Verify -->|"Failed & retries <= max"| Agent
    Verify -->|"Passed (below HITL threshold)"| Trace["save_trace_node\n(traces/<case_id>.json)"]
    Verify -->|"Above HITL threshold or warnings"| Gate["approval_gate_node\n(LangGraph interrupt + SqliteSaver)"]
    Gate -->|"Rejected with feedback"| Agent
    Gate -->|"Approved"| Trace
```

### Step-by-Step Execution Lifecycle

1. **Deterministic Context Assembly (`load_context_node`):**
   - Queries 8 SQLite tables in `?mode=ro` mode via `DatasetStore.build_case_context()` in [`tools/db_tools.py`](tools/db_tools.py).
   - Enforces `delivery_date <= as_of` and `reported_on <= as_of`, partitions `ad_limits` into active (`effective_on <= as_of`) vs. future limits, prefers signed reconciliations over provisional exports, and computes pooled primary and secondary metrics with explicit status flags (`confirmed`, `pending`, `partial_window`, `unavailable`, `projected`).
   - Computes a deterministic greedy allocation hint (`_compute_greedy_allocation_hint`) or reservation net-value projection (`_enrich_net_value_context`).
2. **Tool-Augmented Planning (`agent_node`):**
   - **Phase 1 (Tool Routing):** Using a compact prompt summary (`format_tool_decision_prompt`), the agent selectively calls:
     - `inspect_creative_media(ad_id)`: Inspects image, carousel, or `.mp4` video creatives via [`tools/media_inspector.py`](tools/media_inspector.py), using disk caching in `cache/creative_cache.json` keyed by `(ad_id, media_path, normalized_segment_hint)`.
     - `get_peer_benchmarks()`: Retrieves competitor/peer creative benchmarks when requested or needed for comparison.
     - `recheck_ab_test(comparison_id)`: Audits A/B test validity, confounding variables, and feasibility within budget.
   - **Phase 2 (Structured Output):** Produces a strict Pydantic v2 `CampaignPlan` ([`schemas.py`](schemas.py)).
   - **Resilience & Fallback:** Rate-limited (`RateLimiter`), exponential backoff on `429` / transient errors, ordered model fallback chains, and automatic fallback to `_build_deterministic_fallback_plan` if per-case LLM timeouts or provider failures occur.
3. **Deterministic Verification (`verify_node`):**
   - [`tools/verifier.py`](tools/verifier.py) checks schema validity, exact budget reconciliation (`sum(allocation_usd) + unallocated_budget_usd == budget_usd`), placement eligibility, active scope/ad spend caps, settled secondary guardrail compliance, metric accuracy, and `source_id` citation membership.
   - Any failure routes back to `agent_node` with exact diagnostics (up to `max_verify_retries`, defaulting to `2`).
4. **Optional Human-in-the-Loop Gate (`approval_gate_node`):**
   - When `require_approval_above_usd` is enabled with a SQLite checkpointer (`traces/checkpoints.sqlite`), allocations exceeding the threshold or carrying verifier warnings pause via LangGraph `interrupt()`.
   - A reviewer can approve the plan or reject it with natural-language feedback, sending the run back to `agent_node` for revision before re-verification.
5. **Trace & Artifact Persistence (`save_trace_node`):**
   - Persists full execution traces, tool calls, verifier audit history, token usage, and cost breakdown to `traces/<case_id>.json` and appends token events to `traces/usage_log.jsonl`.

---

## Dashboard Walkthrough

The Next.js 15 App Router frontend provides three primary views backed by FastAPI REST and SSE endpoints:

### 1. Case Directory (`/`)

Search and filter campaigns and marketing cases by status (`Ready to Run` vs. `Audited`), optimization objective, budget, and `as_of` cutoff date, or jump directly into representative benchmark scenarios.

![Case Directory Overview](docs/images/dashboard-overview.png)

### 2. Interactive Case Workbench (`/cases/[id]`)

Inspect a single case end to end: drag the **Decision Cutoff Ruler (`as_of`)** across timeline milestones to observe settled vs. unsettled guardrail flips in real time, test what-if budgets, configure an optional HITL dollar threshold, stream live LangGraph node and tool execution over SSE, and inspect multimodal image/video scene extractions.

![Interactive Case Workbench](docs/images/case-workbench.png)

### 3. Plan Verification & Token Costs (`/evaluate`)

Run deterministic audits across persisted traces, trigger an independent cross-provider LLM-as-a-Judge batch audit (`gemini` or `openai`), and inspect verifier retry distributions alongside per-model token and cost telemetry.

![Verification and Token Cost Dashboard](docs/images/evaluation-dashboard.png)

---

## System Components & Repository Layout

```text
spend-strategy-agent/
├── agent/
│   ├── graph.py                 # Compiled LangGraph StateGraph, tool routing, retry loop, HITL gate, fallback
│   └── prompts.py               # System instructions, compact CaseContext prompt, tool-routing prompt
├── tools/
│   ├── db_tools.py              # Read-only (?mode=ro) SQLite loader, as_of cutoffs, pooled metric math
│   ├── media_inspector.py       # Multimodal image/carousel/video inspector with cache & upload validation
│   ├── verifier.py              # Deterministic guardrail, budget, cap, schema & source_id verifier
│   └── usage_tracker.py         # Thread-safe JSONL token & USD cost tracker
├── backend/
│   ├── Dockerfile               # python:3.11-slim container for Render & Docker Compose
│   ├── start.sh                 # Seeds synthetic demo dataset when empty + launches Uvicorn
│   ├── api/
│   │   ├── app.py               # FastAPI app factory, CORS, slowapi limiter, router registration
│   │   ├── deps.py              # AppSettings, read-only DatasetStore, SQLite WAL & path guards
│   │   ├── models.py            # Pydantic v2 API request, response, and SSE payload models
│   │   ├── rate_limit.py        # Per-IP slowapi rate limiting (proxy-header aware)
│   │   └── routes/              # health.py, campaigns.py, allocate.py, evaluate.py, media.py
│   └── services/
│       ├── llm_provider.py      # Cross-provider abstraction (Gemini + OpenAI-compatible/Ollama)
│       ├── stream_runner.py     # Async LangGraph SSE frame emitter & HITL resume runner
│       └── checkpoint_store.py  # AsyncCompatibleSqliteSaver wrapping LangGraph SqliteSaver
├── frontend/
│   ├── Dockerfile               # Multi-stage Node 22 standalone Next.js build
│   └── src/
│       ├── app/                 # App Router pages: /, /cases/[id], /evaluate
│       ├── components/          # AllocationChart, ApprovalGateModal, CreativeInspector,
│       │                        # GuardrailBadges, LiveTraceStream, TimeTravelSlider, etc.
│       ├── hooks/               # useAllocateStream.ts (SSE parser), useBackendHealth.ts
│       └── lib/                 # Typed API client (api.ts), OpenAPI schema types (schema.d.ts)
├── scripts/                     # seed_demo_data.py, inspect_dataset.py, compare_samples.py, smoke_media.py
├── tests/                       # 10 offline unit & FastAPI integration test suites
├── evaluation/                  # Saved evaluation.md & usage_report.md from 500-case benchmark
├── main.py                      # Parallel CLI batch runner generating output.csv & traces/
├── evaluator.py                 # Two-tier deterministic + cross-provider LLM-as-a-Judge evaluator
├── schemas.py                   # Strict Pydantic v2 CampaignPlan and compact CSV serializers
├── docker-compose.yml           # Local full-stack orchestration (backend :8000 + frontend :3000)
├── render.yaml                  # Render Docker Web Service Blueprint
├── requirements.txt             # Python dependencies
└── .env.example                 # Environment variable template
```

---

## Production Architecture

In production, the frontend and backend are deployed independently so that real-time Server-Sent Events (SSE) stream directly from FastAPI to the browser without serverless function timeouts or proxy buffering:

```mermaid
flowchart LR
    Browser["Browser Client"] -->|"Page Load (HTTPS)"| Vercel["Vercel\nNext.js 15 Frontend\nspend-strategy-agent.vercel.app"]
    Browser -->|"Direct REST & SSE\n(NEXT_PUBLIC_API_URL)"| Render["Render Docker Web Service\nFastAPI + Uvicorn + slowapi\nspend-strategy-api.onrender.com"]
    Render -->|"Read-Only (?mode=ro)"| SQLite[("SQLite Campaign DBs\n+ Markdown Briefs")]
    Render <-->|"Read / Write"| State[("traces/*.json\ncheckpoints.sqlite\ncreative_cache.json")]
    Render <-->|"Structured Output +\nMultimodal Inspection"| LLM["LLM Providers\nGoogle Gemini (google-genai)\nor OpenAI-Compatible API"]
```

### Self-Hosting Your Own Deployment (Vercel + Render)

If you fork or clone this repository, you can deploy your own instance using the following steps:

1. **Backend on Render (`render.yaml`):**
   - Create a Render Blueprint or Docker Web Service from `render.yaml` (`spend-strategy-api`) with health check `/api/v1/health`.
   - Set `GEMINI_API_KEY` (and/or `OPENAI_API_KEY` if using OpenAI-compatible models) in Render environment variables.
   - Note your `https://<your-render-service>.onrender.com` URL and set `CORS_ORIGINS=https://<your-app>.vercel.app` once your frontend is deployed.
2. **Frontend on Vercel (`frontend/`):**
   - Import your repository in Vercel with **Root Directory** set to `frontend`.
   - Set `NEXT_PUBLIC_API_URL=https://<your-render-service>.onrender.com` so browser REST and SSE calls connect directly to your Render API.

---

## REST & SSE API Reference

All endpoints are served under `/api/v1` (full interactive schema at `/docs` and `/openapi.json`):

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Service status, dataset availability, configured models, cache hits, and per-model token/cost breakdown |
| `GET` | `/api/v1/campaigns` | List campaigns with brief titles and completed/total case counts |
| `GET` | `/api/v1/cases` | Paginated, filterable case directory (`campaign_id`, `status`, `search`, `limit`, `offset`) |
| `GET` | `/api/v1/cases/{case_id}/context` | Cutoff-enforced `CaseContext` with optional `?as_of=YYYY-MM-DD` override for time-travel inspection |
| `POST` | `/api/v1/allocate` | Synchronous LangGraph execution (rate-limited per IP; returns `completed` or `approval_required`) |
| `POST` | `/api/v1/allocate/stream` | Live SSE stream emitting `run_started`, `node_completed`, `tool_called`, `verifier_result`, `approval_required`, `run_completed`, and `run_error` |
| `POST` | `/api/v1/allocate/{thread_id}/resume` | Resume a checkpointed HITL session (`approved: true/false`, optional `feedback`, sync or SSE stream) |
| `GET` | `/api/v1/traces/{case_id}` | Retrieve persisted execution trace, verifier history, and token usage for `case_id` |
| `POST` | `/api/v1/evaluate` | Run deterministic invariants and optional cross-provider LLM-as-a-Judge across one or more traces |
| `POST` | `/api/v1/media/upload` | Validate (MIME + magic bytes, max 20 MB), store, and inspect uploaded image/MP4 creatives via `MediaInspector` |
| `GET` | `/api/v1/media/{filename}` | Serve dataset or uploaded creative assets with path-traversal protection and `X-Content-Type-Options: nosniff` |

---

## LLM Providers & Configuration

[`backend/services/llm_provider.py`](backend/services/llm_provider.py) decouples the agent and evaluator from any single model vendor:

- **Agent Provider (`AGENT_PROVIDER`):** `gemini` (default, via `google-genai`) or `openai` (any OpenAI-compatible Chat Completions endpoint such as OpenAI, OpenRouter, or local Ollama).
- **Evaluator Judge Provider (`EVAL_PROVIDER`):** `gemini` (default) or `openai`, allowing cross-provider evaluation (for example, Gemini generating plans and an OpenAI-compatible model judging them).
- **Multimodal Creative Inspection:** Uses `google-genai` (`GEMINI_MEDIA_MODELS`), handling inline bytes under 15 MB and the Gemini Files API (`files.upload` + polling + cleanup) for larger `.mp4` videos.

### Environment Variables

Copy `.env.example` to `.env` at the repository root:

| Variable | Default | Description |
| --- | --- | --- |
| `GEMINI_API_KEY` | — | Google Gemini API key (without a key, `main.py` and the agent fall back cleanly to deterministic planning) |
| `AGENT_PROVIDER` | `gemini` | Agent LLM backend: `gemini` or `openai` |
| `AGENT_MODEL` | — | Optional explicit model or comma-separated fallback list overriding provider defaults |
| `EVAL_PROVIDER` | `gemini` | Evaluator LLM-judge backend: `gemini` or `openai` |
| `EVAL_MODEL` | — | Optional explicit judge model or comma-separated fallback list |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible base URL (supports OpenAI, OpenRouter, or `http://localhost:11434/v1` for Ollama) |
| `OPENAI_API_KEY` | — | API key for the OpenAI-compatible provider |
| `GEMINI_MEDIA_MODELS` | `gemini-2.5-flash,gemini-2.5-flash-lite,gemini-3.1-flash-lite` | Comma-separated fallback order for multimodal inspection |
| `GEMINI_AGENT_MODELS` | `gemini-2.5-flash,gemini-2.5-flash-lite,gemini-3.1-flash-lite` | Comma-separated fallback order for the LangGraph agent |
| `GEMINI_EVAL_MODELS` | `gemini-2.5-flash,gemini-2.5-flash-lite,gemini-3.1-flash-lite` | Comma-separated fallback order for the batched evaluator |
| `GEMINI_RPM_LIMIT` | `30` | Requests-per-minute pacing limit (`0` disables pacing) |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed browser origins for FastAPI CORS |
| `RATE_LIMIT_ENABLED` | `true` | Enable per-IP `slowapi` quotas (`false` in CI/load testing) |
| `RATE_LIMIT_ALLOCATE` | `8/hour` | Per-IP quota across `/api/v1/allocate` and `/api/v1/allocate/stream` |
| `RATE_LIMIT_UPLOAD` | `10/hour` | Per-IP quota on `/api/v1/media/upload` |
| `SPEND_DATASET_DIR` | `./dataset` | Optional override for dataset directory path |
| `SPEND_TRACES_DIR` | `./traces` | Optional override for trace & checkpoint storage path |
| `SPEND_CACHE_PATH` | `./cache/creative_cache.json` | Optional override for multimodal creative cache file |
| `SPEND_UPLOADS_DIR` | `./uploads` | Optional override for uploaded media directory |

---

## Local Setup & Quickstart

### Prerequisites

- Python 3.11+ (CI tests run on Python 3.11)
- Node.js 22+ (only needed for running the frontend outside Docker)
- Docker & Docker Compose (optional, for one-command containerized setup)

### Option A: Full-Stack via Docker Compose

```bash
cp .env.example .env
# Optional: set GEMINI_API_KEY in .env
docker compose up --build
```

- Web UI: http://localhost:3000 (Evaluation dashboard at http://localhost:3000/evaluate)
- Backend API & Docs: http://localhost:8000/docs

### Option B: Local Development Servers

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
python3 scripts/seed_demo_data.py
uvicorn backend.api.app:app --reload --port 8000
```

In a second terminal:

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

### Option C: Zero-Dependency CLI Demo

Generate the self-contained 4-case synthetic demo dataset (`demo_01`–`demo_04`, all 8 SQLite databases, 4 markdown briefs, and 2 synthetic PNG creatives) and run the pipeline:

```bash
python3 scripts/seed_demo_data.py && python3 main.py --limit 4
```

> **Note:** `seed_demo_data.py` refuses to overwrite a non-empty directory unless `--force` is passed (use `--output-dir` to target another folder). If `GEMINI_API_KEY` is unset, `main.py` executes using its deterministic guardrail-compliant fallback planner.

---

## CLI Batch Runner & Evaluator

### Running `main.py`

```bash
python3 main.py
python3 main.py --input dataset/sample_marketing_requests.csv --output sample_pred.csv
python3 main.py --resume --rpm 30 --workers 4 --timeout 60
```

| Flag | Default | Description |
| --- | --- | --- |
| `--input` | `dataset/marketing_requests.csv` | Input marketing requests CSV path |
| `--output` | `output.csv` | Output allocation CSV path |
| `--limit` | `None` | Optional cap on number of requests to process |
| `--resume` | `False` | Skip `case_id`s that already have saved traces in `traces/` |
| `--rpm` | `GEMINI_RPM_LIMIT` (`30`) | Max API requests per minute (`0` disables pacing) |
| `--workers` | `1` | Number of concurrent worker threads |
| `--timeout` | `60.0` | Per-case LLM timeout in seconds before deterministic fallback |
| `--traces-dir` | `traces` | Output directory for `<case_id>.json` traces and `usage_log.jsonl` |

### Running `evaluator.py`

```bash
python3 evaluator.py --max-llm-batches 5 --batch-size 10
python3 evaluator.py --skip-llm-judge
python3 evaluator.py --eval-provider openai --eval-model gpt-4o-mini --batch-size 5
```

| Flag | Default | Description |
| --- | --- | --- |
| `--output` | `output.csv` | Candidate output CSV to evaluate |
| `--requests` | `dataset/marketing_requests.csv` | Requests CSV defining expected `case_id`s and cutoffs |
| `--dataset-dir` | `dataset` | Path to dataset directory |
| `--traces-dir` | `traces` | Directory containing per-case JSON traces |
| `--eval-dir` | `evaluation` | Output directory for `evaluation.md` and `usage_report.md` |
| `--batch-size` | `10` | Cases per batched LLM-judge request |
| `--max-llm-batches` | `5` | Maximum LLM-judge batches (evenly sampled across cases) |
| `--rpm` | `60.0` | Rate limit for evaluator judge calls |
| `--skip-llm-judge` | `False` | Run deterministic Evidence, Reasoning, and Decision checks only |
| `--eval-provider` | `None` | Override `EVAL_PROVIDER` (`gemini` or `openai`) |
| `--eval-model` | `None` | Override `EVAL_MODEL` (single model or comma-separated fallback list) |
| `--case-id` | `None` | Optional single `case_id` filter |

---

## Benchmark Results & Dataset Schema

### Observed Benchmark Results

Results recorded against the 37 worked sample cases (`scripts/compare_samples.py`) and the 500-case evaluation suite (`evaluation/evaluation.md`, `evaluation/usage_report.md`):

| Benchmark Suite | Metric | Observed Result |
| --- | --- | --- |
| Sample Suite (37 cases) | Exact Allocation & Placement Set Match | **37 / 37 (100.0%)** |
| Sample Suite (37 cases) | Mean Absolute Unallocated Budget Diff | **\$0.00** (37/37 exact) |
| Sample Suite (270 pairs) | Primary & Secondary Status + `meets_limit` Match | **270 / 270 (100.0%)** |
| Full Evaluation (500 cases) | Deterministic Evidence Invariants | **500 / 500 (100.0%)** |
| Full Evaluation (500 cases) | Deterministic Reasoning Invariants | **500 / 500 (100.0%)** |
| Full Evaluation (500 cases) | Deterministic Decision Invariants | **500 / 500 (100.0%)** |
| Full Evaluation (500 cases) | Verifier Retry Distribution | **496** on 0 retries, **4** fixed on 1 retry |
| LLM-Judge Sample (50 cases) | Batched Judge Verdicts (`--batch-size 10 --max-llm-batches 5`) | **40 PASS**, 3 WARN, 7 FAIL |
| Full Run Efficiency (500 cases) | Token & List-Rate Cost Profile (384 API calls + 15 cache hits) | **3,315.79** avg tokens/req (**\$0.001558**/req) |

### Expected `dataset/` Schema

Local datasets live under `dataset/` (excluded from version control via `.gitignore`):

| File / Directory | Role & Key Columns |
| --- | --- |
| `marketing_requests.csv` | Scored requests: `case_id, campaign_id, question, as_of, decision_deadline, budget_usd, objective, success_event, outcome_value_usd, incentive_cost_usd, secondary_metric, secondary_operator, secondary_limit_pct` |
| `sample_marketing_requests.csv` | Worked sample requests matching the same schema |
| `sample_output.csv` | Reference plans with the 8 output columns: `case_id, allocations_json, unallocated_budget_usd, decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale` |
| `campaign_briefs/*.md` | Per-campaign markdown briefs containing `Campaign ID`, goals, audiences, and constraints |
| `ads.sqlite` (`ads`) | `ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand` |
| `case_scopes.sqlite` (`case_scopes`) | `scope_id, case_id, country, region, audience, platform, channel, device, os, language, age_band, eligible, max_spend_usd` |
| `ad_limits.sqlite` (`ad_limits`) | `limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason` |
| `delivery_report.sqlite` (`delivery_report`) | `delivery_id, scope_id, delivery_date, impressions, clicks, interactions, video_starts, spend_usd, ad_id` |
| `outcome_reports.sqlite` (`outcome_reports`) | `report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition` |
| `secondary_reports.sqlite` (`secondary_reports`) | `report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on` |
| `ab_tests.sqlite` (`ab_tests`) | `comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on` |
| `video_segment_metrics.sqlite` (`video_segment_metrics`) | `segment_report_id, delivery_id, segment_start_ms, segment_end_ms, playbacks_at_start, playbacks_at_end, cta_clicks, reported_on` |
| `media/` | Image, carousel, and `.mp4` creative files referenced by `ads.media_path` |

---

## Testing & Utility Scripts

All offline tests mock external LLM providers and run without API keys (matching `.github/workflows/ci.yml`):

```bash
python3 scripts/seed_demo_data.py
RATE_LIMIT_ENABLED=false python3 tests/test_agent_offline.py
python3 tests/test_media_unit.py
python3 tests/test_api_campaigns.py
python3 tests/test_api_stream.py
python3 tests/test_provider_abstraction.py
python3 tests/test_api_media.py
python3 tests/test_api_hitl.py
python3 tests/test_api_cors.py
RATE_LIMIT_ENABLED=false python3 tests/test_api_rate_limit.py
```

When the full 500-case + 37-sample benchmark `dataset/` is present, also run:

```bash
python3 tests/test_tools.py
```

Frontend typecheck and lint:

```bash
cd frontend && npm run typecheck && npm run lint
```

Utility scripts in `scripts/`:

```bash
python3 scripts/seed_demo_data.py --output-dir /tmp/spend_demo_dataset
python3 scripts/inspect_dataset.py
python3 scripts/compare_samples.py --pred sample_pred.csv
python3 scripts/smoke_media.py   # Requires GEMINI_API_KEY (hits cache after first run)
```

---

## License

Released under the [MIT License](LICENSE).
