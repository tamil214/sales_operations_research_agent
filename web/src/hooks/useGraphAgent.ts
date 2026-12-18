import { useCallback, useRef, useState } from "react";

import type { AgentDone, AgentStep } from "../api/stream";
import { resumeGraphAgent, streamGraphAgent, type GraphStreamEvent } from "../api/stream";
import { ApiError } from "../api/client";

export interface GraphRun {
  id: string;
  question: string;
  steps: AgentStep[];
  answer: string | null;
  terminatedReason: string | null;
  llmCalls: number;
  totalCostUsd: number;
  status: "running" | "awaiting_approval" | "done" | "error";
  threadId: string | null;
  proposedAnswer: string | null;
}

export interface UseGraphAgentResult {
  runs: GraphRun[];
  input: string;
  setInput: (value: string) => void;
  isLoading: boolean;
  error: string | null;
  send: () => Promise<void>;
  decide: (runId: string, decision: "approve" | "reject") => Promise<void>;
  clearError: () => void;
}

let nextId = 0;
function runId(): string {
  nextId += 1;
  return `grun-${nextId}`;
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  return err instanceof Error ? err.message : "Graph agent request failed";
}

function stepsFrom(data: Record<string, unknown>): AgentStep[] {
  const steps = data.steps;
  return Array.isArray(steps) ? (steps as AgentStep[]) : [];
}

/**
 * Graph agent state hook: streams ``POST /agent/graph/stream`` node events,
 * handles approval interrupts, and resumes via ``/agent/graph/resume``.
 */
export function useGraphAgent(): UseGraphAgentResult {
  const [runs, setRuns] = useState<GraphRun[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const patchRun = useCallback((id: string, patch: Partial<GraphRun>) => {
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
        threadId: null,
        proposedAnswer: null,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    const onEvent = (event: GraphStreamEvent) => {
      switch (event.type) {
        case "node": {
          const steps = stepsFrom(event.data);
          if (steps.length > 0) {
            setRuns((prev) =>
              prev.map((r) => (r.id === id ? { ...r, steps } : r)),
            );
          }
          break;
        }
        case "interrupt":
          patchRun(id, {
            status: "awaiting_approval",
            threadId: event.threadId,
            proposedAnswer: String(event.payload.answer ?? ""),
          });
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
      await streamGraphAgent(question, { signal: controller.signal, onEvent });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        // leave status as-is (may be awaiting approval)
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

  const decide = useCallback(
    async (runIdToDecide: string, decision: "approve" | "reject") => {
      const run = runs.find((r) => r.id === runIdToDecide);
      if (!run?.threadId) {
        return;
      }
      setError(null);
      try {
        const result: AgentDone = await resumeGraphAgent(run.threadId, decision);
        patchRun(runIdToDecide, {
          answer: result.answer,
          terminatedReason: result.terminated_reason,
          llmCalls: result.llm_calls,
          totalCostUsd: result.total_cost_usd,
          steps: result.steps,
          status: "done",
          proposedAnswer: null,
        });
      } catch (err) {
        setError(errorMessage(err));
      }
    },
    [runs, patchRun],
  );

  const clearError = useCallback(() => setError(null), []);

  return { runs, input, setInput, isLoading, error, send, decide, clearError };
}
