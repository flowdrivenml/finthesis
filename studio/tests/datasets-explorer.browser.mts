import assert from "node:assert/strict";
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { extname, join, resolve } from "node:path";
import { test, type TestContext } from "node:test";
import { chromium } from "playwright";

// Full-app browser regression tests for the table-first Dataset explorer:
// verifies removal of the scatter plot and range slider, Set time range dialog,
// canonical market identity in Inventory/Popover/Streams/Preview/Handoff,
// single-day & multi-day timestamps, nanosecond hover/details, and exact
// stream selection for identical symbols across markets.

const DIST = resolve(
  process.env.FINTHESIS_TEST_ASSETS || "../forge/studio/assets",
);
const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".txt": "text/plain; charset=utf-8",
};

const DATASET_KEY = "Merged.1.abc";
const KEY_SPOT = "a".repeat(64);
const KEY_LINEAR_TRADES = "b".repeat(64);
const KEY_LINEAR_DEPTH = "c".repeat(64);
const KEY_INVERSE_DEPTH = "d".repeat(64);

const T_BASE = "1767225600000000001"; // 2026-01-01 00:00:00.000000001Z
const T_END = "1767229200000000999"; // 2026-01-01 01:00:00.000000999Z
const T_NEXT_DAY = "1767312000000000000"; // 2026-01-02 00:00:00.000000000Z

const MERGED_ROW = {
  key: DATASET_KEY,
  stage: "Merged",
  publication: "1",
  engine_publication: null,
  output_ref: null,
  target_quote: null,
  exchange: "binance",
  symbol: null,
  instrument_type: null,
  market_category: "Spot, Linear, Inverse",
  data_type: "trades, depth",
  start: T_BASE,
  finish: T_END,
  file_count: "3",
  recorded_bytes: "2048",
  state: "Registered",
  synthetic: false,
  instrument_count: 3,
  instruments: [
    {
      instrument_id: "binance:spot:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "spot",
      instrument_type: "spot",
      data_types: ["trades"],
    },
    {
      instrument_id: "binance:linear:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "linear",
      instrument_type: "perpetual",
      data_types: ["trades", "depth"],
    },
    {
      instrument_id: "binance:inverse:BTCUSD_PERP",
      symbol: "BTCUSD_PERP",
      exchange: "binance",
      market_category: "inverse",
      instrument_type: "perpetual",
      data_types: ["depth"],
    },
  ],
};

