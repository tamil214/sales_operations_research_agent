import { useCallback, useEffect, useRef, useState } from "react";

import type { MessageRole } from "../components/MessageBubble";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  status: "sending" | "sent";
  createdAt: number;
}

export const CHAT_MAX_LENGTH = 2000;

let idCounter = 0;

function nextId(): string {
  idCounter += 1;
  return `msg-${Date.now()}-${idCounter}`;
}

export interface UseChatOptions {
  sendMessage: (content: string) => Promise<string>;
}

export interface UseChatResult {
  messages: ChatMessage[];
  input: string;
  setInput: (value: string) => void;
  isSending: boolean;
  error: string | null;
  send: () => Promise<void>;
  clearError: () => void;
}

export function useChat({ sendMessage }: UseChatOptions): UseChatResult {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sendMessageRef = useRef(sendMessage);

  useEffect(() => {
    sendMessageRef.current = sendMessage;
  }, [sendMessage]);

  const send = useCallback(async () => {
    const content = input.trim();
    if (!content) {
      setError("Message cannot be empty.");
      return;
    }
    if (content.length > CHAT_MAX_LENGTH) {
      setError(`Message must be ${CHAT_MAX_LENGTH} characters or fewer.`);
      return;
    }

    const userMessage: ChatMessage = {
      id: nextId(),
      role: "user",
      content,
      status: "sending",
      createdAt: Date.now(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setError(null);
    setIsSending(true);

    try {
      const reply = await sendMessageRef.current(content);
      setMessages((prev) => [
        ...prev.map((m) => (m.id === userMessage.id ? { ...m, status: "sent" as const } : m)),
        {
          id: nextId(),
          role: "assistant",
          content: reply,
          status: "sent",
          createdAt: Date.now(),
        },
      ]);
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== userMessage.id));
      setInput(content);
      setError(err instanceof Error ? err.message : "Failed to send message. Please try again.");
    } finally {
      setIsSending(false);
    }
  }, [input]);

  const clearError = useCallback(() => setError(null), []);

  return { messages, input, setInput, isSending, error, send, clearError };
}
