/** Get data on a saved instrument list. A proxy counts anything that tries to leave. */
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

test("choose trades and get them", { timeout: 180_000 }, async () => {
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
    await promisify(execFile)(python, ["tests/instruments_seed.py"], { env });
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
    await nav.getByRole("link", { name: "Get data" }).click();
    await page.getByRole("heading", { name: "Get data" }).waitFor();
    const kinds = page.getByRole("navigation", { name: "Kind of data" });
    assert.equal(
      await kinds
        .getByRole("button", { name: /Every trade/ })
        .getAttribute("aria-pressed"),
      "true",
    );
    await page.getByText("Choose an instrument to get its data.").waitFor();

    await page.getByRole("searchbox", { name: "Instruments" }).fill("btc usdt");
    const matches = page.getByRole("list", { name: "Matching instruments" });
    await matches
      .getByRole("button", { name: /^BTC\/USDT perpetual \d/ })
      .click();
    await page.waitForURL(/i=BTC/);
    const sources = page.getByRole("region", { name: "Sources" });
    const okx = sources.getByRole("listitem", { name: "OKX" });
    await okx.getByText("files by family").waitFor();
    await page.getByRole("button", { name: "Last 7 days" }).click();
    await page.waitForURL(/from=\d{4}/);
    await page.getByRole("radio", { name: "Just download" }).check();

    // The choices are in the address and survive a reload.
    await page.reload();
    await page
      .getByRole("button", { name: "Remove BTC/USDT perpetual" })
      .waitFor();
    assert.ok(
      await page.getByRole("radio", { name: "Just download" }).isChecked(),
    );
    // Nothing has left this computer yet.
    assert.equal(outside, 0);
    await shot("get-data-dark");

    // No source can be reached here; the line says so and can be continued.
    await sources
      .getByRole("listitem", { name: "Bybit" })
      .getByRole("button", { name: "Get", exact: true })
      .click();
    const downloads = page.getByRole("region", { name: "Downloads" });
    await downloads.getByRole("button", { name: "Continue" }).waitFor();
    assert.ok(outside > 0);
    await shot("get-data-failed");
    await downloads.getByRole("button", { name: "Clear" }).click();
    await downloads.waitFor({ state: "detached" });

    await page.evaluate(
      () => (document.documentElement.dataset.theme = "light"),
    );
    await shot("get-data-light");

    // Old links still open the source pages.
    await page.goto(new URL("/data-sources/mine", page.url()).href);
    await page.getByRole("heading", { name: "My data" }).first().waitFor();
    await page.goto(new URL("/data-sources", page.url()).href);
    await page.getByRole("heading", { name: "Get data" }).waitFor();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(
      new URL("/get-data?i=BTC%7CUSDT%7Cspot%7C%7C", page.url()).href,
    );
    await page.getByRole("button", { name: "Remove BTC/USDT spot" }).waitFor();
    await fits();
    await shot("get-data-narrow");
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
