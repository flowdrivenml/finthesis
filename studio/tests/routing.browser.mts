import assert from "node:assert/strict";
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { extname, join, resolve } from "node:path";
import { test, type TestContext } from "node:test";
import { chromium, type Page } from "playwright";

// Full-app routing & secondary-route regression tests against the built
// Studio bundle (../forge/studio/assets). Asserts positive page content,
// sidebar highlighting, document titles, and absence of "Workspace
// unavailable" across every valid route, plus explicit unavailable state
// for unknown routes.

const DIST = resolve(
  process.env.FINTHESIS_TEST_ASSETS || "../forge/studio/assets",
);
const PROJECT_ID = "11111111-1111-4111-8111-111111111111";

const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".json": "application/json",
  ".txt": "text/plain; charset=utf-8",
};

const PROJECTS = [
  {
    id: PROJECT_ID,
    name: "alpha",
    description: "Sample research project",
    environment: "standard",
    notebooks: ["notebooks/sample.py"],
    files: ["notebooks/sample.py"],
    modified: { "sample.py": 1793059200 },
    kind: "research",
    covers: {},
    overrides: {},
    templates: [],
  },
];

const GALLERY_ITEMS = [
  {
    name: "blank",
    reference: "builtin:blank",
    scope: "builtin",
    editor: "marimo",
    description: "Empty marimo notebook.",
    tags: "",
    preferred_environment: "standard",
    fingerprint: "fp-blank",
    dependencies: [],
    parameters: {},
  },
  {
    name: "exploration",
    reference: "builtin:exploration",
    scope: "builtin",
    editor: "marimo",
    description: "Explore a dataset with Polars.",
    tags: "polars",
    preferred_environment: "standard",
    fingerprint: "fp-explore",
    dependencies: ["polars"],
    parameters: {},
  },
  {
    name: "optimize",
    reference: "builtin:optimize",
    scope: "builtin",
    editor: "marimo",
    description: "Optimize parameters and track runs.",
    tags: "optuna,mlflow",
    preferred_environment: "standard",
    fingerprint: "fp-optimize",
    dependencies: ["optuna", "mlflow"],
    parameters: {},
  },
  {
    name: "dataset-inspection",
    reference: "builtin:dataset-inspection",
    scope: "builtin",
    editor: "marimo",
    description: "Inspect schema and coverage.",
    tags: "quality",
    preferred_environment: "standard",
    fingerprint: "fp-inspect",
    dependencies: ["polars"],
    parameters: {},
  },
];

function startSpaServer(): Promise<{ server: Server; url: string }> {
  const indexHtml = join(DIST, "index.html");
  const server = createServer((req, res) => {
    const pathname = decodeURIComponent(
      new URL(req.url ?? "/", "http://127.0.0.1").pathname,
    );
    const candidate = join(DIST, pathname);
    if (
      pathname !== "/" &&
      !pathname.includes("..") &&
      existsSync(candidate) &&
      statSync(candidate).isFile()
    ) {
      res.writeHead(200, {
        "content-type": MIME[extname(candidate)] ?? "application/octet-stream",
      });
      createReadStream(candidate).pipe(res);
      return;
    }
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
    createReadStream(indexHtml).pipe(res);
  });
  return new Promise((resolvePromise) =>
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as { port: number };
      resolvePromise({ server, url: `http://127.0.0.1:${port}` });
    }),
  );
}

