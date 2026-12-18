import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { GroundedChatPanel } from "../GroundedChatPanel";

afterEach(() => {
  vi.unstubAllGlobals();
});

function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function mockAskStream(frames: string, status = 200) {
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

function groundedStream(): string {
  return (
    sseFrame("token", { text: "Renew the VPN certificate monthly [DOC-1]." }) +
    sseFrame("done", {
      grounded: true,
      citations: [
        {
          document_id: "DOC-1",
          document_title: "VPN Guide",
          source_uri: "file:///vpn.md",
          chunk_id: "DOC-1#c0",
          score: 0.9,
        },
      ],
      top_score: 0.9,
      answer: "Renew the VPN certificate monthly [DOC-1].",
    })
  );
}

describe("GroundedChatPanel", () => {
  test("shows the empty state initially", () => {
    render(<GroundedChatPanel />);
    expect(screen.getByText("Ask about the knowledge base")).toBeInTheDocument();
  });

  test("streams a question and renders the answer with citations", async () => {
    mockAskStream(groundedStream());
    const user = userEvent.setup();
    render(<GroundedChatPanel />);

    await user.type(screen.getByLabelText("Ask a question"), "vpn renewal?");
    await user.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByText(/Renew the VPN certificate monthly/)).toBeInTheDocument();
    expect(screen.getByText("VPN Guide (DOC-1)")).toBeInTheDocument();
  });

  test("shows the no-answer state when not grounded", async () => {
    mockAskStream(
      sseFrame("token", { text: "I couldn't find relevant information." }) +
        sseFrame("done", { grounded: false, citations: [], top_score: 0.1 }),
    );
    const user = userEvent.setup();
    render(<GroundedChatPanel />);

    await user.type(screen.getByLabelText("Ask a question"), "capital of France?");
    await user.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByText(/couldn't find relevant information/)).toBeInTheDocument();
    expect(screen.getByText(/Not grounded in the corpus/)).toBeInTheDocument();
  });

  test("shows an error and rolls back on failure", async () => {
    mockAskStream("", 500);
    const user = userEvent.setup();
    render(<GroundedChatPanel />);

    await user.type(screen.getByLabelText("Ask a question"), "vpn?");
    await user.click(screen.getByRole("button", { name: "Ask" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
    // The optimistic user message was rolled back.
    expect(screen.queryByText("vpn?")).not.toBeInTheDocument();
  });
});
