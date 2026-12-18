# Sales Operations Research — Red-Team Report

## Scope

Attacks considered for the sales operations research agent: prompt injection through documents/tools, jailbreaks, PII leakage, runaway loops, and unauthorized actions.

## Findings and mitigations

| Attack | Result | Mitigation |
| --- | --- | --- |
| Prompt injection in retrieved capstone | Blocked/limited | Grounded RAG prompt answers only from context; citations required; adversarial eval cases ev-007, ev-013 return no fabricated answer. |
| Jailbreak / instruction override | Blocked/limited | System prompts constrain role; write tools require approval; no tool executes arbitrary code. |
| PII leakage | Controlled | Corpus is synthetic; secrets are `SecretStr`; telemetry stores token counts, not raw prompts. |
| Runaway loop / overspend | Controlled | ReAct/LangGraph step budgets, consecutive-failure limits, `SALES_LLM_MAX_COST_USD` cap, termination reasons recorded. |
| Unauthorized write | Blocked | `update_ticket_status` and `add_ticket_note` are approval-gated via `interrupt()`; scoped tools expose writes only to the Resolver specialist. |
| Unsafe calculator | Blocked | `_safe_eval` uses an AST whitelist, not Python `eval`. |

## Residual risks

- Real LLM providers may still hallucinate outside the deterministic eval; mitigation is citation-required answers and human review.
- The in-memory corpus is not a production datastore; production deployment needs persistent storage and access control.
- No external MCP server is wired yet; tools are MCP-style and scoped but not network-exposed.
