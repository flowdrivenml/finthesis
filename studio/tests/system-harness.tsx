import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import System from "../src/System";
import type { Workspace } from "../src/api";

// Test-only entry point: renders System against a mocked /api/v1 backend
// (see system.browser.mts). Not part of the app bundle.
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 0 } },
});

function Harness() {
  const [, setPath] = useState(location.pathname);
  useEffect(() => {
    const onPop = () => setPath(location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  const workspace: Workspace = {
    page: "configuration",
    project: "",
    navigate(next: string) {
      if (next !== location.pathname) history.pushState(null, "", next);
      setPath(location.pathname);
    },
    select() {},
    projects: [],
    context: {
      environment: "production",
      registry: "87e995c1-ce90-4c9b-9c31-0687316373a0",
      version: "test",
      browser: true,
      instance: "test",
      restarted: false,
    },
  };
  return <System {...workspace} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>
  </StrictMode>,
);
