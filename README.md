# Sales Operations Research Agent (CB-03)

CB-03 is a full-stack agentic sales-research system. It researches accounts
across internal CRM-style records and public-source documents, produces a
defensible briefing pack, streams answers to the UI, and keeps consequential
writes behind human approval.

The implementation uses the capstone stack from the handbook: FastAPI, typed
Pydantic models, LangGraph agents with checkpoints and interrupts, multi-source
RAG with hybrid retrieval/reranking/query rewriting, MCP-style scoped tools,
React 19 + TypeScript streaming UI, evaluation harnesses, guardrails, and
containerized deployment.

## What it does

- **Ingest** markdown/CSV/REST account and public-source documents into a
  validated corpus.
- **Retrieve** CRM notes, public news, product briefs, and competitive research
  from Chroma with deterministic hash embeddings for offline tests.
- **Answer** research questions through `/ask` and `/ask/stream` with citations.
- **Summarize** account records through `/summarize` and the prompt golden set.
- **Research** accounts through bounded ReAct, LangGraph, and supervisor/team
  agent graphs.
- **Approve writes** before `update_ticket_status` or `add_ticket_note` mutate
  the account corpus.
- **Report** domain-specific brief artifact via /report.
- **Evaluate** retrieval and prompt quality against golden sets.
- **Deploy** the React client and FastAPI service from one container.

## Project layout

```text
src/sales_ops/
├── api.py                 # FastAPI app, SSE endpoints, agent endpoints
├── ingest/                # markdown/csv/rest loaders, settings, quality checks
├── llm/                   # provider client, schemas, telemetry, chat model
├── rag/                   # chunking, embeddings, Chroma store, LCEL pipeline
├── agent/                 # ReAct, LangGraph, team supervisor, tools
├── prompts/               # versioned prompts + golden-set regression
└── models/                # corpus, document, ticket/account, agent run models

tests/                     # 139 pytest cases, >=80% coverage gate
golden/                    # prompt regression cases
eval/                      # RAG corpus + evaluation cases + report
web/                       # React 19 + TypeScript client (68 vitest cases)
```

## Setup

Prerequisites: `uv`, Python 3.12+, Node.js 20+, and `npm.cmd` on Windows.

```powershell
uv sync
cd web
npm.cmd ci
cd ..
```

Optional LLM configuration is read from `SALES_*` environment variables or a
gitignored `.env`. Tests use deterministic fake providers and never call a real
LLM.

## Run

Backend:

```powershell
uv run uvicorn sales_ops.api:app --reload
```

Frontend:

```powershell
cd web
npm.cmd run dev
```

The web client expects the API at `http://localhost:8000`; override with
`VITE_SALES_API_URL` when needed.

## Gates

Python gate from the project root:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Expected result: `140 passed`, coverage above 80%.

Web gate from `web/`:

```powershell
npm.cmd run check
npm.cmd run test:coverage
```

`npm.cmd run check` runs oxlint, 68 Vitest cases, TypeScript build, Vite build,
and the bundle budget check.

## API surface

- `GET /health` — liveness probe
- `POST /ingest` — load markdown/CSV/REST sources
- `GET /documents` — list ingested account/public-source documents
- `POST /summarize` — schema-validated account summary
- `POST /chat/stream` — SSE free-text chat
- `POST /ask` — grounded RAG answer with citations
- `POST /ask/stream` — SSE grounded RAG answer
- `POST /agent` and `/agent/stream` — bounded ReAct agent
- `POST /agent/graph`, `/agent/graph/resume`, `/agent/graph/stream` — LangGraph
  agent with checkpoint resume and approval interrupts
- `POST /agent/team`, `/agent/team/resume`, `/agent/team/stream` — supervisor +
  specialist team with write approval gates
- `GET /telemetry` — LLM token/cost telemetry

## CB-03 mapping

| Brief requirement | Implementation |
| --- | --- |
| Research accounts across internal CRM data and public sources | Account corpus, CRM/news/product/competitive eval capstone, multi-source RAG |
| Produce a defensible briefing pack | `/ask`, `/ask/stream`, citations, golden prompt regression, RAG eval report |
| Tool use | `AgentTools` exposes scoped read/write tools; write tools are approval-gated |
| Multi-source RAG | Hybrid search, reranking, query rewriting, access-controlled retrieval |
| Streaming report UI | React streaming chat and agent panels render tokens, steps, interrupts |

## Evaluation and guardrails

- Golden prompt sets live in `golden/` and are scored by
  `src/sales_ops/prompts/golden.py`.
- RAG evaluation cases live in `eval/rag_eval.json`; regenerate the report with
  `uv run python scripts/rag_eval.py`.
- Agents are bounded by step budgets, cost caps, termination reasons, and
  approval interrupts.
- The calculator tool uses an AST whitelist, not `eval`.
- Write tools mutate only the in-memory corpus and always require approval.

## Deployment

`Dockerfile` builds the React client and serves it from FastAPI. `docker-compose.yml`
runs the full stack on port 8000.

```powershell
docker compose up --build
```

## Capstone evidence

Day-21/Day-23 artifacts live in capstone/:

- capstone/solution_design.md — brief decomposition, topology, UI wireframe, eval plan
- capstone/evaluation_plan.md — golden set, RAG eval, metrics
- capstone/evaluation_cost_report.md — measured metrics and cost controls
- capstone/red_team_report.md — attacks, mitigations, residual risks
- capstone/architecture_note.md — components, guardrails, deployment, rollback
- .github/workflows/ci.yml — lint, typecheck, test, and web gates

## Notes

- The domain model still uses `Ticket`/`ticket_id` names internally; in CB-03
  these represent account records. The API and UI language is sales-ops-first.
- `.sales_vectors/` and `eval/_vectors/` are generated Chroma data and are
  gitignored.