import { useEffect, useRef, type FormEvent } from "react";

import { useChat, type UseChatOptions } from "../hooks/useChat";
import { Badge } from "./Badge";
import { Button } from "./Button";
import { MessageBubble } from "./MessageBubble";
import { Skeleton } from "./Skeleton";

export interface ChatPanelProps extends UseChatOptions {
  title?: string;
  className?: string;
}

export function ChatPanel({ sendMessage, title = "Chat", className = "" }: ChatPanelProps) {
  const { messages, input, setInput, isSending, error, send, clearError } = useChat({ sendMessage });
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages.length, isSending]);

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void send();
  };

  return (
    <section
      aria-label={title}
      className={`bg-surface rounded-lg shadow flex flex-col max-h-[32rem] ${className}`}
    >
      <header className="px-4 py-3 border-b border-gray-200 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-text">{title}</h2>
        <Badge variant="info">{messages.length} messages</Badge>
      </header>

      <div className="flex-1 overflow-y-auto p-4" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <p className="text-sm text-gray-500 text-center py-8">No messages yet. Say hello!</p>
        ) : (
          messages.map((message) => (
            <div key={message.id}>
              <MessageBubble role={message.role} content={message.content} />
              {message.status === "sending" ? (
                <p className="text-xs text-gray-400 -mt-2 mb-3">Sending…</p>
              ) : null}
            </div>
          ))
        )}
        {isSending ? <Skeleton className="h-10 w-2/3" /> : null}
        <div ref={bottomRef} />
      </div>

      {error ? (
        <div
          role="alert"
          className="mx-4 mb-2 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-700 flex items-center justify-between"
        >
          <span>{error}</span>
          <button type="button" onClick={clearError} className="text-xs text-red-700 hover:underline">
            Dismiss
          </button>
        </div>
      ) : null}

      <form onSubmit={onSubmit} className="border-t border-gray-200 p-3 flex gap-2">
        <input
          type="text"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask Sales Ops Research…"
          aria-label="Chat message"
          className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        <Button type="submit" isLoading={isSending} disabled={!input.trim()}>
          Send
        </Button>
      </form>
    </section>
  );
}
