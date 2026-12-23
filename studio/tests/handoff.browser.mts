import { verifyMarkets } from "./markets.mts";
import { adminChecks } from "./admin.mts";
import { workflows } from "./workflows.mts";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium, firefox, type Page } from "playwright";

const start = "1793059200000000001",
  end = "1793059200000000002";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

async function select(page: Page) {
  assert.equal(await button(page, "Try synthetic data").count(), 0);
  await page.getByRole("link", { name: "Datasets", exact: true }).click();
  const row = page.locator(".ds-table tbody tr").first();
  await row.click();
  await page.locator("#stream").waitFor();
  await page.getByRole("button", { name: /^Filters/ }).click();
  await page.locator('select[name="kind"]').selectOption("trades");
  await button(page, "Apply filters").click();
  await row.click();
  await page.locator("#stream").selectOption({ index: 1 });
  await page.getByRole("button", { name: /time range/i }).click();
  await page.getByLabel("Start · inclusive").fill(start);
  await page.getByLabel("End · exclusive").fill(end);
  await button(page, "Apply to selection").click();
  await page.getByText("1 physical row · at most 50 returned").waitFor();
  await page.getByText("9007199254741002", { exact: true }).waitFor();
  const region = page.getByRole("region", { name: "Preview rows" });
  await region.evaluate((el) => {
    el.scrollLeft = 70;
  });
  assert.equal(await region.evaluate((el) => el.scrollLeft), 70);
}

