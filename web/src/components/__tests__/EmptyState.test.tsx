import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { EmptyState } from "../EmptyState";

describe("EmptyState", () => {
  test("renders title and description", () => {
    render(<EmptyState title="No tickets" description="Ingest tickets to begin." />);
    expect(screen.getByText("No tickets")).toBeInTheDocument();
    expect(screen.getByText("Ingest tickets to begin.")).toBeInTheDocument();
  });

  test("renders action slot", () => {
    render(
      <EmptyState title="Empty" action={<button type="button">Add</button>} />,
    );
    expect(screen.getByRole("button", { name: "Add" })).toBeInTheDocument();
  });
});
