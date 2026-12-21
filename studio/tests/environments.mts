// Run from studio/ with node tests/environments.mts after a full development
// installation and Studio build. Requires cached Python 3.13 and pytest in uv.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const python = process.env.PYTHON || "../forge/.venv/bin/python";
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const env = {
  HOME: home,
  PATH: process.env.PATH,
  PYTHONPATH: resolve(".."),
  FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
  UV_OFFLINE: "1",
  UV_CACHE_DIR: execFileSync("uv", ["cache", "dir"], {
    encoding: "utf8",
  }).trim(),
};
const child = spawn(python, ["tests/fixture.py"], {
  env,
  stdio: ["ignore", "pipe", "inherit"],
});
const exit = once(child, "exit");
try {
  const output = createInterface({ input: child.stdout });
  let address = "";
  for await (const line of output) {
    const prefix = "Open once (valid for 2 minutes): ";
    if (line.startsWith(prefix)) {
      address = line.slice(prefix.length);
      break;
    }
  }
  assert.ok(address);
  const cli = (...args: string[]) =>
    JSON.parse(
      execFileSync(python, ["-m", "forge.cli.main", "--json", ...args], {
        env,
        encoding: "utf8",
      }),
    );
  cli("research", "init", "liquidity");
  cli("research", "notebook", "liquidity", "analysis");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1366, height: 920 },
    });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(20000);
    await page.goto(address);
    await page.getByRole("link", { name: "Environments", exact: true }).click();
    await page.getByText("Dependencies verified").waitFor();
    assert.equal(await button("Install packages").count(), 0);
    await button("New environment").click();
    await page.getByLabel("Environment name").fill("signals");
    await page.getByLabel("Use only cached").check();
    await button("Create environment").click();
    await page.getByRole("heading", { name: "signals", exact: true }).waitFor();
    await page.getByLabel("Package names").fill("pytest");
    await button("Install packages").click();
    await button("Update").waitFor();
    await page.getByLabel("Search installed packages").fill("pytest");
    assert.equal(await page.locator("tbody tr").count(), 1);
    await page.getByLabel("Search installed packages").clear();
    await page.locator(".env-links summary").first().click();
    await page
      .getByLabel("Assign to project")
      .selectOption({ label: "liquidity" });
    await button("Assign environment").click();
    await page.getByText("Saved assignment to signals.").waitFor();
    const id = cli("research", "show", "liquidity").environment;
    assert.equal(
      id,
      cli("env", "list").find((e: { name: string }) => e.name === "signals").id,
    );
    await page
      .getByRole("combobox", { name: "Scope" })
      .selectOption("notebooks/analysis.ipynb");
    await button("Assign environment").click();
    await page
      .getByText("Notebook overrides · liquidity/analysis.ipynb")
      .waitFor();
    const download = page.waitForEvent("download");
    await button("Export lock").click();
    const lock = await (await download).path();
    for (const width of [1366, 1024, 390, 320]) {
      await page.setViewportSize({ width, height: 920 });
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      if (process.env.STUDIO_CAPTURE)
        await page.screenshot({
          path: join(
            process.env.STUDIO_CAPTURE,
            "environments-" + width + ".png",
          ),
          fullPage: true,
        });
    }
    await page.setViewportSize({ width: 1366, height: 920 });
    await button("Remove").click();
    await page.getByText(/Verified package changes · remove pytest/).waitFor();
    await button("New environment").click();
    await page.getByLabel("Environment name").fill("recreated");
    await page.getByLabel("Restore from a lock").setInputFiles(lock);
    await button("Restore environment").click();
    await page
      .getByRole("heading", { name: "recreated", exact: true })
      .waitFor();
    await button("Update").waitFor();
    assert.notEqual(
      cli("env", "list").find((e: { name: string }) => e.name === "recreated")
        .id,
      id,
    );
    await page.locator(".env-links summary").last().click();
    await page.getByLabel("Confirm environment name").fill("recreated");
    await button("Delete recreated").click();
    await page.getByRole("heading", { name: /^Standard research/ }).waitFor();
    assert.equal(cli("env", "list").length, 2);
    assert.deepEqual(errors, []);
    console.log(
      "Created and assigned an environment, changed packages, restored its lock and confirmed deletion.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
