import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createReadStream, existsSync, readdirSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { test, type TestContext } from "node:test";
import { chromium, type Browser, type Page } from "playwright";

// Behavioral regression tests for the Datasets inventory filter form.
// They render the real component in Chromium against a mocked API and
// assert only observable behavior: input values, applied requests,
// pagination and selection. No React keys or internals are inspected.

const base = 1793059200000000000n; // 2026-11-01T00:00:00Z in ns
const day = 86_400_000_000_000n;
const symbols = ["AAPL", "MSFT", "NVDA", "TSLA", "AMZN"];
const exchanges = ["XNAS", "XNYS"];

function rows() {
  return Array.from({ length: 45 }, (_, i) => {
    const start = base + BigInt(i) * day;
    return {
      key: `row-${i}`,
      stage: "Merged",
      publication: String(i + 1),
      engine_publication: null,
      output_ref: null,
      target_quote: null,
      exchange: exchanges[i % 2],
      symbol: symbols[i % symbols.length],
      instrument_type: "stock",
      market_category: "us_equity",
      data_type: "trades",
      start: String(start),
      finish: String(start + 3_600_000_000_000n),
      file_count: "1",
      recorded_bytes: "1024",
      state: "Ready",
      synthetic: false,
    };
  });
}

function filtered(params: URLSearchParams) {
  return rows().filter((r) => {
    if (params.get("search")) {
      const q = params.get("search")!.toLowerCase();
      if (!r.symbol!.toLowerCase().includes(q) && !r.exchange!.includes(q))
        return false;
    }
    if (params.get("exchange") && r.exchange !== params.get("exchange"))
      return false;
    if (params.get("symbol") && r.symbol !== params.get("symbol")) return false;
    if (params.get("start") && BigInt(r.start!) < BigInt(params.get("start")!))
      return false;
    if (params.get("end") && BigInt(r.finish!) > BigInt(params.get("end")!))
      return false;
    return true;
  });
}

const ns = (iso: string) => String(BigInt(Date.parse(iso)) * 1_000_000n);

