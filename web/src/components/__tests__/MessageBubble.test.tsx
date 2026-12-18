import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { MessageBubble } from "../MessageBubble";

describe("MessageBubble", () => {
  test("renders content for user role", () => {
    render(<MessageBubble role="user" content="Hello there" />);
    expect(screen.getByText("Hello there")).toBeInTheDocument();
  });

  test("renders citations as badges", () => {
    render(<MessageBubble role="assistant" content="Answer" citations={["DOC-1", "DOC-2"]} />);
    expect(screen.getByText("DOC-1")).toBeInTheDocument();
    expect(screen.getByText("DOC-2")).toBeInTheDocument();
  });

  test("aligns user messages to the end", () => {
    const { container } = render(<MessageBubble role="user" content="Hi" />);
    expect(container.firstChild).toHaveClass("justify-end");
  });
});
