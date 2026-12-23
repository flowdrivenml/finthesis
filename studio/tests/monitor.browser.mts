import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { chromium, firefox } from "playwright";

test(
  "Studio saves monitor preferences and runs without a desktop terminal",
  { timeout: 60000 },
  async (t) => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const root = join(home, "empty checkout");
    const server = spawn(
      process.env.PYTHON || "../forge/.venv/bin/python",
      ["tests/fixture.py"],
      {
        env: {
          HOME: home,
          // Deliberately omit the desktop session, terminal executables and providers.
          PATH: home,
          PYTHONPATH: resolve(".."),
          FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
          FINTHESIS_PROJECT_ROOT: root,
          FINTHESIS_TEST_EMPTY: "1",
        },
        stdio: ["ignore", "pipe", "inherit"],
      },
    );
    const exit = once(server, "exit");
    t.after(async () => {
      server.kill("SIGINT");
      await exit;
      await rm(home, { recursive: true, force: true });
    });
    let address = "";
    for await (const line of createInterface({ input: server.stdout })) {
      const prefix = "Open once (valid for 2 minutes): ";
      if (line.startsWith(prefix)) {
        address = line.slice(prefix.length);
        break;
      }
    }
    assert.ok(address);
    const browser = await (
      process.env.BROWSER_FAMILY === "firefox" ? firefox : chromium
    ).launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1366, height: 900 },
    });
    page.setDefaultTimeout(10000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const toggle = page.getByLabel("Open native execution monitor");
    async function capture(name: string) {
      if (process.env.STUDIO_CAPTURE)
        await page.screenshot({
          path: join(process.env.STUDIO_CAPTURE, name + ".png"),
        });
    }
    await page.goto(address);
    await page
      .getByRole("link", { name: "Configuration", exact: true })
      .click();
    const preferences = page.getByRole("region", {
      name: "Native execution monitor",
    });
    const automatic = preferences.getByLabel("Open by default");
    const hold = preferences.getByLabel("Keep terminal open after completion");
    const terminal = preferences.getByLabel("Preferred terminal");
    await preferences.getByText("Studio preference").waitFor();
    assert.equal(await automatic.isChecked(), false);
    assert.equal(await hold.isChecked(), false);
    assert.equal(await terminal.inputValue(), "default");
    await terminal.selectOption("ghostty");
    await terminal.selectOption("konsole");
    await hold.check();
    await automatic.check();
    await preferences.getByText("Saved").waitFor();
    await page.reload();
    await preferences.getByText("Studio preference").waitFor();
    assert.equal(await automatic.isChecked(), true);
    assert.equal(await hold.isChecked(), true);
    assert.equal(await terminal.inputValue(), "konsole");
    for (const width of [320, 1366]) {
      await page.setViewportSize({ width, height: 900 });
      await preferences.scrollIntoViewIfNeeded();
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      await capture("monitor-settings-" + width);
    }

    await page.getByRole("link", { name: "Workflows", exact: true }).click();
    await button("Merge").click();
    await page.getByLabel("New recipe name").fill("offline_merge");
    await button("Save recipe").click();
    await page.waitForURL(/recipe=offline_merge/);
    await button("Prepare").click();
    await button("Review prepare").click();
    await button("Confirm prepare").waitFor();
    assert.equal(await toggle.count(), 0);
    await button("Back").click();
    await button("Run").click();
    await button("Review run").click();
    await page.locator(".op-review input:enabled").waitFor();
    assert.equal(await toggle.isChecked(), true);
    await toggle.uncheck();
    await button("Back").click();
    await button("Review run").click();
    await page.locator(".op-review input:enabled").waitFor();
    assert.equal(await toggle.isChecked(), true);
    await page.getByText("Konsole · Stays open after completion").waitFor();
    for (const width of [320, 1366]) {
      await page.setViewportSize({ width, height: 900 });
      await page.locator(".op-review").scrollIntoViewIfNeeded();
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
      );
      await capture("monitor-review-" + width);
    }

    // A real registry write lock keeps this tiny workflow active long enough to
    // request a second monitor. Only this test's disposable database is touched.
    const db = new DatabaseSync(
      join(root, "data/database/finthesis_test.sqlite3"),
    );
    try {
      db.exec("BEGIN IMMEDIATE");
      const [submission] = await Promise.all([
        page.waitForResponse((response) =>
          response.url().endsWith("/workflows/confirm"),
        ),
        button("Confirm run").click(),
      ]);
      assert.ok(submission.ok());
      const body = submission.request().postDataJSON();
      assert.equal(body.monitor, true);
      assert.equal(body.terminal, "konsole");
      assert.equal(body.hold, true);
      const operation = await submission.json();
      assert.equal(operation.monitored, true);
      await page
        .getByText(/No supported desktop terminal/)
        .first()
        .waitFor();
      const [reopen] = await Promise.all([
        page.waitForResponse((response) =>
          response.url().endsWith("/operations/" + operation.id + "/monitor"),
        ),
        button("Open monitor").click(),
      ]);
      assert.equal((await reopen.json()).opened, false);
      await page.getByText("Follow progress in Studio.").waitFor();
      await capture("monitor-fallback");
    } finally {
      db.close();
    }
    await button("Cancel").waitFor({ state: "detached" });
    await button("Open monitor").waitFor({ state: "detached" });
    await page.getByRole("link", { name: "Workflows", exact: true }).click();
    await button("Merge").click();
    await button("Run").click();
    await button("Review run").click();
    await page.locator(".op-review input:enabled").waitFor();
    assert.equal(await toggle.isChecked(), true);
    await toggle.uncheck();
    const [unmonitored] = await Promise.all([
      page.waitForResponse((response) =>
        response.url().endsWith("/workflows/confirm"),
      ),
      button("Confirm run").click(),
    ]);
    assert.ok(unmonitored.ok());
    assert.equal((await unmonitored.json()).monitored, false);
    assert.deepEqual(Object.keys(unmonitored.request().postDataJSON()), [
      "review",
    ]);
    assert.deepEqual(errors, []);
  },
);
