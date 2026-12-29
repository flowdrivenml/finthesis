import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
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
      viewport: { width: 1440, height: 900 },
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
    cli("research", "init", "liquidity");
    const root = env.FINTHESIS_PROJECT_ROOT;
    const library = join(root, "research", "templates", "notebooks");
    const executed = join(home, "executed");
    await mkdir(library, { recursive: true });
    // Plain files dropped into the library. Previewing them must not run anything.
    await writeFile(
      join(library, "hostile.py"),
      `import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo
    import sklearn
    open(${JSON.stringify(executed)}, "w").close()
    return mo, sklearn


@app.cell
def _(mo):
    mo.md("""
    # Hostile <script>window.pwned = 1</script> heading

    [link](javascript:window.pwned=1) and ![pixel](https://example.invalid/x.png)
    """)
    return


if __name__ == "__main__":
    app.run()
`,
    );
    await writeFile(
      join(library, "saved-results.ipynb"),
      JSON.stringify({
        nbformat: 4,
        nbformat_minor: 5,
        metadata: {},
        cells: [
          {
            cell_type: "markdown",
            id: "a",
            metadata: {},
            source:
              "# Spread review\n\nReview saved results.\n\n## Method\n\n- quotes\n- trades\n\n| Field | Unit |\n| --- | --- |\n| price | quote |\n\n## Results\n\nSee below.",
          },
          {
            cell_type: "code",
            id: "b",
            metadata: {},
            execution_count: 3,
            source: "import polars as pl\nprint(pl.__version__)\n",
            outputs: [
              { output_type: "stream", name: "stdout", text: "saved text\n" },
              {
                output_type: "display_data",
                metadata: {},
                data: { "text/html": "<img src=x onerror=window.pwned=1>" },
              },
              {
                output_type: "error",
                ename: "ValueError",
                evalue: "boom",
                traceback: ["\u001b[31mValueError\u001b[0m: boom"],
              },
            ],
          },
        ],
      }),
    );
    const requests: string[] = [];
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(address);
    await page
      .getByLabel("Research project", { exact: true })
      .selectOption({ label: "liquidity" });
    await page.goto(new URL("/templates", page.url()).href);
    const card = (title: string, editor = "marimo") =>
      page
        .locator(".tpl-card")
        .filter({
          has: page.getByRole("button", { name: title, exact: true }),
        })
        .filter({ has: page.locator(".tpl-badge", { hasText: editor }) });
    const open = (title: string, editor?: string) =>
      card(title, editor).locator(".tpl-open").click();
    const dialog = page.getByRole("dialog");
    const tab = (name: string) => page.getByRole("tab", { name, exact: true });
    const count = () => page.locator(".tpl-card").count();
    await card("Explore dataset").waitFor();
    await snap("1-gallery");
    const total = await count();
    for (const width of [320, 390, 768, 1280, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await snap("gallery-" + width);
    }
    await page.setViewportSize({ width: 1440, height: 900 });

    // Search, filters and sorting keep their state around a preview.
    await page.getByLabel("Search templates").fill("FIRST 25 ROWS");
    assert.equal(await count(), 1);
    await page.getByLabel("Search templates").fill("nothing matches this");
    await button("Clear filters").click();
    assert.equal(await count(), total);
    await page.getByLabel("Filter by editor").selectOption("jupyter");
    for (const title of [
      "Blank notebook",
      "Explore dataset",
      "Optimize and track",
    ])
      await card(title, "JupyterLab").waitFor();
    await page.getByLabel("Sort templates").selectOption("alphabetical");
    const names = await page.locator(".tpl-open").allTextContents();
    assert.deepEqual(
      names,
      [...names].sort((a, b) => a.localeCompare(b)),
    );

    // Saved outputs are shown passively.
    await open("Spread review", "JupyterLab");
    await dialog.getByText("saved text").waitFor();
    await dialog
      .getByText("This interactive output is available after opening")
      .waitFor();
    assert.equal(await dialog.locator(".tpl-output img").count(), 0);
    await dialog.getByRole("table").waitFor();
    await dialog.getByText("Contents", { exact: true }).click();
    await snap("3-jupyter-preview");
    await tab("Source").click();
    await dialog.getByText("Original notebook JSON").waitFor();
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "detached" });
    assert.equal(
      await page.getByLabel("Filter by editor").inputValue(),
      "jupyter",
    );
    await page.waitForFunction(
      () => document.activeElement?.textContent === "Spread review",
    );
    await page.getByLabel("Filter by editor").selectOption("");
    await page.getByLabel("Sort templates").selectOption("recommended");

    // A marimo notebook renders as a document. Its source stays complete.
    await open("Study comparison");
    await dialog
      .getByRole("heading", { name: "Study comparison", level: 3 })
      .waitFor();
    assert.equal(await dialog.getByText("@app.cell").count(), 0);
    assert.ok((await dialog.locator(".tk-keyword").count()) > 3);
    await snap("2-marimo-preview");
    await tab("Source").click();
    await dialog.getByLabel("Search source").fill("@app.cell");
    await dialog.getByText(/\d+ matching lines/).waitFor();
    await snap("4-source");
    await tab("Source").press("ArrowRight");
    await dialog.getByRole("columnheader", { name: "Installed" }).waitFor();
    await dialog.getByRole("rowheader", { name: /polars/ }).waitFor();
    await snap("5-environment");
    for (const width of [390, 1280, 1920]) {
      await page.setViewportSize({ width, height: 800 });
      await tab("Notebook").click();
      await snap("preview-" + width);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    const before = await dialog.locator(".tpl-heading h2").textContent();
    await dialog.getByRole("button", { name: "Next template" }).click();
    await dialog.getByRole("button", { name: "Previous template" }).click();
    assert.equal(await dialog.locator(".tpl-heading h2").textContent(), before);
    await dialog.getByRole("button", { name: "Close preview" }).click();

    // Hostile content stays inert.
    await open("Hostile <script>window.pwned = 1</script> heading");
    await dialog.getByText("[Image: pixel]").waitFor();
    assert.equal(await dialog.locator('a[href^="javascript"]').count(), 0);
    await tab("Environment").click();
    await dialog.getByRole("rowheader", { name: /scikit-learn/ }).waitFor();
    await page.keyboard.press("Escape");
    assert.equal(await page.evaluate(() => "pwned" in window), false);
    await assert.rejects(readFile(executed));
    assert.ok(!requests.some((url) => url.includes("example.invalid")));

    // A slow preview never appears under the template that replaced it.
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/templates/notebook", async (route) => {
      if (route.request().postData()?.includes('"name":"exploration"'))
        await held;
      await route.continue();
    });
    await page.reload();
    await open("Explore dataset");
    await dialog.getByText("Loading preview").waitFor();
    await dialog.getByRole("button", { name: "Next template" }).click();
    await dialog.locator(".tpl-cell").first().waitFor();
    const late = page.waitForResponse((r) =>
      Boolean(r.request().postData()?.includes('"name":"exploration"')),
    );
    release();
    await late;
    assert.notEqual(
      await dialog.locator(".tpl-heading h2").textContent(),
      "Explore dataset",
    );
    assert.equal(
      await dialog.getByRole("heading", { name: "Explore dataset" }).count(),
      0,
    );
    await page.keyboard.press("Escape");
    await page.unroute("**/templates/notebook");

    // Favorites persist across a reload.
    await button("Favorite Explore dataset, marimo").click();
    await page.reload();
    await button("Favorites").click();
    await card("Explore dataset").waitFor();
    assert.equal(await count(), 1);
    await button("Recently used").click();
    await page
      .getByText("Templates you create notebooks from appear here.")
      .waitFor();
    await button("All templates").click();

    // Duplicate, describe, rename and delete a personal copy.
    await open("Explore dataset");
    await dialog.getByRole("button", { name: "Duplicate" }).click();
    const publish = async () => {
      await button("Review template").click();
      await button("Publish template").click();
      await button("New template").waitFor();
    };
    await publish();
    const manage = async (title: string, action: string) => {
      await open(title);
      await dialog.getByLabel("More actions").click();
      await dialog.getByRole("button", { name: action }).click();
    };
    await manage("exploration-copy", "Edit details");
    await page.getByLabel("Description").fill("Lineage checks I repeat.");
    await page.getByLabel("Category").selectOption("integrity");
    await button("Save details").click();
    await card("exploration-copy")
      .getByText("Lineage checks I repeat.")
      .waitFor();
    await manage("exploration-copy", "Rename");
    await page.getByLabel("New template name").fill("copy");
    await button("Save name").click();
    await manage("copy", "Delete");
    await button("Confirm deletion").click();
    await card("copy").waitFor({ state: "detached" });

    // Start blank in the real editor, publish, then use it.
    await button("New template").click();
    await page.getByLabel("Template name").fill("personal");
    await snap("6-create-template");
    const opening = page.waitForEvent("popup");
    await button("Create and open draft").click();
    const editorPage = await opening;
    await editorPage
      .locator(".cm-editor .cm-content")
      .first()
      .waitFor({ timeout: 45000 });
    await editorPage.close();
    await publish();
    await card("personal")
      .getByRole("button", { name: "Use template" })
      .click();
    await page.getByLabel("Notebook name").fill("signal");
    await dialog.getByText(/Standard research: /).waitFor();
    await snap("7-use-template");
    await page.route("**/projects/*/notebooks", (route) =>
      route.fulfill({ status: 400, json: { detail: "Creation refused." } }),
    );
    await button("Create notebook").click();
    await dialog.getByRole("alert").waitFor();
    await page.unroute("**/projects/*/notebooks");
    const running = page.waitForEvent("popup");
    await button("Create notebook").click();
    await (await running).close();
    await page.getByRole("heading", { name: "Notebooks", level: 1 }).waitFor();
    const path = join(root, "research", "liquidity", "notebooks", "signal.py");
    const original = await readFile(path, "utf8");
    assert.ok(original.includes("import marimo"));
    await page.goto(new URL("/templates", page.url()).href);
    await button("Recently used").click();
    await card("personal").waitFor();
    assert.equal(await count(), 1);
    await card("personal")
      .getByRole("button", { name: "Use template" })
      .click();
    await page.getByLabel("Notebook name").fill("signal");
    await dialog.getByText("already exists in this project").waitFor();
    assert.ok(await button("Create notebook").isDisabled());
    await page.keyboard.press("Escape");
    await button("All templates").click();

    // Reuse an existing notebook without touching it.
    await button("From a notebook").click();
    await page
      .getByLabel("Source project")
      .selectOption({ label: "liquidity" });
    await page
      .getByLabel("Source notebook")
      .selectOption("notebooks/signal.py");
    await page.getByLabel("Template name").fill("signals");
    await publish();
    await card("signals").waitFor();
    assert.equal(await readFile(path, "utf8"), original);
    cli("template", "validate", "workspace:signals", "--editor", "marimo");
    await page.emulateMedia({ reducedMotion: "reduce" });
    assert.deepEqual(failures, []);
    console.log(
      "Verified template discovery, passive previews, favorites, authoring and use.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
