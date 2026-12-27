/** The Data sources menu and pages, on the testing registry. No network. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "browse sources, get data and find OpenBB",
  { timeout: 180_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const child = spawn(python, ["tests/fixture.py"], {
      env: {
        HOME: home,
        PATH: "/usr/bin:/bin",
        FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
        PYTHONPATH: resolve(".."),
        FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
        UV_OFFLINE: "1",
        HTTPS_PROXY: "http://127.0.0.1:9",
        NO_PROXY: "127.0.0.1,localhost",
      },
      stdio: ["ignore", "pipe", "inherit"],
    });
    const exit = once(child, "exit");
    const browser = await chromium.launch();
    try {
      let address = "";
      for await (const line of createInterface({ input: child.stdout })) {
        const prefix = "Open once (valid for 2 minutes): ";
        if (line.startsWith(prefix)) {
          address = line.slice(prefix.length);
          break;
        }
      }
      assert.ok(address);
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1000 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(20_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const external: string[] = [];
      page.on("request", (request) => {
        if (new URL(request.url()).hostname !== "127.0.0.1")
          external.push(request.url());
      });
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
            fullPage: true,
          });
      };
      const fits = async () =>
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      await page.goto(address);
      const nav = page.getByRole("navigation", { name: "Workspace" });
      const list = nav.getByRole("group", { name: "Sources" });
      const toggle = nav.getByRole("button", { name: "Data sources" });
      await nav.getByText("Will be replaced").waitFor();
      assert.equal(await list.getByRole("link").count(), 14);

      // The list stays as it was left, and works from the keyboard.
      await toggle.focus();
      await page.keyboard.press("Enter");
      await list.waitFor({ state: "detached" });
      await page.reload();
      await toggle.waitFor();
      assert.equal(await list.count(), 0);
      await toggle.click();

      await list.getByRole("link", { name: /^Binance/ }).click();
      const data = page.getByRole("region", { name: "Available data" });
      await data.getByRole("button", { name: /Trades$/ }).waitFor();
      assert.equal(await data.getByRole("button").count(), 1);
      assert.equal(await data.getByText("Coming later").count(), 5);
      await page.getByText("All data belongs to Binance.").waitFor();
      await shot("binance-1440");
      await list.getByRole("link", { name: /^Kraken/ }).click();
      await page.getByRole("heading", { name: "Kraken", level: 1 }).waitFor();
      assert.equal(await data.getByRole("button").count(), 0);
      await page.goBack();
      await page.getByRole("heading", { name: "Binance", level: 1 }).waitFor();
      await page.reload();
      await page.getByRole("heading", { name: "Binance", level: 1 }).waitFor();

      await page.keyboard.press("Control+k");
      await page.keyboard.type("data source bybit");
      await page.keyboard.press("Enter");
      await page.getByRole("heading", { name: "Bybit", level: 1 }).waitFor();
      const mine = page.getByRole("complementary", { name: "My data" });
      await mine.getByRole("heading", { name: "On your computer" }).waitFor();
      await page
        .getByText("Reading your datasets")
        .waitFor({ state: "detached" });
      await shot("bybit-1440");

      // One stand-in market: this workspace has not synced any.
      await page.route("**/api/v1/inventory/markets?*", (route) =>
        route.fulfill({
          json: {
            rows: [
              {
                symbol: "BTCUSDT",
                exchange: "bybit",
                market_category: "linear",
                instrument_type: "perpetual",
                last_price: "1.0",
                turnover_24h: "100",
                turnover_denomination: "USD",
                fetched_at: "2026-01-01",
              },
            ],
            more: false,
          },
        }),
      );

      // Data already on this computer changes the offer and can be used.
      const row = {
        key: "row",
        stage: "Normalized",
        exchange: "okx",
        symbol: "BTCUSDT",
        data_type: "trades",
        instrument_type: "perpetual",
        state: "complete",
        synthetic: false,
      };
      await page.route("**/api/v1/datasets?*", (route) =>
        route.fulfill({
          json: {
            rows: route.request().url().includes("stage=Normalized")
              ? [row]
              : [],
            more: false,
          },
        }),
      );
      await page.route("**/api/v1/datasets/row", (route) =>
        route.fulfill({
          json: {
            row,
            streams: [
              {
                key: "s",
                stream_id: "s",
                kind: "trades",
                exchange: "okx",
                symbol: "BTCUSDT",
                files: [],
              },
            ],
          },
        }),
      );
      await list.getByRole("link", { name: /^OKX/ }).click();
      await data.getByRole("button", { name: "Get more Trades" }).waitFor();
      await data
        .getByRole("button", { name: /Get data: Order book/ })
        .waitFor();
      await mine.getByText("okx/btcusdt/trades").waitFor();
      await mine.getByRole("button", { name: "Add to notebook" }).waitFor();
      await shot("okx-owned-1440");
      await mine.getByRole("button", { name: "Add to notebook" }).click();
      await page.getByRole("dialog").waitFor();
      await page.keyboard.press("Escape");
      await page.unroute("**/api/v1/datasets?*");

      // Get data opens Markets with the exchange and type filled in.
      await list.getByRole("link", { name: /^Bybit/ }).click();
      await page.getByRole("heading", { name: "Bybit", level: 1 }).waitFor();
      await data.getByRole("button", { name: /Order book/ }).click();
      await page.getByText("Order book (L2) is filled in.").waitFor();
      assert.match(page.url(), /exchange=bybit&data=order_book_l2/);
      await page.getByRole("button", { name: "Exchange: Bybit" }).waitFor();
      await page
        .getByRole("note")
        .filter({ hasText: "will be replaced" })
        .waitFor();
      await shot("markets-1440");
      await page
        .getByRole("checkbox", { name: /Select.*BTCUSDT/ })
        .first()
        .check();
      await page
        .getByRole("button", { name: "Add to acquisition recipe" })
        .click();
      await page.getByRole("radio", { name: "Depth", checked: true }).waitFor();
      await page.getByRole("button", { name: "Close" }).click();

      // The note is dismissed once, for every current page.
      await page.getByRole("button", { name: "Dismiss" }).click();
      await nav.getByRole("link", { name: "Datasets" }).click();
      await page.getByRole("heading", { name: "Datasets" }).first().waitFor();
      assert.equal(await page.getByText("It will be replaced").count(), 0);

      // An unreadable registry says so.
      await page.route("**/api/v1/datasets?*", (route) =>
        route.fulfill({
          status: 500,
          contentType: "application/json",
          body: '{"detail":"Registry unavailable.","message":"Registry unavailable."}',
        }),
      );
      await list.getByRole("link", { name: /^Gate/ }).click();
      await mine.getByRole("button", { name: "Retry" }).waitFor();
      await page.unroute("**/api/v1/datasets?*");

      // OpenBB: no environment of your own yet, then the chosen one is used.
      await list.getByRole("link", { name: /^OpenBB/ }).click();
      await page
        .getByRole("button", { name: "Create an environment" })
        .waitFor();
      await page.getByLabel("Search OpenBB sources").fill("inflation");
      await page.getByText("US jobs and inflation").waitFor();
      await page.getByRole("link", { name: "BLS website" }).waitFor();
      assert.equal(await page.getByText("Fama-French").count(), 0);
      await page.getByLabel("Search OpenBB sources").fill("");
      await shot("openbb-1440");
      const identity = "11111111-2222-3333-4444-555555555555";
      const summary = (id: string, name: string) => ({
        id,
        name,
        python: "3.13",
        count: 0,
        modified: 0,
        size: 0,
        available: true,
        projects: [],
        overrides: [],
        active: [],
      });
      await page.route("**/api/v1/environments", (route) =>
        route.fulfill({
          json: [
            summary("standard", "Standard research"),
            summary(identity, "macro"),
          ],
        }),
      );
      await page.route(`**/api/v1/environments/${identity}`, (route) =>
        route.fulfill({
          json: { packages: [], notebooks: [], lock: null, problem: null },
        }),
      );
      await page.reload();
      await page.getByText("OpenBB is not installed in macro").waitFor();
      await page.getByRole("button", { name: "Install OpenBB" }).click();
      await page.getByRole("heading", { name: "Environments" }).waitFor();
      assert.match(
        page.url(),
        new RegExp(`environment=${identity}&add=openbb`),
      );
      // Nothing is installed: the package only waits for the usual review.
      await page.getByText("openbb", { exact: true }).first().waitFor();

      // CCXT: arriving from a source chooses that exchange.
      await page.goto(new URL("/data-sources/gateio", page.url()).href);
      await page
        .getByText(
          "Direct data is saved and checked. CCXT is for a quick look.",
        )
        .waitFor();
      await page
        .getByRole("link", { name: "Also available through CCXT" })
        .click();
      await page.getByRole("heading", { name: "Thank you, CCXT" }).waitFor();
      assert.match(page.url(), /ccxt\?exchange=gate$/);
      const exchange = page.getByRole("combobox", {
        name: "Exchange for the notebook",
      });
      assert.equal(await exchange.inputValue(), "gate");
      await page.getByRole("link", { name: "KuCoin website" }).waitFor();
      await page.getByLabel("Search CCXT sources").fill("funding");
      await page.getByText("Funding rates for perpetuals").waitFor();
      assert.equal(await page.getByText("Market lists").count(), 0);
      await page.getByLabel("Search CCXT sources").fill("");
      await shot("ccxt-1440");
      await page.getByRole("button", { name: "Install CCXT" }).click();
      await page.getByRole("heading", { name: "Environments" }).waitFor();
      assert.match(page.url(), new RegExp(`environment=${identity}&add=ccxt`));
      await page.getByText("ccxt", { exact: true }).first().waitFor();
      await page.goto(new URL("/data-sources/dukascopy", page.url()).href);
      await page
        .getByRole("heading", { name: "Dukascopy", level: 1 })
        .waitFor();
      assert.equal(
        await page.getByText("Also available through CCXT").count(),
        0,
      );

      // Installed: the environment's own list, and the chosen exchange is sent.
      await page.route(`**/api/v1/environments/${identity}`, (route) =>
        route.fulfill({
          json: {
            packages: [{ name: "ccxt", version: "4.5.99", direct: true }],
            notebooks: [],
            lock: null,
            problem: null,
          },
        }),
      );
      await page.route("**/api/v1/data-sources/ccxt/exchanges?*", (route) =>
        route.fulfill({ json: { exchanges: ["gate", "zaif"] } }),
      );
      let sent: Record<string, string> = {};
      await page.route("**/api/v1/data-sources/ccxt/notebook", (route) => {
        sent = route.request().postDataJSON();
        return route.fulfill({ json: { notebook: "ccxt.py" } });
      });
      await page.route("**/api/v1/projects", (route) =>
        route.fulfill({
          json: [
            {
              id: identity,
              name: "study",
              notebooks: [],
              description: "",
              environment: identity,
              overrides: {},
              modified: {},
              kind: "research",
            },
          ],
        }),
      );
      await page.goto(
        new URL("/data-sources/ccxt?exchange=kraken", page.url()).href,
      );
      await page.getByText("CCXT 4.5.99 is installed in macro").waitFor();
      await page.getByRole("button", { name: "zaif" }).waitFor();
      await page.getByLabel("Notebook project").selectOption(identity);
      await page.getByLabel("Notebook type").selectOption("JupyterLab");
      await page.getByRole("button", { name: "Use in a notebook" }).click();
      await page.getByText("Created ccxt.py.").waitFor();
      assert.equal(sent.exchange, "kraken");
      assert.equal(sent.editor, "jupyter");

      await page.setViewportSize({ width: 400, height: 850 });
      await page.goto(new URL("/data-sources/openbb", page.url()).href);
      await page.getByRole("heading", { name: "Thank you, OpenBB" }).waitFor();
      await fits();
      await shot("openbb-400");
      await page.goto(new URL("/data-sources/binance", page.url()).href);
      await page.getByRole("heading", { name: "Binance", level: 1 }).waitFor();
      await fits();
      await page
        .getByText("Reading your datasets")
        .waitFor({ state: "detached" });
      await shot("binance-400");
      await page.goto(new URL("/data-sources/ccxt", page.url()).href);
      await page.getByRole("heading", { name: "Thank you, CCXT" }).waitFor();
      await fits();
      await shot("ccxt-400");
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.goto(new URL("/data-sources/binance", page.url()).href);
      await page.getByRole("heading", { name: "Binance", level: 1 }).waitFor();
      await page.evaluate(() => (localStorage.theme = "light"));
      await page.reload();
      await page.getByRole("heading", { name: "Binance", level: 1 }).waitFor();
      await page
        .getByText("Reading your datasets")
        .waitFor({ state: "detached" });
      await shot("binance-light-1440");

      // Removing it from the sidebar is remembered.
      await nav.getByRole("button", { name: "Edit sidebar" }).click();
      await nav.getByRole("button", { name: "Unpin Data sources" }).click();
      await nav.getByRole("button", { name: "Done" }).click();
      await page.reload();
      await nav.getByRole("link", { name: "Datasets" }).waitFor();
      assert.equal(await toggle.count(), 0);

      assert.deepEqual(failures, []);
      assert.deepEqual(external, []);
    } finally {
      await browser.close();
      child.kill("SIGINT");
      await exit;
    }
  },
);
