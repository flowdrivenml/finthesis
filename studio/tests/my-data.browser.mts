/** My data on invented datasets. A proxy counts anything that tries to leave. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

type Studio = {
  page: Page;
  home: string;
  /** Requests that tried to leave this computer. */
  outside: () => number;
  seed: (...args: string[]) => Promise<string[]>;
  shot: (name: string) => Promise<void>;
  themes: (name: string) => Promise<void>;
  fits: () => Promise<void>;
  go: (path: string) => Promise<unknown>;
};

async function studio(work: (studio: Studio) => Promise<void>) {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  let left = 0;
  const proxy = createServer((socket) => {
    left++;
    socket.destroy();
  });
  await once(proxy.listen(0, "127.0.0.1"), "listening");
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
    FINTHESIS_TEST_EMPTY: "1",
    PYTHONPATH: resolve(".."),
    FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
    UV_OFFLINE: "1",
    HTTPS_PROXY: "http://127.0.0.1:" + (proxy.address() as AddressInfo).port,
    NO_PROXY: "127.0.0.1,localhost",
  };
  const child = spawn(python, ["tests/fixture.py"], {
    env,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const exit = once(child, "exit");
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
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1240 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(15_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        await page.evaluate(() => document.fonts.ready);
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      await page.goto(address);
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      await work({
        page,
        home,
        outside: () => left,
        seed: async (...args) =>
          (
            await promisify(execFile)(
              python,
              ["tests/my_data_seed.py", ...args],
              { env },
            )
          ).stdout
            .trim()
            .split("\n"),
        shot,
        themes: async (name) => {
          for (const theme of ["light", "dark"]) {
            await page.evaluate(
              (value) => (document.documentElement.dataset.theme = value),
              theme,
            );
            await shot(`${name}-${theme}`);
          }
        },
        fits: async () =>
          assert.ok(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          ),
        go: (path) => page.goto(new URL(path, page.url()).href),
      });
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
    }
  } finally {
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
}

test("the list, its groupings and filters", { timeout: 110_000 }, () =>
  studio(async ({ page, seed, shot, themes, fits, go, outside }) => {
    const nav = page.getByRole("navigation", { name: "Workspace" });
    await nav.getByRole("link", { name: "My data" }).click();
    await page.getByText("Nothing here yet.").waitFor();
    await shot("empty");
    await seed();
    await page.reload();
    const btc = page.getByRole("region", { name: "BTC/USDT perpetual" });
    const trades = btc.getByRole("button", { name: /Trades, Binance/ });
    await trades.getByText("179 of 181 days").waitFor();
    assert.match(
      (await trades.getAttribute("aria-label"))!,
      /2 days missing, Original only, 21\.3 GB/,
    );
    await page.getByText("1 set has missing days.").waitFor();
    // Weekends are not missing, nor a day the source did not have.
    await page.getByText("4 days", { exact: true }).waitFor();
    assert.equal(await page.locator(".md-lines .md-gap").count(), 1);
    await themes("market");

    const total = await page.getByText(/ used, /).textContent();
    const by = page.getByRole("group", { name: "Group by" });
    for (const name of ["Kind of data", "Source", "Project"]) {
      await by.getByRole("button", { name }).click();
      await shot("by-" + name.toLowerCase().replaceAll(" ", "-"));
    }
    // Used in two projects: under both, and counted once.
    assert.equal(
      await page.getByRole("button", { name: /Trades, Binance/ }).count(),
      2,
    );
    assert.equal(await page.getByText(/ used, /).textContent(), total);

    // The filters work together, are in the address and survive a reload.
    await page.getByLabel("Any source").selectOption("Binance");
    await page.getByLabel("Any state").selectOption("Missing days");
    await page.getByLabel("Has data on").fill("2026-03-13");
    await page.waitForURL(
      /by=project&source=binance&state=gaps&day=2026-03-13/,
    );
    await page.reload();
    await page.getByText("1 of 8 shown").waitFor({ state: "attached" });
    await shot("filters");
    await page.getByLabel("Has data on").fill("2026-03-14");
    await page.getByText("Nothing matches these filters.").waitFor();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.waitForURL(/\/my-data\?by=project$/);
    await page.goBack();
    await page.getByText("Nothing matches these filters.").waitFor();
    await by.getByRole("button", { name: "Market" }).click();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByLabel("Search my data").fill("bybit bars");
    await page.getByText("1 of 8 shown").waitFor({ state: "attached" });
    await page.getByLabel("Search my data").fill("");
    await page.getByText("8 of 8 shown").waitFor({ state: "attached" });

    // With the keyboard: a row, then the next one.
    await btc.getByRole("button", { name: /Funding/ }).focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await page.waitForURL(/open=raw\/binance\/linear\/btcusdt\/order-book/);
    const focused = () =>
      page.evaluate(() => document.activeElement?.getAttribute("aria-label"));
    assert.match((await focused())!, /Order book/);

    // An old address opens the same dataset, also by its standard format.
    await go("/data-sources/mine/canonical/bybit/linear/ethusdt/trades");
    await page.waitForURL(/\/my-data\?open=canonical\/bybit/);
    await page
      .getByRole("button", {
        name: /ETH\/USDT perpetual, Trades/,
        pressed: true,
      })
      .waitFor();

    // Narrow: the list alone, then the chosen dataset alone.
    await page.setViewportSize({ width: 390, height: 844 });
    await go("/my-data");
    await trades.waitFor();
    await fits();
    await shot("narrow");
    await trades.click();
    await page.getByRole("button", { name: "Back to the list" }).waitFor();
    assert.equal(await trades.isVisible(), false);
    await fits();
    await page.getByRole("button", { name: "Back to the list" }).click();
    await trades.waitFor();
    assert.equal(outside(), 0);
  }),
);

test("two thousand datasets stay quick", { timeout: 110_000 }, () =>
  studio(async ({ page, seed, go }) => {
    await seed("2000");
    await go("/my-data");
    const status = page.getByText("2008 of 2008 shown");
    await status.waitFor({ state: "attached" });
    const took = async (work: () => Promise<unknown>) => {
      const began = performance.now();
      await work();
      return performance.now() - began;
    };
    const filter = await took(async () => {
      await page.getByLabel("Any source").selectOption("Kraken");
      await page.getByText("2000 of 2008 shown").waitFor({ state: "attached" });
    });
    const group = await took(async () => {
      await page.getByRole("button", { name: "Kind of data" }).click();
      await page.getByRole("region", { name: "Trades" }).waitFor();
    });
    // Generous for a busy computer; each takes a fraction of a second.
    assert.ok(filter < 3000 && group < 3000, `${filter} ${group}`);
    await page.getByRole("button", { name: "Show 200 more" }).click();
    assert.equal(await page.locator(".md-row").count(), 400);
  }),
);
