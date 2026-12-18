import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";

import { ChatPanel } from "../ChatPanel";

const echo = async (content: string) => `Echo: ${content}`;

describe("ChatPanel", () => {
  test("sends a message and shows user and assistant bubbles", async () => {
    const user = userEvent.setup();
    render(<ChatPanel sendMessage={echo} />);

    await user.type(screen.getByLabelText("Chat message"), "hello");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("hello")).toBeInTheDocument();
    expect(await screen.findByText("Echo: hello")).toBeInTheDocument();
    expect(screen.getByLabelText("Chat message")).toHaveValue("");
  });

  test("shows an error and rolls back the message on failure", async () => {
    const user = userEvent.setup();
    const failing = async () => {
      throw new Error("boom");
    };
    render(<ChatPanel sendMessage={failing} />);

    await user.type(screen.getByLabelText("Chat message"), "hi");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    expect(screen.queryByText("hi")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Chat message")).toHaveValue("hi");
  });

  test("send button is disabled while the input is empty", () => {
    render(<ChatPanel sendMessage={echo} />);
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  test("shows the empty state before any message is sent", () => {
    render(<ChatPanel sendMessage={echo} />);
    expect(screen.getByText("No messages yet. Say hello!")).toBeInTheDocument();
  });
});
