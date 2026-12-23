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
  FINTHESIS_TEST_EMPTY: process.env.FINTHESIS_TEST_EMPTY,
  PATH: process.env.PATH,
  PYTHONPATH: resolve(".."),
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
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
      await page.evaluate(() =>
        Promise.all(Array.from(document.images, (img) => img.decode())),
      );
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
    await page.goto(address);
    await page.getByText("Start with a notebook").waitFor();
    await page
      .getByText("Standard research", { exact: true })
      .first()
      .waitFor();
    await snap("fresh");
    await button("New project").click();
    await page.getByLabel("Project name", { exact: true }).fill("liquidity");
    await page
      .getByLabel("Description", { exact: true })
      .fill("Investigate depth and trade flow");
    await page.getByLabel("Include an initial notebook").check();
    await page.getByLabel("Notebook name", { exact: true }).fill("exploration");
    const empty = process.env.FINTHESIS_TEST_EMPTY === "1";
    if (!empty) {
      await page.getByLabel("Initial dataset").selectOption("Merged");
      await page
        .getByRole("combobox", { name: "Dataset", exact: true })
        .selectOption({ index: 1 });
      await page
        .getByRole("combobox", { name: "Stream", exact: true })
        .selectOption({ index: 1 });
      await button("Create project & review data").click();
      await page.getByText("Review initial dataset").waitFor();
      await page
        .getByText(/FinThesis instrument/)
        .first()
        .waitFor();
    }
    await snap("creator");
    const [editor] = await Promise.all([
      page.context().waitForEvent("page"),
      button("Create & open in marimo").click(),
    ]);
    await editor
      .getByText("import marimo as mo")
      .first()
      .waitFor({ timeout: 45000 });
    await editor.close();
    await page.getByRole("link", { name: "Return to notebook" }).waitFor();
    page.once("dialog", (d) => d.accept());
    await button("Stop").click();
    await button("Stop").waitFor({ state: "detached" });
    await page.getByRole("link", { name: "Home", exact: true }).click();
    await page.getByText("Continue researching").waitFor();
    await snap("home");
    for (const width of [320, 390, 768, 1024, 1366, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await snap("home-" + width);
    }
    await page.evaluate(() => {
      localStorage.theme = "light";
    });
    await page.reload();
    await page.getByText("Continue researching").waitFor();
    await page
      .getByText("Standard research", { exact: true })
      .first()
      .waitFor();
    await snap("light");
    await button("View all").click();
    await page.getByLabel("Filter by editor").selectOption("jupyter");
    await page.getByText("No notebooks match these filters.").waitFor();
    await page.getByLabel("Filter by editor").selectOption("marimo");
    await page.getByLabel("Filter by environment").selectOption("standard");
    await page.getByLabel("Filter by project").selectOption({ index: 1 });
    await page.getByText("exploration.py", { exact: true }).first().waitFor();
    assert.deepEqual(failures, []);
    console.log(
      "Created and opened project. Verified notebook, editor, responsive home and library filters.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
