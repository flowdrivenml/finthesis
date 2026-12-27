/** The News page on saved made-up items. No network. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test("read, filter and follow on News", { timeout: 120_000 }, async () => {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_EMPTY: "1",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
    PYTHONPATH: resolve(".."),
    FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
    UV_OFFLINE: "1",
    // Nothing may leave this computer: any request would fail here.
    HTTPS_PROXY: "http://127.0.0.1:9",
    NO_PROXY: "127.0.0.1,localhost",
  };
  // The fixture creates the workspace, so the items are stored once it is up.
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
    await promisify(execFile)(python, ["tests/news_seed.py"], { env });
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
      timezoneId: "Europe/Sofia",
    });
    page.setDefaultTimeout(15_000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
        });
    };
    await page.goto(address);
    await page.getByRole("link", { name: "News", exact: true }).click();
    const feed = page.getByRole("region", { name: "News feed" });
    const rows = feed.locator("li");
    await rows.first().waitFor();
    assert.equal(await rows.count(), 3);
    // Markup in a title stays text.
    await feed.getByText("<b>Made-up</b> delisting of XYZUSDT").waitFor();
    await page.getByText("Collecting is off.").waitFor();
    await shot("news-1440");

    await feed.getByText("Made-up listing of ABCUSDT").click();
    const detail = page.getByRole("article", { name: "Selected item" });
    // 09:00 UTC, shown in the reader's time with UTC kept beside it.
    await detail
      .getByText(/11:00 your time/)
      .first()
      .waitFor();
    await detail.getByText("2026-03-10 09:00:00 UTC").waitFor();
    assert.equal(
      await detail
        .getByRole("link", { name: "Read it at the source" })
        .getAttribute("href"),
      "https://example.test/listing",
    );
    // No trades are stored here, and the chart says so instead of drawing.
    await detail.getByText("No trade data for ABCUSDT").waitFor();
    await detail.getByRole("button", { name: "Follow ABCUSDT" }).click();
    await page
      .getByRole("button", { name: "Stop following ABCUSDT" })
      .waitFor();
    await shot("news-detail-1440");

    await page.getByLabel("Type").selectOption("Speech");
    // The speech was listed already, so wait for the others to go.
    await feed
      .getByText("Made-up listing of ABCUSDT")
      .waitFor({ state: "detached" });
    assert.equal(await rows.count(), 1);
    await page.getByLabel("Type").selectOption("");
    await page.getByLabel("Search news").fill("nothing like this");
    await feed.getByText("Nothing matches.").waitFor();
    await page.getByLabel("Search news").fill("");

    // Keyboard only: open a row.
    await rows.first().getByRole("button").focus();
    await page.keyboard.press("Enter");
    await detail.waitFor();

    await page.setViewportSize({ width: 390, height: 844 });
    await shot("news-detail-390");
    await detail.getByRole("button", { name: "Close" }).click();
    await rows.first().waitFor();
    await page.getByText("Sources", { exact: true }).click();
    // The box changes when the answer arrives.
    await page.getByRole("checkbox", { name: "Bybit" }).click();
    await page
      .getByRole("checkbox", { name: "Bybit", checked: false })
      .waitFor();
    await page.getByRole("checkbox", { name: "Binance" }).waitFor();
    await page.getByLabel("Contact email for SEC").waitFor();
    await page.getByLabel("FRED API key").fill("abc123");
    await page.getByLabel("FRED API key").press("Enter");
    await page.getByText("A key is saved.").waitFor();
    await shot("news-sources-390");
    await page.getByRole("button", { name: "Remove key" }).click();

    // Save what is listed, then start the notebook from it.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByText("Save as dataset", { exact: true }).click();
    const save = page.locator(".news-save");
    await page.getByLabel("Dataset name").fill("listings");
    await save.getByRole("button", { name: "Save", exact: true }).click();
    await page.getByText(/Saved \d+ items/).waitFor();
    await page.getByRole("button", { name: /Create a project/ }).waitFor();
    await shot("news-saved-1440");
    await shot("news-390");
    assert.ok(
      (await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      )) <= 1,
    );
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
  }
});
