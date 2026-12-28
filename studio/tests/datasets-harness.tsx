import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Datasets from "../src/Datasets";
import type { Workspace } from "../src/api";

// Test-only entry point: renders the real Datasets inventory against a
// mocked /api/v1 backend (see datasets.browser.mts). Not part of the app
// bundle; built separately by the harness Vite config.
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, staleTime: 0 } },
});

function Harness() {
  const [, setPath] = useState(location.pathname);
  const workspace: Workspace = {
    page: "datasets",
    project: "",
    navigate(next: string) {
      if (next !== location.pathname) history.pushState(null, "", next);
      setPath(location.pathname);
    },
    select() {},
    projects: [],
    context: {
      environment: "testing",
      registry: "Testing",
      version: "test",
      browser: true,
      instance: "test",
      restarted: false,
    },
  };
  return <Datasets {...workspace} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>
  </StrictMode>,
);
