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
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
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
    assert.equal(await button("Review changes").count(), 0);
    await button("New environment").click();
    await page.getByLabel("Environment name").fill("signals");
    await page.getByLabel("Use only cached").check();
    await button("Create environment").click();
    await page.getByRole("heading", { name: "signals", exact: true }).waitFor();
    const shot = async (name: string) => {
      if (process.env.STUDIO_CAPTURE)
        await page.screenshot({
          path: join(process.env.STUDIO_CAPTURE, name + ".png"),
          fullPage: true,
        });
    };
    await page.getByLabel("Offline · cached").check();
    const input = page.getByLabel("Package names");
    // Keyboard: suggestions from the curated list while offline.
    await input.fill("pan");
    await page
      .getByRole("option", { name: /pandas/ })
      .first()
      .waitFor();
    await shot("package-autocomplete");
    await input.press("ArrowDown");
    await input.press("Escape");
    assert.equal(await page.getByRole("listbox").count(), 0);
    await input.fill("pytest>=8,<99, ruff");
    await button("Add").click();
    const pending = page.getByRole("list", { name: "Pending changes" });
    assert.equal(await pending.getByRole("listitem").count(), 2);
    assert.equal(
      await page.getByLabel("Requirement for pytest").inputValue(),
      "pytest>=8,<99",
    );
    await button("Review changes").click();
    const plan = page.getByLabel("Dependency preview");
    await plan
      .getByRole("table", { name: "Requirement changes" })
      .getByRole("cell", { name: "pytest<99,>=8" })
      .waitFor();
    await plan.getByText(/ruff .* is already installed and managed/).waitFor();
    await shot("dependency-preview");
    // Editing a selection invalidates the reviewed plan.
    await page.getByLabel("Requirement for pytest").fill("pytest");
    assert.equal(await plan.count(), 0);
    await page.getByLabel("Requirement for pytest").fill("pytest>=8,<99");
    await button("Review changes").click();
    await button("Apply reviewed changes").click();
    await button("Update").waitFor();
    // Updating from the installed list keeps the saved range.
    await button("Update").click();
    assert.equal(
      await page.getByLabel("Requirement for pytest").inputValue(),
      "pytest<99,>=8",
    );
    await button("Review changes").click();
    await plan.waitFor();
    assert.equal(await plan.getByLabel("Requirement changes").count(), 0);
    await button("Clear selection").click();
    await input.fill("scipy");
    await page.getByLabel("Management filter").selectOption("protected");
    assert.ok((await page.locator("tbody tr").count()) > 0);
    assert.equal(await button("Remove").count(), 0);
    await page.getByLabel("Management filter").selectOption("user");
    assert.equal(await page.locator("tbody tr").count(), 1);
    await shot("installed-filtering");
    await page.getByLabel("Management filter").selectOption("all");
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
    // Selecting a row action keeps what was typed in the search field.
    assert.equal(await input.inputValue(), "scipy");
    await button("Review changes").click();
    await button("Apply reviewed changes").click();
    await page.getByText("Applied the reviewed uv package plan.").waitFor();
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
