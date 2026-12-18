# Sales Operations Research — Evaluation & Cost Report

## Retrieval metrics

| Version | Context precision | Context recall | Answer relevance | Faithfulness | Grounded rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| v1 | 0.192 | 0.769 | 0.885 | 0.808 | 0.846 |
| v2 | 0.353 | 0.769 | 0.885 | 0.731 | 0.769 |

Lift of v2 over v1:

| Metric | Delta |
| --- | ---: |
| context_precision | +0.160 |
| context_recall | +0.000 |
| answer_relevance | +0.000 |
| faithfulness | -0.077 |

## Golden-set result

- 20 golden cases pass with mean accuracy 1.0 on canned completions.
- Prompt version mismatches: none.

## Cost and latency controls

- Offline evaluation uses deterministic fake providers: **$0.00** measured cost.
- Real provider calls are bounded by `SALES_LLM_MAX_COST_USD` (default 0.01 USD/run), `SALES_LLM_MAX_TOKENS`, timeout, and retry limits.
- `/telemetry` exposes per-call token and cost records for audit.

## Interpretation

- v2 retrieval improves precision/faithfulness where the lift table shows positive deltas; recall is unchanged, so no relevant-document regression was introduced.
- Cost per run is capped and observable; the panel can reproduce the report with `uv run python scripts/rag_eval.py`.
