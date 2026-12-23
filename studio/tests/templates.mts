import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const python = process.env.PYTHON || "../forge/.venv/bin/python";
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const env = {
  HOME: home,
  FINTHESIS_TEST_EMPTY: "1",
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
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 960 },
    });
    const failures: string[] = [];
    page.on("pageerror", (err) => failures.push(err.message));
    page.setDefaultTimeout(18000);
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const snap = async (name: string) => {
      await page.evaluate(() => document.fonts.ready);
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
          fullPage: true,
        });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        name,
      );
    };
    const cli = (...args: string[]) =>
      execFileSync(python, ["-m", "forge.cli.main", "--json", ...args], {
        env,
        encoding: "utf8",
      });
    cli("research", "init", "liquidity");
    await page.goto(address);
    await page
      .getByLabel("Research project", { exact: true })
      .selectOption({ label: "liquidity" });
    const gallery = page.getByRole("link", { name: "Templates", exact: true });
    await gallery.click();
    await button("Use template").waitFor();
    await snap("gallery");
    for (const width of [320, 390, 768, 1024, 1366]) {
      await page.setViewportSize({ width, height: 900 });
      await snap("templates-" + width);
    }
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.getByLabel("Filter by editor").selectOption("jupyter");
    await page.getByRole("heading", { name: "Jupyter exploration" }).waitFor();
    await page.getByLabel("Filter by editor").selectOption("marimo");
    const find = (name: string) =>
      page
        .locator(".gallery-card")
        .filter({ has: page.getByText(name, { exact: true }) });
    await find("Dataset inspection").click();
    await button("Duplicate").click();
    const publish = async () => {
      await button("Review template").click();
      await button("Publish template").click();
      await button("New template").waitFor();
    };
    await publish();
    await find("dataset-inspection-copy").click();
    await button("Rename").click();
    await page.getByLabel("New template name").fill("copy");
    await button("Save name").click();
    await find("copy").click();
    await button("Delete").click();
    await button("Confirm deletion").click();
    await find("copy").waitFor({ state: "detached" });
    await button("New template").click();
    await page.getByLabel("Template name").fill("personal");
    const opening = page.waitForEvent("popup");
    await button("Create and open draft").click();
    const tab = await opening;
    await tab
      .locator(".cm-editor .cm-content")
      .first()
      .waitFor({ timeout: 45000 });
    assert.match(await tab.title(), /template-personal.*\.py/);
    await tab.close();
    await publish();
    await find("personal").click();
    await button("Use template").click();
    await page
      .locator(
        "select:has(option:checked:text-is('workspace:research/notebooks/personal@1.0.0'))",
      )
      .waitFor();
    await page.getByLabel("Notebook name", { exact: true }).fill("signal");
    await button("Create notebook").click();
    await button("Create notebook").waitFor({ state: "detached" });
    const path = join(
      env.FINTHESIS_PROJECT_ROOT,
      "research",
      "liquidity",
      "notebooks",
      "signal.py",
    );
    const original = await readFile(path, "utf8");
    assert.ok(original.includes("workspace:research/notebooks/personal@1.0.0"));
    await page
      .getByLabel("Search notebooks", { exact: true })
      .fill("signal.py");
    await snap("published");
    await button("Manage notebook").click();
    await page
      .getByRole("button", { name: "Save as Template", exact: true })
      .click();
    await page.getByLabel("Template name").fill("signals");
    await page.getByRole("combobox", { name: "Scope" }).selectOption("project");
    await publish();
    await find("signals").waitFor();
    assert.equal(await readFile(path, "utf8"), original);
    cli(
      "template",
      "validate",
      "project:signals",
      "--project",
      "liquidity",
      "--editor",
      "marimo",
    );
    assert.deepEqual(failures, []);
    console.log(
      "Verified template discovery, responsive gallery, editable draft, publication, use, Save as Template, rename and deletion.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