async function mockApi(page: Page) {
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = route.request().method();
    const json = (body: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (path === "/context") {
      return json({
        environment: "production",
        registry: "sqlite",
        registry_path: null,
        project_root: "/tmp/mock",
        data_root: "/tmp/mock/data",
      });
    }
    if (path === "/projects") return json(PROJECTS);
    if (path.startsWith("/environments/")) {
      return json({
        id: "standard",
        name: "Standard",
        state: "ready",
        packages: [],
        projects: [],
        notebooks: [],
        warnings: [],
        kind: "managed",
      });
    }
    if (path === "/environments") {
      return json([
        {
          id: "standard",
          name: "Standard",
          state: "ready",
          packages: [],
          projects: [],
          notebooks: [],
          warnings: [],
          kind: "managed",
        },
      ]);
    }
    if (path === "/templates" && method === "GET")
      return json(
        GALLERY_ITEMS.map((item, order) => ({
          ...item,
          title:
            {
              blank: "Blank notebook",
              exploration: "Explore dataset",
              optimize: "Optimize and track",
            }[item.name] ?? "Dataset inspection",
          category: "getting-started",
          cells: 1,
          order,
          packages: item.dependencies,
          modified: null,
        })),
      );
    if (path === "/templates/compatibility")
      return json({
        environment: "standard",
        name: "Standard",
        python: "3.13",
        packages: 0,
        dependencies: [],
      });
    if (path === "/template-preferences")
      return json({ favorites: [], recent: [] });
    if (path === `/projects/${PROJECT_ID}/templates` && method === "GET") {
      return json(
        GALLERY_ITEMS.map((item) => ({
          name: item.name,
          reference: item.reference,
          scope: item.scope,
          editor: item.editor,
          fingerprint: item.fingerprint,
          parameters: item.parameters,
          dependencies: item.dependencies,
          description: item.description,
        })),
      );
    }
    if (path === `/projects/${PROJECT_ID}/notebook`)
      return json({
        version: "0".repeat(64),
        project_bound: false,
        inputs: [],
      });
    if (path === "/editor/sessions") return json([]);
    if (path === "/research/starters") return json([]);
    if (path === "/research/bundles") return json([]);
    if (path === "/templates/drafts") return json([]);
    if (path === "/tracking/studies") return json([]);
    if (path === "/tracking/diagnostics") {
      return json({
        environment: "production",
        paths: {
          root: "/tmp/mock/data/tracking/production",
          mlflow_db: "/tmp/mock/data/tracking/production/mlflow.db",
          mlflow_uri: "sqlite:////tmp/mock/data/tracking/production/mlflow.db",
          artifact_root: "file:///tmp/mock/data/tracking/production/artifacts",
          artifact_dir: "/tmp/mock/data/tracking/production/artifacts",
        },
        entries: [],
      });
    }
    if (path.endsWith("/marimo/sessions")) return json([]);
    if (path === "/inventory/status" || path === "/markets/status") {
      return json({ active: false, stage: null, scopes: [], progress: null });
    }
    if (path.endsWith("/status")) {
      return json({ state: "stopped", url: null, message: "" });
    }
    if (path === "/studies" || path === "/results" || path === "/snapshots") {
      return json({ rows: [], next_cursor: null, warnings: [] });
    }
    if (path.startsWith("/projects/" + PROJECT_ID + "/")) {
      return json({ rows: [], next_cursor: null, warnings: [] });
    }
    if (path === "/editor/sessions") return json([]);
    if (path === "/datasets/summary") {
      return json({
        registered: "0",
        with_history: "0",
        exchanges: "0",
        storage: {},
      });
    }
    if (path === "/datasets") {
      return json({
        rows: [],
        total: "0",
        next: null,
        summary: { datasets: "0", files: "0", bytes: "0" },
        facets: {
          exchange: [],
          symbol: [],
          instrument_type: [],
          market_category: [],
          data_type: [],
          stage: [],
          state: [],
        },
        stages: {},
      });
    }
    if (path === "/inventory/rankings/snapshots") return json([]);
    if (path === "/inventory/status" || path === "/markets/status") {
      return json({ active: false, stage: null, scopes: [], progress: null });
    }
    if (path.startsWith("/inventory/")) {
      return json({ rows: [], total: "0", next: null });
    }
    if (path === "/operations" || path === "/runs") {
      return json({
        rows: [],
        runs: [],
        operations: [],
        next: null,
        next_cursor: null,
      });
    }
    if (path === "/workflows") return json([]);
    if (path === "/admin/database") {
      return json({
        registry: "sqlite",
        applied: [1, 2],
        pending: [],
        missing: [],
        testing: false,
      });
    }
    if (path === "/diagnostics") return json({});
    if (path === "/storage" || path === "/storage/search") {
      return json({
        rows: [],
        items: [],
        total: "0",
        total_bytes: 0,
        bytes: "0",
        more: false,
      });
    }
    if (path === "/configuration") return json([]);
    return json({});
  });
}

