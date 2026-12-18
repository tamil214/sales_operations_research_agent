import { useEffect, useRef, type FormEvent } from "react";

import { STREAM_CHAT_MAX_LENGTH, useStreamingChat } from "../hooks/useStreamingChat";
import { Badge } from "./Badge";
import { Button } from "./Button";
import { MessageBubble } from "./MessageBubble";
import { Skeleton } from "./Skeleton";

export interface StreamingChatPanelProps {
  title?: string;
  className?: string;
}

const STATUS_LABEL: Record<string, string> = {
  idle: "Ready",
  connecting: "Connecting…",
  streaming: "Streaming…",
  done: "Done",
  stopped: "Stopped",
  error: "Failed",
};

export function StreamingChatPanel({ title = "Chat", className = "" }: StreamingChatPanelProps) {
  const { messages, input, setInput, status, error, isBusy, send, stop, retry, clearError } =
    useStreamingChat();
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastContentLength = messages[messages.length - 1]?.content.length ?? 0;

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages.length, lastContentLength, isBusy]);

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void send();
  };

  const canRetry = status === "error" || status === "stopped";

  return (
    <section
      aria-label={title}
      className={`bg-surface rounded-lg shadow flex flex-col max-h-[32rem] ${className}`}
    >
      <header className="px-4 py-3 border-b border-gray-200 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-text">{title}</h2>
        <div className="flex items-center gap-2">
          <Badge variant={status === "error" ? "error" : status === "done" ? "success" : "info"}>
            {STATUS_LABEL[status] ?? status}
          </Badge>
          <Badge variant="neutral">{messages.length} messages</Badge>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-4" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <p className="text-sm text-gray-500 text-center py-8">
            No messages yet. Ask Sales Ops Research anything.
          </p>
        ) : (
          messages.map((message) => (
            <div key={message.id}>
              <MessageBubble role={message.role} content={message.content} />
              {message.status === "sending" ? (
                <p className="text-xs text-gray-400 -mt-2 mb-3">Sending…</p>
              ) : null}
              {message.status === "streaming" && message.content === "" ? (
                <Skeleton className="h-10 w-2/3" />
              ) : null}
              {message.status === "stopped" ? (
                <p className="text-xs text-gray-400 -mt-2 mb-3">Stopped</p>
              ) : null}
              {message.status === "error" ? (
                <p className="text-xs text-red-500 -mt-2 mb-3">Failed</p>
              ) : null}
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>

      {error ? (
        <div
          role="alert"
          className="mx-4 mb-2 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-700 flex items-center justify-between"
        >
          <span>{error}</span>
          <span className="flex gap-2">
            {canRetry ? (
              <button type="button" onClick={() => void retry()} className="text-xs text-red-700 hover:underline">
                Retry
              </button>
            ) : null}
            <button type="button" onClick={clearError} className="text-xs text-red-700 hover:underline">
              Dismiss
            </button>
          </span>
        </div>
      ) : null}

      <form onSubmit={onSubmit} className="border-t border-gray-200 p-3 flex gap-2">
        <input
          type="text"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask Sales Ops Research…"
          aria-label="Chat message"
          maxLength={STREAM_CHAT_MAX_LENGTH}
          className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        {isBusy ? (
          <Button type="button" variant="secondary" onClick={stop}>
            Stop
          </Button>
        ) : (
          <Button type="submit" disabled={!input.trim()}>
            Send
          </Button>
        )}
      </form>
    </section>
  );
}
