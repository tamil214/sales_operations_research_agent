import { act, renderHook } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";

import { useChat } from "../useChat";

describe("useChat", () => {
  test("send appends user message optimistically, then the assistant reply", async () => {
    const sendMessage = vi.fn(async (content: string) => `reply:${content}`);
    const { result } = renderHook(() => useChat({ sendMessage }));

    act(() => result.current.setInput("hello"));
    await act(async () => {
      await result.current.send();
    });

    expect(sendMessage).toHaveBeenCalledWith("hello");
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]).toMatchObject({
      role: "user",
      content: "hello",
      status: "sent",
    });
    expect(result.current.messages[1]).toMatchObject({
      role: "assistant",
      content: "reply:hello",
      status: "sent",
    });
    expect(result.current.input).toBe("");
    expect(result.current.isSending).toBe(false);
    expect(result.current.error).toBeNull();
  });

  test("shows sending state while the request is in flight", async () => {
    let resolveReply!: (value: string) => void;
    const sendMessage = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          resolveReply = resolve;
        }),
    );
    const { result } = renderHook(() => useChat({ sendMessage }));

    act(() => result.current.setInput("hi"));
    let sendPromise!: Promise<void>;
    act(() => {
      sendPromise = result.current.send();
    });

    expect(result.current.isSending).toBe(true);
    expect(result.current.messages).toHaveLength(1);
    expect(result.current.messages[0]?.status).toBe("sending");

    await act(async () => {
      resolveReply("done");
      await sendPromise;
    });

    expect(result.current.isSending).toBe(false);
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]?.status).toBe("sent");
  });

  test("rejects empty input with a validation error and no send", async () => {
    const sendMessage = vi.fn(async () => "unused");
    const { result } = renderHook(() => useChat({ sendMessage }));

    act(() => result.current.setInput("   "));
    await act(async () => {
      await result.current.send();
    });

    expect(sendMessage).not.toHaveBeenCalled();
    expect(result.current.error).toBe("Message cannot be empty.");
    expect(result.current.messages).toHaveLength(0);
    expect(result.current.isSending).toBe(false);
  });

  test("rolls back the optimistic message and restores input on failure", async () => {
    const sendMessage = vi.fn(async () => {
      throw new Error("network down");
    });
    const { result } = renderHook(() => useChat({ sendMessage }));

    act(() => result.current.setInput("doomed"));
    await act(async () => {
      await result.current.send();
    });

    expect(result.current.messages).toHaveLength(0);
    expect(result.current.input).toBe("doomed");
    expect(result.current.error).toBe("network down");
    expect(result.current.isSending).toBe(false);
  });

  test("clearError resets the error state", async () => {
    const sendMessage = vi.fn(async () => {
      throw new Error("boom");
    });
    const { result } = renderHook(() => useChat({ sendMessage }));

    act(() => result.current.setInput("x"));
    await act(async () => {
      await result.current.send();
    });
    expect(result.current.error).toBe("boom");

    act(() => result.current.clearError());
    expect(result.current.error).toBeNull();
  });
});
