import { useRef, useEffect } from "react";

import { useAsk } from "../hooks/useAsk";
import { Button } from "./Button";
import { Card } from "./Card";
import { EmptyState } from "./EmptyState";
import { MessageBubble } from "./MessageBubble";
import { Skeleton } from "./Skeleton";

/**
 * Grounded Q&A panel: answers from POST /ask with clickable source citations.
 * Shows an honest no-answer state when the corpus lacks the information.
 */
export function GroundedChatPanel({ title = "Grounded Q&A" }: { title?: string }) {
  const { messages, input, setInput, isLoading, error, send, clearError } = useAsk();
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, isLoading]);

  const onSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void send();
  };

  return (
    <Card title={title}>
      <div className="space-y-2 mb-4 max-h-96 overflow-y-auto" aria-live="polite">
        {messages.length === 0 ? (
          <EmptyState
            title="Ask about the knowledge base"
            description="Answers are grounded in your ingested documents and cite their sources."
          />
        ) : (
          messages.map((message) => (
            <div key={message.id}>
              {message.role === "assistant" && message.streaming && message.content.length === 0 ? (
                <Skeleton className="h-10 w-2/3" />
              ) : null}
              <MessageBubble
                role={message.role}
                content={message.content}
                citations={message.citations.map((c) => c.document_id)}
              />
              {message.role === "assistant" && message.citations.length > 0 ? (
                <div className="-mt-2 mb-3 ml-1 flex flex-wrap gap-2">
                  {message.citations.map((c) => (
                    <a
                      key={c.chunk_id}
                      href={c.source_uri}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-primary hover:underline"
                      title={`score ${c.score.toFixed(2)}`}
                    >
                      {c.document_title} ({c.document_id})
                    </a>
                  ))}
                </div>
              ) : null}
              {message.role === "assistant" && !message.grounded && !message.streaming ? (
                <p className="text-xs text-gray-400 -mt-2 mb-3 ml-1">
                  Not grounded in the corpus — no matching sources.
                </p>
              ) : null}
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>

      {error ? (
        <div role="alert" className="mb-3 flex items-center justify-between text-sm text-red-600">
          <span>{error}</span>
          <Button variant="ghost" onClick={clearError}>
            Dismiss
          </Button>
        </div>
      ) : null}

      <form onSubmit={onSubmit} className="flex gap-2">
        <label htmlFor="ask-input" className="sr-only">
          Ask a question
        </label>
        <input
          id="ask-input"
          type="text"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask a question about the knowledge base…"
          disabled={isLoading}
          className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:opacity-50"
        />
        <Button type="submit" disabled={isLoading || input.trim().length === 0}>
          {isLoading ? "Asking…" : "Ask"}
        </Button>
      </form>
    </Card>
  );
}