async function buildHarness() {
  const out = await mkdtemp(join(tmpdir(), "datasets-harness-"));
  await new Promise<void>((resolvePromise, reject) => {
    const child = spawn(
      "npx",
      ["vite", "build", "--config", "tests/datasets-harness.config.ts"],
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
  // Vite preserves the input's relative path under outDir.
  const html = readdirSync(dist, { recursive: true }).find((p) =>
    String(p).endsWith("datasets-harness.html"),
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
      // SPA fallback: the harness reads location.pathname itself.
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

async function setup(t: TestContext) {
  const context = await browser.newContext();
  t.after(() => context.close());
  const page = await context.newPage();
  const requests: URLSearchParams[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const reqUrl = new URL(route.request().url());
    if (reqUrl.pathname === "/api/v1/datasets") {
      const params = new URLSearchParams(reqUrl.search);
      requests.push(params);
      const offset = Number(params.get("offset") ?? 0);
      const all = filtered(params);
      await route.fulfill({
        json: {
          rows: all.slice(offset, offset + 20),
          more: offset + 20 < all.length,
        },
      });
    } else if (reqUrl.pathname.startsWith("/api/v1/datasets/")) {
      const row = rows().find(
        (r) => r.key === decodeURIComponent(reqUrl.pathname.split("/").pop()!),
      );
      await route.fulfill({ json: { row } });
    } else {
      await route.fulfill({ json: {} });
    }
  });
  await page.goto(url + "/datasets/Merged");
  await page.getByRole("heading", { name: "Datasets" }).waitFor();
  await page.locator(".inventory button").first().waitFor();
  return { page, requests };
}

const filtersButton = (page: Page) =>
  page.getByRole("button", { name: /Filters/ });
const searchInput = (page: Page) => page.getByLabel("Search inventory");
const field = (page: Page, name: string) =>
  page.locator(`input[name="${name}"]`);
const lastRequest = (requests: URLSearchParams[]) => requests.at(-1)!;

async function waitForRequests(requests: URLSearchParams[], count: number) {
  const deadline = Date.now() + 5000;
  while (requests.length < count && Date.now() < deadline)
    await new Promise((r) => setTimeout(r, 25));
  assert.ok(
    requests.length >= count,
    `expected ${count} list requests, got ${requests.length}`,
  );
}

async function openFilters(page: Page) {
  await filtersButton(page).click();
  await field(page, "exchange").waitFor();
}

async function apply(page: Page) {
  await page
    .getByRole("button", { name: "Apply filters", exact: true })
    .click();
}

test("editing draft filters without applying sends no request and keeps the draft", async (t) => {
  const { page, requests } = await setup(t);
  const before = requests.length;
  await openFilters(page);
  await searchInput(page).fill("ZZZ");
  await field(page, "exchange").fill("XNAS");
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(requests.length, before, "draft edits must not fetch");
  assert.equal(await searchInput(page).inputValue(), "ZZZ");
  assert.equal(await field(page, "exchange").inputValue(), "XNAS");
  assert.equal(await filtersButton(page).innerText(), "Filters");
});

test("clearing draft-only edits when applied filters are empty resets the inputs", async (t) => {
  const { page, requests } = await setup(t);
  const before = requests.length;
  await openFilters(page);
  await searchInput(page).fill("ZZZ");
  await field(page, "exchange").fill("XNAS");
  await field(page, "start").fill("2026-11-01 00:00:00Z");
  await page.getByLabel("Event kind").selectOption("trades");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  assert.equal(await searchInput(page).inputValue(), "");
  assert.equal(await field(page, "exchange").inputValue(), "");
  assert.equal(await field(page, "start").inputValue(), "");
  assert.equal(await page.getByLabel("Event kind").inputValue(), "");
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(
    requests.length,
    before,
    "clearing empty applied filters must not fetch",
  );
});

test("submitting values that normalize to the applied values re-initializes inputs from applied state", async (t) => {
  const { page, requests } = await setup(t);
  await openFilters(page);
  await field(page, "start").fill("2026-11-01 00:00:00Z");
  await field(page, "end").fill("2026-11-02 00:00:00Z");
  await apply(page);
  await waitForRequests(requests, 2);
  assert.equal(lastRequest(requests).get("start"), ns("2026-11-01T00:00:00Z"));
  assert.equal(lastRequest(requests).get("end"), ns("2026-11-02T00:00:00Z"));
  // Same instants, different representations: the draft must be replaced
  // by the normalized applied values, not left in its raw form.
  await field(page, "start").fill(ns("2026-11-01T00:00:00Z"));
  await field(page, "end").fill("2026-11-02T00:00:00Z");
  await apply(page);
  // Identical applied filters need no refetch, but the form must still
  // remount so the raw draft representation is replaced by applied values.
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(requests.length, 2);
  assert.equal(
    await field(page, "start").inputValue(),
    ns("2026-11-01T00:00:00Z"),
  );
  assert.equal(
    await field(page, "end").inputValue(),
    ns("2026-11-02T00:00:00Z"),
  );
  assert.equal(lastRequest(requests).get("start"), ns("2026-11-01T00:00:00Z"));
  assert.equal(lastRequest(requests).get("end"), ns("2026-11-02T00:00:00Z"));
});

test("invalid interval submission shows an error and preserves draft values", async (t) => {
  const { page, requests } = await setup(t);
  await openFilters(page);
  await field(page, "start").fill("2026-11-01 00:00:00Z");
  await field(page, "end").fill("2026-11-02 00:00:00Z");
  await apply(page);
  await waitForRequests(requests, 2);
  const before = requests.length;
  await field(page, "start").fill("2026-11-03 00:00:00Z");
  await field(page, "end").fill("2026-11-02 00:00:00Z");
  await apply(page);
  await page.getByRole("alert").waitFor();
  assert.match(await page.getByRole("alert").innerText(), /exclusive end/);
  assert.equal(await field(page, "start").inputValue(), "2026-11-03 00:00:00Z");
  assert.equal(await field(page, "end").inputValue(), "2026-11-02 00:00:00Z");
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(requests.length, before, "invalid submission must not fetch");
  // An unparseable date is likewise rejected without touching the draft.
  await field(page, "start").fill("2026-02-31 00:00:00");
  await apply(page);
  assert.match(await page.getByRole("alert").innerText(), /exact Unix/);
  assert.equal(await field(page, "start").inputValue(), "2026-02-31 00:00:00");
  assert.equal(await field(page, "end").inputValue(), "2026-11-02 00:00:00Z");
  assert.equal(requests.length, before);
});

test("clearing previously applied filters empties inputs and refetches unfiltered", async (t) => {
  const { page, requests } = await setup(t);
  await openFilters(page);
  await searchInput(page).fill("AAPL");
  await field(page, "exchange").fill("XNAS");
  await page.getByLabel("Event kind").selectOption("depth");
  await apply(page);
  await waitForRequests(requests, 2);
  assert.equal(lastRequest(requests).get("search"), "AAPL");
  assert.equal(lastRequest(requests).get("exchange"), "XNAS");
  assert.equal(lastRequest(requests).get("kind"), "depth");
  assert.match(await filtersButton(page).innerText(), /Filters 3/);
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await waitForRequests(requests, 3);
  assert.equal(lastRequest(requests).get("search"), null);
  assert.equal(lastRequest(requests).get("exchange"), null);
  assert.equal(lastRequest(requests).get("kind"), null);
  assert.equal(await searchInput(page).inputValue(), "");
  assert.equal(await field(page, "exchange").inputValue(), "");
  assert.equal(await page.getByLabel("Event kind").inputValue(), "");
  assert.equal(await filtersButton(page).innerText(), "Filters");
});

test("pagination moves between pages and applying filters returns to page one", async (t) => {
  const { page, requests } = await setup(t);
  const pageLabel = page.locator(".explorer aside .between span");
  assert.equal(await pageLabel.innerText(), "Page 1");
  assert.equal(await page.getByLabel("Previous page").isDisabled(), true);
  const firstRow = await page.locator(".inventory button").first().innerText();
  await page.getByLabel("Next page").click();
  await waitForRequests(requests, 2);
  assert.equal(lastRequest(requests).get("offset"), "20");
  assert.equal(await pageLabel.innerText(), "Page 2");
  assert.notEqual(
    await page.locator(".inventory button").first().innerText(),
    firstRow,
  );
  await page.getByLabel("Previous page").click();
  await waitForRequests(requests, 3);
  assert.equal(lastRequest(requests).get("offset"), "0");
  assert.equal(await pageLabel.innerText(), "Page 1");
  await page.getByLabel("Next page").click();
  await waitForRequests(requests, 4);
  await openFilters(page);
  await searchInput(page).fill("AAPL");
  await apply(page);
  await waitForRequests(requests, 5);
  assert.equal(lastRequest(requests).get("offset"), "0");
  assert.equal(await pageLabel.innerText(), "Page 1");
});

async function scrollInventory(page: Page, y: number) {
  await page.locator(".inventory button").first().waitFor();
  await page.evaluate((target) => {
    const el = document.querySelector(".inventory")!;
    el.scrollTop = target;
  }, y);
  await page.waitForFunction(
    (target) => document.querySelector(".inventory")?.scrollTop === target,
    y,
  );
}

async function inventoryScrollTop(page: Page) {
  return page.evaluate(() => document.querySelector(".inventory")?.scrollTop);
}

test("pagination starts at the top of the new page", async (t) => {
  const { page, requests } = await setup(t);
  await scrollInventory(page, 200);
  await page.getByLabel("Next page").click();
  await waitForRequests(requests, 2);
  assert.equal(await inventoryScrollTop(page), 0);
  await scrollInventory(page, 200);
  await page.getByLabel("Previous page").click();
  await waitForRequests(requests, 3);
  assert.equal(await inventoryScrollTop(page), 0);
});

test("applying and clearing filters reset inventory scroll", async (t) => {
  const { page, requests } = await setup(t);
  await scrollInventory(page, 200);
  await openFilters(page);
  await searchInput(page).fill("AAPL");
  await apply(page);
  await waitForRequests(requests, 2);
  assert.equal(await inventoryScrollTop(page), 0);
  await scrollInventory(page, 200);
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await waitForRequests(requests, 3);
  assert.equal(await inventoryScrollTop(page), 0);
});

test("invalid submission and selection preserve inventory scroll", async (t) => {
  const { page, requests } = await setup(t);
  await openFilters(page);
  await searchInput(page).fill("A");
  await apply(page);
  await waitForRequests(requests, 2);
  await scrollInventory(page, 200);
  await field(page, "start").fill("2026-11-03 00:00:00Z");
  await field(page, "end").fill("2026-11-02 00:00:00Z");
  await apply(page);
  await page.getByRole("alert").waitFor();
  assert.equal(await inventoryScrollTop(page), 200);
  // Click a row already in view so the click itself does not scroll.
  await page.locator(".inventory button").nth(3).click();
  await page.getByRole("heading", { name: "AMZN" }).waitFor();
  assert.equal(await inventoryScrollTop(page), 200);
});

test("background refresh preserves inventory scroll", async (t) => {
  const { page, requests } = await setup(t);
  await scrollInventory(page, 200);
  const before = requests.length;
  await page.getByRole("button", { name: "Refresh datasets" }).click();
  await waitForRequests(requests, before + 1);
  assert.equal(await inventoryScrollTop(page), 200);
});

test("returning to an unchanged inventory restores its saved scroll", async (t) => {
  const { page } = await setup(t);
  await scrollInventory(page, 200);
  await page.getByRole("button", { name: "Raw", exact: true }).click();
  await page.getByRole("heading", { name: "Datasets" }).waitFor();
  await page.getByRole("button", { name: "Merged", exact: true }).click();
  await page.waitForFunction(
    () => document.querySelector(".inventory")?.scrollTop === 200,
  );
});

test("selecting a row marks it pressed and opens its detail", async (t) => {
  const { page } = await setup(t);
  const row = page.locator(".inventory button").first();
  await row.click();
  await page.getByRole("heading", { name: "AAPL" }).waitFor();
  assert.equal(await row.getAttribute("aria-pressed"), "true");
  assert.equal(
    await page.locator(".inventory button").nth(1).getAttribute("aria-pressed"),
    "false",
  );
});
