import { render } from "@testing-library/react";
import { axe } from "vitest-axe";
import { describe, expect, test } from "vitest";

import { StreamingChatPanel } from "../components/StreamingChatPanel";
import { LoginPage } from "../pages/LoginPage";
import { AuthProvider } from "../auth/AuthContext";
import { MemoryRouter } from "react-router-dom";

describe("accessibility", () => {
  test("StreamingChatPanel has no axe violations", async () => {
    const { container } = render(<StreamingChatPanel title="Sales Ops Research" />);
    const results = await axe(container);
    expect(results.violations).toEqual([]);
  });

  test("LoginPage has no axe violations", async () => {
    const { container } = render(
      <MemoryRouter>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>,
    );
    const results = await axe(container);
    expect(results.violations).toEqual([]);
  });
});
