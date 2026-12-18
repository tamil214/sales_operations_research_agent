import { useCallback, useMemo, useState, type ReactNode } from "react";

import { AuthContext, type AuthContextValue } from "./context";
import { clearToken, getToken, setToken } from "./token";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => getToken());

  const login = useCallback((value: string) => {
    setToken(value);
    setTokenState(value);
  }, []);

  const logout = useCallback(() => {
    clearToken();
    setTokenState(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ token, isAuthenticated: token !== null, login, logout }),
    [token, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
