import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../auth/context";

/**
 * Route guard: redirects unauthenticated users to /login, preserving the
 * intended destination so login can send them back.
 */
export function RequireAuth() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <Outlet />;
}
