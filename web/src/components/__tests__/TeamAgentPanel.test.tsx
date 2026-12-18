import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { TeamAgentPanel } from "../TeamAgentPanel";

afterEach(() => {
  vi.unstubAllGlobals();
});

function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function mockTeamStream(frames: string, status = 200) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/agent/team/resume")) {
        return new Response(
          JSON.stringify({
            status: "done",
            result: {
              answer: "Write approved and executed.",
              steps: [],
              terminated_reason: "final_answer",
              llm_calls: 4,
              total_cost_usd: 0.002,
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
  agent: "resolver",
  thought: "The ticket should be resolved.",
  action: "update_ticket_status",
  action_input: '{"ticket_id":"T-1","status":"resolved"}',
  observation: "",
  error: null,
};

describe("TeamAgentPanel", () => {
  test("shows the empty state initially", () => {
    render(<TeamAgentPanel />);
    expect(screen.getByText("Ask the team to solve a task")).toBeInTheDocument();
  });

  test("streams node events and shows write approval prompt", async () => {
    mockTeamStream(
      sseFrame("node", { node: "resolver", data: { steps: [STEP] } }) +
        sseFrame("interrupt", {
          thread_id: "t1",
          payload: {
            type: "write_approval",
            tool: "update_ticket_status",
            args: { ticket_id: "T-1", status: "resolved" },
            reason: "The ticket should be resolved.",
          },
        }),
    );
    const user = userEvent.setup();
    render(<TeamAgentPanel />);

    await user.type(screen.getByLabelText("Ask the team agent"), "resolve T-1");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByText("Write approval required")).toBeInTheDocument();
    expect(screen.getAllByText(/update_ticket_status/).length).toBeGreaterThan(0);
    expect(screen.getByText(/\[resolver\]/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });

  test("approve resumes and shows the final answer", async () => {
    mockTeamStream(
      sseFrame("node", { node: "resolver", data: { steps: [STEP] } }) +
        sseFrame("interrupt", {
          thread_id: "t1",
          payload: {
            type: "write_approval",
            tool: "update_ticket_status",
            args: { ticket_id: "T-1", status: "resolved" },
            reason: "",
          },
        }),
    );
    const user = userEvent.setup();
    render(<TeamAgentPanel />);

    await user.type(screen.getByLabelText("Ask the team agent"), "resolve T-1");
    await user.click(screen.getByRole("button", { name: "Run" }));
    await user.click(await screen.findByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/Write approved and executed/)).toBeInTheDocument();
    expect(screen.getByText(/final_answer/)).toBeInTheDocument();
  });

  test("shows an error on failure", async () => {
    mockTeamStream("", 500);
    const user = userEvent.setup();
    render(<TeamAgentPanel />);

    await user.type(screen.getByLabelText("Ask the team agent"), "hi");
    await user.click(screen.getByRole("button", { name: "Run" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