const STREAMS = [
  {
    key: KEY_SPOT,
    stream_id: "11111111-spot-trades",
    kind: "trades",
    exchange: "binance",
    symbol: "BTCUSDT",
    market_category: "spot",
    instrument_type: "spot",
    instrument_id: "binance:spot:BTCUSDT",
    start: T_BASE,
    finish: T_BASE, // single-event stream
    event_count: "0",
    files: ["f1"],
    fingerprint: "fp1",
  },
  {
    key: KEY_LINEAR_TRADES,
    stream_id: "22222222-linear-trades",
    kind: "trades",
    exchange: "binance",
    symbol: "BTCUSDT",
    market_category: "linear",
    instrument_type: "perpetual",
    instrument_id: "binance:linear:BTCUSDT",
    start: T_BASE,
    finish: T_END,
    event_count: null, // unavailable — must render "—", distinct from 0
    files: ["f2"],
    fingerprint: "fp2",
  },
  {
    key: KEY_LINEAR_DEPTH,
    stream_id: "33333333-linear-depth",
    kind: "depth",
    exchange: "binance",
    symbol: "BTCUSDT",
    market_category: "linear",
    instrument_type: "perpetual",
    instrument_id: "binance:linear:BTCUSDT",
    start: T_BASE,
    finish: T_END,
    event_count: "4200",
    files: ["f2"],
    fingerprint: "fp3",
  },
  {
    key: KEY_INVERSE_DEPTH,
    stream_id: "44444444-inverse-depth",
    kind: "depth",
    exchange: "binance",
    symbol: "BTCUSD_PERP",
    market_category: "inverse",
    instrument_type: "perpetual",
    instrument_id: "binance:inverse:BTCUSD_PERP",
    start: T_BASE,
    finish: T_END,
    event_count: "12",
    files: ["f3"],
    fingerprint: "fp4",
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

test("table-first dataset explorer preserves canonical market identity end to end", async (t: TestContext) => {
  assert.ok(existsSync(join(DIST, "index.html")));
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
  const previewRequests: Array<{
    key: string;
    stream: string;
    start: string | null;
    end: string | null;
  }> = [];
  const datasetQueries: string[] = [];
  let useMultiDay = false;

  page.on("pageerror", (e) => {
    console.error("PAGEERROR:", e.message);
    errors.push(e.message);
  });
  await page.route("**/api/v1/**", async (route) => {
    const reqUrl = new URL(route.request().url());
    const path = reqUrl.pathname.replace(/^\/api\/v1/, "");
    const method = route.request().method();
    const json = (body: unknown) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (path === "/context") {
      return json({
        environment: "production",
        registry: "sqlite",
        registry_path: null,
        project_root: "/tmp/m",
        data_root: "/tmp/m/data",
      });
    }
    if (path === "/editor/sessions") return json([]);
    if (path === "/research/starters") return json([]);
    if (path === "/research/bundles") return json([]);
    if (path === "/projects") return json([]);
    if (path === "/environments") return json([]);
    if (path === "/templates") return json([]);
    if (path === "/operations") return json({ operations: [] });
    if (path === "/datasets/summary") {
      return json({
        registered: "3",
        with_history: "3",
        exchanges: "1",
        storage: {},
      });
    }
    if (path === "/datasets" && method === "GET") {
      datasetQueries.push(reqUrl.search);
      return json({ rows: [MERGED_ROW], more: false });
    }
    if (path.startsWith("/datasets/") && method === "GET") {
      const streams = useMultiDay
        ? STREAMS.map((s, i) => (i === 1 ? { ...s, finish: T_NEXT_DAY } : s))
        : STREAMS;
      return json({ row: MERGED_ROW, streams, lineage: [], partitions: [] });
    }
    if (path === "/previews/rows" && method === "POST") {
      const body = JSON.parse(route.request().postData() ?? "{}");
      previewRequests.push(body);
      return json({
        schema: [{ name: "price", type: "Float64", meaning: "Price" }],
        rows: [
          { price: body.stream === KEY_LINEAR_TRADES ? "99999.5" : "100.0" },
        ],
        limited: false,
      });
    }
    return json({});
  });

  // 1. Inventory table headers & concise market summary + Instrument popover
  await page.goto(url + "/datasets/Merged", { waitUntil: "networkidle" });
  const headers = await page
    .locator("table.ds-table thead th")
    .allTextContents();
  assert.ok(headers.some((h) => h.includes("Instruments")));
  assert.ok(headers.some((h) => h.includes("Markets")));
  assert.ok(headers.some((h) => h.includes("Data types")));
  const invText = await page.locator("table.ds-table tbody").innerText();
  assert.ok(invText.includes("3 instruments"));
  assert.ok(invText.includes("Spot, Linear, Inverse"));

  // Hover, focus, and click-to-pin popover
  const trigger = page.locator(".instrument-trigger").first();
  await trigger.hover();
  await page.locator(".instrument-popover").waitFor();
  const popText = await page.locator(".instrument-popover").innerText();
  assert.ok(popText.includes("Spot"));
  assert.ok(popText.includes("Linear perpetual"));
  assert.ok(popText.includes("Inverse perpetual"));
  assert.ok(popText.includes("Depth, Trades"));
  await trigger.click(); // pin open
  await page.mouse.move(10, 10);
  assert.equal(await page.locator(".instrument-popover").count(), 1);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".instrument-popover").count(), 0);

  // 2. Open dataset detail — NO scatter plot, NO range slider!
  await page.getByRole("button", { name: "Inspect", exact: true }).click();
  await page.locator(".streams-table").waitFor();
  assert.equal(
    await page.locator("input[type='range']").count(),
    0,
    "No range slider allowed",
  );
  assert.equal(
    await page.locator(".coverage").count(),
    0,
    "No coverage graph allowed",
  );

  // 3. Shared calendar date header on single-day streams + exact ns hover + single event
  assert.equal(
    await page.getByTestId("shared-date").textContent(),
    "2026-01-01 UTC",
  );
  const streamsText = await page.locator(".streams-table tbody").innerText();
  assert.ok(streamsText.includes("Linear perpetual"));
  assert.ok(streamsText.includes("Inverse perpetual"));
  assert.ok(streamsText.includes("(single)"));
  // Distinguish 0 vs missing ("—")
  const spotRow = page.locator(`tr[data-stream-key="${KEY_SPOT}"]`);
  assert.ok(
    (await spotRow.innerText()).includes("\t0\t") ||
      (await spotRow.locator("td.num").innerText()).trim() === "0",
  );
  const linearRow = page.locator(`tr[data-stream-key="${KEY_LINEAR_TRADES}"]`);
  assert.equal((await linearRow.locator("td.num").innerText()).trim(), "—");

  // Expandable exact nanosecond UTC details
  await linearRow
    .getByRole("button", { name: /Show exact stream details/i })
    .click();
  const detailText = await page.locator(".stream-detail-row").innerText();
  assert.ok(detailText.includes("2026-01-01 00:00:00.000000001Z"));
  assert.ok(detailText.includes("2026-01-01 01:00:00.000000999Z"));

  // 4. Preview selects exact canonical stream (Linear perpetual BTCUSDT, NOT Spot!)
  await linearRow.getByRole("button", { name: /Preview/i }).click();
  await page.getByText("99999.5").waitFor();
  assert.equal(
    previewRequests[previewRequests.length - 1].stream,
    KEY_LINEAR_TRADES,
  );
  const headerSubtitle = await page.locator(".subject + p").textContent();
  assert.ok(headerSubtitle?.includes("Binance"));
  assert.ok(headerSubtitle?.includes("Linear perpetual"));
  assert.ok(headerSubtitle?.includes("Trades"));

  // Use in Research preserves canonical identity
  await page.mouse.move(10, 10);
  await page
    .getByRole("button", { name: "Use in Research", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "Use in Research" });
  await dialog.waitFor();
  const dialogText = await dialog.innerText();
  assert.ok(dialogText.toLowerCase().includes("linear perpetual"));
  assert.ok(dialogText.toLowerCase().includes("binance"));
  await page.keyboard.press("Escape");

  // 5. Set time range dialog applies exact nanosecond bounds
  await page.getByRole("button", { name: /Set time range/i }).click();
  await page.getByLabel(/Start · inclusive/i).fill("1767225600000000005");
  await page.getByLabel(/End · exclusive/i).fill("1767225600000000010");
  await page
    .getByRole("button", { name: "Apply to selection", exact: true })
    .click();
  await page.getByText("2026-01-01 00:00:00.000000005Z").waitFor();

  // 6. Independent market_category and instrument_type filters
  await page.getByRole("button", { name: /Filters/i }).click();
  await page.locator('input[name="market_category"]').fill("linear");
  await page.locator('input[name="instrument_type"]').fill("perpetual");
  await page
    .getByRole("button", { name: "Apply filters", exact: true })
    .click();
  await page.waitForTimeout(200);
  const lastQuery = datasetQueries[datasetQueries.length - 1];
  assert.ok(lastQuery.includes("market_category=linear"));
  assert.ok(lastQuery.includes("instrument_type=perpetual"));

  // 7. Multi-day timestamps omit shared single-day header and show full dates per row
  useMultiDay = true;
  await page.goto(url + "/datasets/Merged/" + encodeURIComponent(DATASET_KEY), {
    waitUntil: "networkidle",
  });
  await page.locator(".streams-table").waitFor();
  assert.equal(await page.getByTestId("shared-date").count(), 0);
  assert.ok(
    (await page.locator(".streams-table tbody").innerText()).includes(
      "2026-01-02",
    ),
  );

  assert.deepEqual(errors, []);
});
