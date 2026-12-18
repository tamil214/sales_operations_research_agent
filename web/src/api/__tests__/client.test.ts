import { describe, expect, test } from "vitest";

import { ApiError, toApiError } from "../client";

describe("ApiError", () => {
  test("classifies 4xx as client error", () => {
    const err = new ApiError("http", "bad request", 422);
    expect(err.isClientError).toBe(true);
    expect(err.isServerError).toBe(false);
  });

  test("classifies 5xx as server error", () => {
    const err = new ApiError("http", "boom", 503);
    expect(err.isServerError).toBe(true);
    expect(err.isClientError).toBe(false);
  });

  test("network errors have no status", () => {
    const err = new ApiError("network", "offline");
    expect(err.status).toBeNull();
    expect(err.isClientError).toBe(false);
    expect(err.isServerError).toBe(false);
  });
});

describe("toApiError", () => {
  test("passes through ApiError instances", () => {
    const original = new ApiError("http", "x", 500);
    expect(toApiError(original)).toBe(original);
  });

  test("maps TypeError to a network error", () => {
    const err = toApiError(new TypeError("fetch failed"));
    expect(err.kind).toBe("network");
    expect(err.message).toContain("Network error");
  });

  test("maps a status code to an http error", () => {
    const err = toApiError(new Error("oops"), 404);
    expect(err.kind).toBe("http");
    expect(err.status).toBe(404);
    expect(err.isClientError).toBe(true);
  });

  test("falls back for unknown values", () => {
    expect(toApiError("weird").kind).toBe("http");
  });
});
