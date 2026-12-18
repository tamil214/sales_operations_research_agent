import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "./client";
import type { DocumentSummary } from "./schema-types";

/**
 * Fetch the document list with TanStack Query caching: stale after 30s,
 * two retries with exponential backoff, typed ApiError on failure.
 */
export function useDocuments() {
  return useQuery<DocumentSummary[], ApiError>({
    queryKey: ["documents"],
    staleTime: 30_000,
    retry: 2,
    queryFn: async () => {
      const { data, error, response } = await api.GET("/documents");
      if (error || !data) {
        throw new ApiError(
          "http",
          `Documents request failed with status ${response.status}`,
          response.status,
        );
      }
      return data;
    },
  });
}
