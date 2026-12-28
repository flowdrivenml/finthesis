/** The sidebar, Apps, pins and Ctrl K against a real server.
 * VS Code on PATH is a fake one that records how it was started. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import {
  chmod,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const bin = join(home, "bin");
const opened = join(home, "opened.txt");
await mkdir(bin);
await writeFile(
  join(bin, "code"),
  `#!/bin/sh\n{ pwd; echo "$@"; echo "$VIRTUAL_ENV"; } > "${opened}"\n`,
);
await chmod(join(bin, "code"), 0o755);
const env = {
  HOME: home,
  FINTHESIS_TEST_EMPTY: "1",
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
  PATH: bin + ":" + process.env.PATH,
  DISPLAY: ":99",
  PYTHONPATH: resolve(".."),
  FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
  UV_OFFLINE: "1",
  // No icon or Flathub request leaves the test.
  HTTPS_PROXY: "http://127.0.0.1:9",
  NO_PROXY: "127.0.0.1,localhost",
};
const child = spawn(python, ["tests/fixture.py"], {
  env,
  stdio: ["ignore", "pipe", "inherit"],
});
const exit = once(child, "exit");

const links = async (page: Page, section: string) =>
  page
    .locator('nav[aria-label="Workspace"] section')
    .filter({ has: page.getByText(section, { exact: true }) })
    // The list of sources under Get data has its own test.
    .locator("a:not(.sb-list a)")
    .allTextContents();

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
  const cli = (...args: string[]) =>
    execFileSync(python, ["-m", "forge.cli.main", "--json", ...args], {
      env,
      encoding: "utf8",
    });
  cli("research", "init", "liquidity_research");
  for (const name of ["book_depth", "funding_cycles"])
    cli(
      "research",
      "notebook",
      "liquidity_research",
      name,
      "--editor",
      "marimo",
    );
  const project = join(
    env.FINTHESIS_PROJECT_ROOT,
    "research",
    "liquidity_research",
  );
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
    });
    const failures: string[] = [];
    page.on("pageerror", (err) => failures.push(err.message));
    page.setDefaultTimeout(18000);
    const nav = page.getByRole("navigation", { name: "Workspace" });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const link = (name: string) => nav.getByRole("link", { name, exact: true });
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
    const themes = async (name: string) => {
      for (const theme of ["dark", "light"]) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value;
        }, theme);
        await snap(`${name}-${theme}`);
      }
      await page.evaluate(() => {
        document.documentElement.dataset.theme = "dark";
      });
    };
    const saved = () =>
      page.waitForResponse(
        (r) => r.url().includes("/api/v1/layout/") && r.ok(),
      );

    // Default sidebar and the one-time note.
    await page.goto(address);
    await link("Notebooks").waitFor();
    assert.deepEqual(await links(page, "Data"), [
      "Get data",
      "My data",
      "Instruments",
      "Datasets",
      "Markets",
      "Workflows",
      "Add data",
    ]);
    assert.equal(await link("MLflow").count(), 0);
    await nav.getByRole("note").waitFor();
    await themes("sidebar-first-run");
    await button("Got it").click();
    await nav.getByRole("note").waitFor({ state: "detached" });

    // Edit by keyboard and by dragging, then reload to prove it was saved.
    await button("Edit sidebar").click();
    let done = saved();
    await button("Move Notebooks up").focus();
    await page.keyboard.press("Enter");
    await done;
    done = saved();
    await button("Unpin Discover").click();
    await done;
    done = saved();
    await button("Add section").click();
    await done;
    const added = page.getByLabel("Name of section New section");
    await added.fill("Mine");
    done = saved();
    await added.press("Enter");
    await done;
    done = saved();
    await nav
      .locator("li", { hasText: "Markets" })
      .dragTo(page.getByRole("region", { name: "Mine section" }));
    await done;
    await themes("sidebar-editing");
    await button("Done").click();
    await page.reload();
    await link("Notebooks").waitFor();
    assert.deepEqual((await links(page, "Research")).slice(0, 2), [
      "Notebooks",
      "Home",
    ]);
    assert.deepEqual(await links(page, "Mine"), ["Markets"]);
    assert.equal(await link("Discover").count(), 0);
    assert.equal(await nav.getByRole("note").count(), 0);
    // Unpinned pages still open by URL.
    await page.goto(new URL("/discover", page.url()).href);
    await page.getByRole("heading", { name: "Discover" }).first().waitFor();

    // Edit sidebar holds pages and layouts, and asks before replacing one.
    const extras = page.getByRole("dialog", { name: "Layouts and pages" });
    await button("Edit sidebar").click();
    await button("Layouts and pages").click();
    done = saved();
    await button("Pin MLflow").click();
    await done;
    await themes("sidebar-layouts");
    await extras.getByRole("button", { name: /^Minimal/ }).click();
    await button("Keep mine").click();
    await extras.getByRole("button", { name: /^Minimal/ }).click();
    done = saved();
    await button("Replace layout").click();
    await done;
    await button("Close").click();
    assert.equal(await nav.getByText("MLflow").count(), 0);
    done = saved();
    await button("Reset").click();
    await done;
    await button("Done").click();
    await link("Discover").waitFor();
    // Both old addresses lead to Apps.
    for (const old of ["/tools", "/toolbox"]) {
      await page.goto(new URL(old, page.url()).href);
      await page.getByRole("heading", { name: "Apps", level: 1 }).waitFor();
    }

    // Pin a project and a notebook. A deleted file is reported, not dropped.
    await link("Projects").click();
    await button("Open Liquidity research").click();
    done = saved();
    await button("Pin").click();
    await done;
    await link("Notebooks").click();
    await page.locator(".nb-card").filter({ hasText: "book depth" }).click();
    done = saved();
    await page
      .getByRole("region", { name: "Selected notebook" })
      .getByRole("button", { name: "Pin", exact: true })
      .click();
    await done;
    const pinned = nav.getByRole("region", { name: "Pinned work" });
    await link("Home").click();
    await pinned.getByRole("link", { name: "book depth" }).click();
    await page
      .getByRole("region", { name: "Selected notebook" })
      .getByRole("heading", { name: "book depth" })
      .waitFor();
    await themes("pins");

    // Ctrl K offers pinned work first and never skips a review page.
    await page.locator("h1").first().click();
    await page.keyboard.press("Control+k");
    const palette = page.getByRole("dialog");
    await palette.getByRole("group", { name: "Pinned" }).waitFor();
    assert.equal(
      await palette.locator("[cmdk-group-heading]").first().textContent(),
      "Pinned",
    );
    await palette.getByRole("group", { name: "Recent" }).waitFor();
    await themes("search-or-run");
    await palette.getByRole("combobox").fill("open project in vs code");
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: "Apps", level: 1 }).waitFor();

    // Apps: see exactly what is set, then open with the fake editor.
    await page
      .getByRole("combobox", { name: "Research project" })
      .selectOption({ label: "liquidity_research" });
    const chosen = page.getByRole("region", { name: "Chosen app" });
    await chosen.getByLabel("More about VS Code").click();
    await chosen.getByRole("button", { name: "What Studio sets" }).click();
    await chosen.getByText("MLFLOW_TRACKING_URI").waitFor();
    await assert.rejects(readFile(opened));
    await themes("apps-settings");
    await page.keyboard.press("Escape");
    await chosen.getByRole("button", { name: "Open VS Code" }).click();
    await page.getByText("Asked VS Code to open.").waitFor();
    let record: string[] = [];
    for (let i = 0; i < 100 && record.length < 3; i++) {
      await new Promise((r) => setTimeout(r, 50));
      record = (await readFile(opened, "utf8").catch(() => ""))
        .split("\n")
        .filter(Boolean);
    }
    assert.equal(record[0], project);
    assert.equal(record[1], "--new-window " + project);

    // An app is pinned from its menu and opens its place on the Apps page.
    await chosen.getByLabel("More about VS Code").click();
    done = saved();
    await chosen.getByRole("button", { name: "Pin to sidebar" }).click();
    await done;
    await link("VS Code").waitFor();

    await rm(join(project, "notebooks", "book_depth.py"));
    await page.reload();
    await pinned.getByText("not found").waitFor();
    done = saved();
    await pinned.getByRole("button", { name: "Unpin book depth" }).click();
    await done;
    await pinned.getByText("not found").waitFor({ state: "detached" });

    // Narrow desktop, compact mode and the phone menu keep working.
    await page.setViewportSize({ width: 1024, height: 800 });
    await link("Apps").waitFor();
    await snap("sidebar-1024");
    await button("Edit sidebar").click();
    await button("Move Home down").waitFor();
    await snap("sidebar-editing-1024");
    await button("Done").click();
    await page.setViewportSize({ width: 390, height: 800 });
    await button("Toggle navigation").click();
    await link("Datasets").waitFor();
    await button("Edit sidebar").click();
    await snap("sidebar-editing-390");
    await button("Done").click();
    await link("Apps").click();
    await page.getByRole("heading", { name: "Apps", level: 1 }).waitFor();
    await snap("apps-390");
    assert.deepEqual(failures, []);
    console.log("Verified the sidebar, Apps, pins and Ctrl K.");
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
