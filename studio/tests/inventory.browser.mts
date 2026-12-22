import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createReadStream, existsSync, readdirSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { test, type TestContext } from "node:test";
import { chromium, type Browser, type Page } from "playwright";

// Behavioral tests for Catalogue/Markets instrument actions. Renders the
// real components in Chromium against a mocked API and asserts observable
// behavior only: tabs, menus, navigation and prepopulated drafts.

const template = (version: number) => `version = ${version}
[[requests]]
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"
data_type = "trades"
[requests.scope]
identifier = "BTCUSDT"
`;

function marketRows() {
  const symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"];
  return Array.from({ length: 30 }, (_, i) => ({
    symbol: symbols[i % symbols.length],
    exchange: i % 3 === 0 ? "binance" : "bybit",
    market_category: i % 2 ? "linear" : "spot",
    instrument_type: i % 2 ? "perpetual" : "spot",
    last_price: "1.0",
    turnover_24h: "100",
    turnover_denomination: "USD",
    fetched_at: "2026-01-01",
  }));
}

function catalogueRows() {
  return [
    {
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "linear",
      instrument_type: "perpetual",
      base_asset: "BTC",
      quote_asset: "USDT",
      status: "active",
    },
    {
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "spot",
      instrument_type: "spot",
      base_asset: "BTC",
      quote_asset: "USDT",
      status: "active",
    },
    {
      symbol: "ETHUSDT",
      exchange: "okx",
      market_category: "linear",
      instrument_type: "perpetual",
      base_asset: "ETH",
      quote_asset: "USDT",
      status: "active",
    },
  ];
}

async function buildHarness() {
  const out = await mkdtemp(join(tmpdir(), "inventory-harness-"));
  await new Promise<void>((resolvePromise, reject) => {
    const child = spawn(
      "npx",
      ["vite", "build", "--config", "tests/inventory-harness.config.ts"],
      { env: { ...process.env, HARNESS_OUT: out }, stdio: "inherit" },
    );
    child.on("exit", (code) =>
      code === 0
        ? resolvePromise()
        : reject(new Error(`harness build failed: ${code}`)),
    );
  });
  return out;
}

function serve(dist: string): Promise<{ server: Server; url: string }> {
  const types: Record<string, string> = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".json": "application/json",
  };
  const html = readdirSync(dist, { recursive: true }).find((p) =>
    String(p).endsWith("inventory-harness.html"),
  )!;
  const htmlPath = join(dist, String(html));
  const server = createServer((req, res) => {
    const path = decodeURIComponent(new URL(req.url!, "http://x").pathname);
    const file = join(dist, path);
    if (existsSync(file) && !path.includes("..")) {
      res.writeHead(200, {
        "content-type": types[extname(file)] ?? "text/plain",
      });
      createReadStream(file).pipe(res);
    } else {
      res.writeHead(200, { "content-type": "text/html" });
      createReadStream(htmlPath).pipe(res);
    }
  });
  return new Promise((resolvePromise) =>
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as { port: number };
      resolvePromise({ server, url: `http://127.0.0.1:${port}` });
    }),
  );
}

let browser: Browser;
let url: string;
let dist: string;
let server: Server;

test.before(async () => {
  dist = await buildHarness();
  ({ server, url } = await serve(dist));
  browser = await chromium.launch();
});

test.after(async () => {
  await browser.close();
  server.close();
  await rm(dist, { recursive: true, force: true });
});

async function setup(t: TestContext, path: string) {
  const context = await browser.newContext();
  t.after(() => context.close());
  const page = await context.newPage();
  const requests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const reqUrl = new URL(route.request().url());
    requests.push(reqUrl.pathname + reqUrl.search);
    const params = new URLSearchParams(reqUrl.search);
    const offset = Number(params.get("offset") ?? 0);
    const pageOf = (rows: unknown[]) => ({
      rows: rows.slice(offset, offset + 25),
      more: offset + 25 < rows.length,
    });
    if (reqUrl.pathname === "/api/v1/inventory/status") {
      await route.fulfill({
        json: { active: false, stage: null, scopes: [], progress: null },
      });
    } else if (reqUrl.pathname === "/api/v1/inventory/markets") {
      const q = (params.get("search") ?? "").toLowerCase();
      await route.fulfill({
        json: pageOf(
          marketRows().filter(
            (r) =>
              !q ||
              r.symbol.toLowerCase().includes(q) ||
              r.exchange.includes(q),
          ),
        ),
      });
    } else if (reqUrl.pathname === "/api/v1/inventory/catalogue") {
      if (params.get("entity") === "exchange") {
        await route.fulfill({
          json: pageOf([
            { code: "binance", name: "Binance", id: "1" },
            { code: "bybit", name: "Bybit", id: "2" },
          ]),
        });
      } else {
        const q = (params.get("search") ?? "").toLowerCase();
        await route.fulfill({
          json: pageOf(
            catalogueRows().filter(
              (r) => !q || r.symbol.toLowerCase().includes(q),
            ),
          ),
        });
      }
    } else if (reqUrl.pathname === "/api/v1/inventory/evidence") {
      await route.fulfill({
        json: pageOf([
          {
            symbol: "BTCUSDT",
            exchange: "binance",
            market_category: "linear",
            tick_size: "0.01",
            qty_step: "0.001",
            fetched_at: "2026-01-01",
          },
        ]),
      });
    } else if (reqUrl.pathname === "/api/v1/inventory/rankings") {
      await route.fulfill({ json: { rows: [], more: false } });
    } else if (reqUrl.pathname === "/api/v1/workflows") {
      await route.fulfill({
        json: [
          {
            family: "acquisition",
            actions: ["plan"],
            recipes: [],
            template: template(1),
          },
          {
            family: "pipeline",
            actions: ["run"],
            recipes: [],
            template: template(2),
          },
        ],
      });
    } else if (reqUrl.pathname === "/api/v1/workflows/form") {
      const body = route.request().postDataJSON() as {
        text: string;
        changes: Record<string, string>;
      };
      let text = body.text;
      for (const [key, value] of Object.entries(body.changes)) {
        const field = key.split(".").pop()!;
        text = text.replace(
          new RegExp(`^${field} = ".*"$`, "m"),
          `${field} = "${value}"`,
        );
      }
      await route.fulfill({
        json: {
          text,
          fields: [],
          requests: [],
          archives: [],
          files: [],
          conversion: false,
          sourcePublication: null,
          registeredGroups: [],
          pinned: false,
          derivedSource: null,
          approved: [],
        },
      });
    } else {
      await route.fulfill({ json: {} });
    }
  });
  await page.goto(url + path);
  await page.locator("table tbody tr").first().waitFor();
  return { page, requests };
}

