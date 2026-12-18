import { getToken } from "../auth/token";
import { API_BASE_URL, ApiError } from "./client";

/** Events emitted by the backend's SSE ``/chat/stream`` endpoint. */
export type ChatStreamEvent =
  | { type: "status"; stage: string }
  | { type: "token"; text: string }
  | { type: "done"; message: string }
  | { type: "error"; kind: string; message: string };

export interface StreamChatOptions {
  signal?: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
}

/** Parse one SSE frame (the text between blank lines). */
function parseSseFrame(frame: string): ChatStreamEvent | null {
  let event = "message";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trim();
    }
  }
  if (!data) {
    return null;
  }
  try {
    const payload = JSON.parse(data) as Record<string, unknown>;
    switch (event) {
      case "status":
        return { type: "status", stage: String(payload.stage ?? "") };
      case "token":
        return { type: "token", text: String(payload.text ?? "") };
      case "done":
        return { type: "done", message: String(payload.message ?? "") };
      case "error":
        return {
          type: "error",
          kind: String(payload.kind ?? "unknown"),
          message: String(payload.message ?? "Stream failed"),
        };
      default:
        return null;
    }
  } catch {
    return null;
  }
}

export interface AskCitation {
  document_id: string;
  document_title: string;
  source_uri: string;
  chunk_id: string;
  score: number;
}

/** Events emitted by the backend's SSE ``/ask/stream`` endpoint (Day 13). */
export type AskStreamEvent =
  | { type: "status"; stage: string }
  | { type: "token"; text: string }
  | {
      type: "done";
      grounded: boolean;
      citations: AskCitation[];
      top_score: number;
      answer?: string;
    }
  | { type: "error"; kind: string; message: string };

export interface StreamAskOptions {
  signal?: AbortSignal;
  sessionId?: string;
  onEvent: (event: AskStreamEvent) => void;
}

function parseAskSseFrame(frame: string): AskStreamEvent | null {
  let event = "message";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trim();
    }
  }
  if (!data) {
    return null;
  }
  try {
    const payload = JSON.parse(data) as Record<string, unknown>;
    switch (event) {
      case "status":
        return { type: "status", stage: String(payload.stage ?? "") };
      case "token":
        return { type: "token", text: String(payload.text ?? "") };
      case "done":
        return {
          type: "done",
          grounded: Boolean(payload.grounded),
          citations: Array.isArray(payload.citations)
            ? (payload.citations as AskCitation[])
            : [],
          top_score: Number(payload.top_score ?? 0),
          answer: payload.answer === undefined ? undefined : String(payload.answer),
        };
      case "error":
        return {
          type: "error",
          kind: String(payload.kind ?? "unknown"),
          message: String(payload.message ?? "Stream failed"),
        };
      default:
        return null;
    }
  } catch {
    return null;
  }
}

/**
 * POST a question to ``/ask/stream`` and dispatch SSE events as they arrive.
 * Throws {@link ApiError} for HTTP (4xx/5xx) and network failures.
 */
export async function streamAsk(question: string, options: StreamAskOptions): Promise<void> {
  const { signal, sessionId, onEvent } = options;
  const token = getToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/ask/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ question, session_id: sessionId ?? null }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("network", "Network error — is the API running?");
  }

  if (!response.ok) {
    throw new ApiError(
      "http",
      `Ask request failed with status ${response.status}`,
      response.status,
    );
  }
  if (!response.body) {
    throw new ApiError("network", "Streaming response has no body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseAskSseFrame(frame);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}

/** A single ReAct step in the agent's decision log (Day 14). */
export interface AgentStep {
  step: number;
  thought: string;
  action: string;
  action_input: string;
  observation: string;
  error: string | null;
}

/** Final payload of ``/agent/stream`` — mirrors the ``/agent`` response. */
export interface AgentDone {
  answer: string;
  steps: AgentStep[];
  terminated_reason: string;
  llm_calls: number;
  total_cost_usd: number;
}

/** Events emitted by the backend's SSE ``/agent/stream`` endpoint (Day 14). */
export type AgentStreamEvent =
  | { type: "status"; stage: string }
  | { type: "step"; step: AgentStep }
  | { type: "done"; result: AgentDone }
  | { type: "error"; kind: string; message: string };

export interface StreamAgentOptions {
  signal?: AbortSignal;
  maxSteps?: number;
  onEvent: (event: AgentStreamEvent) => void;
}

function parseAgentSseFrame(frame: string): AgentStreamEvent | null {
  let event = "message";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trim();
    }
  }
  if (!data) {
    return null;
  }
  try {
    const payload = JSON.parse(data) as Record<string, unknown>;
    switch (event) {
      case "status":
        return { type: "status", stage: String(payload.stage ?? "") };
      case "step":
        return { type: "step", step: payload as unknown as AgentStep };
      case "done":
        return { type: "done", result: payload as unknown as AgentDone };
      case "error":
        return {
          type: "error",
          kind: String(payload.kind ?? "unknown"),
          message: String(payload.message ?? "Stream failed"),
        };
      default:
        return null;
    }
  } catch {
    return null;
  }
}

/**
 * POST a question to ``/agent/stream`` and dispatch SSE events as they arrive.
 * Throws {@link ApiError} for HTTP (4xx/5xx) and network failures.
 */
