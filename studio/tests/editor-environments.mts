// Opt in with node tests/editor-environments.mts from studio/. Requires uv,
// the development installation and Chromium. Uses no external market requests.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const python = process.env.PYTHON || "../forge/.venv/bin/python";
const home = await mkdtemp(join(tmpdir(), "ft-editor-test-"));
const checkout = join(home, "checkout");
const env = {
  HOME: home,
  PATH: process.env.PATH,
  PYTHONPATH: resolve(".."),
  FINTHESIS_PROJECT_ROOT: checkout,
  UV_OFFLINE: process.env.UV_OFFLINE,
  UV_CACHE_DIR: execFileSync("uv", ["cache", "dir"], {
    encoding: "utf8",
  }).trim(),
};
const browser = await chromium.launch();
try {
  execFileSync(python, ["tests/editor_environments.py"], {
    env,
    stdio: "inherit",
  });
  for (const name of ["alpha", "beta"]) {
    for (const extension of ["py", "ipynb"]) {
      const child = spawn(
        python,
        [
          "-m",
          "forge.cli.main",
          "research",
          "open",
          name,
          "--testing",
          "--no-browser",
          "--notebook",
          "check." + extension,
        ],
        { env, stdio: ["ignore", "pipe", "inherit"] },
      );
      const exit = once(child, "exit");
      const page = await browser.newPage({
        viewport: { width: 1366, height: 880 },
      });
      try {
        const prefix = "Open once (valid for 2 minutes): ";
        const output = createInterface({ input: child.stdout });
        for await (const line of output) {
          if (line.startsWith(prefix)) {
            await page.goto(line.slice(prefix.length));
            break;
          }
        }
        const marimo = extension === "py";
        const editor = page
          .locator(
            marimo
              ? ".cm-editor .cm-content"
              : ".jp-Notebook .cm-editor .cm-content",
          )
          .first();
        await editor.waitFor();
        await page.waitForTimeout(1700);
        const result = join(checkout, "research", name, "result.json");
        assert.ok(!existsSync(result));
        await editor.click();
        await page.keyboard.press("Shift+Enter");
        for (let i = 0; i < 60 && !existsSync(result); i++)
          await page.waitForTimeout(250);
        if (!existsSync(result))
          console.log((await page.locator("body").innerText()).slice(-1800));
        const values = JSON.parse(await readFile(result, "utf8"));
        assert.equal(values.env, name);
        console.log(extension, values);
        await rm(result);
      } finally {
        await page.close();
        child.kill("SIGINT");
        await exit;
      }
    }
  }
} finally {
  await browser.close();
  await rm(home, { recursive: true, force: true });
}
