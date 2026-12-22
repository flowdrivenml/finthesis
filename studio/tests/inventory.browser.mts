import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import type { Browser, Page } from "playwright";
import { startHarness } from "./browser-harness.mts";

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

let browser: Browser;
let url: string;

let cleanup: () => Promise<void>;

test.before(async () => {
  ({ browser, url, cleanup } = await startHarness(
    "tests/inventory-harness.config.ts",
    "inventory-harness",
  ));
});

test.after(async () => cleanup());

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
        append?:
          | {
              exchange: string;
              instrument_type: string;
              market_category: string;
              identifier: string;
              data_type: string;
            }
          | {
              exchange: string;
              instrument_type: string;
              market_category: string;
              identifier: string;
              data_type: string;
            }[];
      };
      let text = body.text;
      for (const [key, value] of Object.entries(body.changes)) {
        const field = key.split(".").pop()!;
        text = text.replace(
          new RegExp(`^${field} = ".*"$`, "m"),
          `${field} = "${value}"`,
        );
      }
      let appended: number | null = null;
      const skipped: string[] = [];
      if (body.append) {
        const appends = Array.isArray(body.append)
          ? body.append
          : [body.append];
        for (const a of appends) {
          const duplicate =
            text.includes(`exchange = "${a.exchange}"`) &&
            text.includes(`identifier = "${a.identifier}"`) &&
            text.includes(`data_type = "${a.data_type}"`);
          if (duplicate) {
            if (appends.length === 1) {
              await route.fulfill({
                status: 409,
                json: { detail: "duplicate" },
              });
              return;
            }
            skipped.push(a.data_type);
            continue;
          }
          text += `\n[[requests]]\nexchange = "${a.exchange}"\ninstrument_type = "${a.instrument_type}"\nmarket_category = "${a.market_category}"\ndata_type = "${a.data_type}"\n[requests.scope]\nkind = "instrument"\nidentifier = "${a.identifier}"\n`;
          appended = (appended ?? 0) + 1;
        }
        appended ??= 0;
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
          appended,
          skipped,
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
    .nth(1)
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
    .nth(1)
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
  await rows.nth(1).locator("td").nth(1).locator("button").click();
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
    .getByRole("combobox", { name: "Select" })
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
  await page.getByText("Add to current draft").waitFor();
  await page.getByLabel("Add to current draft").check();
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
    .getByRole("combobox", { name: "Select" })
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
  await page.getByLabel("Add to current draft").check();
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
    await page
      .getByRole("radio", { name: dataType === "trades" ? "Trades" : "Depth" })
      .click();
    await page.locator("dialog").waitFor();
    if (await page.getByLabel("Add to current draft").count()) {
      await page.getByLabel("Add to current draft").check();
    } else {
      await page.getByLabel("Add to existing recipe").check();
      await page
        .getByRole("combobox", { name: "Select" })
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
      document.querySelectorAll("table tbody tr td")[1]?.textContent === "ETHUSDT",
  );
  await page.getByLabel("Search inventory").fill("");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByLabel("Next page").click();
  await page.waitForFunction(
    () =>
      document.querySelector("table tbody tr td")?.textContent !== "BTCUSDT",
  );
});

async function openDestination(page: Page, family: "acquisition" | "pipeline") {
  await firstSymbol(page).click();
  await page
    .getByRole("menuitem", {
      name:
        family === "pipeline" ? "Add to pipeline" : "Add to acquisition recipe",
    })
    .click();
  await page.locator("dialog").waitFor();
}

async function chooseExisting(page: Page) {
  await page.getByLabel("Add to existing recipe").check();
  await page
    .getByRole("combobox", { name: "Select" })
    .selectOption("saved_recipe");
}

async function requestCount(page: Page) {
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  return (await editor.inputValue()).match(/\[\[requests\]\]/g)?.length ?? 0;
}