test(
  "review exact synthetic data, create and reopen both notebook formats",
  { timeout: 180000 },
  async (t) => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const root = join(home, "empty checkout");
    const python = (args: string[]) =>
      spawn(process.env.PYTHON || "../forge/.venv/bin/python", args, {
        env: {
          HOME: home,
          // Capture Python's desktop dispatch in this child only. The browser
          // below follows the URL in a fresh, unauthenticated context.
          BROWSER: "echo %s",
          PATH: process.env.PATH,
          PYTHONPATH: resolve(".."),
          FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
          FINTHESIS_PROJECT_ROOT: root,
        },
        stdio: ["ignore", "pipe", "inherit"],
      });
    const server = python(["tests/fixture.py"]);
    const exit = once(server, "exit");
    t.after(async () => {
      server.kill("SIGINT");
      await exit;
      await rm(home, { recursive: true, force: true });
    });
    async function redirect(child: typeof server, prefix = "") {
      const output = createInterface({ input: child.stdout })[
        Symbol.asyncIterator
      ]();
      for (;;) {
        const { value, done } = await output.next();
        assert.ok(!done, "Studio stopped unexpectedly");
        if (value.startsWith(prefix + "http://127.0.0.1:")) {
          const url = value.slice(prefix.length);
          assert.ok(url.startsWith("http://127.0.0.1:"));
          return url;
        }
      }
    }
    const browser = await (
      process.env.BROWSER_FAMILY === "firefox" ? firefox : chromium
    ).launch();
    t.after(() => browser.close());
    const context = await browser.newContext({
      viewport: { width: 1366, height: 880 },
    });
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.name));
    page.on("response", (response) => {
      if (response.status() >= 400)
        errors.push(new URL(response.url()).pathname + " " + response.status());
    });
    await page.goto(
      await redirect(server, "Open once (valid for 2 minutes): "),
    );
    await verifyMarkets(page);
    await select(page);
    const cli = (...args: string[]) =>
      python(["-m", "forge.cli.main", ...args]);
    const reconnect = cli("studio", "--testing");
    const complete = once(reconnect, "exit");
    const fresh = await browser.newPage();
    await fresh.goto(await redirect(reconnect));
    await fresh.getByRole("link", { name: "Notebooks", exact: true }).waitFor();
    assert.equal(new URL(fresh.url()).origin, new URL(page.url()).origin);
    assert.ok(!fresh.url().includes("_start"));
    await fresh.close();
    assert.equal((await complete)[0], 0);
    const source = page.url();
    const dialog = page.getByRole("dialog");
    for (const [editor, serverName, ext] of [
      ["marimo", "marimo", "py"],
      ["JupyterLab", "lab", "ipynb"],
    ]) {
      await button(page, "Use in Research").click();
      const environment = dialog.getByLabel("Notebook environment");
      assert.equal(await environment.inputValue(), "marimo");
      if (editor === "marimo") {
        await dialog.getByLabel("Project name").fill("Liquidity");
        await button(page, "Create project").click();
      } else {
        await environment.selectOption("jupyter");
      }
      const name = "inspect_" + ext;
      const filename = name + "." + ext;
      await dialog.getByLabel("Notebook name").fill(name);
      let release!: () => void;
      const pending = new Promise<void>((resolve) => {
        release = resolve;
      });
      await page.route(
        "**/research/selections/preview",
        async (route) => {
          await pending;
          await route.continue();
        },
        { times: 1 },
      );
      await button(page, "Review selection").click();
      try {
        await dialog.locator("fieldset:disabled").waitFor();
        assert.ok(await environment.isDisabled());
        assert.ok(await dialog.getByLabel("Research project").isDisabled());
        assert.ok(await dialog.getByLabel("Notebook name").isDisabled());
      } finally {
        release();
      }
      await dialog
        .getByText("research/Liquidity/notebooks/" + filename)
        .waitFor();
      assert.match(
        await dialog.innerText(),
        /00:00:00\.000000001Z\s+< 2026-10-27 00:00:00\.000000002Z/,
      );
      const opened = () =>
        page.waitForResponse(
          (r) => r.url().endsWith("/" + serverName + "/open"),
          { timeout: 60000 },
        );
      const first = opened();
      const popup = context.waitForEvent("page");
      await button(page, "Create & open in " + editor).click();
      const initial = await (await first).json();
      assert.equal(initial.state, "ready");
      assert.ok(initial.instance);
      const notebook = await popup;
      notebook.setDefaultTimeout(30000);
      if (ext === "py") {
        await notebook.getByText("import marimo as mo").first().waitFor();
        assert.equal(await notebook.title(), filename);
      } else {
        await notebook
          .locator(".jp-Notebook")
          .getByText("_forge_reopen", { exact: false })
          .first()
          .waitFor();
        await notebook
          .getByText("FinThesis Research", { exact: true })
          .first()
          .waitFor();
        assert.ok(new URL(notebook.url()).pathname.endsWith("/" + filename));
      }
      assert.ok(notebook.url().startsWith("http://127.0.0.1:"));
      assert.ok(!notebook.url().includes("token="));
      await notebook.close();
      const reopen = context.waitForEvent("page");
      const again = opened();
      await button(page, "Open existing notebook").click();
      assert.equal((await (await again).json()).instance, initial.instance);
      const next = await reopen;
      await next
        .locator(ext === "py" ? ".cm-editor" : ".jp-Notebook")
        .first()
        .waitFor();
      await next.close();
      const file = await readFile(
        join(root, "research/Liquidity/notebooks", filename),
        "utf8",
      );
      assert.ok(file.includes(start) && file.includes(end));
      if (ext === "ipynb") {
        for (const cell of JSON.parse(file).cells.filter(
          (c: { cell_type: string }) => c.cell_type === "code",
        )) {
          assert.equal(cell.execution_count, null);
          assert.deepEqual(cell.outputs, []);
        }
      }
      await button(page, "Close review").click();
      await page.reload();
      await page.getByRole("region", { name: "Preview rows" }).waitFor();
      assert.equal(page.url(), source);
      assert.equal(
        await page.locator('select[name="kind"]').inputValue(),
        "trades",
      );
      await page.getByRole("button", { name: /time range/i }).click();
      assert.equal(
        await page.getByLabel("Start · inclusive").inputValue(),
        start,
      );
      assert.equal(await page.getByLabel("End · exclusive").inputValue(), end);
      await button(page, "Close").click();
      assert.equal(
        await page
          .getByRole("region", { name: "Preview rows" })
          .evaluate((el) => el.scrollLeft),
        70,
      );
      assert.equal(
        await page.locator("header select option:checked").innerText(),
        "Liquidity",
      );
      console.log(
        editor,
        "created, opened, reused one managed instance and restored Studio selection",
      );
    }
    await page.keyboard.press("Control+k");
    await page.getByRole("dialog").getByRole("combobox").fill("Notebooks");
    await page.keyboard.press("Enter");
    const running = page.getByRole("group", { name: "Running now" });
    const selected = page.getByRole("region", { name: "Selected notebook" });
    await running.getByRole("button", { name: /^inspect py/ }).click();
    const [reopened] = await Promise.all([
      context.waitForEvent("page"),
      selected.getByRole("link", { name: "Return to notebook" }).click(),
    ]);
    await reopened.getByText("import marimo as mo").first().waitFor();
    assert.equal(await reopened.title(), "inspect_py.py");
    await reopened.close();
    page.once("dialog", (d) => d.accept());
    await selected.getByRole("button", { name: "Stop", exact: true }).click();
    await selected
      .getByRole("button", { name: "Stop", exact: true })
      .waitFor({ state: "detached" });
    await running.getByRole("button", { name: /JupyterLab/ }).click();
    await page.getByRole("button", { name: /^inspect ipynb/ }).click();
    page.once("dialog", (d) => d.accept());
    await selected.getByRole("button", { name: "Stop JupyterLab" }).click();
    await running.waitFor({ state: "detached" });
    await page.goBack();
    await page.getByRole("region", { name: "Preview rows" }).waitFor();
    await page.getByLabel("Research project").selectOption("");
    await page.locator(".ds-table tbody tr").first().click();
    await page.locator("#stream").waitFor();
    assert.equal(await page.locator("#stream").inputValue(), "");
    await page.getByRole("button", { name: /time range/i }).click();
    assert.equal(await page.getByLabel("Start · inclusive").inputValue(), "");
    await button(page, "Close").click();
    await page.getByRole("link", { name: "Notebooks", exact: true }).click();
    await page.getByLabel("Filter by editor").selectOption("marimo");
    assert.equal(
      await page.getByRole("button", { name: /^inspect ipynb/ }).count(),
      0,
    );
    await page.getByRole("button", { name: /^inspect py/ }).click();
    await selected.getByRole("button", { name: "Open notebook" }).waitFor();
    await page.getByRole("button", { name: "New notebook" }).click();
    await dialog.getByLabel("Name", { exact: true }).fill("plain");
    await dialog.getByLabel("Editor", { exact: true }).selectOption("jupyter");
    await button(page, "Create notebook").click();
    await selected.getByRole("heading", { name: "plain" }).waitFor();
    await page.goto(new URL("/projects", page.url()).href);
    await page.getByText("Tools", { exact: true }).click();
    await page.getByLabel("Template scope").selectOption("bundle");
    await page
      .getByLabel("Project files, one per line")
      .fill("notebooks/plain.ipynb");
    await page.getByLabel("Template name", { exact: true }).fill("starter");
    await button(page, "Save template").click();
    await page.getByText("Saved starter").waitFor();
    await button(page, "New project").click();
    await dialog
      .getByLabel("Start from")
      .selectOption({ label: "workspace:research/projects/starter@1.0.0" });
    await page.getByLabel("New project name").fill("CopiedProject");
    await button(page, "Preview project").click();
    await button(page, "Create reviewed project").click();
    await page.getByRole("heading", { name: "CopiedProject" }).waitFor();
    const notebookPath = join(
      root,
      "research/CopiedProject/notebooks/plain.ipynb",
    );
    assert.ok(JSON.parse(await readFile(notebookPath, "utf8")).cells.length);
    await adminChecks(page);
    await workflows(page);
    assert.deepEqual(errors, []);
    // Test CLI foreground launch without relying on cookies from Studio.
    for (const ext of ["py", "ipynb"]) {
      const child = cli(
        "research",
        "open",
        "Liquidity",
        "--testing",
        "--notebook",
        "inspect_" + ext + "." + ext,
      );
      const closed = once(child, "exit");
      const editor = await browser.newPage();
      try {
        await editor.goto(await redirect(child));
        await editor
          .locator(ext === "py" ? ".cm-editor" : ".jp-Notebook")
          .first()
          .waitFor();
        assert.ok(!editor.url().includes("token="));
      } finally {
        await editor.close();
        child.kill("SIGINT");
        await closed;
      }
    }
  },
);
