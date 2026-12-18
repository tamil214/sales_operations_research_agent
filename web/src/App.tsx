import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { AuthProvider } from "./auth/AuthContext";
import { RequireAuth } from "./components/RequireAuth";
import { Layout } from "./components/Layout";
import { Skeleton } from "./components/Skeleton";
import { DocumentsPage } from "./pages/DocumentsPage";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";

// The chat and agent routes are lazy-loaded to keep them out of the main bundle.
const LazyChatPage = lazy(() =>
  import("./pages/ChatPage").then((m) => ({ default: m.ChatPage })),
);
const LazyAgentPage = lazy(() =>
  import("./pages/AgentPage").then((m) => ({ default: m.AgentPage })),
);

function ChatRoute() {
  return (
    <Suspense fallback={<Skeleton className="h-64 w-full" />}>
      <LazyChatPage />
    </Suspense>
  );
}

function AgentRoute() {
  return (
    <Suspense fallback={<Skeleton className="h-64 w-full" />}>
      <LazyAgentPage />
    </Suspense>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<RequireAuth />}>
            <Route element={<Layout />}>
              <Route index element={<HomePage />} />
              <Route path="chat" element={<ChatRoute />} />
              <Route path="agent" element={<AgentRoute />} />
              <Route path="documents" element={<DocumentsPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
