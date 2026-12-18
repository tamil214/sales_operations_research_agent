import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { Card } from "../Card";

describe("Card", () => {
  test("renders title and children", () => {
    render(
      <Card title="Summary">
        <p>Body content</p>
      </Card>,
    );
    expect(screen.getByText("Summary")).toBeInTheDocument();
    expect(screen.getByText("Body content")).toBeInTheDocument();
  });

  test("omits title heading when not provided", () => {
    render(
      <Card>
        <p>Only body</p>
      </Card>,
    );
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
    expect(screen.getByText("Only body")).toBeInTheDocument();
  });
});