export async function streamAgent(question: string, options: StreamAgentOptions): Promise<void> {
  const { signal, maxSteps, onEvent } = options;
  const token = getToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/agent/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ question, max_steps: maxSteps ?? 6 }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("network", "Network error — is the API running?");
  }

  if (!response.ok) {
    throw new ApiError(
      "http",
      `Agent request failed with status ${response.status}`,
      response.status,
    );
  }
  if (!response.body) {
    throw new ApiError("network", "Streaming response has no body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseAgentSseFrame(frame);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}

/** Events emitted by ``/agent/graph/stream`` (Day 15 LangGraph). */
export type GraphStreamEvent =
  | { type: "node"; node: string; data: Record<string, unknown> }
  | { type: "interrupt"; threadId: string; payload: Record<string, unknown> }
  | { type: "done"; result: AgentDone }
  | { type: "error"; kind: string; message: string };

export interface StreamGraphOptions {
  signal?: AbortSignal;
  maxSteps?: number;
  onEvent: (event: GraphStreamEvent) => void;
}

function parseGraphSseFrame(frame: string): GraphStreamEvent | null {
  let event = "message";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trim();
    }
  }
  if (!data) {
    return null;
  }
  try {
    const payload = JSON.parse(data) as Record<string, unknown>;
    switch (event) {
      case "node":
        return {
          type: "node",
          node: String(payload.node ?? ""),
          data: (payload.data ?? {}) as Record<string, unknown>,
        };
      case "interrupt":
        return {
          type: "interrupt",
          threadId: String(payload.thread_id ?? ""),
          payload: (payload.payload ?? {}) as Record<string, unknown>,
        };
      case "done":
        return { type: "done", result: payload as unknown as AgentDone };
      case "error":
        return {
          type: "error",
          kind: String(payload.kind ?? "unknown"),
          message: String(payload.message ?? "Stream failed"),
        };
      default:
        return null;
    }
  } catch {
    return null;
  }
}

/** POST a question to ``/agent/graph/stream`` and dispatch SSE events. */
export async function streamGraphAgent(
  question: string,
  options: StreamGraphOptions,
): Promise<void> {
  const { signal, maxSteps, onEvent } = options;
  const token = getToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/agent/graph/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ question, max_steps: maxSteps ?? 6 }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("network", "Network error — is the API running?");
  }
  if (!response.ok) {
    throw new ApiError("http", `Graph request failed with status ${response.status}`, response.status);
  }
  if (!response.body) {
    throw new ApiError("network", "Streaming response has no body");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseGraphSseFrame(frame);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}

/** Resume an interrupted graph run with an approval decision. */
export async function resumeGraphAgent(
  threadId: string,
  decision: "approve" | "reject",
): Promise<AgentDone> {
  const token = getToken();
  const response = await fetch(`${API_BASE_URL}/agent/graph/resume`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ thread_id: threadId, decision }),
  });
  if (!response.ok) {
    throw new ApiError("http", `Resume failed with status ${response.status}`, response.status);
  }
  const data = (await response.json()) as {
    status: string;
    result?: AgentDone;
    interrupt?: Record<string, unknown>;
  };
  if (data.status === "interrupted") {
    throw new ApiError("http", "Run interrupted again — approve or reject again");
  }
  return data.result as AgentDone;
}

/** POST a question to ``/agent/team/stream`` and dispatch SSE events (Day 16). */
export async function streamTeamAgent(
  question: string,
  options: StreamGraphOptions,
): Promise<void> {
  const { signal, maxSteps, onEvent } = options;
  const token = getToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/agent/team/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ question, max_steps: maxSteps ?? 6 }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("network", "Network error — is the API running?");
  }
  if (!response.ok) {
    throw new ApiError("http", `Team request failed with status ${response.status}`, response.status);
  }
  if (!response.body) {
    throw new ApiError("network", "Streaming response has no body");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseGraphSseFrame(frame);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}

export interface ResumeResult {
  status: "done" | "interrupted";
  result?: AgentDone;
  interrupt?: Record<string, unknown>;
}

/** Resume an interrupted team run with an approval decision (Day 16). */
export async function resumeTeamAgent(
  threadId: string,
  decision: "approve" | "reject",
): Promise<ResumeResult> {
  const token = getToken();
  const response = await fetch(`${API_BASE_URL}/agent/team/resume`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ thread_id: threadId, decision }),
  });
  if (!response.ok) {
    throw new ApiError("http", `Resume failed with status ${response.status}`, response.status);
  }
  return (await response.json()) as ResumeResult;
}

/**
 * POST a chat message to ``/chat/stream`` and dispatch SSE events as they
 * arrive. Throws {@link ApiError} for HTTP (4xx/5xx) and network failures;
 * mid-stream failures arrive as ``error`` events instead.
 */
export async function streamChat(message: string, options: StreamChatOptions): Promise<void> {
  const { signal, onEvent } = options;
  const token = getToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/chat/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ message }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("network", "Network error — is the API running?");
  }

  if (!response.ok) {
    throw new ApiError(
      "http",
      `Chat request failed with status ${response.status}`,
      response.status,
    );
  }
  if (!response.body) {
    throw new ApiError("network", "Streaming response has no body");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseSseFrame(frame);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
}
