"""Versioned prompts: chat system instruction + user message template."""

from sales_ops.prompts.base import Prompt, register

CHAT_SYSTEM_V1 = register(
    Prompt(
        id="chat_system",
        version="1.0.0",
        description="System instruction for free-text chat answers.",
        template=(
            "You are Sales Ops Research, a sales operations research copilot. "
            "Answer concisely and cite document IDs when relevant."
        ),
    )
)

CHAT_USER_V1 = register(
    Prompt(
        id="chat_user",
        version="1.0.0",
        description="User-turn template for a chat message.",
        template="{message}",
    )
)

# System prompt for structured (JSON-mode) completions.
JSON_SYSTEM_V1 = register(
    Prompt(
        id="json_system",
        version="1.0.0",
        description="System instruction for schema-validated JSON completions.",
        template=(
            "You are Sales Ops Research. Respond ONLY with valid JSON. "
            "Do not include markdown fences or commentary."
        ),
    )
)

# RAG grounded Q&A prompts.
RAG_ANSWER_SYSTEM_V1 = register(
    Prompt(
        id="rag_answer_system",
        version="1.0.0",
        description="System instruction for grounded RAG answers with citations.",
        template=(
            "You are Sales Ops Research, a sales operations research copilot. "
            "Answer ONLY from the provided context passages. "
            "If the context does not contain the answer, say you don't know. "
            "Cite the source document IDs in square brackets, e.g. [DOC-1]. "
            "Be concise and factual."
        ),
    )
)

RAG_ANSWER_USER_V1 = register(
    Prompt(
        id="rag_answer_user",
        version="1.0.0",
        description="User-turn template for a grounded RAG question.",
        template=(
            "Context passages:\n"
            "{context}\n\n"
            "Question: {question}\n\n"
            "Answer using only the context above, citing document IDs:"
        ),
    )
)

# v2 adds a conversation-history slot for the LCEL pipeline (Day 13).
RAG_ANSWER_USER_V2 = register(
    Prompt(
        id="rag_answer_user",
        version="2.0.0",
        description="User-turn template for a grounded RAG question with history.",
        template=(
            "Conversation so far:\n"
            "{history}\n\n"
            "Context passages:\n"
            "{context}\n\n"
            "Question: {question}\n\n"
            "Answer using only the context above, citing document IDs:"
        ),
    )
)
