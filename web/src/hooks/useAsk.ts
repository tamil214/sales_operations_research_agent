import { useCallback, useRef, useState } from "react";

import type { AskCitation } from "../api/stream";
import { streamAsk, type AskStreamEvent } from "../api/stream";
import { ApiError } from "../api/client";

export interface AskMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: AskCitation[];
  grounded: boolean;
  streaming: boolean;
}

export interface UseAskResult {
  messages: AskMessage[];
  input: string;
  setInput: (value: string) => void;
  isLoading: boolean;
  error: string | null;
  send: () => Promise<void>;
  clearError: () => void;
}

let nextId = 0;
function messageId(): string {
  nextId += 1;
  return `m${nextId}`;
}

function newSessionId(): string {
  return `ask-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  return err instanceof Error ? err.message : "Ask failed";
}

/**
 * Grounded Q&A state hook: streams questions to ``POST /ask/stream`` and
 * keeps the conversation with citations. Errors are surfaced, not thrown.
 */
export function useAsk(): UseAskResult {
  const [messages, setMessages] = useState<AskMessage[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sessionIdRef = useRef<string>(newSessionId());
  const abortRef = useRef<AbortController | null>(null);

  const patchMessage = useCallback((id: string, patch: Partial<AskMessage>) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }, []);

  const send = useCallback(async () => {
    const question = input.trim();
    if (!question || isLoading) {
      return;
    }
    setError(null);
    setIsLoading(true);
    setInput("");
    const userId = messageId();
    const assistantId = messageId();
    setMessages((prev) => [
      ...prev,
      {
        id: userId,
        role: "user",
        content: question,
        citations: [],
        grounded: false,
        streaming: false,
      },
      {
        id: assistantId,
        role: "assistant",
        content: "",
        citations: [],
        grounded: false,
        streaming: true,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    let terminal = false;

    const onEvent = (event: AskStreamEvent) => {
      switch (event.type) {
        case "token":
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: m.content + event.text } : m,
            ),
          );
          break;
        case "done":
          terminal = true;
          patchMessage(assistantId, {
            ...(event.answer !== undefined ? { content: event.answer } : {}),
            citations: event.citations,
            grounded: event.grounded,
            streaming: false,
          });
          break;
        case "error":
          terminal = true;
          patchMessage(assistantId, { streaming: false });
          setError(event.message);
          break;
        default:
          break;
      }
    };

    try {
      await streamAsk(question, {
        signal: controller.signal,
        sessionId: sessionIdRef.current,
        onEvent,
      });
      if (!terminal) {
        patchMessage(assistantId, { streaming: false });
        setError("Stream ended before the answer completed.");
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        patchMessage(assistantId, { streaming: false });
      } else {
        // Roll back the optimistic pair on pre-stream failure.
        setMessages((prev) => prev.filter((m) => m.id !== userId && m.id !== assistantId));
        setInput(question);
        setError(errorMessage(err));
      }
    } finally {
      abortRef.current = null;
      setIsLoading(false);
    }
  }, [input, isLoading, patchMessage]);

  const clearError = useCallback(() => setError(null), []);

  return { messages, input, setInput, isLoading, error, send, clearError };
}
