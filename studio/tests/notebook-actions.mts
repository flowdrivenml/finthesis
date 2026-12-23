// Run from studio/ with node tests/notebook-actions.mts after a full development
// installation and Studio build. Requires cached Python 3.13 and Studio dependencies in uv.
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
  const cli = (...args: string[]) =>
    JSON.parse(
      execFileSync(python, ["-m", "forge.cli.main", "--json", ...args], {
        env,
        encoding: "utf8",
      }),
    );
  const first = cli("research", "init", "liquidity").project;
  const second = cli("research", "init", "microstructure").project;
  cli("research", "notebook", "liquidity", "signals", "--editor", "marimo");
  cli("research", "notebook", "liquidity", "review", "--editor", "jupyter");
  const runtime = cli("env", "create", "researcher", "--offline").id;
  const read = (project: { name: string }, file: string) =>
    readFile(
      join(
        env.FINTHESIS_PROJECT_ROOT,
        "research",
        project.name,
        "notebooks",
        file,
      ),
      "utf8",
    );
  const original = await read(first, "review.ipynb");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1366, height: 920 },
    });
    const panel = page.getByRole("region", { name: "Notebook actions" });
    const button = (name: string) =>
      panel.getByRole("button", { name, exact: true });
    const location = (project: { id: string }, file: string) =>
      new URL(
        "/notebooks/" +
          project.id +
          "?file=" +
          encodeURIComponent("notebooks/" + file),
        page.url(),
      ).href;
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(20000);
    await page.goto(address);
    await page.getByRole("link", { name: "Notebooks", exact: true }).waitFor();
    await page.goto(location(first, "review.ipynb"));
    await panel.locator("summary").click();
    await panel
      .getByText("No reviewed dataset bindings", { exact: false })
      .waitFor();
    await button("Duplicate").click();
    await button("Duplicate notebook").click();
    await page.waitForURL(location(first, "review-copy.ipynb"));
    assert.equal(await read(first, "review-copy.ipynb"), original);
    await button("Rename").click();
    await panel.getByLabel("New name without extension").fill("price-response");
    await button("Rename notebook").click();
    await page.waitForURL(location(first, "price-response.ipynb"));
    await assert.rejects(read(first, "review-copy.ipynb"), { code: "ENOENT" });
    await button("Move").click();
    await panel.getByLabel("Destination project").selectOption(second.id);
    await button("Move notebook").click();
    await page.waitForURL(location(second, "price-response.ipynb"));
    await assert.rejects(read(first, "price-response.ipynb"), {
      code: "ENOENT",
    });
    assert.equal(await read(second, "price-response.ipynb"), original);
    await button("Delete").click();
    assert.ok(await button("Delete notebook").isDisabled());
    await panel
      .getByLabel(/Type price-response.ipynb/)
      .fill("price-response.ipynb");
    await button("Delete notebook").click();
    await page.waitForURL("**/notebooks/" + second.id);
    await assert.rejects(read(second, "price-response.ipynb"), {
      code: "ENOENT",
    });
    assert.equal(await read(first, "review.ipynb"), original);

    await page.goto(location(first, "signals.py"));
    await button("Save as Template").click();
    await page.waitForURL("**/templates?source=notebooks%2Fsignals.py");
    await page.getByText("notebooks/signals.py", { exact: true }).waitFor();
    await page.goto(location(first, "signals.py"));
    const open = async (action: () => Promise<void>) => {
      const editor = page.waitForEvent("popup");
      await action();
      const tab = await editor;
      await tab.locator(".cm-editor .cm-content").first().waitFor();
      return tab;
    };
    const previous = await open(() =>
      page.getByRole("button", { name: "Open notebook", exact: true }).click(),
    );
    const status = panel.getByRole("status");
    await status.getByText("Standard research").waitFor();
    await button("Restart marimo").waitFor();
    await panel.getByLabel("Notebook environment").selectOption(runtime);
    await button("Apply environment").click();
    await panel.getByText(/Restart to use researcher/).waitFor();
    page.once("dialog", async (d) => {
      assert.match(d.message(), /Save your notebook first/);
      await d.dismiss();
    });
    await button("Restart marimo").click();
    await status.getByText("Standard research").waitFor();
    page.once("dialog", (d) => d.accept());
    const current = await open(() => button("Restart marimo").click());
    await status.getByText("researcher").waitFor();
    await previous.close();
    assert.ok(await button("Delete").isDisabled());
    assert.ok(await button("Duplicate").isEnabled());
    for (const width of [1366, 1024, 390, 320]) {
      await page.setViewportSize({ width, height: 920 });
      await page.evaluate(() => window.scrollTo(0, 0));
      if (process.env.STUDIO_CAPTURE)
        await page.screenshot({
          path: join(
            process.env.STUDIO_CAPTURE,
            "notebook-actions-" + width + ".png",
          ),
          fullPage: true,
        });
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
    }
    await current.close();
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "Stop", exact: true }).click();
    await page
      .getByRole("group", { name: "Running now" })
      .waitFor({ state: "detached" });
    assert.ok(await button("Delete").isEnabled());
    assert.deepEqual(errors, []);
    console.log(
      "Verified notebook copies, moves, deletion, template handoff and confirmed interpreter restart.",
    );
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
