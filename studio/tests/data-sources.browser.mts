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
      const toggle = nav.getByRole("button", { name: "Sources and keys" });
      await nav.getByText("Will be replaced").waitFor();
      assert.equal(await list.getByRole("link").count(), 16);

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
      assert.equal(await data.getByRole("button").count(), 2);
      assert.equal(await data.getByText("Coming later").count(), 4);
      await page.getByText("All data belongs to Binance.").waitFor();
      await shot("binance-1440");
      let job = { state: "idle", name: "", step: "", done: 0, total: 0 };
      const asked: string[] = [];
      await page.route("**/api/v1/adapters/**", (route) => {
        const path = new URL(route.request().url()).pathname.split("/");
        const step = path.at(-1)!;
        if (route.request().method() === "POST") asked.push(step);
        if (step === "program")
          return route.fulfill({ json: { ready: true, build: "" } });
        if (step === "plan")
          return route.fulfill({
            json: {
              name: "binance/btcusdt-spot/bars-1m",
              files: 29,
              bytes: 2_097_152,
              requests: 58,
              seconds: 24,
              first: "2026-11-01",
              last: "2026-11-29",
              missing: ["2026-11-30"],
            },
          });
        if (step === "download") {
          assert.equal(
            route.request().postDataJSON().reviewed_bytes,
            2_097_152,
          );
          job = {
            state: "done",
            name: "binance/btcusdt-spot/bars-1m",
            step: "",
            done: 29,
            total: 29,
          };
        }
        return route.fulfill({ json: { ...job, message: "" } });
      });
      // Without the program the page says so, and offers no form to fill in.
      await page.route("**/api/v1/adapters/program", (route) =>
        route.fulfill({
          json: { ready: false, build: "cargo build", source: false },
        }),
      );
      await data.getByRole("button", { name: "Get data: Bars" }).click();
      await page.getByText("has not been published").waitFor();
      assert.equal(await page.getByLabel("Symbol").isVisible(), false);
      await page.unroute("**/api/v1/adapters/program");
      await page.reload();
      await page.getByRole("heading", { name: "Binance bars" }).waitFor();
      await page.getByRole("button", { name: "Review download" }).click();
      const review = page.getByRole("region", { name: "Review" });
      await review.getByText(/29 daily files, 2026-11-01 to/).waitFor();
      await review.getByText("No file for 1 day: 2026-11-30").waitFor();
      assert.deepEqual(asked, ["plan"]);
      // Changing the form throws the review away.
      await page.getByLabel("Symbol").fill("ethusdt");
      await review.waitFor({ state: "detached" });
      await page.getByRole("button", { name: "Review download" }).click();
      await review.getByRole("heading", { name: "Review" }).waitFor();
      await shot("bars-review");
      await review.getByRole("button", { name: "Download 2.0 MiB" }).click();
      await page.getByText("Done. It is in My data.").waitFor();
      assert.deepEqual(asked, ["plan", "plan", "download"]);
      await fits();
      await page.unroute("**/api/v1/adapters/**");
      // The forms below are only offered with the program there.
      await page.route("**/api/v1/adapters/program", (route) =>
        route.fulfill({ json: { ready: true, build: "", source: true } }),
      );
      await list.getByRole("link", { name: /^Binance/ }).click();
      await list.getByRole("link", { name: /^Deribit/ }).click();
      await page.getByRole("heading", { name: "Deribit", level: 1 }).waitFor();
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
      // Each Bybit type from its API has its own choices.
      await page
        .getByRole("button", { name: "Get data: Mark and index prices" })
        .click();
      await page
        .getByRole("heading", { name: "Bybit mark and index prices" })
        .waitFor();
      assert.equal(
        await page.getByRole("combobox", { name: /^Price/ }).inputValue(),
        "mark-price-bars",
      );
      assert.equal(
        await page.getByRole("combobox", { name: /^Market/ }).inputValue(),
        "linear",
      );
      await page.goBack();
      await page
        .getByRole("button", { name: "Get data: Option volatility" })
        .click();
      assert.equal(
        await page.getByRole("textbox", { name: /^Coin/ }).inputValue(),
        "BTC",
      );
      assert.equal(
        await page.getByRole("combobox", { name: /^Period/ }).inputValue(),
        "7d",
      );
      await page.goBack();
      await page.getByRole("heading", { name: "Bybit", level: 1 }).waitFor();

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
      const item = (extra: Record<string, unknown>) => ({
        type: "trades",
        source: "okx",
        start: "1767225600000000000",
        end: "1767225600000000000",
        bytes: "2048",
        state: "ready",
        version: 1,
        key: null,
        stage: null,
        instrument_type: null,
        ...extra,
      });
      await page.route("**/api/v1/my-data?*", (route) =>
        route.fulfill({
          json: {
            items: [
              item({
                origin: "new",
                kind: "canonical",
                name: "okx/btcusdt-perp/trades",
              }),
              item({
                origin: "old",
                kind: "old",
                name: "okx/btcusdt/trades",
                key: "row",
                stage: "Normalized",
                state: "complete",
              }),
            ],
            cursor: null,
            sources: ["okx"],
            types: ["trades"],
          },
        }),
      );
      await page.route("**/api/v1/datasets/row", (route) =>
        route.fulfill({
          json: {
            row: {
              key: "row",
              stage: "Normalized",
              exchange: "okx",
              symbol: "BTCUSDT",
              data_type: "trades",
              instrument_type: "perpetual",
              state: "complete",
              synthetic: false,
            },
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
        .getByRole("button", { name: "Get data: Order book (L2)", exact: true })
        .waitFor();
      await mine.getByText("okx/btcusdt/trades").waitFor();
      await mine.getByText("Old format").waitFor();
      const old = mine.getByRole("listitem", { name: "okx/btcusdt/trades" });
      await old.getByRole("button", { name: "Add to notebook" }).click();
      await old.getByRole("button", { name: "Add to notebook" }).click();
      await page.getByRole("dialog").waitFor();
      await page.keyboard.press("Escape");
      await shot("okx-owned-1440");
      await page.unroute("**/api/v1/my-data?*");

      // Get data opens Markets with the exchange and type filled in.
      await list.getByRole("link", { name: /^Bybit/ }).click();
      await page.getByRole("heading", { name: "Bybit", level: 1 }).waitFor();
      await data
        .getByRole("button", { name: "Get data: Order book (L2)", exact: true })
        .click();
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
      await page.route("**/api/v1/my-data?*", (route) =>
        route.fulfill({
          status: 500,
          contentType: "application/json",
          body: '{"detail":"Registry unavailable.","message":"Registry unavailable."}',
        }),
      );
      await list.getByRole("link", { name: /^Gate/ }).click();
      await mine.getByRole("button", { name: "Retry" }).waitFor();
      await page.unroute("**/api/v1/my-data?*");

      await list.getByRole("link", { name: "My data" }).click();
      await page.getByRole("heading", { name: "My data", level: 1 }).waitFor();
      const datasets = page.getByRole("region", { name: "Datasets" });
      await datasets.getByText("Old format").first().waitFor();
      await page.getByLabel("Search my data").fill("zzz");
      await datasets.getByText("Nothing matches these filters.").waitFor();
      await page.getByLabel("Search my data").fill("");
      await datasets.getByText("Old format").first().waitFor();
      await shot("mydata-1440");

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

      // My data: the line goes into a chosen notebook, by button or by drag.
      const dataset = "binance/btcusdt-perp/trades";
      const mine_ = {
        origin: "new",
        kind: "canonical",
        name: dataset,
        type: "trades",
        source: "binance",
        start: "1767225600000000000",
        end: "1767225600000000000",
        bytes: "2048",
        state: "ready",
        version: 1,
        key: null,
        stage: null,
        instrument_type: null,
      };
      await page.route("**/api/v1/my-data?*", (route) =>
        route.fulfill({
          json: {
            items: [mine_],
            cursor: null,
            sources: ["binance"],
            types: ["trades"],
          },
        }),
      );
      await page.route("**/api/v1/projects", (route) =>
        route.fulfill({
          json: [
            {
              id: identity,
              name: "study",
              notebooks: ["notebooks/one.py"],
              description: "",
              environment: identity,
              overrides: {},
              modified: {},
              kind: "research",
            },
          ],
        }),
      );
      const appended: Record<string, string>[] = [];
      await page.route("**/api/v1/my-data/notebook", (route) => {
        appended.push(route.request().postDataJSON());
        return route.fulfill({
          json: {
            notebook: "notebooks/one.py",
            variable: "trades",
            added: true,
          },
        });
      });
      await page.goto(new URL("/data-sources/mine", page.url()).href);
      const card = page.getByRole("listitem", { name: dataset });
      await card.getByRole("button", { name: "Add to notebook" }).click();
      await card.getByText("Added as trades").waitFor();
      const targets = page.getByRole("complementary", { name: "Notebooks" });
      await card.dragTo(targets.locator(".ds-drop").first());
      await targets.getByText("Added as trades").waitFor();
      assert.equal(appended.length, 2);
      assert.equal(appended[1].notebook, "notebooks/one.py");
      await shot("mydata-new-1440");
      await page.route("**/api/v1/my-data/dataset?*", (route) =>
        route.fulfill({
          json: {
            item: { ...mine_, state: "missing" },
            format: "trades v1",
            terms: null,
            columns: [{ name: "price", type: "decimal128(38, 18)" }],
            rows: [["12345.000000000000000001"]],
            files: [
              {
                path: "/data/a.parquet",
                bytes: "2048",
                rows: "1",
                start: null,
                end: null,
              },
            ],
            versions: [
              {
                version: 1,
                created_at: "2026-01-02T00:00:00+00:00",
                adapter: "binance 0.1.0",
                made_from: [dataset + " v1"],
                files: 1,
                state: "missing",
              },
            ],
          },
        }),
      );
      await card.getByRole("link").click();
      await page.getByRole("heading", { name: dataset, level: 1 }).waitFor();
      await page.getByText("12345.000000000000000001").waitFor();
      await page.getByRole("button", { name: "Check again" }).waitFor();
      await page.getByRole("button", { name: "Remove…" }).click();
      await page.getByText("Your files stay on your computer.").waitFor();
      await shot("dataset-1440");
      await page.getByRole("button", { name: "Keep" }).click();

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
      await nav.getByRole("button", { name: "Unpin Get data" }).click();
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
