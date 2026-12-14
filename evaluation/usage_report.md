# Token Usage and Cost Analysis (Final 500-Case Run)

- **Scored requests in run**: 500
- **Traces aggregated**: 500 / 500 (118 full LLM traces + 382 deterministic-fallback traces under rate-limit/timeout protection)
- **Total model API calls**: 384 (plus 15 disk-cache hits saving duplicate media calls)
- **Usage log records (`traces/usage_log.jsonl`)**: 399
- **Total input tokens**: 1,493,468 (of which 45,533 cached prompt tokens)
- **Total output tokens**: 164,428
- **Total tokens**: 1,657,896
- **Average tokens per request**: 3,315.79
- **Estimated total cost (USD)**: \$0.779184
- **Estimated cost per request (USD)**: \$0.001558

## Per-Model Breakdown

| Provider | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Avg Tokens / Request | Est. Cost (USD) | Est. Cost / Request (USD) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Google Gemini API (google-genai) | `gemini-2.5-flash` | 347 | 1,335,631 | 146,901 | 1,482,532 | 2,965.06 | \$0.756760 | \$0.001514 |
| Google Gemini API (google-genai) | `gemini-2.5-flash-lite` | 20 | 83,046 | 10,954 | 94,000 | 188.00 | \$0.012315 | \$0.000025 |
| Google Gemini API (google-genai) | `gemini-3.1-flash-lite` | 17 | 74,791 | 6,573 | 81,364 | 162.73 | \$0.010108 | \$0.000020 |
| **All Models (Total)** | **Total** | **384** | **1,493,468** | **164,428** | **1,657,896** | **3,315.79** | **\$0.779184** | **\$0.001558** |

## Pricing Assumptions

- Token pricing rates per 1M tokens (USD): `gemini-2.5-flash` ($0.30 input / $0.03 cached / $2.50 output), `gemini-2.5-flash-lite` ($0.10 input / $0.01 cached / $0.40 output), `gemini-3.1-flash-lite` ($0.10 input / $0.01 cached / $0.40 output). On free-tier API quotas, billed dollar spend is $0.00; standard list-rate equivalents are reported above.
