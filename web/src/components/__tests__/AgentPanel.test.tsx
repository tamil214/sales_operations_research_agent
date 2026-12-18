import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { AgentPanel } from "../AgentPanel";

afterEach(() => {
  vi.unstubAllGlobals();
});

function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function mockAgentStream(frames: string, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(frames, {
        status,
        headers: { "Content-Type": "text/event-stream" },
      }),
    ),
  );
}

const STEP = {
  step: 1,
  thought: "I need the VPN info.",
  action: "knowledge_search",
  action_input: '{"query": "vpn"}',
  observation: "[DOC-1] VPN Guide: renew monthly.",
  error: null,
};

const DONE = {
  answer: "Renew the VPN certificate monthly.",
  steps: [STEP],
  terminated_reason: "final_answer",
  llm_calls: 2,
  total_cost_usd: 0.001,
};

describe("AgentPanel", () => {
  test("shows the empty state initially", () => {
    render(<AgentPanel />);
    expect(screen.getByText("Ask the agent to solve a task")).toBeInTheDocument();
  });

  test("streams the reasoning trace and final answer", async () => {
    mockAgentStream(
      sseFrame("step", STEP) + sseFrame("done", DONE),
    );
    const user = userEvent.setup();
    render(<AgentPanel />);

    await user.type(screen.getByLabelText("Ask the agent"), "vpn renewal?");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByText(/Renew the VPN certificate monthly/)).toBeInTheDocument();
    expect(screen.getByText(/knowledge_search/)).toBeInTheDocument();
    expect(screen.getByText(/final_answer/)).toBeInTheDocument();
    expect(screen.getByText(/2 LLM calls/)).toBeInTheDocument();
  });

  test("shows an error on failure", async () => {
    mockAgentStream("", 500);
    const user = userEvent.setup();
    render(<AgentPanel />);

    await user.type(screen.getByLabelText("Ask the agent"), "hi");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
