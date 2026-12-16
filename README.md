# spend-strategy-agent

[![CI](https://github.com/RajabDildar/spend-strategy-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/RajabDildar/spend-strategy-agent/actions/workflows/ci.yml)

A full-stack, verifiable, multimodal marketing budget allocation platform (**v3.0**) built with **LangGraph**, **FastAPI (SSE)**, **Next.js (App Router)**, **Pydantic v2**, **SQLite**, and **Google Gemini / OpenAI-compatible** providers.

> **Live Demo & Walkthrough (Post-Deploy Setup):**
> - **Live Dashboard (Vercel):** _Add your `https://<your-app>.vercel.app` URL here after deploying `frontend/`_
> - **Demo Recording:** _Embed your 60–90s GIF/video here (`![Spend Strategy Agent Demo](docs/demo.gif)`) showing the `as_of` Time-Travel Slider, live SSE LangGraph stream, clickable video timestamp inspector, and HITL approval gate._

Given a client request with a decision cutoff date (`as_of`), remaining campaign budget, primary optimization objective (`cost_per_outcome`, `max_confirmed_outcomes`, or `net_value`), and a safety guardrail metric (`secondary_metric` limit), the agent synthesizes read-only SQLite evidence, markdown campaign briefs, and actual creative images/videos into a strictly verified, citation-grounded budget allocation plan — with real-time LangGraph SSE streaming, interactive `as_of` time-travel, Human-in-the-Loop (`interrupt`) approval gates, and cross-provider evaluation.

---

## Problem & Approach

Performance marketing decisions frequently fail in production due to subtle data-integrity hazards:

1. **Temporal Leakage**: Reading delivery or attribution rows reported after the decision cutoff (`as_of`), or enforcing spend caps whose `effective_on` date is still in the future.
2. **Unsettled Windows & Provisional Exports**: Mistaking `pending` or `partial_window` secondary metrics (e.g., 7-day uninstall/refund rates whose review window has not closed by `as_of`), or operational dashboard exports, for finalized outcomes.
3. **Simpson's Paradox in Reporting**: Averaging per-delivery rates or percentages instead of pooling raw numerators and denominators (`sum(spend) / sum(outcomes)`, `100 * sum(numerator) / sum(denominator)`).
4. **Hard Constraint Violations**: Overrunning per-scope or per-ad caps, funding ineligible placements or competitor (`peer`) creatives, subtracting proposed A/B test costs from rollout unallocated budget, or hallucinating non-existent `source_id` citations.

`spend-strategy-agent` solves these by isolating all data retrieval and metric math inside deterministic SQLite query layers, routing creative and experiment analysis through a tool-augmented LangGraph agent, gating every plan through a deterministic verifier retry loop (plus optional HITL `interrupt()` approval), and exposing both a CLI runner and a streaming FastAPI + Next.js agency dashboard.

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js 15 Dashboard (Vercel)\n/, /cases/[id], /evaluate"] -->|"Direct REST & SSE\n(NEXT_PUBLIC_API_URL)"| API["FastAPI + slowapi (Render Docker)\nCORS + Per-IP Rate Limits"]
    API --> Load["load_context_node\n(as_of cutoff + pooled math)"]
    DB[("Read-Only SQLite DBs\n(?mode=ro) + Briefs")] --> Load
    Load --> Agent["agent_node\n(Gemini / OpenAI-compatible)"]
    Tools["Tools: inspect_creative_media /\nget_peer_benchmarks / recheck_ab_test"] <--> Agent
    MediaCache[("cache/creative_cache.json")] <--> Tools
    Agent --> Verify["verify_node\n(Deterministic Verifier)"]
    Verify -->|"Failed & retries <= 2"| Agent
    Verify -->|"Above HITL threshold"| Gate["approval_gate_node\n(LangGraph interrupt + SqliteSaver)"]
    Gate -->|"Reject + feedback"| Agent
    Gate -->|"Approved"| Trace["save_trace_node\n(traces/<case_id>.json)"]
    Verify -->|"Passed"| Trace
    Trace --> Eval["evaluator.py & /evaluate\n(Deterministic + Cross-Provider Judge)"]
```

### Repository Layout

```text
spend-strategy-agent/
├── backend/
│   ├── Dockerfile           # python:3.11-slim Render/Compose backend image
│   ├── start.sh             # Auto-seeds demo dataset when empty + starts Uvicorn
│   ├── api/                 # FastAPI app, CORS, slowapi rate limits, REST & SSE routes
│   └── services/            # Provider abstraction, SSE stream runner, SQLite checkpointer
├── frontend/
│   ├── Dockerfile           # Multi-stage Node 22 standalone Next.js build
│   └── src/                 # App Router UI (/, /cases/[id], /evaluate), Recharts, SSE hooks
├── agent/
│   ├── graph.py             # Compiled LangGraph StateGraph, HITL interrupt, retry & fallback
│   └── prompts.py           # System rules and compact CaseContext / tool-routing prompts
├── tools/
│   ├── db_tools.py          # Read-only SQLite loader with strict as_of cutoff & pooled metric math
│   ├── media_inspector.py   # Multimodal image/carousel/video inspector with disk cache & fallback
│   ├── usage_tracker.py     # Thread-safe token & cost tracker (JSONL + per-model summaries)
│   └── verifier.py          # Deterministic guardrail, budget, cap, schema & citation verifier
├── main.py                  # Parallel CLI runner producing output.csv and per-case traces
├── evaluator.py             # Two-tier deterministic + cross-provider LLM-as-a-Judge evaluator
├── schemas.py               # Strict Pydantic v2 CampaignPlan and compact CSV serializers
├── scripts/                 # seed_demo_data.py, inspect_dataset.py, smoke_media.py, compare_samples.py
├── tests/                   # Offline agent, media, CORS, SSE, HITL, provider & rate-limit tests
├── docker-compose.yml       # Local 1-command full-stack (backend :8000 + frontend :3000)
├── render.yaml              # Render Free Docker Web Service Blueprint
├── requirements.txt
├── .env.example
└── LICENSE
```

---

## Key Engineering Highlights

- **Strict `as_of` Temporal Isolation**: Every SQLite query in [`tools/db_tools.py`](tools/db_tools.py) enforces `delivery_date <= as_of` and `reported_on <= as_of`, partitions `ad_limits` into active (`effective_on <= as_of`) vs. upcoming, rejects operational/provisional dashboard exports when signed reconciliations exist, and verifies whether multi-day secondary observation windows (`delivery_date + window_days <= as_of`) have fully settled.
- **Pooled A/B & Placement Math (No Simpson's Paradox)**: Placement and A/B test metrics are aggregated exclusively from raw summed spend, qualifying outcomes, and secondary numerator/denominator counts rather than averaging pre-computed percentages or per-delivery ratios.
- **Asset-Level Multimodal Video & Image Cache**: [`tools/media_inspector.py`](tools/media_inspector.py) inspects images, carousels, and MP4 videos via `google-genai` (inline `Part.from_bytes` under 15 MB, Gemini Files API `files.upload` + polling + cleanup for larger assets) and caches structured visual/timestamped scene extractions in `cache/creative_cache.json` keyed by `(ad_id, media_path, normalized_segment_hint)`.
- **Pydantic v2 Structured Outputs & Verifier Retry Loop**: [`schemas.py`](schemas.py) enforces strict `CampaignPlan` types and compact single-line JSON serialization (`[]` for empty lists, `null` for unsettled values, numeric `0` for confirmed zeros). Every plan passes through [`tools/verifier.py`](tools/verifier.py); any eligibility, cap, budget reconciliation, secondary-limit, metric-accuracy, or citation error routes back to `agent_node` with exact failure diagnostics (up to 2 retries).
- **Graceful Timeout & Rate-Limit Fallback**: Thread-safe RPM pacing (`RateLimiter`), exponential backoff with jitter on `429 RESOURCE_EXHAUSTED` / transient errors, ordered model fallback (`gemini-2.5-flash` → `gemini-2.5-flash-lite` → `gemini-3.1-flash-lite`), and a deterministic guardrail-compliant fallback planner (`_build_deterministic_fallback_plan`) when per-case LLM timeouts or quota limits trigger.
- **Two-Tier Deterministic + LLM-as-a-Judge Evaluator**: [`evaluator.py`](evaluator.py) audits 100% of cases deterministically across **Evidence** (cutoff, scope counts, citations), **Reasoning** (metric math, A/B coverage, test budget arithmetic), and **Decision** (placement eligibility, caps, reconciliation, secondary limits), paired with batched structured Gemini LLM-judge checks (`CaseJudgeVerdict` / `BatchJudgeOutput`) for rationale, creative grounding, and experiment feasibility.

---

## Observed Benchmark Results

Evaluated against the 37 worked sample cases (`scripts/compare_samples.py`) and the full 500-case request dataset (`evaluation/evaluation.md`, `evaluation/usage_report.md`):

| Benchmark Suite | Metric | Observed Result |
| --- | --- | --- |
| **Sample Suite (37 cases)** | Exact Allocation & Placement Set Match | **37 / 37 (100.0%)** |
| **Sample Suite (37 cases)** | Mean Absolute Unallocated Budget Diff | **\$0.00** (37/37 exact) |
| **Sample Suite (270 pairs)** | Primary & Secondary Status + `meets_limit` Match | **270 / 270 (100.0%)** |
| **Full Evaluation (500 cases)** | Deterministic Evidence Invariants | **500 / 500 (100.0%)** |
| **Full Evaluation (500 cases)** | Deterministic Reasoning Invariants | **500 / 500 (100.0%)** |
| **Full Evaluation (500 cases)** | Deterministic Decision Invariants | **500 / 500 (100.0%)** |
| **Full Evaluation (500 cases)** | Verifier Retry Distribution | **496** on 0 retries, **4** fixed on 1 retry |
| **Audited LLM-Judge Sample (50 cases)** | Batched Judge Verdicts (`--batch-size 10`) | **40 PASS**, 3 WARN, 7 FAIL |
| **Full Run Efficiency (500 cases)** | Token & List-Rate Cost Profile | **3,315.79** avg tokens/req (**\$0.001558**/req) |

---

## Quickstart

### 1. Install Dependencies

Requires Python 3.11+ (tested on Python 3.13; CI runs on Python 3.11):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Full-Stack Web Dashboard (Docker Compose — 1 Command)

Launch the FastAPI backend (`:8000`, auto-seeding demo data if empty) and Next.js dashboard (`:3000`) together:

```bash
docker compose up --build
```

Then open [http://localhost:3000](http://localhost:3000) (or [http://localhost:3000/evaluate](http://localhost:3000/evaluate) for the evaluation & token cost dashboard).

### 3. Local Dev Mode (Backend + Frontend)

```bash
python3 scripts/seed_demo_data.py
uvicorn backend.api.app:app --reload --port 8000
# In a second terminal:
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

### 4. 1-Command CLI Demo Quickstart (Zero External Data)

Generate a self-contained 4-case synthetic demo dataset inside `dataset/` (`demo_01`–`demo_04`, all 8 SQLite databases, briefs, and 2 synthetic PNG creatives; kept gitignored) and run the full pipeline immediately:

```bash
python3 scripts/seed_demo_data.py && python3 main.py --limit 4
```

> **Note:** `seed_demo_data.py` refuses to overwrite an existing non-empty directory unless `--force` is passed (use `--output-dir` to target another folder). Without `GEMINI_API_KEY`, `main.py` cleanly falls back to its deterministic guardrail-compliant planner; with `GEMINI_API_KEY` set in `.env`, it executes full Gemini tool-calling and multimodal creative inspection.

### 3. Configure Environment (Optional for Full Gemini Mode)

```bash
cp .env.example .env
# Edit .env and set GEMINI_API_KEY
```

Environment variables supported in `.env`:

- `GEMINI_API_KEY`: Google Gemini API key.
- `GEMINI_MEDIA_MODELS`: Comma-separated model fallback order for multimodal inspection (default: `gemini-2.5-flash,gemini-2.5-flash-lite,gemini-3.1-flash-lite`).
- `GEMINI_AGENT_MODELS`: Comma-separated model fallback order for the LangGraph agent.
- `GEMINI_EVAL_MODELS`: Comma-separated model fallback order for the batched evaluator.
- `GEMINI_RPM_LIMIT`: Default requests-per-minute pacing limit (`30`; `0` disables pacing).
- `CORS_ORIGINS`: Comma-separated allowed browser origins for FastAPI CORS (default: `http://localhost:3000`).
- `RATE_LIMIT_ENABLED`: Enable per-IP `slowapi` quota protection (`true` default; `false` in CI).
- `RATE_LIMIT_ALLOCATE`: Per-IP quota across `POST /api/v1/allocate` and `/allocate/stream` (default: `8/hour`).
- `RATE_LIMIT_UPLOAD`: Per-IP quota on `POST /api/v1/media/upload` (default: `10/hour`).

---

## Cloud Deployment (Render + Vercel)

1. **Backend on Render (`render.yaml`)**: Create a Render Blueprint pointing to this repo (`spend-strategy-api`, Docker free plan, `/api/v1/health` check). Add `GEMINI_API_KEY` in Render environment variables and note your `https://<service>.onrender.com` URL.
2. **Frontend on Vercel (`frontend/`)**: Import the repo in Vercel, set **Root Directory** to `frontend`, set `NEXT_PUBLIC_API_URL=https://<your-render-service>.onrender.com`, and deploy (do **not** proxy SSE through Next.js Route Handlers).
3. **Wire CORS**: Set `CORS_ORIGINS=https://<your-app>.vercel.app` in Render so browser SSE requests from Vercel succeed directly.

### 4. Run the Agent (Full or Custom Input)

```bash
python3 main.py
```

Run on the 37-case sample set or resume an interrupted run:

```bash
python3 main.py --input dataset/sample_marketing_requests.csv --output sample_pred.csv
python3 main.py --resume --rpm 30 --workers 4 --timeout 60
```

#### `main.py` CLI Flags

| Flag | Default | Description |
| --- | --- | --- |
| `--input` | `dataset/marketing_requests.csv` | Input marketing requests CSV path |
| `--output` | `output.csv` | Output allocation CSV path |
| `--limit` | `None` | Optional cap on number of requests to process |
| `--resume` | `False` | Skip `case_id`s already persisted in `traces/` |
| `--rpm` | `GEMINI_RPM_LIMIT` (`30`) | Max Gemini API requests per minute (`0` disables pacing) |
| `--workers` | `1` | Number of concurrent worker threads |
| `--timeout` | `60.0` | Per-case LLM timeout in seconds before deterministic fallback |
| `--traces-dir` | `traces` | Output directory for `<case_id>.json` traces and `usage_log.jsonl` |

### 5. Run the Evaluator

```bash
python3 evaluator.py --max-llm-batches 5 --batch-size 10
```

To run deterministic invariants without calling the Gemini API:

```bash
python3 evaluator.py --skip-llm-judge
```

#### `evaluator.py` CLI Flags

| Flag | Default | Description |
| --- | --- | --- |
| `--output` | `output.csv` | Candidate output CSV to evaluate |
| `--requests` | `dataset/marketing_requests.csv` | Requests CSV defining expected `case_id`s and cutoffs |
| `--traces-dir` | `traces` | Directory containing per-case JSON traces |
| `--eval-dir` | `evaluation` | Output directory for `evaluation.md` and `usage_report.md` |
| `--batch-size` | `10` | Cases per batched LLM-judge request |
| `--max-llm-batches` | `5` | Maximum LLM-judge batches (evenly sampled across cases) |
| `--rpm` | `60.0` | Rate limit for evaluator judge calls |
| `--skip-llm-judge` | `False` | Run deterministic Evidence/Reasoning/Decision checks only |

---

## Expected `dataset/` Schema

Local datasets live under `dataset/` (excluded from version control via `.gitignore`):

| File / Directory | Role & Key Columns |
| --- | --- |
| `marketing_requests.csv` | Scored requests: `case_id, campaign_id, question, as_of, decision_deadline, budget_usd, objective, success_event, outcome_value_usd, incentive_cost_usd, secondary_metric, secondary_operator, secondary_limit_pct` |
| `sample_marketing_requests.csv` | Worked sample requests matching the same schema |
| `sample_output.csv` | Worked reference plans with the 8 output columns: `case_id, allocations_json, unallocated_budget_usd, decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale` |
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

## Tests & Utility Scripts

Run the offline unit and demo-dataset verification suites (no API keys or external data required):

```bash
python3 scripts/seed_demo_data.py && python3 tests/test_agent_offline.py && python3 tests/test_media_unit.py
```

When the full 500-case + 37-sample benchmark `dataset/` is present, also run the full dataset integrity checks:

```bash
python3 tests/test_tools.py
```

Diagnostic & comparison scripts in `scripts/` (all guard gracefully if `dataset/` has not been seeded yet):

```bash
python3 scripts/seed_demo_data.py --output-dir /tmp/spend_demo_dataset
python3 scripts/inspect_dataset.py
python3 scripts/compare_samples.py --pred sample_pred.csv
python3 scripts/smoke_media.py   # Requires GEMINI_API_KEY (hits cache after first run)
```

---

## License

Released under the [MIT License](LICENSE).
