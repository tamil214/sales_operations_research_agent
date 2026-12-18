import { api, ApiError } from "./client";
import type { AskResponse } from "./schema-types";

/**
 * Ask a grounded question against the ingested corpus.
 * Returns an answer with citations, or an honest no-answer (grounded=false).
 */
export async function askQuestion(question: string): Promise<AskResponse> {
  const { data, error, response } = await api.POST("/ask", {
    body: { question },
  });
  if (error || !data) {
    throw new ApiError(
      "http",
      `Ask request failed with status ${response.status}`,
      response.status,
    );
  }
  return data;
}
