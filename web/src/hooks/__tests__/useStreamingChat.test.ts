import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { useStreamingChat } from "../useStreamingChat";

function sseFrame(event: string, data: Record<string, unknown>): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function sseResponse(frames: string[], signal?: AbortSignal | null, hang = false): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      if (signal) {
        signal.addEventListener("abort", () => {
          controller.error(new DOMException("The operation was aborted.", "AbortError"));
        });
      }
      for (const frame of frames) {
        controller.enqueue(encoder.encode(frame));
      }
      if (!hang) {
        controller.close();
      }
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function mockFetch(frames: string[], hang = false) {
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
    sseResponse(frames, init?.signal, hang),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useStreamingChat", () => {
  test("streams tokens into the assistant message and completes", async () => {
    mockFetch([
      sseFrame("status", { stage: "connecting" }),
      sseFrame("token", { text: "Hello" }),
      sseFrame("token", { text: " world" }),
      sseFrame("done", { message: "Hello world" }),
    ]);
    const { result } = renderHook(() => useStreamingChat());

    act(() => result.current.setInput("hi"));
    await act(async () => {
      await result.current.send();
    });

    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]).toMatchObject({ role: "user", content: "hi" });
    expect(result.current.messages[1]).toMatchObject({
      role: "assistant",
      content: "Hello world",
      status: "done",
    });
    expect(result.current.status).toBe("done");
    expect(result.current.error).toBeNull();
    expect(result.current.input).toBe("");
  });

  test("keeps the partial answer and surfaces an error event", async () => {
    mockFetch([
      sseFrame("token", { text: "partial " }),
      sseFrame("error", { kind: "provider", message: "upstream exploded" }),
    ]);
    const { result } = renderHook(() => useStreamingChat());

    act(() => result.current.setInput("hi"));
    await act(async () => {
      await result.current.send();
    });

    expect(result.current.messages[1]).toMatchObject({
      content: "partial ",
      status: "error",
    });
    expect(result.current.error).toBe("upstream exploded");
    expect(result.current.status).toBe("error");
  });

  test("rolls back both messages on a pre-stream HTTP failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("nope", { status: 503 })),
    );
    const { result } = renderHook(() => useStreamingChat());

    act(() => result.current.setInput("hi"));
    await act(async () => {
      await result.current.send();
    });

    expect(result.current.messages).toHaveLength(0);
    expect(result.current.input).toBe("hi");
    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain("503");
  });

  test("stop aborts the stream and keeps the partial answer", async () => {
    // A stream that stays open until the client aborts it.
    mockFetch([sseFrame("token", { text: "partial " })], true);
    const { result } = renderHook(() => useStreamingChat());

    act(() => result.current.setInput("hi"));
    let sendPromise!: Promise<void>;
    act(() => {
      sendPromise = result.current.send();
    });

    // Let the stream deliver the first token, then stop.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
    });
    expect(result.current.messages[1]?.content).toBe("partial ");
    act(() => result.current.stop());
    await act(async () => {
      await sendPromise;
    });

    expect(result.current.status).toBe("stopped");
    expect(result.current.messages[1]).toMatchObject({
      content: "partial ",
      status: "stopped",
    });
  });

  test("retry resends the last user message after a failure", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(async (_url: string, init?: RequestInit) =>
        sseResponse(
          [sseFrame("error", { kind: "provider", message: "boom" })],
          init?.signal,
        ),
      )
      .mockImplementationOnce(async (_url: string, init?: RequestInit) =>
        sseResponse(
          [
            sseFrame("token", { text: "recovered" }),
            sseFrame("done", { message: "recovered" }),
          ],
          init?.signal,
        ),
      );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useStreamingChat());

    act(() => result.current.setInput("hi"));
    await act(async () => {
      await result.current.send();
    });
    expect(result.current.status).toBe("error");

    await act(async () => {
      await result.current.retry();
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.status).toBe("done");
    expect(result.current.messages.at(-1)).toMatchObject({
      role: "assistant",
      content: "recovered",
      status: "done",
    });
  });
});
