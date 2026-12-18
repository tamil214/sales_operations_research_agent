import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/context";
import { Button } from "../components/Button";
import { Card } from "../components/Card";

/** Demo sign-in: any non-empty token is accepted (real auth comes later). */
export function LoginPage() {
  const { login, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);

  const from = (location.state as { from?: string } | null)?.from ?? "/";

  if (isAuthenticated) {
    return <Navigate to={from} replace />;
  }

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = token.trim();
    if (!value) {
      setError("Token cannot be empty.");
      return;
    }
    login(value);
    navigate(from, { replace: true });
  };

  return (
    <div className="min-h-screen bg-surface-muted flex items-center justify-center p-6">
      <Card title="Sign in to Sales Ops Research" className="w-full max-w-sm">
        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label htmlFor="token" className="block text-sm font-medium text-text mb-1">
              Bearer token
            </label>
            <input
              id="token"
              type="password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Paste your API token"
              autoComplete="off"
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
            <p className="mt-1 text-xs text-gray-500">
              Demo auth — any non-empty token works. It is sent as{" "}
              <code>Authorization: Bearer</code> on API calls.
            </p>
          </div>
          {error ? (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          ) : null}
          <Button type="submit" className="w-full">
            Sign in
          </Button>
        </form>
      </Card>
    </div>
  );
}

