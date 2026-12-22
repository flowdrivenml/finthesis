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
            recipes: ["saved_recipe"],
            template: template(1),
          },
          {
            family: "pipeline",
            actions: ["run"],
            recipes: ["saved_recipe"],
            template: template(2),
          },
        ],
      });
    } else if (
      /^\/api\/v1\/workflows\/(acquisition|pipeline)\/[^/]+$/.test(
        reqUrl.pathname,
      )
    ) {
      await route.fulfill({
        json: {
          text: template(reqUrl.pathname.includes("pipeline") ? 2 : 1),
          version: "v1",
        },
      });
    } else if (reqUrl.pathname === "/api/v1/workflows/form") {
      const body = route.request().postDataJSON() as {
        text: string;
        changes: Record<string, string>;
        append?: {
          exchange: string;
          instrument_type: string;
          market_category: string;
          identifier: string;
          data_type: string;
        };
      };
      let text = body.text;
      for (const [key, value] of Object.entries(body.changes)) {
        const field = key.split(".").pop()!;
        text = text.replace(
          new RegExp(`^${field} = ".*"$`, "m"),
          `${field} = "${value}"`,
        );
      }
      if (body.append) {
        const a = body.append;
        const duplicate =
          text.includes(`exchange = "${a.exchange}"`) &&
          text.includes(`identifier = "${a.identifier}"`) &&
          text.includes(`data_type = "${a.data_type}"`);
        if (duplicate) {
          await route.fulfill({ status: 409, json: { detail: "duplicate" } });
          return;
        }
        text += `\n[[requests]]\nexchange = "${a.exchange}"\ninstrument_type = "${a.instrument_type}"\nmarket_category = "${a.market_category}"\ndata_type = "${a.data_type}"\n[requests.scope]\nkind = "instrument"\nidentifier = "${a.identifier}"\n`;
      }
      const fields = [...text.matchAll(/^([a-z_]+) = "([^"]*)"$/gm)].map(
        (m) => ({
          key:
            m[1] === "identifier"
              ? "requests.1.scope.identifier"
              : `requests.1.${m[1]}`,
          value: m[2],
        }),
      );
      await route.fulfill({
        json: {
          text,
          fields,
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
  if (path.startsWith("/workflows")) {
    await page.getByRole("heading", { name: "Workflows" }).waitFor();
  } else {
    await page.locator("table tbody tr").first().waitFor();
  }
  return { page, requests };
}

const firstSymbol = (page: Page) =>
  page
    .locator("table tbody tr")
    .first()
    .locator("td")
    .first()
    .locator("button");

// The destination dialog defaults to "Create new"; confirm it.
async function confirmDestination(page: Page) {
  await page.getByRole("button", { name: "Add request" }).click();
  await page.getByRole("heading", { name: "Workflows" }).waitFor();
}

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

test("keyboard opens the menu, arrows navigate, Escape restores focus", async (t) => {
  const { page } = await setup(t, "/markets");
  const trigger = firstSymbol(page);
  await trigger.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("menu").waitFor();
  assert.equal(
    await page.evaluate(() => document.activeElement?.textContent?.trim()),
    "Add to acquisition recipe",
  );
  await page.keyboard.press("ArrowDown");
  assert.equal(
    await page.evaluate(() => document.activeElement?.textContent?.trim()),
    "Add to pipeline",
  );
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => !document.querySelector('[role="menu"]'));
  assert.equal(
    await page.evaluate(
      () =>
        document.activeElement ===
        document.querySelector("table tbody tr td button"),
    ),
    true,
  );
});

test("menu stays within the viewport near the bottom edge", async (t) => {
  const { page } = await setup(t, "/markets");
  await page.setViewportSize({ width: 900, height: 320 });
  await page.locator("table tbody tr").last().scrollIntoViewIfNeeded();
  await page
    .locator("table tbody tr")
    .last()
    .locator("td")
    .first()
    .locator("button")
    .click();
  const menu = page.getByRole("menu");
  await menu.waitFor();
  const box = await menu.boundingBox();
  assert.ok(box, "menu has a bounding box");
  assert.ok(box!.y >= 0, `menu top ${box!.y} is within viewport`);
  assert.ok(
    box!.y + box!.height <= 320,
    `menu bottom ${box!.y + box!.height} is within viewport`,
  );
});

test("acquisition action prepopulates the full instrument identity", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await confirmDestination(page);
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
  await confirmDestination(page);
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
  await confirmDestination(page);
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
  await confirmDestination(page);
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
  await confirmDestination(page);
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
  await confirmDestination(page);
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
  await confirmDestination(page);
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /market_category = "spot"/);
  assert.match(text, /instrument_type = "spot"/);
});

