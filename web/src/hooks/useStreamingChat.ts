import { useCallback, useEffect, useRef, useState } from "react";

import { streamChat, type ChatStreamEvent } from "../api/stream";
import { ApiError } from "../api/client";
import type { MessageRole } from "../components/MessageBubble";

export const STREAM_CHAT_MAX_LENGTH = 2000;

let idCounter = 0;

function nextId(): string {
  idCounter += 1;
  return `msg-${Date.now()}-${idCounter}`;
}

export interface StreamChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  status: "sending" | "streaming" | "done" | "stopped" | "error";
  createdAt: number;
}

export type StreamChatStatus =
  | "idle"
  | "connecting"
  | "streaming"
  | "done"
  | "stopped"
  | "error";

export interface UseStreamingChatResult {
  messages: StreamChatMessage[];
  input: string;
  setInput: (value: string) => void;
  status: StreamChatStatus;
  error: string | null;
  isBusy: boolean;
  send: () => Promise<void>;
  stop: () => void;
  retry: () => Promise<void>;
  clearError: () => void;
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.isClientError) {
      return `Request rejected (${err.status}). Check your message and try again.`;
    }
    if (err.isServerError) {
      return `The service hit an error (${err.status}). Please try again.`;
    }
    if (err.kind === "network") {
      return err.message;
    }
    return `Request failed with status ${err.status ?? "unknown"}.`;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

export function useStreamingChat(): UseStreamingChatResult {
  const [messages, setMessages] = useState<StreamChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [status, setStatus] = useState<StreamChatStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const lastUserContentRef = useRef<string | null>(null);

  // Abort any in-flight stream when the component unmounts.
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const patchMessage = useCallback((id: string, patch: Partial<StreamChatMessage>) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }, []);

  const runStream = useCallback(
    async (content: string) => {
      const userMessage: StreamChatMessage = {
        id: nextId(),
        role: "user",
        content,
        status: "sending",
        createdAt: Date.now(),
      };
      const assistantId = nextId();
      const assistantMessage: StreamChatMessage = {
        id: assistantId,
        role: "assistant",
        content: "",
        status: "streaming",
        createdAt: Date.now(),
      };

      lastUserContentRef.current = content;
      setMessages((prev) => [...prev, userMessage, assistantMessage]);
      setInput("");
      setError(null);
      setStatus("connecting");

      const controller = new AbortController();
      abortRef.current = controller;
      let terminalEvent = false;

      const onEvent = (event: ChatStreamEvent) => {
        switch (event.type) {
          case "status":
            if (event.stage === "connecting") {
              setStatus("connecting");
            }
            break;
          case "token":
            setStatus("streaming");
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + event.text } : m,
              ),
            );
            break;
          case "done":
            terminalEvent = true;
            patchMessage(assistantId, { content: event.message, status: "done" });
            patchMessage(userMessage.id, { status: "done" });
            setStatus("done");
            break;
          case "error":
            terminalEvent = true;
            patchMessage(assistantId, { status: "error" });
            setError(event.message);
            setStatus("error");
            break;
        }
      };

      try {
        await streamChat(content, { signal: controller.signal, onEvent });
        // Stream ended without a done/error event (e.g. server closed early).
        if (!terminalEvent) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId && m.status === "streaming" ? { ...m, status: "error" } : m,
            ),
          );
          setStatus((prev) => (prev === "streaming" || prev === "connecting" ? "error" : prev));
          setError((prev) => prev ?? "Stream ended before the answer completed.");
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          patchMessage(assistantId, { status: "stopped" });
          setStatus("stopped");
          return;
        }
        // Pre-stream failure (4xx/5xx/network): roll back both messages.
        setMessages((prev) =>
          prev.filter((m) => m.id !== userMessage.id && m.id !== assistantId),
        );
        setInput(content);
        setError(errorMessage(err));
        setStatus("error");
      } finally {
        abortRef.current = null;
      }
    },
    [patchMessage],
  );

  const send = useCallback(async () => {
    const content = input.trim();
    if (!content) {
      setError("Message cannot be empty.");
      return;
    }
    if (content.length > STREAM_CHAT_MAX_LENGTH) {
      setError(`Message must be ${STREAM_CHAT_MAX_LENGTH} characters or fewer.`);
      return;
    }
    if (status === "connecting" || status === "streaming") {
      return;
    }
    await runStream(content);
  }, [input, status, runStream]);

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const retry = useCallback(async () => {
    const content = lastUserContentRef.current;
    if (!content || status === "connecting" || status === "streaming") {
      return;
    }
    // Remove the failed/stopped assistant bubble and its user message so the
    // resend doesn't duplicate them; runStream re-adds a fresh pair.
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last?.role === "assistant" && (last.status === "error" || last.status === "stopped")) {
        const before = prev[prev.length - 2];
        return before?.role === "user" ? prev.slice(0, -2) : prev.slice(0, -1);
      }
      return prev;
    });
    await runStream(content);
  }, [status, runStream]);

  const clearError = useCallback(() => setError(null), []);

  const isBusy = status === "connecting" || status === "streaming";

  return {
    messages,
    input,
    setInput,
    status,
    error,
    isBusy,
    send,
    stop,
    retry,
    clearError,
  };
}
