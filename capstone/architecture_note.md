# Sales Operations Research — Architecture Note

## Components

- **API**: FastAPI app in `src/sales_ops/api.py` exposes health, ingest, documents, summarize, chat/ask streaming, agent/ReAct, LangGraph, and team endpoints.
- **Ingest**: markdown/CSV/REST loaders normalize sources into `Corpus`, `Document`, and record models.
- **RAG**: chunking → hash embeddings → Chroma → hybrid retrieval with query rewriting, reranking, and citations.
- **LLM**: provider client with retries, timeout, structured output validation, telemetry, and cost caps.
- **Agents**: ReAct loop, LangGraph state machine with checkpoints/interrupts, and supervisor/team graph with scoped tools.
- **Web**: React 19 + TypeScript client with streaming chat, agent trace, graph interrupt/resume, and team approval panels.

## Data flow

`/ingest` → corpus/vector store → `/ask` or `/agent*` → grounded answer or approval interrupt → optional `/resume` → final answer/stream.

## Guardrails

- Bounded agent steps and consecutive-failure limits.
- Approval gates before consequential writes.
- Least-privilege scoped tools.
- AST-safe calculator.
- Cost/token caps and telemetry.

## Deployment and operability

- `Dockerfile` builds the React client and serves API + static client from FastAPI.
- `docker-compose.yml` runs the full stack on port 8000.
- `/health` is the liveness probe; `/telemetry` exposes LLM call records.
- CI workflow `.github/workflows/ci.yml` runs lint, typecheck, tests, and web gates.

## Rollback

- Code rollback: `git revert` the offending commit and redeploy.
- Deployment rollback: keep the previous Docker image tag and run `docker compose up -d` with that tag; verify `/health` returns 200.
- Agent rollback: disable write tools by removing them from the Resolver scope or rejecting all approval interrupts.

## Limitations

- Domain depth is scaffold-level for some briefs; see each `capstone/solution_design.md` for the intended capability and current gaps.
- No persistent production datastore or external MCP server is included.
- Day-24 presentation/demo evidence is outside this repository.
