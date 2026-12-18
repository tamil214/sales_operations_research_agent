import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { Skeleton } from "../Skeleton";

describe("Skeleton", () => {
  test("renders a pulsing placeholder", () => {
    const { container } = render(<Skeleton className="h-4 w-1/2" />);
    const el = container.firstChild as HTMLElement;
    expect(el).toHaveClass("animate-pulse");
    expect(el).toHaveClass("h-4");
    expect(el).toHaveAttribute("aria-hidden", "true");
  });
});
