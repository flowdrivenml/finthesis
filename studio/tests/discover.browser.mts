import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import test from "node:test";
import { chromium } from "playwright";

test("Discover works end to end against a fake GitHub", async () => {
  const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  const offline = join(home, "offline");
  const env = {
    HOME: home,
    FINTHESIS_TEST_EMPTY: "1",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS ?? "",
    DISCOVER_OFFLINE: offline,
    PATH: process.env.PATH,
    PYTHONPATH: resolve(".."),
    FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
    UV_OFFLINE: "1",
    UV_CACHE_DIR: execFileSync("uv", ["cache", "dir"], {
      encoding: "utf8",
    }).trim(),
  };
  const child = spawn(python, ["-m", "studio.tests.discover_fixture"], {
    env,
    cwd: resolve(".."),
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
      viewport: { width: 1366, height: 768 },
    });
    page.setDefaultTimeout(20000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const external: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).hostname !== "127.0.0.1")
        external.push(request.url());
    });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const cards = page.locator(".dc-card:visible");
    const titles = () =>
      cards.evaluateAll((all) =>
        all.map((card) => card.getAttribute("aria-label")!.split("/")[1]),
      );
    const expect = async (expected: string[]) => {
      await page.waitForFunction(
        (wanted) =>
          [...document.querySelectorAll(".dc-card")]
            .filter((card) => card.checkVisibility())
            .map((card) => card.getAttribute("aria-label")!.split("/")[1])
            .join() === wanted,
        expected.join(),
      );
      assert.deepEqual(await titles(), expected);
    };
    const fits = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );

    // First use: nothing is fetched until asked.
    await page.goto(address);
    await page.getByRole("link", { name: "Discover", exact: true }).click();
    await page
      .getByRole("heading", { name: "Build your research catalogue" })
      .waitFor();
    await page.locator(".dc-empty").getByRole("button").click();
    await expect(["lobster", "bookworm", "replay"]);
    await fits();
    assert.equal(
      await page.getByRole("button", { name: /in FinThesis$/ }).count(),
      3,
    );

    // Search and faceted filtering.
    await page.getByLabel("Search the catalogue").fill("replay");
    await expect(["replay", "lobster"].slice(0, 1));
    await page.getByLabel("Search the catalogue").fill("");
    await expect(["lobster", "bookworm", "replay"]);
    const facets = page.getByRole("complementary", { name: "Filters" });
    const category = (name: string) =>
      facets.getByRole("checkbox", { name: new RegExp("^" + name) });
    await category("Market microstructure").check();
    await expect(["lobster", "bookworm"]);
    await category("Backtesting and simulation").check();
    await expect(["lobster", "bookworm", "replay"]); // union counts each once
    await button("Match all").click();
    await expect(["bookworm"]);
    await button("Clear all").click();
    await facets.getByRole("checkbox", { name: /^Rust/ }).check();
    await expect(["lobster"]);
    await button("Remove filter Rust").click();
    await page.getByLabel("Sort by").selectOption("forks");
    await expect(["replay", "bookworm", "lobster"]);
    await button("Table view").click();
    await page.locator(".dc-table tbody tr").nth(2).waitFor();
    await fits();
    await button("Gallery view").click();

    // Keyboard navigation, safe README and returning to the same results.
    await facets.getByRole("checkbox", { name: /^Rust/ }).check();
    await expect(["lobster"]);
    const filtered = page.url();
    await cards.first().locator(".dc-title").focus();
    await page.keyboard.press("Enter");
    await page.getByRole("tab", { name: "README" }).click();
    await page.getByRole("heading", { name: "Lobster", exact: true }).waitFor();
    assert.equal(
      await page.evaluate(() => (window as { hacked?: number }).hacked),
      undefined,
    );
    assert.equal(
      await page.locator(".dc-readme :is(script, iframe, img)").count(),
      0,
    );
    assert.equal(
      await page.locator('.dc-readme a[href^="javascript"]').count(),
      0,
    );
    assert.equal(await page.locator(".dc-readme .pl-k").textContent(), "fn");
    await button("Back to results").click();
    await expect(["lobster"]);
    assert.equal(page.url(), filtered);

    // A link restores filters after a full reload.
    await page.reload();
    await expect(["lobster"]);

    // Bookmarks and collections.
    await button("Save acme-research/lobster").click();
    await button("Remove bookmark acme-research/lobster").waitFor();
    await button("Save search").click();
    await page.getByLabel("Smart collection name").fill("Rust books");
    await button("Create smart collection").click();
    await page.getByRole("heading", { name: "Rust books" }).waitFor();
    await expect(["lobster"]);
    await page.getByRole("link", { name: /^Saved/ }).click();
    await expect(["lobster"]);
    await page.getByRole("link", { name: "Collections", exact: true }).click();
    await page.getByLabel("New collection name").fill("To investigate");
    await button("New collection").click();
    await page.getByRole("button", { name: /^To investigate/ }).waitFor();

    // A custom discovery rule with a preview.
    await page.getByRole("link", { name: "Categories", exact: true }).click();
    await button("New category").click();
    await page.getByLabel("Name", { exact: true }).fill("Replay tools");
    await page.getByLabel("Topics · any of").fill("backtesting");
    await button("Preview matches").click();
    await page
      .getByText("2 of 3 stored repositories", { exact: false })
      .waitFor();
    await button("Save category").click();
    await page.getByRole("button", { name: /^Replay tools/ }).waitFor();

    // Many groups: each collapses, and search opens what it finds.
    const group = page.locator(".dc-group", { hasText: "AI for markets" });
    await group.locator("summary").focus();
    await page.keyboard.press("Enter");
    const card = page.getByRole("button", { name: /^News sentiment/ });
    await card.waitFor({ state: "hidden" });
    await page.getByLabel("Search categories").fill("news sentiment");
    await card.waitFor();
    assert.equal(await page.locator(".dc-group").count(), 1);
    await page.getByLabel("Search categories").fill("");
    await card.waitFor({ state: "hidden" });
    await group.locator("summary").click();
    await card.waitFor();

    // Package lookup and the reviewed handoff.
    await page.getByRole("link", { name: "Explore", exact: true }).click();
    await page.getByLabel("Search the catalogue").fill("lobster");
    await expect(["lobster"]);
    await button("Find package").click();
    await button("Add lobster to selection").click();
    await button("Review for environment").click();
    await page.getByText("Standard research is protected").waitFor();
    await button("New environment").click();
    await page.getByLabel("Environment name").waitFor();
    await button("Close").click();
    await button("Deselect lobster").click();
    assert.equal(
      await page.getByRole("region", { name: "Selected packages" }).count(),
      0,
    );
    await page.getByLabel("Target environment").selectOption("standard");

    // Public stars, then offline: the local catalogue keeps working.
    await page.getByRole("link", { name: "GitHub", exact: true }).click();
    await page.getByLabel("GitHub username").fill("researcher");
    await button("Import stars").click();
    await expect(["replay"]);
    await writeFile(offline, "");
    await page.getByLabel("Search GitHub").fill("anything");
    await button("Search GitHub").click();
    await page
      .getByText("GitHub cannot be reached", { exact: false })
      .waitFor();
    await page.getByRole("link", { name: "Explore", exact: true }).click();
    await expect(["lobster", "bookworm", "replay"]);

    await page.setViewportSize({ width: 700, height: 800 });
    await fits();
    await button("Filters").click();
    await category("Market microstructure").waitFor();

    // Removing from suggestions: one action, with Undo in reach of the keyboard.
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.getByRole("link", { name: "Explore", exact: true }).click();
    await page.getByLabel("Sort by").selectOption("stars");
    await expect(["lobster", "bookworm", "replay"]);
    const remove = () =>
      button("Remove from suggestions: acme-research/lobster");
    const notice = page.getByRole("region", { name: "Removed repository" });
    await remove().focus();
    await page.keyboard.press("Enter");
    await expect(["bookworm", "replay"]);
    await notice.waitFor();
    await page.waitForFunction(
      () => document.activeElement?.textContent === "Undo",
    );
    await page.keyboard.press("Enter");
    await expect(["lobster", "bookworm", "replay"]);
    await notice.waitFor({ state: "detached" });

    await button("Table view").click();
    await remove().click();
    await page.locator(".dc-table tbody tr").nth(2).waitFor({
      state: "detached",
    });
    await button("Not about trading").click();
    await notice
      .locator('[aria-pressed="true"]', { hasText: "Not about trading" })
      .waitFor();
    await button("Gallery view").click();
    await button("Dismiss").click();

    // A saved repository stays saved, and says why it left Explore.
    await page.getByRole("link", { name: /^Saved/ }).click();
    await expect(["lobster"]);
    await cards.first().getByText("Hidden from suggestions").waitFor();

    const hiddenList = async (count: number) => {
      await page.getByLabel("Discovery settings").click();
      await page
        .getByRole("link", { name: `Hidden repositories (${count})` })
        .click();
      await page
        .getByRole("heading", { name: "Hidden repositories" })
        .waitFor();
    };
    await hiddenList(1);
    const rows = page.locator(".dc-hidden li");
    await rows.getByText("Not about trading").waitFor();
    await page.getByLabel("Search hidden repositories").fill("nothing");
    await page.getByText("No hidden repository matches.").waitFor();
    await page.getByLabel("Search hidden repositories").fill("lobster");
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await button("Restore acme-research/lobster").focus();
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: "Nothing hidden" }).waitFor();
    await page.getByRole("link", { name: "Explore", exact: true }).click();
    await expect(["lobster", "bookworm", "replay"]);

    // The repository page, and the list after downloaded metadata is cleared.
    await cards.first().locator(".dc-title").click();
    await button("Mark as trading").click();
    await button("Marked as trading").click();
    await button("Remove from suggestions").click();
    await notice.waitFor();
    await button("Restore to suggestions").waitFor();
    await fits();
    await button("Back to results").click();
    await expect(["bookworm", "replay"]);
    await page.getByLabel("Discovery settings").click();
    await button("Clear downloaded metadata").click();
    await page.getByLabel("Discovery settings").click();
    await hiddenList(1);
    await rows.getByText("acme-research/lobster").waitFor();
    await page.reload();
    await rows.getByText("acme-research/lobster").waitFor();
    await button("Restore acme-research/lobster").click();
    await page.getByRole("heading", { name: "Nothing hidden" }).waitFor();

    // General tools: off by default, searched and listed only on request.
    await rm(offline);
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.getByRole("link", { name: "Explore", exact: true }).click();
    const switcher = page.getByRole("switch", { name: "Show general tools" });
    assert.equal(await switcher.isChecked(), false);
    await switcher.focus();
    await page.keyboard.press("Space");
    await button("Refresh").click();
    const general = page.getByRole("region", { name: "General tools" });
    await general.getByRole("article", { name: /framer$/ }).waitFor();
    await expect(["lobster", "bookworm", "replay", "framer"]);
    await general.getByText("General tool: no trading evidence").waitFor();
    await page.getByText("Trading: topic backtesting").first().waitFor();
    await page.reload();
    await general.getByRole("article", { name: /framer$/ }).waitFor();
    assert.equal(await switcher.isChecked(), true);

    await switcher.click();
    await expect(["lobster", "bookworm", "replay"]);
    await page.getByLabel("Search the catalogue").fill("framer");
    await page.getByText("1 general tool also matches.").waitFor();
    await button("Show them").click();
    await general.getByRole("article", { name: /framer$/ }).waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await general.getByRole("button", { name: "Mark as trading" }).click();
    await general.getByRole("article").waitFor({ state: "detached" });
    await page.getByText("Trading: marked as trading by you").waitFor();
    await expect(["framer"]);
    await fits();

    // Optional sign-in: a code to enter on github.com, then the account.
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
        });
    };
    await page.getByRole("link", { name: "GitHub", exact: true }).click();
    const panel = page.getByRole("group", { name: "GitHub login" });
    await panel.getByRole("button", { name: "Sign in with GitHub" }).waitFor();
    await fits();
    await shot("login-out-390");
    await panel.getByRole("button", { name: "Sign in with GitHub" }).focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Connect GitHub" });
    await dialog.getByText("WDJB-MJHT").waitFor();
    await dialog.getByRole("button", { name: "Copy" }).waitFor();
    await fits();
    await shot("login-code-390");
    await panel.getByLabel("GitHub: test-reader").waitFor();
    await dialog.waitFor({ state: "hidden" });
    await panel.getByLabel("GitHub: test-reader").click();
    await panel.getByText("until Studio closes").waitFor();
    await shot("login-in-390");
    await page.setViewportSize({ width: 1366, height: 768 });
    await shot("login-in-1366");
    await panel.getByRole("button", { name: "Disconnect" }).click();
    await panel.getByRole("button", { name: "Sign in with GitHub" }).waitFor();

    assert.deepEqual(failures, []);
    assert.deepEqual(external, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    await rm(home, { recursive: true, force: true });
  }
});
