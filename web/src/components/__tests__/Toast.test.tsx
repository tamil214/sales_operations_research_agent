import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { Toast } from "../Toast";

describe("Toast", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  test("renders message with status role", () => {
    render(<Toast message="Saved" variant="success" />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
  });

  test("uses alert role for error variant", () => {
    render(<Toast message="Failed" variant="error" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Failed");
  });

  test("auto-dismisses after durationMs", () => {
    vi.useFakeTimers();
    const onDismiss = vi.fn();
    render(<Toast message="Hi" durationMs={1000} onDismiss={onDismiss} />);
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(onDismiss).toHaveBeenCalledOnce();
  });
});
