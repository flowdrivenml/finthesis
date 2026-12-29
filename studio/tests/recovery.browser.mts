/** A full restart from the page, in a temporary checkout. */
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

test("restart Studio without a terminal", { timeout: 240_000 }, async () => {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  const child = spawn(python, ["tests/fixture.py"], {
    env: {
      HOME: home,
      PATH: "/usr/bin:/bin",
      FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
      PYTHONPATH: resolve(".."),
      FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
      UV_OFFLINE: "1",
    },
    stdio: ["ignore", "pipe", "inherit"],
  });
  const exit = once(child, "exit");
  const lines = createInterface({ input: child.stdout });
  const output: string[] = [];
  const address = new Promise<string>((found) => {
    lines.on("line", (line) => {
      output.push(line);
      const prefix = "Open once (valid for 2 minutes): ";
      if (line.startsWith(prefix)) found(line.slice(prefix.length));
    });
  });
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    page.setDefaultTimeout(30_000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
        });
    };
    const link = await address;
    const origin = new URL(link).origin;
    await page.goto(link);
    await page.getByRole("navigation", { name: "Workspace" }).waitFor();

    const other = await context.newPage();
    const second = await page.evaluate(async () => {
      const response = await fetch("/api/v1/environment?target=production", {
        method: "POST",
        headers: { "X-FinThesis": "studio" },
      });
      return response.json() as Promise<string>;
    });
    await other.goto(second);
    await other.getByRole("navigation", { name: "Workspace" }).waitFor();
    const instance = () =>
      other.evaluate(async () => {
        const response = await fetch("/api/v1/context");
        return response.ok
          ? ((await response.json()).instance as string)
          : response.status;
      });
    const old = await instance();

    await page.goto(origin + "/diagnostics");
    await page.getByRole("button", { name: "Restart Studio" }).click();
    await page.getByText("No notebooks are open").waitFor();
    const cookies = await context.cookies(origin + "/api/v1");
    await page.getByRole("button", { name: "Restart now" }).click();
    // The same tab comes back to the same page, still signed in.
    await page
      .getByRole("button", { name: "Restart Studio" })
      .waitFor({ timeout: 60_000 });
    assert.equal(new URL(page.url()).pathname, "/diagnostics");
    assert.deepEqual(await context.cookies(origin + "/api/v1"), cookies);
    assert.ok(output.includes("Restarting Studio…"));
    let now: string | number = old;
    for (let tries = 0; tries < 60 && (now === old || !now); tries++) {
      await page.waitForTimeout(500);
      now = await instance().catch(() => old);
    }
    assert.equal(typeof now, "string");
    assert.notEqual(now, old);
    await other.close();

    // The System page restarts too. If Studio stays away, show the command.
    await page.goto(origin + "/diagnostics");
    await page.getByRole("button", { name: "Restart Studio" }).click();
    await page.getByText("No notebooks are open").waitFor();
    await page.clock.install();
    await page.route("**/api/v1/recovery/restart", (route) =>
      route.fulfill({
        status: 202,
        contentType: "application/json",
        body: "null",
      }),
    );
    await page.route("**/api/v1/context", (route) => route.abort());
    await page.getByRole("button", { name: "Restart now" }).click();
    await page.getByText("Restarting Studio.").waitFor();
    await page.clock.fastForward(61_000);
    await page.getByText("has not come back after 60 seconds").waitFor();
    await page
      .getByText(/--project-root .* studio restart --testing/)
      .waitFor();
    await shot("late");
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
  }
});
