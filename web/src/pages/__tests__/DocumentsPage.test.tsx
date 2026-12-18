import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { DocumentsPage } from "../DocumentsPage";

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DocumentsPage />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DocumentsPage", () => {
  test("lists documents from the API", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify([{ id: "DOC-1", title: "VPN Guide", source_uri: "file:///x" }]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );
    renderPage();

    expect(await screen.findByText("VPN Guide")).toBeInTheDocument();
    expect(screen.getByText("(DOC-1)")).toBeInTheDocument();
  });

  test("shows the empty state when there are no documents", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("[]", { status: 200 })),
    );
    renderPage();

    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
  });

  test("shows an error state when the API fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("boom", { status: 500 })),
    );
    renderPage();

    // useDocuments retries twice — the error state appears after backoff.
    expect(await screen.findByText("Could not load documents", {}, { timeout: 8000 })).toBeInTheDocument();
  });
});
