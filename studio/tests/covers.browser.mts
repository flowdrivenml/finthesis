/** Every cover drawing in both themes, on the hidden test page. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "covers follow the theme and stay quick",
  { timeout: 180_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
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
        viewport: { width: 1440, height: 1000 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(20_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      await page.goto(address);
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      await page.goto(new URL("/covers-check", page.url()).href);
      await page.getByRole("heading", { name: "Cover drawings" }).waitFor();
      const covers = page.locator("svg.art");
      assert.equal(await covers.count(), 40 + 3 * 6);
      assert.equal(await page.locator("svg.art:not([aria-hidden])").count(), 0);
      const paint = () =>
        covers
          .first()
          .locator("rect")
          .evaluate((rect) => getComputedStyle(rect).fill);
      const shot = async (name: string) => {
        if (!process.env.CAPTURE_DIR) return;
        // Off-screen covers are not painted until they are needed.
        await page.addStyleTag({
          content: ".art{content-visibility:visible!important}",
        });
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
          fullPage: true,
        });
      };
      const dark = await paint();
      const first = await covers.first().evaluate((svg) => svg.innerHTML);
      await shot("covers-dark");
      await page.getByRole("button", { name: "Switch to light theme" }).click();
      assert.notEqual(await paint(), dark);
      // Only CSS changed: the drawing itself is the same.
      assert.equal(await covers.first().evaluate((s) => s.innerHTML), first);
      await shot("covers-light");
      await page.getByLabel("Colours").selectOption("harbour");
      await shot("covers-harbour");
      await page.getByLabel("Colours").selectOption("mixed");

      await page.setViewportSize({ width: 400, height: 900 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await shot("covers-400");

      // A hundred small covers on one page scroll smoothly.
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.reload();
      await page.getByRole("heading", { name: "Cover drawings" }).waitFor();
      const frames = await page.evaluate(async () => {
        const grid = document.querySelector(".art-grid")!;
        const figures = [...grid.children];
        for (let i = figures.length; i < 100; i++)
          grid.append(figures[i % figures.length].cloneNode(true));
        const scroller =
          document.querySelector("main") ?? document.scrollingElement!;
        const target =
          scroller.scrollHeight > scroller.clientHeight
            ? scroller
            : document.scrollingElement!;
        const times: number[] = [];
        let last = performance.now();
        for (let i = 0; i < 60; i++) {
          target.scrollTop += 60;
          await new Promise(requestAnimationFrame);
          const now = performance.now();
          times.push(now - last);
          last = now;
        }
        times.sort((a, b) => a - b);
        return { median: times[30], worst: times[57] };
      });
      console.log("scrolling 100 covers, ms per frame", frames);
      assert.ok(frames.median < 34, JSON.stringify(frames));
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill("SIGINT");
      await exit;
    }
  },
);
