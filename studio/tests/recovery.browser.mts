/** The database panel and a full restart, on a temporary database only. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import {
  copyFile,
  mkdtemp,
  readFile,
  rename,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
const RAW = "Registry unavailable or changed";

test(
  "set up, update and restart Studio without a terminal",
  { timeout: 240_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const database = join(
      home,
      "empty checkout/data/database/finthesis_test.sqlite3",
    );
    const child = spawn(python, ["tests/fixture.py"], {
      env: {
        HOME: home,
        PATH: "/usr/bin:/bin",
        FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
        FINTHESIS_TEST_PENDING: "1",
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
      const panel = page.getByRole("region", { name: "Database status" });
      const onlyThePanel = async (title: string) => {
        await panel.getByRole("heading", { name: title }).waitFor();
        assert.equal(await panel.count(), 1);
        assert.equal(await page.getByText(RAW).count(), 0);
        assert.equal(await page.getByRole("alert").count(), 0);
      };

      const link = await address;
      const origin = new URL(link).origin;
      // An update was waiting at start. It happened by itself, after a backup.
      await page.goto(link);
      const notice = page.getByText("Your database was updated.");
      await notice.waitFor();
      const backup = /is in (.*finthesis_test\.sqlite3)/.exec(
        await notice.innerText(),
      )?.[1];
      assert.ok(backup?.includes("data/backups/before-update-"));
      assert.equal(await panel.count(), 0);
      await shot("updated");
      await page.getByRole("button", { name: "Dismiss" }).click();
      await page.reload();
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      assert.equal(await notice.count(), 0);

      // An older copy put back while Studio is open is updated again.
      await page.goto(origin + "/projects");
      const projects = page.getByRole("heading", { name: /Projects/ });
      await projects.waitFor();
      await copyFile(backup!, database);
      await page.reload();
      await notice.waitFor();
      await projects.waitFor();
      assert.equal(await panel.count(), 0);

      // A second environment has no database and no history, so it gets one.
      const production = join(dirname(database), "finthesis.sqlite3");
      await assert.rejects(readFile(production));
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
      assert.ok((await readFile(production)).length);
      assert.equal(
        await other.getByRole("region", { name: "Database status" }).count(),
        0,
      );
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

      await fileStates(page, origin, database, onlyThePanel, shot);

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
  },
);

/** Gone, damaged and back again, on the temporary database. */
async function fileStates(
  page: Page,
  origin: string,
  database: string,
  onlyThePanel: (title: string) => Promise<void>,
  shot: (name: string) => Promise<void>,
) {
  const check = page.getByRole("button", { name: "Check again" });
  const projects = page.getByRole("heading", { name: /Projects/ });
  await writeFile(database + ".aside", await readFile(database));
  await writeFile(database, "not a database ".repeat(100));
  await page.goto(origin + "/projects");
  await onlyThePanel("Your database is damaged");
  await shot("damaged");
  await rename(database + ".aside", database);
  await check.click();
  await projects.waitFor();
  assert.equal(await page.getByRole("alert").count(), 0);

  // It goes away. Studio remembers it, so nothing is created without a yes.
  await rename(database, join(dirname(database), "..", "kept.sqlite3"));
  for (const journal of ["-wal", "-shm"])
    await rm(database + journal, { force: true });
  await page.reload();
  await onlyThePanel("Your Testing database is missing");
  await page.getByRole("list", { name: "What was found" }).waitFor();
  await assert.rejects(readFile(database), "Studio must not create one");
  await shot("earlier");

  await page.getByRole("button", { name: "Start with a new database" }).click();
  await assert.rejects(readFile(database), "Not before it is confirmed");
  await page.getByRole("button", { name: "Yes, start new" }).click();
  // Nothing was open or typed, so Studio restarts by itself and carries on.
  await projects.waitFor({ timeout: 60_000 });
  assert.equal(new URL(page.url()).pathname, "/projects");
  const restarted = await page.evaluate(async () => {
    const response = await fetch("/api/v1/context");
    return (await response.json()).restarted as boolean;
  });
  assert.ok(restarted);
}
