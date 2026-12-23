// Run from studio/ with node tests/canonical.mts after a full development
// installation and Studio build (needs .bin/finthesis-normalize).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const child = spawn(
  process.env.PYTHON || "../forge/.venv/bin/python",
  ["tests/fixture.py"],
  {
    env: {
      HOME: home,
      PATH: process.env.PATH,
      PYTHONPATH: resolve(".."),
      FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
      FINTHESIS_ENGINE_BINARY: resolve("../.bin/finthesis-normalize"),
      FINTHESIS_TEST_RECORDING: "1",
      FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
    },
    stdio: ["ignore", "pipe", "inherit"],
  },
);
const exit = once(child, "exit");
try {
  let address = "";
  let recording = "";
  for await (const line of createInterface({ input: child.stdout })) {
    if (line.startsWith("Recording: ")) recording = line.slice(11);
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
      viewport: { width: 1366, height: 768 },
    });
    page.setDefaultTimeout(20000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(address);
    // Schemas is not pinned by default, so it is reached through All tools.
    await page.getByRole("link", { name: "All tools", exact: true }).click();
    await page.getByRole("button", { name: "Schemas", exact: true }).click();
    const register = page.getByRole("button", { name: "Register recording" });
    await register.waitFor();
    await page.getByLabel("Recording path").fill(recording);
    assert.equal(await register.isDisabled(), true);
    await page.getByRole("button", { name: "Inspect recording" }).click();
    const evidence = page.getByRole("status").filter({ hasText: "bytes" });
    await evidence.waitFor();
    // Changed inputs hide evidence gathered for the previous interpretation.
    await page.getByLabel("Delimiter").fill(";");
    assert.equal(await evidence.count(), 0);
    await page.getByLabel("Delimiter").fill(",");
    await page.getByLabel("Search catalogue instrument").fill("BTCUSDT");
    const matches = page.getByRole("group", { name: "Matching instruments" });
    await matches.getByRole("button").first().waitFor();
    assert.equal(await matches.getByRole("button").count(), 2);
    assert.equal(await register.isDisabled(), true);
    await matches
      .getByRole("button", { name: "BTCUSDT · Bybit · Linear · Perpetual" })
      .click();
    await register.click();
    await page.getByText(/Recording \d+ registered\./).waitFor();
    await page
      .getByRole("cell", { name: "BTCUSDT · Bybit · Linear · Perpetual" })
      .waitFor();
    assert.deepEqual(errors, []);
    console.log(
      "Registered a recording against an explicitly chosen instrument.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
