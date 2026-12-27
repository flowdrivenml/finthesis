import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const python = process.env.PYTHON || "../forge/.venv/bin/python";
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const env = {
  HOME: home,
  FINTHESIS_TEST_EMPTY: "1",
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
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
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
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
    cli("research", "init", "liquidity_research");
    cli("research", "init", "empty_study");
    for (const name of ["book_depth", "funding_cycles", "coverage_check"])
      cli(
        "research",
        "notebook",
        "liquidity_research",
        name,
        "--editor",
        "marimo",
      );
    cli(
      "research",
      "notebook",
      "liquidity_research",
      "spread_by_hour",
      "--editor",
      "jupyter",
    );
    const root = env.FINTHESIS_PROJECT_ROOT;
    const stored = (file: string) =>
      join(root, "research", "liquidity_research", "notebooks", file);
    const original = await readFile(stored("book_depth.py"), "utf8");
    const themes = async (name: string) => {
      for (const theme of ["dark", "light"]) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value;
        }, theme);
        for (const width of [1440, 1024, 390]) {
          await page.setViewportSize({ width, height: 900 });
          await snap(`${name}-${theme}-${width}`);
        }
      }
      await page.evaluate(() => {
        document.documentElement.dataset.theme = "dark";
      });
      await page.setViewportSize({ width: 1440, height: 900 });
    };
    await page.goto(address);
    await page.getByRole("link", { name: "Notebooks", exact: true }).click();
    const selected = page.getByRole("region", { name: "Selected notebook" });
    const card = (title: string) =>
      page.locator(".nb-card").filter({ hasText: title });
    await card("book depth").waitFor();
    assert.equal(await page.locator(".nb-card").count(), 4);
    await selected.getByText("Illustration", { exact: true }).waitFor();
    assert.equal(await selected.locator("svg text").count(), 0);

    // Keyboard only: focus a card and select it.
    await card("book depth").focus();
    await page.keyboard.press("Enter");
    await selected.getByRole("heading", { name: "book depth" }).waitFor();
    assert.equal(await card("book depth").getAttribute("aria-pressed"), "true");
    assert.equal(
      await selected.locator(".cover.large").getAttribute("data-art"),
      "depth",
    );
    await themes("notebooks");

    await page.getByLabel("Search notebooks").fill("funding");
    assert.equal(await page.locator(".nb-card").count(), 1);
    await page.getByLabel("Search notebooks").fill("nothing");
    await button("Clear filters").click();
    await page.getByLabel("Filter by editor").selectOption("jupyter");
    assert.equal(await page.locator(".nb-card").count(), 1);
    await page.getByLabel("Filter by editor").selectOption("");

    // The cover follows the name. Creating does not overwrite.
    await button("New notebook").click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Name", { exact: true }).fill("slippage_study");
    await dialog.getByText("Cover: Impact").waitFor();
    await dialog.getByLabel("Name", { exact: true }).fill("book_depth");
    await dialog
      .getByLabel("Project", { exact: true })
      .selectOption({ label: "Liquidity research" });
    await dialog.getByText("That file already exists").waitFor();
    await dialog.getByLabel("Name", { exact: true }).fill("trade_flow");
    await snap("new-notebook");
    await button("Create notebook").click();
    await selected.getByRole("heading", { name: "trade flow" }).waitFor();
    assert.ok((await readFile(stored("trade_flow.py"), "utf8")).length);

    // Edit keeps the reviewed, version-checked file actions.
    await card("coverage check").click();
    await selected.getByRole("button", { name: "Edit", exact: true }).click();
    const actions = page.getByRole("region", { name: "Notebook actions" });
    await actions.getByRole("button", { name: "Delete" }).click();
    assert.ok(
      await actions
        .getByRole("button", { name: "Delete notebook" })
        .isDisabled(),
    );
    await selected.getByRole("button", { name: "Edit", exact: true }).click();

    // Open, find it under running sessions, stop it.
    // A double-click selects and opens, even from another selection.
    const opening = page.waitForEvent("popup");
    await card("book depth").dblclick();
    const editor = await opening;
    await editor
      .locator(".cm-editor .cm-content")
      .first()
      .waitFor({ timeout: 45000 });
    await selected
      .getByRole("link", { name: "Return to notebook" })
      .waitFor({ timeout: 30000 });
    await page
      .getByRole("group", { name: "Running now" })
      .getByRole("button", { name: /book depth/ })
      .waitFor();
    await snap("notebook-running");
    await editor.close();
    page.once("dialog", (d) => void d.accept());
    await selected.getByRole("button", { name: "Stop", exact: true }).click();
    await selected.getByRole("button", { name: "Open notebook" }).waitFor();
    assert.equal(await readFile(stored("book_depth.py"), "utf8"), original);

    // JupyterLab: one server for the project, opened, returned to and stopped.
    await page.getByRole("button", { name: /^spread by hour/ }).click();
    const lab = page.context().waitForEvent("page", { timeout: 60000 });
    await selected.getByRole("button", { name: "Open notebook" }).click();
    const jupyter = await lab;
    await jupyter.locator(".jp-Notebook").first().waitFor({ timeout: 45000 });
    await selected
      .getByRole("link", { name: "Return to JupyterLab" })
      .waitFor({ timeout: 30000 });
    await jupyter.close();
    page.once("dialog", (d) => void d.accept());
    await selected.getByRole("button", { name: "Stop JupyterLab" }).click();
    await selected.getByRole("button", { name: "Open notebook" }).waitFor();

    // Projects: preview, cards, dashboard tabs.
    await page.getByRole("link", { name: "Projects", exact: true }).click();
    const project = page.getByRole("region", { name: "Selected project" });
    await page
      .getByRole("button", { name: /^Liquidity research/ })
      .first()
      .click();
    await project.getByRole("button", { name: "funding_cycles.py" }).click();
    await project.getByText("funding_cycles.py", { exact: true }).waitFor();
    await themes("projects");
    await page
      .getByRole("button", { name: /^Empty study/ })
      .first()
      .click();
    await project.getByText("This project has no notebooks yet.").waitFor();
    await button("Open Liquidity research").click();
    await page.getByRole("heading", { name: "Liquidity research" }).waitFor();
    await page.getByRole("heading", { name: "Research path" }).waitFor();
    assert.equal(await page.locator(".pj-path li").count(), 5);
    await themes("dashboard");
    const section = (name: string) =>
      page
        .getByRole("navigation", { name: "Project sections" })
        .getByRole("link", { name, exact: true });
    await section("Notebooks").click();
    await button("Open Lab").waitFor();
    await snap("dashboard-notebooks");
    await section("Environment").click();
    await button("Apply to project").waitFor();
    await section("Settings").click();
    await page.getByText("Project ID", { exact: true }).waitFor();
    await page.getByRole("button", { name: "All projects" }).click();

    // A scratch notebook needs no project, gets a chosen cover and can move.
    await button("New scratch notebook").click();
    const scratch = page.getByRole("dialog");
    await scratch.getByLabel("Name", { exact: true }).fill("quick_vwap");
    await scratch.getByText("Change cover", { exact: true }).click();
    await scratch.getByRole("button", { name: "Charts", exact: true }).click();
    await scratch.getByLabel("Drawing").selectOption("funding");
    await scratch.getByText("chosen by you").waitFor();
    await scratch
      .getByRole("button", { name: "Create notebook", exact: true })
      .click();
    await selected.getByRole("heading", { name: "quick vwap" }).waitFor();
    assert.equal(
      await selected.locator(".cover.large").getAttribute("data-topic"),
      "funding",
    );
    await selected.getByText("Scratchpad", { exact: true }).waitFor();
    // Change cover: nothing changes until Save.
    const change = async () => {
      await selected.getByRole("button", { name: "Change cover" }).click();
      return page.getByRole("dialog", { name: "Change cover" });
    };
    let editing = await change();
    await editing.getByRole("button", { name: "Choose for me" }).click();
    await editing.getByRole("button", { name: "Cancel" }).click();
    await selected.locator('.cover.large[data-topic="funding"]').waitFor();
    editing = await change();
    await editing.getByRole("button", { name: "Choose for me" }).click();
    await snap("change-cover");
    await editing.getByRole("button", { name: "Save cover" }).click();
    await selected.locator('.cover.large[data-art="tape"]').waitFor();
    editing = await change();
    await editing.getByRole("button", { name: "Rings", exact: true }).click();
    await editing.getByRole("button", { name: "Rose", exact: true }).click();
    await editing.getByLabel("Show the title on the cover").check();
    await editing.getByRole("button", { name: "Shuffle" }).click();
    await snap("change-cover-rings");
    // The whole project: asks first, and can be undone.
    const whole = editing.getByRole("button", {
      name: "Use this style for the whole project",
    });
    page.once("dialog", (d) => void d.dismiss());
    await whole.click();
    assert.equal(
      await editing.getByRole("button", { name: "Undo" }).count(),
      0,
    );
    page.once("dialog", (d) => void d.accept());
    await whole.click();
    await editing.getByRole("button", { name: "Undo" }).click();
    await whole.waitFor();
    page.once("dialog", (d) => void d.accept());
    await whole.click();
    await editing.getByRole("button", { name: "Close" }).click();
    await selected.locator('.cover.large[data-style="rings"]').waitFor();
    await selected.locator(".cover.large .cover-title").waitFor();
    // Your own picture: a damaged one is explained, a good one is shown.
    editing = await change();
    const chooser = editing.getByLabel("Your picture");
    await chooser.setInputFiles({
      name: "broken.png",
      mimeType: "image/png",
      buffer: Buffer.from("not a picture"),
    });
    await editing.getByText("That picture cannot be read.").waitFor();
    await chooser.setInputFiles({
      name: "large.png",
      mimeType: "image/png",
      buffer: Buffer.alloc(5 * 1024 * 1024 + 1),
    });
    await editing.getByText("That picture is over 5 MB.").waitFor();
    const made = await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 2400;
      canvas.height = 800;
      canvas.getContext("2d")!.fillRect(0, 0, 2400, 400);
      return canvas.toDataURL("image/png").split(",")[1];
    });
    await chooser.setInputFiles({
      name: "wide.png",
      mimeType: "image/png",
      buffer: Buffer.from(made, "base64"),
    });
    await editing.getByText("Press Save cover to keep it.").waitFor();
    await editing.getByRole("button", { name: "Save cover" }).click();
    const own = selected.locator('.cover.large[data-style="picture"] img');
    await own.waitFor();
    await page.waitForFunction(
      () =>
        document.querySelector<HTMLImageElement>(
          '.cover.large[data-style="picture"] img',
        )?.naturalWidth === 1200,
    );
    await snap("own-picture");
    editing = await change();
    await editing.getByRole("button", { name: "Rings", exact: true }).click();
    await editing.getByRole("button", { name: "Save cover" }).click();
    await selected.locator('.cover.large[data-style="rings"]').waitFor();
    await page.getByRole("link", { name: "Projects", exact: true }).click();
    const pad = page.getByRole("region", { name: "Scratchpad" });
    await pad.getByText("quick_vwap.py").waitFor();
    assert.equal(await page.locator(".pj-card").count(), 2);
    await themes("scratchpad");
    await pad
      .getByLabel("Move quick_vwap.py to project")
      .selectOption({ label: "Empty study" });
    await pad.getByText("quick_vwap.py").waitFor({ state: "detached" });
    await readFile(
      join(root, "research", "empty_study", "notebooks", "quick_vwap.py"),
    );

    // Whole-project templates: listed by Forge, previewed by name, then created.
    await page.getByRole("link", { name: "Templates", exact: true }).click();
    await page.getByRole("heading", { name: "Whole projects" }).waitFor();
    await page.getByRole("heading", { name: "Single notebooks" }).waitFor();
    await page.getByText("impact_curve.py").waitFor();
    await themes("templates");
    await button("Use Basis and carry").click();
    const starter = page.getByRole("dialog");
    await starter
      .getByText("Creates price_alignment.py, basis.py, funding.py.")
      .waitFor();
    await starter.getByLabel("Project name").fill("Carry study");
    await starter.getByText("Will be created as carry_study").waitFor();
    await themes("new-from-template");
    await starter
      .getByRole("button", { name: "Create project", exact: true })
      .click();
    await page.getByRole("heading", { name: "Carry study" }).waitFor();
    await readFile(
      join(root, "research", "carry_study", "notebooks", "funding.py"),
    );
    await page.getByRole("link", { name: "Projects", exact: true }).click();
    await page.getByRole("region", { name: "Start from a template" }).waitFor();
    await themes("projects-with-templates");

    await button("New project").click();
    await page.getByRole("dialog").getByLabel("Project name").fill("second");
    await snap("new-project");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Create project", exact: true })
      .click();
    await page.getByRole("heading", { name: "Second" }).waitFor();
    assert.deepEqual(failures, []);
    console.log("Verified the Notebooks and Projects pages and dashboard.");
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
