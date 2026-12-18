import { useEffect, useRef } from "react";

import { useGraphAgent } from "../hooks/useGraphAgent";
import { Badge } from "./Badge";
import { Button } from "./Button";
import { Card } from "./Card";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";

/**
 * LangGraph agent panel (Day 15): streams node-level events, shows the
 * decision log, and pauses for human approval — resumable from checkpoint.
 */
export function GraphAgentPanel({ title = "Sales Ops Research Agent v2 (LangGraph)" }: { title?: string }) {
  const { runs, input, setInput, isLoading, error, send, decide, clearError } =
    useGraphAgent();
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [runs, isLoading]);

  const onSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void send();
  };

  return (
    <Card title={title}>
      <div className="space-y-3 mb-4 max-h-[32rem] overflow-y-auto" aria-live="polite">
        {runs.length === 0 ? (
          <EmptyState
            title="Ask the graph agent to solve a task"
            description="Explicit state graph with checkpointing — approve or reject its answer."
          />
        ) : (
          runs.map((run) => (
            <div key={run.id} className="rounded-md border border-gray-200 p-3 space-y-2">
              <p className="text-sm font-medium text-text">Q: {run.question}</p>
              {run.steps.map((step) => (
                <div key={step.step} className="rounded bg-surface-muted p-2 text-xs space-y-1">
                  <p className="font-semibold text-text">Step {step.step}</p>
                  {step.thought ? <p className="text-gray-600">Thought: {step.thought}</p> : null}
                  <p className="text-primary">
                    Action: {step.action}
                    {step.action_input ? ` (${step.action_input})` : ""}
                  </p>
                  {step.observation ? (
                    <p className="text-gray-600 whitespace-pre-wrap">
                      Observation: {step.observation}
                    </p>
                  ) : null}
                  {step.error ? <p className="text-red-600">Error: {step.error}</p> : null}
                </div>
              ))}
              {run.status === "running" && run.steps.length === 0 ? (
                <Skeleton className="h-8 w-2/3" />
              ) : null}
              {run.status === "awaiting_approval" ? (
                <div className="rounded bg-amber-50 border border-amber-200 p-2 text-sm space-y-2">
                  <p className="font-semibold text-text">Approval required</p>
                  <p className="text-text whitespace-pre-wrap">{run.proposedAnswer}</p>
                  <div className="flex gap-2">
                    <Button onClick={() => void decide(run.id, "approve")}>Approve</Button>
                    <Button variant="ghost" onClick={() => void decide(run.id, "reject")}>
                      Reject
                    </Button>
                  </div>
                </div>
              ) : null}
              {run.answer !== null && run.status === "done" ? (
                <div className="rounded bg-primary/5 p-2 text-sm">
                  <p className="font-semibold text-text">Answer</p>
                  <p className="text-text whitespace-pre-wrap">{run.answer}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <Badge variant={run.terminatedReason === "final_answer" ? "success" : "warning"}>
                      {run.terminatedReason}
                    </Badge>
                    <span className="text-xs text-gray-500">
                      {run.llmCalls} LLM calls · ${run.totalCostUsd.toFixed(4)}
                    </span>
                  </div>
                </div>
              ) : null}
              {run.status === "error" ? (
                <p className="text-xs text-red-600">This run failed — see the error above.</p>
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
        <label htmlFor="graph-agent-input" className="sr-only">
          Ask the graph agent
        </label>
        <input
          id="graph-agent-input"
          type="text"
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask the graph agent to solve a task…"
          disabled={isLoading}
          className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:opacity-50"
        />
        <Button type="submit" disabled={isLoading || input.trim().length === 0}>
          {isLoading ? "Running…" : "Run"}
        </Button>
      </form>
    </Card>
  );
}
