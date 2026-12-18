import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { Badge } from "../Badge";

describe("Badge", () => {
  test("renders children", () => {
    render(<Badge>Active</Badge>);
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  test("applies variant class", () => {
    render(<Badge variant="success">OK</Badge>);
    expect(screen.getByText("OK")).toHaveClass("bg-green-100");
  });

  test("defaults to neutral variant", () => {
    render(<Badge>Neutral</Badge>);
    expect(screen.getByText("Neutral")).toHaveClass("bg-gray-100");
  });
});