test("appending to an existing saved recipe keeps both requests", async (t) => {
  const { page, requests } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByLabel("Add to existing recipe").check();
  await page
    .getByRole("combobox", { name: "Recipe" })
    .selectOption("saved_recipe");
  await page.getByRole("button", { name: "Add request" }).click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.match(text, /exchange = "bybit"/);
  assert.match(text, /exchange = "binance"/);
  assert.equal(text.match(/\[\[requests\]\]/g)?.length, 2);
  assert.ok(!requests.some((r) => /\/save(\?|$)/.test(r)), "no automatic save");
});

test("appending to an unsaved draft preserves existing edits", async (t) => {
  const { page } = await setup(
    t,
    "/workflows?family=acquisition&recipe=saved_recipe",
  );
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  // Edit a form field (blur applies it) to create an unsaved draft.
  const exchangeField = page.locator('input[value="bybit"]');
  await exchangeField.waitFor();
  await exchangeField.fill("okx");
  await exchangeField.blur();
  await page.waitForFunction(() =>
    (
      document.querySelector(
        'textarea[aria-label="Recipe TOML"]',
      ) as HTMLTextAreaElement | null
    )?.value.includes('exchange = "okx"'),
  );
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByText("Add to current draft (saved_recipe)").waitFor();
  await page.getByLabel("Add to current draft (saved_recipe)").check();
  await page.getByRole("button", { name: "Add request" }).click();
  await editor.waitFor();
  await page.waitForFunction(
    () =>
      (
        (
          document.querySelector(
            'textarea[aria-label="Recipe TOML"]',
          ) as HTMLTextAreaElement | null
        )?.value.match(/\[\[requests\]\]/g) ?? []
      ).length === 2,
  );
  const text = await editor.inputValue();
  assert.match(text, /exchange = "okx"/, "unsaved edit preserved");
  assert.match(text, /exchange = "binance"/);
  assert.equal(text.match(/\[\[requests\]\]/g)?.length, 2);
});

test("duplicate request is rejected without modifying the draft", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByLabel("Add to existing recipe").check();
  await page
    .getByRole("combobox", { name: "Recipe" })
    .selectOption("saved_recipe");
  await page.getByRole("button", { name: "Add request" }).click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  // The draft now contains the binance request; appending it again must
  // be rejected and leave the draft untouched.
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", { name: "Add to acquisition recipe" })
    .click();
  await page.getByLabel("Add to current draft (saved_recipe)").check();
  await page.getByRole("button", { name: "Add request" }).click();
  await editor.waitFor();
  await page.getByRole("alert").waitFor();
  assert.equal(
    (await editor.inputValue()).match(/\[\[requests\]\]/g)?.length,
    2,
  );
});

test("trades and depth for the same instrument are both kept", async (t) => {
  const { page } = await setup(t, "/catalogue");
  const append = async (dataType: string) => {
    await firstSymbol(page).click();
    await page
      .getByRole("menuitem", { name: "Add to acquisition recipe" })
      .click();
    await page.getByLabel("Data type").selectOption(dataType);
    await page.locator("dialog").waitFor();
    if (await page.getByLabel("Add to current draft (saved_recipe)").count()) {
      await page.getByLabel("Add to current draft (saved_recipe)").check();
    } else {
      await page.getByLabel("Add to existing recipe").check();
      await page
        .getByRole("combobox", { name: "Recipe" })
        .selectOption("saved_recipe");
    }
    await page.getByRole("button", { name: "Add request" }).click();
    await page.getByLabel("Recipe TOML").waitFor();
    await page.waitForFunction(
      (expected) =>
        (
          (
            document.querySelector(
              'textarea[aria-label="Recipe TOML"]',
            ) as HTMLTextAreaElement | null
          )?.value.match(/\[\[requests\]\]/g) ?? []
        ).length >= expected,
      dataType === "trades" ? 2 : 3,
    );
    await page.evaluate(() => {
      history.pushState(null, "", "/catalogue");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await page.locator("table tbody tr").first().waitFor();
  };
  await append("trades");
  await append("order_book_l2");
  // Return to the draft to inspect the accumulated requests.
  await page.evaluate(() => {
    history.pushState(
      null,
      "",
      "/workflows?family=acquisition&recipe=saved_recipe",
    );
    dispatchEvent(new PopStateEvent("popstate"));
  });
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  const text = await editor.inputValue();
  assert.equal(text.match(/\[\[requests\]\]/g)?.length, 3);
  assert.match(text, /data_type = "order_book_l2"/);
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
