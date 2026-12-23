import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import type { Browser, Page } from "playwright";
import { startHarness } from "./browser-harness.mts";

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

let browser: Browser;
let url: string;

let cleanup: () => Promise<void>;

test.before(async () => {
  ({ browser, url, cleanup } = await startHarness(
    "tests/datasets-harness.config.ts",
    "datasets-harness",
  ));
});

test.after(async () => cleanup());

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
    } else if (reqUrl.pathname === "/api/v1/datasets/summary") {
      await route.fulfill({
        json: {
          registered: "5",
          with_history: "5",
          exchanges: "2",
          storage: {},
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
  // Unthemed rows are short; bound the table so twenty of them overflow.
  await page.addStyleTag({ content: ".ds-table-wrap { max-height: 120px }" });
  await page.getByRole("heading", { name: "Datasets" }).waitFor();
  await page.locator(".ds-table tbody tr").first().waitFor();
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
  await page.getByLabel("Data type").selectOption("trades");
  await page.getByRole("button", { name: "Clear filters" }).click();
  assert.equal(await searchInput(page).inputValue(), "");
  assert.equal(await field(page, "exchange").inputValue(), "");
  assert.equal(await field(page, "start").inputValue(), "");
  assert.equal(await page.getByLabel("Data type").inputValue(), "");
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
  await page.getByLabel("Data type").selectOption("depth");
  await apply(page);
  await waitForRequests(requests, 2);
  assert.equal(lastRequest(requests).get("search"), "AAPL");
  assert.equal(lastRequest(requests).get("exchange"), "XNAS");
  assert.equal(lastRequest(requests).get("kind"), "depth");
  assert.match(await filtersButton(page).innerText(), /Filters 3/);
  await page.getByRole("button", { name: "Clear filters" }).click();
  await waitForRequests(requests, 3);
  assert.equal(lastRequest(requests).get("search"), null);
  assert.equal(lastRequest(requests).get("exchange"), null);
  assert.equal(lastRequest(requests).get("kind"), null);
  assert.equal(await searchInput(page).inputValue(), "");
  assert.equal(await field(page, "exchange").inputValue(), "");
  assert.equal(await page.getByLabel("Data type").inputValue(), "");
  assert.equal(await filtersButton(page).innerText(), "Filters");
});

test("pagination moves between pages and applying filters returns to page one", async (t) => {
  const { page, requests } = await setup(t);
  const pageLabel = page.locator(".stack > .between .row > span");
  assert.equal(await pageLabel.innerText(), "Page 1 · 20 per page");
  assert.equal(await page.getByLabel("Previous page").isDisabled(), true);
  const firstRow = await page.locator(".ds-table tbody tr").first().innerText();
  await page.getByLabel("Next page").click();
  await waitForRequests(requests, 2);
  assert.equal(lastRequest(requests).get("offset"), "20");
  assert.equal(await pageLabel.innerText(), "Page 2 · 20 per page");
  assert.notEqual(
    await page.locator(".ds-table tbody tr").first().innerText(),
    firstRow,
  );
  await page.getByLabel("Previous page").click();
  await waitForRequests(requests, 3);
  assert.equal(lastRequest(requests).get("offset"), "0");
  assert.equal(await pageLabel.innerText(), "Page 1 · 20 per page");
  await page.getByLabel("Next page").click();
  await waitForRequests(requests, 4);
  await openFilters(page);
  await searchInput(page).fill("AAPL");
  await apply(page);
  await waitForRequests(requests, 5);
  assert.equal(lastRequest(requests).get("offset"), "0");
  assert.equal(await pageLabel.innerText(), "Page 1 · 20 per page");
});

async function scrollInventory(page: Page, y: number) {
  await page.locator(".ds-table tbody tr").first().waitFor();
  await page.evaluate((target) => {
    const el = document.querySelector(".ds-table-wrap")!;
    el.scrollTop = target;
  }, y);
  await page.waitForFunction(
    (target) => document.querySelector(".ds-table-wrap")?.scrollTop === target,
    y,
  );
}

async function inventoryScrollTop(page: Page) {
  return page.evaluate(
    () => document.querySelector(".ds-table-wrap")?.scrollTop,
  );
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
  await searchInput(page).fill("A");
  await apply(page);
  await waitForRequests(requests, 2);
  assert.equal(await inventoryScrollTop(page), 0);
  await scrollInventory(page, 200);
  await page.getByRole("button", { name: "Clear filters" }).click();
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
  // Dispatched directly: a pointer click would first scroll the row into view.
  await page.locator(".ds-table tbody tr").nth(3).dispatchEvent("click");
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
    () => document.querySelector(".ds-table-wrap")?.scrollTop === 200,
  );
});

test("selecting a row marks it selected and opens its detail", async (t) => {
  const { page } = await setup(t);
  const row = page.locator(".ds-table tbody tr").first();
  await row.click();
  await page.getByRole("heading", { name: "AAPL" }).waitFor();
  assert.equal(await row.getAttribute("class"), "selected");
  assert.equal(
    await page.locator(".ds-table tbody tr").nth(1).getAttribute("class"),
    null,
  );
});
