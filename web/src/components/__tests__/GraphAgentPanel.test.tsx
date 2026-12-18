import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { GraphAgentPanel } from "../GraphAgentPanel";

afterEach(() => {
  vi.unstubAllGlobals();
});

function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function mockGraphStream(frames: string, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/agent/graph/resume")) {
        return new Response(
          JSON.stringify({
            status: "done",
            thread_id: "t1",
            result: {
              answer: "Approved answer.",
              steps: [],
              terminated_reason: "final_answer",
              llm_calls: 2,
              total_cost_usd: 0.001,
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(frames, {
        status,
        headers: { "Content-Type": "text/event-stream" },
      });
    }),
  );
}

const STEP = {
  step: 1,
  thought: "I need the VPN info.",
  action: "knowledge_search",
  action_input: '{"query": "vpn"}',
  observation: "[DOC-1] VPN Guide.",
  error: null,
};

describe("GraphAgentPanel", () => {
  test("shows the empty state initially", () => {
    render(<GraphAgentPanel />);
    expect(screen.getByText("Ask the graph agent to solve a task")).toBeInTheDocument();
  });

  test("streams node events and shows approval prompt", async () => {
    mockGraphStream(
      sseFrame("node", { node: "think", data: { steps: [STEP] } }) +
        sseFrame("interrupt", {
          thread_id: "t1",
          payload: { type: "approval", answer: "Renew monthly." },
        }),
    );
    const user = userEvent.setup();
    render(<GraphAgentPanel />);

    await user.type(screen.getByLabelText("Ask the graph agent"), "vpn renewal?");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByText("Approval required")).toBeInTheDocument();
    expect(screen.getByText(/Renew monthly/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });

  test("approve resumes and shows the final answer", async () => {
    mockGraphStream(
      sseFrame("node", { node: "think", data: { steps: [STEP] } }) +
        sseFrame("interrupt", {
          thread_id: "t1",
          payload: { type: "approval", answer: "Renew monthly." },
        }),
    );
    const user = userEvent.setup();
    render(<GraphAgentPanel />);

    await user.type(screen.getByLabelText("Ask the graph agent"), "vpn renewal?");
    await user.click(screen.getByRole("button", { name: "Run" }));
    await user.click(await screen.findByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/Approved answer/)).toBeInTheDocument();
    expect(screen.getByText(/final_answer/)).toBeInTheDocument();
  });

  test("shows an error on failure", async () => {
    mockGraphStream("", 500);
    const user = userEvent.setup();
    render(<GraphAgentPanel />);

    await user.type(screen.getByLabelText("Ask the graph agent"), "hi");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
