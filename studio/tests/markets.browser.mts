/** The stocks tab on an invented list. A proxy counts anything that tries to leave. */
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
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test("stocks and other markets", { timeout: 180_000 }, async () => {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  let outside = 0;
  const proxy = createServer((socket) => {
    outside++;
    socket.destroy();
  });
  await once(proxy.listen(0, "127.0.0.1"), "listening");
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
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
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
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
    await nav.getByRole("link", { name: "Instruments" }).click();

    // A tab without a list says so, offers one button and asks nobody.
    const tabs = page.getByRole("navigation", { name: "Markets" });
    await tabs.getByRole("button", { name: "Stocks" }).click();
    const get = page.getByRole("button", { name: "Get the list" });
    await get.waitFor();
    assert.equal(outside, 0);
    await get.click();
    await page.getByRole("alert").getByText("did not finish").waitFor();
    assert.ok(outside > 0);
    await get.waitFor();

    await promisify(execFile)(python, ["tests/markets_seed.py"], { env });
    outside = 0;
    await page.reload();
    const table = page.getByRole("table", { name: "Stocks" });
    await table.waitFor();
    await shot("stocks");

    // Two countries, and both are still there after a reload.
    const country = page.locator(".in-multi").first().locator("summary");
    await country.click();
    const choices = page.getByRole("group", { name: "Country" });
    await choices.getByRole("checkbox", { name: /^Japan/ }).check();
    await choices.getByRole("checkbox", { name: /^Germany/ }).check();
    await page.waitForURL(/country=Japan&country=Germany/);
    await page.reload();
    await table.getByText("7203.T").waitFor();
    await table.getByText("AAPL").waitFor({ state: "detached" });
    assert.equal(await country.innerText(), "Japan, Germany");

    await table.getByRole("button", { name: /SIE\.DE/ }).click();
    const details = page.getByRole("complementary", { name: "Details" });
    await details.getByText("Daily bars with volume").waitFor();
    await details.getByText(/May be out of date/).waitFor();
    await details.getByText("+2 listings").click();
    await shot("stock-details");
    await details.getByRole("button", { name: "Open in OpenBB" }).click();
    await details.getByText("comes from Yahoo").waitFor();
    await details.getByRole("button", { name: "Continue to OpenBB" }).click();
    const history = page.getByRole("region", { name: "Price history" });
    await history.getByRole("heading", { name: /SIE\.DE/ }).waitFor();

    // Coming back opens the tab that was left, as it was left.
    await nav.getByRole("link", { name: "Instruments" }).click();
    await table.waitFor();
    assert.ok(page.url().includes("country=Japan"));
    await page.getByLabel("Search a name, symbol or ISIN").fill("no such name");
    await page.getByText("Nothing matches these filters.").waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    // Forex points at no outside files, and an old address still opens Add data.
    await page.setViewportSize({ width: 1440, height: 1000 });
    await tabs.getByRole("button", { name: "Forex" }).click();
    await page.waitForURL(/market=forex/);
    await page.waitForLoadState("networkidle");
    assert.equal(await page.getByText("Dukascopy").count(), 0);
    await page.goto(new URL("/add-data?from=dukascopy", page.url()).href);
    await page.getByRole("heading", { name: "Add data", level: 1 }).waitFor();
    // Alpaca: the key is entered in one place, and nothing goes out on opening.
    await page.goto(new URL("/data-sources/alpaca", page.url()).href);
    await page.getByText("Works with Alpaca.").waitFor();
    assert.equal(await page.locator("input[type=password]").count(), 0);
    await page
      .getByRole("region", { name: "Your Alpaca key" })
      .getByRole("button", { name: "Connect" })
      .click();
    const steps = page.getByRole("region", { name: "Steps" });
    await steps.getByText("Do not share or publish this data.").waitFor();
    await steps.getByRole("button", { name: "Paste and connect" }).waitFor();
    await shot("alpaca");
    assert.equal(outside, 0);
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