test("Both adds two independent requests to an existing recipe", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Both" }).click();
  await chooseExisting(page);
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  await page.waitForFunction(
    () =>
      (
        (
          document.querySelector(
            'textarea[aria-label="Recipe TOML"]',
          ) as HTMLTextAreaElement | null
        )?.value.match(/\[\[requests\]\]/g) ?? []
      ).length === 3,
  );
  const text = await editor.inputValue();
  assert.match(text, /data_type = "trades"/);
  assert.match(text, /data_type = "order_book_l2"/);
});

test("Both adds only the missing request", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Trades" }).click();
  await chooseExisting(page);
  await page.getByRole("button", { name: "Add request" }).click();
  assert.equal(await requestCount(page), 2);
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Both" }).click();
  await page.getByLabel("Add to current draft").check();
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  await page.waitForFunction(
    () =>
      (
        (
          document.querySelector(
            'textarea[aria-label="Recipe TOML"]',
          ) as HTMLTextAreaElement | null
        )?.value.match(/\[\[requests\]\]/g) ?? []
      ).length === 3,
  );
  assert.match(await editor.inputValue(), /data_type = "order_book_l2"/);
});

test("Both with both requests present adds nothing", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Both" }).click();
  await chooseExisting(page);
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  assert.equal(await requestCount(page), 3);
  await page.evaluate(() => {
    history.pushState(null, "", "/catalogue");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await page.locator("table tbody tr").first().waitFor();
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Both" }).click();
  await page.getByLabel("Add to current draft").check();
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  const editor = page.getByLabel("Recipe TOML");
  await editor.waitFor();
  await page.getByRole("alert").waitFor();
  assert.equal(await requestCount(page), 3);
});

test("Both creates a new recipe with two requests", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "acquisition");
  await page.getByRole("radio", { name: "Both" }).click();
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  const editor = page.getByLabel("Recipe TOML");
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
  assert.match(text, /data_type = "trades"/);
  assert.match(text, /data_type = "order_book_l2"/);
});

test("pipeline destination dialog supports Both", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "pipeline");
  await page.getByRole("radio", { name: "Both" }).click();
  await page.getByRole("button", { name: "Add 2 requests" }).click();
  const editor = page.getByLabel("Recipe TOML");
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
});

test("destination dialog radios align with labels and stay compact", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await openDestination(page, "acquisition");
  const box = await page.locator("dialog").boundingBox();
  assert.ok(
    box && box.width >= 400 && box.width <= 500,
    `dialog width ${box?.width}`,
  );
  const radio = page.getByLabel("Create new recipe").first();
  const labelBox = await radio.locator("xpath=ancestor::label").boundingBox();
  const inputBox = await radio.boundingBox();
  assert.ok(labelBox && inputBox);
  assert.ok(
    inputBox.y + inputBox.height / 2 >= labelBox.y &&
      inputBox.y + inputBox.height / 2 <= labelBox.y + labelBox.height,
    "radio centered within its label row",
  );
  assert.ok(
    inputBox.width <= 20 && inputBox.height <= 20,
    "standard-sized radio",
  );
  await page.screenshot({ path: "/tmp/destination-dialog.png" });
});

test("destination dialog fits a narrow viewport", async (t) => {
  const { page } = await setup(t, "/catalogue");
  await page.setViewportSize({ width: 390, height: 700 });
  await page.reload();
  await page.locator("table tbody tr").first().waitFor();
  await openDestination(page, "acquisition");
  const box = await page.locator("dialog").boundingBox();
  assert.ok(box && box.width <= 390 && box.x >= 0);
});

test("multi-instrument selection shows a toolbar and batch destination", async (t) => {
  const { page } = await setup(t, "/markets");
  await page.getByRole("checkbox", { name: "Select BTCUSDT" }).first().check();
  await page.getByRole("checkbox", { name: "Select ETHUSDT" }).first().check();
  await page.getByText("2 selected").waitFor();
  await page.getByRole("button", { name: "Add to acquisition recipe" }).click();
  await page.getByText("2 instruments").waitFor();
  await page.getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Clear selection" }).click();
  assert.equal(await page.getByText("2 selected").count(), 0);
});