async function assertAvailable(page: Page, label: string) {
  const h1 = page.locator("main h1").first();
  await h1.waitFor({ timeout: 5000 }).catch((err) => {
    throw new Error(`${label} never rendered main h1: ${err.message}`);
  });
  const heading = (await h1.textContent()) ?? "";
  assert.notEqual(
    heading.trim(),
    "Workspace unavailable",
    `${label} unexpectedly rendered "Workspace unavailable"`,
  );
  const body = (await page.locator("main").innerText()) ?? "";
  assert.ok(
    !body.includes("Workspace unavailable"),
    `${label} body unexpectedly contained "Workspace unavailable"`,
  );
}

test("routing decouples valid pages from sidebar visibility and renders positive content", async (t: TestContext) => {
  assert.ok(
    existsSync(join(DIST, "index.html")),
    "Build Studio assets first so ../forge/studio/assets exists.",
  );
  const { server, url } = await startSpaServer();
  const browser = await chromium.launch();
  t.after(async () => {
    await browser.close();
    await new Promise<void>((done) => server.close(() => done()));
  });

  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  const errors: string[] = [];
  page.on("pageerror", (e) => {
    console.error("PAGEERROR:", e.message);
    errors.push("PAGEERROR: " + e.message);
  });
  await mockApi(page);

  // 1. Removed sidebar entries stay removed
  await page.goto(url + "/", { waitUntil: "networkidle" });
  const navLabels = await page
    .locator('nav[aria-label="Workspace"] a')
    .allTextContents();
  assert.deepEqual(
    navLabels.slice(0, 5),
    ["Home", "Notebooks", "Templates", "Projects", "Environments"],
    "Research pages keep their order",
  );
  assert.ok(!navLabels.includes("Studies"), "Studies must not be in sidebar");
  assert.ok(!navLabels.includes("Results"), "Results must not be in sidebar");

  // 2. Home → Browse templates opens actual Templates gallery
  await page.getByRole("button", { name: /Browse templates/i }).click();
  await page.getByRole("heading", { name: "Templates", exact: true }).waitFor();
  await assertAvailable(page, "Home → Browse templates");
  assert.equal(await page.title(), "Templates · FinThesis Studio");
  assert.equal(
    await page
      .locator('nav[aria-label="Workspace"] a[aria-current="page"]')
      .textContent(),
    "Templates",
  );

  // 3. Notebooks → Templates opens actual Templates gallery
  await page
    .locator('nav[aria-label="Workspace"] a', { hasText: "Notebooks" })
    .click();
  await page.getByRole("heading", { name: "Notebooks", exact: true }).waitFor();
  await page
    .locator('nav[aria-label="Workspace"] a', { hasText: "Templates" })
    .click();
  await page.getByRole("heading", { name: "Templates", exact: true }).waitFor();
  await assertAvailable(page, "Notebooks → Templates");

  // 4. Direct /templates navigation + refresh works
  await page.goto(url + "/templates", { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Templates", exact: true }).waitFor();
  await assertAvailable(page, "Direct /templates");
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Templates", exact: true }).waitFor();
  await assertAvailable(page, "Reload /templates");

  // 5. Built-in templates appear; their previews are covered by templates.browser
  for (const title of [
    "Blank notebook",
    "Explore dataset",
    "Optimize and track",
  ])
    await page.getByRole("button", { name: title, exact: true }).waitFor();
  assert.equal(await page.getByRole("dialog").count(), 0);

  // 6. Use template asks for the notebook's details
  await page
    .locator(".tpl-card", { hasText: "Explore dataset" })
    .getByRole("button", { name: "Use template", exact: true })
    .click();
  await page.getByRole("dialog").getByLabel("Notebook name").waitFor();
  await assertAvailable(page, "Use template");

  // 7. Save as template opens the editor
  await page.goto(url + "/templates?source=notebooks%2Fsample.py", {
    waitUntil: "networkidle",
  });
  await page.getByRole("heading", { name: /Save/i }).waitFor();
  await assertAvailable(page, "Save as template");

  // 8. Project-level Studies & Results render real views and highlight Projects
  for (const [route, expectedTitle] of [
    ["/studies", "Studies · FinThesis Studio"],
    ["/results", "Results · FinThesis Studio"],
  ] as const) {
    await page.goto(url + route, { waitUntil: "networkidle" });
    await page.waitForTimeout(250);
    await assertAvailable(page, route);
    assert.equal(await page.title(), expectedTitle);
    assert.equal(
      await page
        .locator('nav[aria-label="Workspace"] a[aria-current="page"]')
        .textContent(),
      "Projects",
    );
  }

  // 9. Legacy /tracking opens MLflow launcher cleanly
  await page.goto(url + "/tracking", { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "MLflow", exact: true }).waitFor();
  await assertAvailable(page, "/tracking");
  assert.equal(await page.title(), "Tracking · FinThesis Studio");
  // An unpinned tool still opens by URL, with nothing marked in the sidebar.
  assert.equal(
    await page
      .locator('nav[aria-label="Workspace"] a[aria-current="page"]')
      .count(),
    0,
  );

  // 10. Home, /overview, and legacy /catalogue compatibility
  await page.goto(url + "/overview", { waitUntil: "networkidle" });
  await assertAvailable(page, "/overview");
  assert.equal(await page.title(), "Home · FinThesis Studio");

  await page.goto(url + "/catalogue", { waitUntil: "networkidle" });
  await page.waitForURL(/\/markets$/);
  await assertAvailable(page, "/catalogue → /markets");
  assert.equal(await page.title(), "Markets · FinThesis Studio");

  // 11. Every registered route loads without "Workspace unavailable"
  const registeredRoutes: Array<[string, string]> = [
    ["/", "Home · FinThesis Studio"],
    ["/datasets", "Datasets · FinThesis Studio"],
    ["/markets", "Markets · FinThesis Studio"],
    ["/projects", "Projects · FinThesis Studio"],
    ["/notebooks", "Notebooks · FinThesis Studio"],
    ["/templates", "Templates · FinThesis Studio"],
    ["/environments", "Environments · FinThesis Studio"],
    ["/runs", "Run history · FinThesis Studio"],
    ["/workflows", "Workflows · FinThesis Studio"],
    ["/studies", "Studies · FinThesis Studio"],
    ["/results", "Results · FinThesis Studio"],
    ["/tracking", "Tracking · FinThesis Studio"],
    ["/mlflow", "MLflow · FinThesis Studio"],
    ["/optuna", "Optuna · FinThesis Studio"],
    ["/storage", "Storage · FinThesis Studio"],
    ["/configuration", "Configuration · FinThesis Studio"],
    ["/diagnostics", "Diagnostics · FinThesis Studio"],
  ];
  for (const [route, expectedTitle] of registeredRoutes) {
    await page.goto(url + route, { waitUntil: "networkidle" });
    await page.waitForTimeout(150);
    await assertAvailable(page, route);
    assert.equal(
      await page.title(),
      expectedTitle,
      `Unexpected title for ${route}`,
    );
  }

  // 12. Unknown routes explicitly render "Workspace unavailable" (no Inventory fallback)
  for (const unknown of ["/does-not-exist", "/unknown/deep/path"]) {
    await page.goto(url + unknown, { waitUntil: "networkidle" });
    const h1 = await page.locator("main h1").first().textContent();
    assert.equal(
      h1?.trim(),
      "Workspace unavailable",
      `${unknown} must render Workspace unavailable`,
    );
    assert.equal(await page.title(), "Workspace · FinThesis Studio");
  }

  assert.deepEqual(errors, [], "Unexpected page errors");
});
