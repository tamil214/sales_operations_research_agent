import { useCallback, useRef, useState } from "react";

import type { AgentStep } from "../api/stream";
import { streamAgent, type AgentStreamEvent } from "../api/stream";
import { ApiError } from "../api/client";

export interface AgentRun {
  id: string;
  question: string;
  steps: AgentStep[];
  answer: string | null;
  terminatedReason: string | null;
  llmCalls: number;
  totalCostUsd: number;
  status: "running" | "done" | "error";
}

export interface UseAgentResult {
  runs: AgentRun[];
  input: string;
  setInput: (value: string) => void;
  isLoading: boolean;
  error: string | null;
  send: () => Promise<void>;
  clearError: () => void;
}

let nextId = 0;
function runId(): string {
  nextId += 1;
  return `run-${nextId}`;
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  return err instanceof Error ? err.message : "Agent request failed";
}

/**
 * Agent state hook: streams ``POST /agent/stream`` and accumulates the
 * reasoning trace (steps) plus the final answer per run.
 */
export function useAgent(): UseAgentResult {
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const patchRun = useCallback((id: string, patch: Partial<AgentRun>) => {
    setRuns((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }, []);

  const send = useCallback(async () => {
    const question = input.trim();
    if (!question || isLoading) {
      return;
    }
    setError(null);
    setIsLoading(true);
    setInput("");
    const id = runId();
    setRuns((prev) => [
      ...prev,
      {
        id,
        question,
        steps: [],
        answer: null,
        terminatedReason: null,
        llmCalls: 0,
        totalCostUsd: 0,
        status: "running",
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    const onEvent = (event: AgentStreamEvent) => {
      switch (event.type) {
        case "step":
          setRuns((prev) =>
            prev.map((r) =>
              r.id === id ? { ...r, steps: [...r.steps, event.step] } : r,
            ),
          );
          break;
        case "done":
          patchRun(id, {
            answer: event.result.answer,
            terminatedReason: event.result.terminated_reason,
            llmCalls: event.result.llm_calls,
            totalCostUsd: event.result.total_cost_usd,
            status: "done",
          });
          break;
        case "error":
          patchRun(id, { status: "error" });
          setError(event.message);
          break;
        default:
          break;
      }
    };

    try {
      await streamAgent(question, { signal: controller.signal, onEvent });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        patchRun(id, { status: "done" });
      } else {
        setRuns((prev) => prev.filter((r) => r.id !== id));
        setInput(question);
        setError(errorMessage(err));
      }
    } finally {
      abortRef.current = null;
      setIsLoading(false);
    }
  }, [input, isLoading, patchRun]);

  const clearError = useCallback(() => setError(null), []);

  return { runs, input, setInput, isLoading, error, send, clearError };
}
