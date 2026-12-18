import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { Modal } from "../Modal";

describe("Modal", () => {
  test("renders nothing when closed", () => {
    render(
      <Modal isOpen={false} onClose={() => {}} title="Hidden">
        <p>Secret</p>
      </Modal>,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  test("renders dialog when open", () => {
    render(
      <Modal isOpen onClose={() => {}} title="Details">
        <p>Body</p>
      </Modal>,
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Body")).toBeInTheDocument();
  });

  test("calls onClose on Escape", () => {
    const onClose = vi.fn();
    render(
      <Modal isOpen onClose={onClose} title="Details">
        <p>Body</p>
      </Modal>,
    );
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
  });

  test("calls onClose when backdrop is clicked", () => {
    const onClose = vi.fn();
    render(
      <Modal isOpen onClose={onClose} title="Details">
        <p>Body</p>
      </Modal>,
    );
    fireEvent.click(screen.getByRole("dialog").parentElement!.firstChild as Element);
    expect(onClose).toHaveBeenCalledOnce();
  });
});
