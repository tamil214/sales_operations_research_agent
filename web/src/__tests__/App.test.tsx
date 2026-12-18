import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test } from "vitest";

import App from "../App";
import { TOKEN_KEY } from "../auth/token";

afterEach(() => {
  localStorage.clear();
});

describe("App routing + auth guard", () => {
  test("redirects unauthenticated users to /login", async () => {
    render(<App />);
    expect(await screen.findByLabelText(/bearer token/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
  });

  test("signing in reveals the home page", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.type(await screen.findByLabelText(/bearer token/i), "demo-token");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByText("Component showcase")).toBeInTheDocument();
    expect(localStorage.getItem(TOKEN_KEY)).toBe("demo-token");
  });

  test("protected /chat route renders the streaming panel when authenticated", async () => {
    localStorage.setItem(TOKEN_KEY, "demo-token");
    window.history.pushState({}, "", "/chat");
    render(<App />);

    expect(await screen.findByLabelText("Chat message")).toBeInTheDocument();
    expect(screen.getAllByText("Sales Ops Research").length).toBeGreaterThan(0);
  });

  test("unknown route shows the not-found page when authenticated", async () => {
    localStorage.setItem(TOKEN_KEY, "demo-token");
    window.history.pushState({}, "", "/nope");
    render(<App />);

    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });

  test("sign out returns to the login page", async () => {
    const user = userEvent.setup();
    localStorage.setItem(TOKEN_KEY, "demo-token");
    render(<App />);

    await user.click(await screen.findByRole("button", { name: /sign out/i }));
    await waitFor(() => {
      expect(screen.getByLabelText(/bearer token/i)).toBeInTheDocument();
    });
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
  });
});
