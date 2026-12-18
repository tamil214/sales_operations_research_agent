# Sales Operations Research — Solution Design (Day 21)

## Brief

Research accounts across internal CRM data and public sources, and produce a defensible briefing pack.

## Requirements and success metrics

- Decomposed the brief into measurable criteria for account research, CRM/public sources, briefing pack, streaming report UI.
- Success metrics: Briefing-pack completeness on golden accounts, Multi-source retrieval recall, Streaming report latency, Bounded agent cost per run.
- Assumptions: the corpus is ingested through `/ingest`; consequential writes are approval-gated; evaluation uses deterministic fake providers offline.

## Agent topology

- **ReAct agent** (`agent/react.py`): bounded Thought/Action/Observation loop for tool use.
- **LangGraph agent** (`agent/graph.py`): explicit state machine with `MemorySaver` checkpointing and `interrupt()` for approvals.
- **Team graph** (`agent/team.py`): supervisor routes to Researcher, Resolver, and Writer specialists with scoped tools; write tools are approval-gated.
- **State**: typed Pydantic models for corpus, documents, records, answers, and agent runs.
- **Memory**: conversation memory for chat/RAG; checkpointed graph state for resumable runs.

## Retrieval and integration

- Chunking → hash embeddings → Chroma vector store → hybrid retrieval with query rewriting, reranking, and citation metadata.
- Tools are MCP-style scoped functions (`knowledge_search`, `ticket_lookup`, `calculator`, approval-gated writes).

## UI wireframe

- React 19 + TypeScript client with routes for Home, Chat, Documents, Agent, and Login.
- Streaming panels render tokens, agent steps, interrupts, and approval decisions.
- States covered: loading, error, stop, retry, empty, and approval pending.

## Evaluation plan

- Golden prompt set: 20 cases (10 chat + 10 structured summary) in `golden/`.
- RAG evaluation: 13 cases in `eval/rag_eval.json` over corpus capstone DOC-PWD, DOC-VPN, DOC-API, DOC-BILL, DOC-HR, DOC-NET, DOC-SALES-CRM, DOC-SALES-NEWS, DOC-SALES-PRODUCT, DOC-SALES-COMPETITIVE.
- Metrics: context precision/recall, answer relevance, faithfulness, grounded rate, latency, and cost per run.
- Adversarial cases included: ev-007, ev-013.

## Rubric-area ownership

- Architecture & agent design: topology, state, tools, control flow.
- Retrieval & evaluation: corpus, retrieval metrics, golden set.
- Full-stack delivery & UX: React client, streaming, approval UI.
- Guardrails, ops & deployment: bounds, approvals, Docker, health/telemetry.
