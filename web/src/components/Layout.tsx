import { NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../auth/context";
import { Badge } from "./Badge";
import { Button } from "./Button";

/** Authenticated app shell: header nav + sidebar + routed content. */
export function Layout() {
  const { logout } = useAuth();

  return (
    <div className="min-h-screen bg-surface-muted flex flex-col">
      <header className="bg-surface border-b border-gray-200 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <h1 className="text-xl font-bold text-primary">Sales Ops Research</h1>
          <Badge variant="info">CB-03</Badge>
        </div>
        <nav className="flex items-center gap-4 text-sm" aria-label="Main">
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              isActive ? "text-primary font-medium" : "text-text hover:text-primary"
            }
          >
            Home
          </NavLink>
          <NavLink
            to="/chat"
            className={({ isActive }) =>
              isActive ? "text-primary font-medium" : "text-text hover:text-primary"
            }
          >
            Chat
          </NavLink>
          <NavLink
            to="/agent"
            className={({ isActive }) =>
              isActive ? "text-primary font-medium" : "text-text hover:text-primary"
            }
          >
            Agent
          </NavLink>
          <NavLink
            to="/documents"
            className={({ isActive }) =>
              isActive ? "text-primary font-medium" : "text-text hover:text-primary"
            }
          >
            Documents
          </NavLink>
          <Button variant="ghost" onClick={logout}>
            Sign out
          </Button>
        </nav>
      </header>

      <div className="flex flex-1">
        <aside className="w-64 bg-surface border-r border-gray-200 p-4 hidden md:block">
          <p className="text-sm font-semibold text-text mb-2">Filters</p>
          <ul className="text-sm text-gray-500 space-y-1">
            <li>• Target accounts</li>
            <li>• High intent</li>
            <li>• Briefing ready</li>
          </ul>
        </aside>

        <main className="flex-1 p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
