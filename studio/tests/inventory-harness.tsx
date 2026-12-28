import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Inventory from "../src/Inventory";
import { Workflows } from "../src/WorkflowEditor";
import type { Workspace } from "../src/api";

// Test-only entry point: renders Inventory and Workflows against a mocked
// /api/v1 backend (see inventory.browser.mts). Not part of the app bundle.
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
    page:
      location.pathname.split("/")[1] === "catalogue" ? "catalogue" : "markets",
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
  const route = location.pathname.split("/")[1];
  return route === "workflows" ? (
    <Workflows {...workspace} />
  ) : (
    <Inventory {...workspace} />
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>
  </StrictMode>,
);