const firstSymbol = (page: Page) =>
  page
    .locator("table tbody tr")
    .first()
    .locator("td")
    .first()
    .locator("button");

test("catalogue has no Evidence tab and remaining tabs work", async (t) => {
  const { page } = await setup(t, "/catalogue");
  assert.equal(await page.getByRole("button", { name: "Evidence" }).count(), 0);
  for (const tab of ["Instruments", "Exchanges", "Specifications"]) {
    await page.getByRole("button", { name: tab, exact: true }).click();
    await page.locator("table tbody tr").first().waitFor();
  }
  await page.getByRole("button", { name: "Instruments", exact: true }).click();
  await page.locator("table tbody tr").first().waitFor();
});

test("clicking an instrument opens an action menu without a detail panel", async (t) => {
  const { page } = await setup(t, "/markets");
  await firstSymbol(page).click();
  const menu = page.getByRole("menu");
  await menu.waitFor();
  assert.match(await menu.innerText(), /BTCUSDT/);
  assert.equal(
    await page
      .getByRole("menuitem", { name: "Add to acquisition recipe" })
      .count(),
    1,
  );
  assert.equal(
    await page.getByRole("menuitem", { name: "Add to pipeline" }).count(),
    1,
  );
  assert.equal(await page.locator("article.panel").count(), 0);
  assert.equal(await page.locator("h3").count(), 0);
});

test("Escape and clicking outside close the menu", async (t) => {
  const { page } = await setup(t, "/markets");
  await firstSymbol(page).click();
  await page.getByRole("menu").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("menu").count(), 0);
  await firstSymbol(page).click();
  await page.getByRole("menu").waitFor();
  await page.getByRole("heading", { name: "Markets" }).click();
  await page.waitForFunction(() => !document.querySelector('[role="menu"]'));
});

test("acquisition action prepopulates the full instrument identity", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /exchange = "binance"/);
  assert.match(text, /market_category = "linear"/);
  assert.match(text, /instrument_type = "perpetual"/);
  assert.match(text, /identifier = "BTCUSDT"/);
  assert.match(text, /data_type = "trades"/);
});

test("pipeline action prepopulates the same identity without executing", async (t) => {
  const { page, requests } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page.getByRole("menuitem", { name: "Add to pipeline" }).click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /version = 2/);
  assert.match(text, /exchange = "binance"/);
  assert.match(text, /identifier = "BTCUSDT"/);
  assert.ok(
    !requests.some((r) => r.includes("/run") || r.includes("/execute")),
    "no operation should be executed",
  );
});

test("acquisition then pipeline for the same instrument keep separate drafts", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  assert.match(await editor.inputValue(), /version = 1/);
  // Return to Catalogue via SPA navigation (query cache preserved) and
  // open the same instrument as a pipeline.
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await firstSymbol(page).click();
  await page.getByRole("menuitem", { name: "Add to pipeline" }).click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /version = 2/);
  assert.match(text, /exchange = "binance"/);
  assert.match(text, /identifier = "BTCUSDT"/);
});

test("pipeline then acquisition for the same instrument keep separate drafts", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page.getByRole("menuitem", { name: "Add to pipeline" }).click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  assert.match(await editor.inputValue(), /version = 2/);
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
  await editor.waitFor();
  assert.match(await editor.inputValue(), /version = 1/);
});

test("identical symbols on different exchanges stay distinct", async (t) => {
  const { page } = await setup(t, "/catalogue");
  const rows = page.locator("table tbody tr");
  await rows.nth(1).locator("td").first().locator("button").click();
  const menu = page.getByRole("menu");
  await menu.waitFor();
  assert.match(await menu.innerText(), /binance · spot/);
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /market_category = "spot"/);
  assert.match(text, /instrument_type = "spot"/);
});

test("non-instrument rows have no action button", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await page.getByRole("button", { name: "Exchanges", exact: true }).click();
  await page.locator("table tbody tr").first().waitFor();
  assert.equal(await page.locator("table tbody tr td button").count(), 0);
});

test("search and pagination still work", async (t) => {
  const { page } = await setup(t, "/markets");
  await page.getByLabel("Search inventory").fill("ETHUSDT");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelectorAll("table tbody tr").length > 0 &&
      document.querySelector("table tbody tr td")?.textContent === "ETHUSDT",
  );
  await page.getByLabel("Search inventory").fill("");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByLabel("Next page").click();
  await page.waitForFunction(
    () =>
      document.querySelector("table tbody tr td")?.textContent !== "BTCUSDT",
  );
});
