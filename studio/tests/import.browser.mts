/** Import a made-up folder and file through the page. Nothing in them may run. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "a folder and a file can be read without running anything",
  { timeout: 180_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const demo = join(home, "momentum-study");
    const marker = join(home, "ran");
    const touch = `open(${JSON.stringify(marker)}, "w").write("ran")`;
    await mkdir(join(demo, "notebooks"), { recursive: true });
    await writeFile(
      join(demo, "README.md"),
      '# Momentum study\n\n<p align="center"><img src="https://example.invalid/logo.png" alt="Logo"></p>\n\nDaily signals on **two** markets.\n\n<script>alert(1)</script>\n',
    );
    await writeFile(
      join(demo, "notebooks", "signals.py"),
      `import marimo\n\napp = marimo.App()\n\n\n@app.cell\ndef _():\n    ${touch}\n    return\n`,
    );
    await writeFile(
      join(demo, "notebooks", "report.ipynb"),
      JSON.stringify({
        nbformat: 4,
        nbformat_minor: 5,
        metadata: {},
        cells: [
          {
            id: "a",
            cell_type: "code",
            metadata: {},
            outputs: [],
            execution_count: null,
            source:
              'import pandas as pd\n\nbars = pd.read_csv("BTCUSDT-1d.csv")\nprices = pd.read_csv("../prices.csv")',
          },
        ],
      }),
    );
    await writeFile(join(demo, "setup.py"), touch + "\n");
    await writeFile(join(demo, "prices.csv"), "day,close\n1,2\n");
    await writeFile(join(demo, ".env"), "KEY=secret\n");
    const single = join(home, "one.py");
    await writeFile(single, "print('one')\n");

    const child = spawn(python, ["tests/fixture.py"], {
      env: {
        HOME: home,
        PATH: "/usr/bin:/bin",
        FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
        PYTHONPATH: resolve(".."),
        FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
        UV_OFFLINE: "1",
        HTTPS_PROXY: "http://127.0.0.1:9",
        NO_PROXY: "127.0.0.1,localhost",
      },
      stdio: ["ignore", "pipe", "inherit"],
    });
    const exit = once(child, "exit");
    const browser = await chromium.launch();
    try {
      let address = "";
      for await (const line of createInterface({ input: child.stdout })) {
        const prefix = "Open once (valid for 2 minutes): ";
        if (line.startsWith(prefix)) {
          address = line.slice(prefix.length);
          break;
        }
      }
      assert.ok(address);
      const page = await browser.newPage({
        viewport: { width: 1440, height: 900 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(20_000);
      const failures: string[] = [];
      const outside: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      page.on("request", (request) => {
        if (request.url().includes("example.invalid"))
          outside.push(request.url());
      });
      await page.goto(address);
      // A link from outside only fills in the box.
      await page.route("**/imports/waiting", (route) =>
        route.fulfill({ json: "https://github.com/someone/demo" }),
      );
      const began: string[] = [];
      page.on("request", (request) => {
        if (request.method() === "POST" && /\/imports$/.test(request.url()))
          began.push(request.url());
      });
      await page.getByLabel("Paste a link or drop anything here").waitFor();
      await page.reload();
      await page.getByText("This link came from outside Studio.").waitFor();
      assert.equal(
        await page
          .getByLabel("Paste a link or drop anything here")
          .inputValue(),
        "https://github.com/someone/demo",
      );
      assert.deepEqual(began, []);
      await page.unroute("**/imports/waiting");
      await page.reload();
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
            fullPage: true,
          });
      };
      const go = (path: string) => page.goto(new URL(path, page.url()).href);
      const box = page.getByRole("textbox", {
        name: "Paste a link or drop anything here",
      });
      const importing = page.getByRole("button", {
        name: "Import",
        exact: true,
      });

      await box.waitFor(); // on Home
      await shot("home");
      await go("/projects");
      await page.getByRole("button", { name: "Import", exact: true }).waitFor();
      await box.fill("http://localhost/a/b");
      await importing.click();
      await page.getByText("Only https links are accepted.").waitFor();

      await box.fill(demo);
      await box.press("Enter");
      await page.getByRole("button", { name: "Make a copy" }).click();
      await page
        .getByRole("heading", { name: "Momentum study", level: 3 })
        .waitFor();
      await page.getByText("Not checked by FinThesis").waitFor();
      await page.getByText("None was found").waitFor();
      await page.getByText(/Contains a \.env file/).waitFor();
      assert.equal(
        await page.getByRole("link", { name: "Picture: Logo" }).count(),
        1,
      );
      assert.equal(await page.getByText("alert(1)").count(), 0);
      await shot("imported-readme-dark");
      // Only the file being read is marked, and the name is kept as it was.
      const marked = await page
        .locator(".import-file")
        .evaluateAll((all) =>
          all
            .filter((item) => getComputedStyle(item).boxShadow !== "none")
            .map((item) => item.textContent),
        );
      assert.deepEqual(marked, ["README"]);
      await page
        .getByRole("heading", { name: "momentum-study", exact: true })
        .waitFor();
      await page.getByRole("button", { name: "notebooks/signals.py" }).click();
      await page.getByRole("region", { name: "Cell 1 · Python" }).waitFor();
      await shot("imported-notebook-dark");
      await page
        .getByRole("button", { name: "notebooks/report.ipynb" })
        .click();
      const reading = page.getByRole("region", {
        name: "Data this notebook reads",
      });
      await reading.getByText("is missing").waitFor();
      await reading.getByText("is in the project").waitFor();
      await shot("data-dark");
      await page.getByRole("button", { name: "notebooks/signals.py" }).click();
      const project = page.url();

      await page.getByRole("button", { name: "Switch to light theme" }).click();
      await shot("imported-notebook-light");
      await page.setViewportSize({ width: 400, height: 900 });
      await page.goto(project);
      await page
        .getByRole("heading", { name: "Momentum study", level: 3 })
        .waitFor();
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await shot("imported-400");
      await go("/projects");
      await page.setViewportSize({ width: 1440, height: 900 });
      const card = page.locator(".pj-card", { hasText: "momentum-study" });
      await card.getByText("2 notebooks").waitFor();
      await page.locator(".pj-selected .pj-gallery .cover").first().waitFor();
      const heights = await page
        .locator(".pj-card")
        .evaluateAll((all) => [
          ...new Set(all.map((item) => Math.round(item.clientHeight))),
        ]);
      assert.equal(heights.length, 1);
      const tops = await page
        .locator(".import-form :is(input:not([type=file]), button)")
        .evaluateAll((all) => [
          ...new Set(all.map((item) => item.getBoundingClientRect().top)),
        ]);
      assert.equal(tops.length, 1);
      await shot("projects");
      await go("/");
      await page.getByText("2 notebooks ·").waitFor();
      await shot("home-after");
      await page.setViewportSize({ width: 400, height: 900 });
      await go("/projects");
      await box.fill(demo);
      await box.press("Enter");
      await page.getByRole("button", { name: "Make a copy" }).click();
      await page.getByText("You imported this before").waitFor();
      await shot("again-400");
      await page.getByRole("button", { name: "Open it" }).click();
      await page
        .getByRole("heading", { name: "Momentum study", level: 3 })
        .waitFor();

      // A review shows the packages before anything is installed.
      await page.getByRole("button", { name: "Review packages" }).click();
      await page.getByRole("heading", { name: "Before installing" }).waitFor();
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await shot("review-400");
      await page.setViewportSize({ width: 1440, height: 900 });
      await shot("review-light");
      // Deleting needs the name, and leaves the original folder alone.
      await page.getByText("Delete this imported project").click();
      const remove = page.getByRole("button", { name: "Delete project" });
      assert.equal(await remove.isDisabled(), true);
      await page.getByLabel(/to confirm/).fill("momentum-study");
      await remove.click();
      await page.getByRole("heading", { name: "Projects" }).waitFor();
      assert.equal(existsSync(join(demo, "notebooks", "signals.py")), true);
      await page.setViewportSize({ width: 400, height: 900 });

      // Choosing a file sends it to Studio.
      await go("/projects");
      await page
        .locator('.import-box input[type="file"]')
        .setInputFiles(single);
      await page.getByRole("button", { name: "one.py", exact: true }).waitFor();
      await page.getByText("print", { exact: false }).first().waitFor();

      assert.equal(existsSync(marker), false);
      assert.deepEqual(outside, []);
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill("SIGTERM");
      await exit;
    }
  },
);
