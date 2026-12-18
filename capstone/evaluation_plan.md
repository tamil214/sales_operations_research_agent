# Sales Operations Research — Evaluation Plan

## Golden set

- `golden/chat.json`: 10 cases.
- `golden/ticket_summary.json`: 10 cases.
- Total: 20 cases, covering happy path, missing knowledge, and adversarial prompts.

## RAG evaluation

- `eval/rag_eval.json`: 13 cases.
- Corpus documents: DOC-PWD, DOC-VPN, DOC-API, DOC-BILL, DOC-HR, DOC-NET, DOC-SALES-CRM, DOC-SALES-NEWS, DOC-SALES-PRODUCT, DOC-SALES-COMPETITIVE.
- Adversarial/out-of-scope cases: ev-007, ev-013.

## Metrics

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

## Success criteria

- Mean golden accuracy = 1.0 on canned completions.
- Retrieval v2 improves context precision/faithfulness over v1 without recall regression.
- Every consequential write requires human approval.
- Agent runs are bounded by step budget and `SALES_LLM_MAX_COST_USD`.
