import createClient from "openapi-fetch";

import { getToken } from "../auth/token";
import type { paths } from "./schema";

/** Base URL of the FastAPI service — override with VITE_SALES_API_URL. */
export const API_BASE_URL: string =
  import.meta.env.VITE_SALES_API_URL ?? "http://localhost:8000";

/**
 * fetch wrapper that attaches the bearer token (when present) to every API
 * call. openapi-fetch accepts a custom `fetch` implementation.
 */
const authedFetch: typeof fetch = (input, init) => {
  const token = getToken();
  const headers = new Headers(init?.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  return fetch(input, { ...init, headers });
};

/** Typed client generated from the backend's OpenAPI schema. */
export const api = createClient<paths>({ baseUrl: API_BASE_URL, fetch: authedFetch });

export type ApiErrorKind = "http" | "network";

/** Typed API failure: distinguishes HTTP errors from network failures. */
export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | null;

  constructor(kind: ApiErrorKind, message: string, status: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }

  /** True for client errors (4xx) — the request was understood but rejected. */
  get isClientError(): boolean {
    return this.status !== null && this.status >= 400 && this.status < 500;
  }

  /** True for server errors (5xx) — the service failed. */
  get isServerError(): boolean {
    return this.status !== null && this.status >= 500;
  }
}

/**
 * Normalize anything thrown by the typed client or fetch into an ApiError.
 * openapi-fetch surfaces HTTP errors via `{ error, response }`; network
 * failures surface as thrown TypeErrors.
 */
export function toApiError(error: unknown, status: number | null = null): ApiError {
  if (error instanceof ApiError) {
    return error;
  }
  if (status !== null) {
    return new ApiError("http", `Request failed with status ${status}`, status);
  }
  if (error instanceof TypeError) {
    return new ApiError("network", "Network error — is the API running?");
  }
  if (error instanceof Error) {
    return new ApiError("http", error.message);
  }
  return new ApiError("http", "Unknown API error");
}
