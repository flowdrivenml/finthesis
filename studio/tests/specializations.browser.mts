import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import test from "node:test";
import { chromium } from "playwright";

test("Specializations: directory, page, Explore, sidebar and Ctrl K", async () => {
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

    const synced: string[] = [];
    page.on("request", (request) => {
      if (
        request.method() === "POST" &&
        request.url().endsWith("/discover/sync")
      )
        synced.push(request.postData() ?? "");
    });
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
        });
    };
    const flyout = page.getByRole("navigation", { name: "Specializations" });
    const chevron = button("Show specializations");
    const view = (name: string) =>
      page
        .getByRole("navigation", { name: "Discover views" })
        .getByRole("link", { name, exact: true });

    await page.goto(address);
    await page.getByRole("link", { name: "Discover", exact: true }).click();
    await page.locator(".dc-empty").getByRole("button").click();
    await expect(["lobster", "bookworm", "replay"]);
    await page.getByText("Follow the work you do").waitFor();

    // Looking around asks nothing of GitHub.
    const before = synced.length;
    await view("Specializations").click();
    await page.getByRole("heading", { name: "Specializations" }).waitFor();
    await chevron.click();
    await flyout.getByRole("link", { name: /Compare all/ }).waitFor();
    await page.keyboard.press("Escape");
    await flyout.waitFor({ state: "detached" });
    assert.equal(synced.length, before);

    // Following searches its categories; Explore then ranks around it.
    await button("Follow Market Microstructure").click();
    await button("Unfollow Market Microstructure").waitFor();
    assert.ok(synced.length > before);
    await shot("directory");
    await view("Explore").click();
    const forYou = page.getByRole("region", { name: "For you" });
    await forYou.getByRole("article", { name: /lobster$/ }).waitFor();
    await forYou.locator("summary", { hasText: "Core" }).first().click();
    await forYou.getByText("Topic matched: order-book").first().waitFor();
    await shot("explore");

    // The flyout: mouse, chevron and keyboard.
    const discover = page
      .getByRole("navigation", { name: "Workspace" })
      .getByRole("link", { name: "Discover", exact: true });
    await discover.hover();
    await flyout.waitFor();
    await shot("flyout");
    await page.mouse.move(900, 700);
    await flyout.waitFor({ state: "detached" });
    await chevron.focus();
    await page.keyboard.press("Enter");
    await flyout.waitFor();
    await page.waitForFunction(() =>
      document.activeElement?.closest(".sb-flyout"),
    );
    await page.keyboard.press("Escape");
    await flyout.waitFor({ state: "detached" });
    assert.equal(
      await chevron.evaluate((node) => node === document.activeElement),
      true,
    );
    await chevron.click();
    await flyout
      .getByRole("link", { name: "Market Microstructure" })
      .first()
      .click();
    await page
      .getByRole("heading", { name: "Market Microstructure", exact: true })
      .waitFor();
    assert.match(
      page.url(),
      /\/discover\/for\/market-microstructure-developer/,
    );

    // The page keeps its own condition when filters are cleared.
    const results = page.locator(".dc-results .dc-card");
    await results.first().waitFor();
    await page.getByLabel("Search the catalogue").fill("lobster");
    await page.getByRole("button", { name: "Clear all" }).waitFor();
    await button("Clear all").click();
    await page.getByLabel("Search the catalogue").waitFor();
    assert.match(page.url(), /\/discover\/for\//);
    const sections = page.getByRole("group", { name: "Sections" });
    await sections.getByRole("button").nth(1).click();
    assert.match(page.url(), /section=/);
    await results.first().waitFor();
    await page
      .getByRole("complementary", { name: "Filters" })
      .getByRole("checkbox", { name: /^Rust/ })
      .check();
    assert.match(page.url(), /section=.*|language=Rust/);
    assert.match(page.url(), /section=/);
    await shot("specialization");
    await button("Trending now").click();
    await page.getByRole("heading", { name: /^Trending starts in/ }).waitFor();
    // Emerging and Learn have their own membership and say so when empty.
    await button("Best fit").click();
    await button("Clear all").click();
    await button("Emerging").click();
    await page.getByRole("heading", { name: "Nothing emerging yet" }).waitFor();
    await page.getByText(/created since \d{4}-\d{2}-01/).waitFor();
    await button("Learn").click();
    await page
      .getByRole("heading", {
        name: "No learning material in the catalogue yet",
      })
      .waitFor();
    await button("Best fit").click();

    // A saved search remembers the specialization.
    await button("Save search").click();
    await page.getByLabel("Smart collection name").fill("Order books");
    await button("Create smart collection").click();
    await page.getByRole("heading", { name: "Order books" }).waitFor();
    await page.getByRole("article", { name: /lobster$/ }).waitFor();

    // Ctrl K navigates to a specialization.
    await page.keyboard.press("Control+k");
    await page
      .getByRole("dialog")
      .getByRole("combobox")
      .fill("backtesting engine");
    await page.getByRole("option", { name: /Backtesting Engine/ }).click();
    await page
      .getByRole("heading", { name: "Backtesting Engine", exact: true })
      .waitFor();

    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => (localStorage.theme = value), theme);
      for (const width of [390, 1000, 1366]) {
        await page.setViewportSize({ width, height: 800 });
        for (const path of [
          "/discover",
          "/discover/specializations",
          "/discover/for/market-microstructure-developer",
        ]) {
          await page.goto(new URL(path, page.url()).href);
          await page.getByRole("heading", { level: 2 }).first().waitFor();
          await fits();
        }
        if (width === 1366) await shot("specialization-" + theme);
      }
    }

    await page.goto(new URL("/discover/specializations", page.url()).href);
    await button("Unfollow Market Microstructure").click();
    await button("Follow Market Microstructure").waitFor();
    await view("Explore").click();
    await page.getByText("Follow the work you do").waitFor();

    // In the drawer of a small screen the chevron opens a plain list.
    await page.setViewportSize({ width: 390, height: 800 });
    await button("Toggle navigation").click();
    await chevron.click();
    await flyout.getByRole("link", { name: /Compare all/ }).waitFor();
    await fits();
    await shot("drawer");

    assert.deepEqual(failures, []);
    assert.deepEqual(external, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    await rm(home, { recursive: true, force: true });
  }
});
