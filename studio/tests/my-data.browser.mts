/** My data on invented datasets. A proxy counts anything that tries to leave. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

type Studio = {
  page: Page;
  home: string;
  /** Requests that tried to leave this computer. */
  outside: () => number;
  seed: (...args: string[]) => Promise<string[]>;
  shot: (name: string) => Promise<void>;
  themes: (name: string) => Promise<void>;
  fits: () => Promise<void>;
  go: (path: string) => Promise<unknown>;
};

async function studio(work: (studio: Studio) => Promise<void>) {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  let left = 0;
  const proxy = createServer((socket) => {
    left++;
    socket.destroy();
  });
  await once(proxy.listen(0, "127.0.0.1"), "listening");
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
    FINTHESIS_TEST_EMPTY: "1",
    PYTHONPATH: resolve(".."),
    FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
    UV_OFFLINE: "1",
    HTTPS_PROXY: "http://127.0.0.1:" + (proxy.address() as AddressInfo).port,
    NO_PROXY: "127.0.0.1,localhost",
  };
  const child = spawn(python, ["tests/fixture.py"], {
    env,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const exit = once(child, "exit");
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
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1240 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(15_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        await page.evaluate(() => document.fonts.ready);
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      await page.goto(address);
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      try {
        await work({
          page,
          home,
          outside: () => left,
          seed: async (...args) =>
            (
              await promisify(execFile)(
                python,
                ["tests/my_data_seed.py", ...args],
                { env },
              )
            ).stdout
              .trim()
              .split("\n"),
          shot,
          themes: async (name) => {
            for (const theme of ["light", "dark"]) {
              await page.evaluate(
                (value) => (document.documentElement.dataset.theme = value),
                theme,
              );
              await shot(`${name}-${theme}`);
            }
          },
          fits: async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
            ),
          go: (path) => page.goto(new URL(path, page.url()).href),
        });
      } catch (error) {
        await shot("failed");
        throw error;
      }
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
    }
  } finally {
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
}

test("the list, its groupings and filters", { timeout: 110_000 }, () =>
  studio(async ({ page, seed, shot, themes, fits, go, outside }) => {
    const nav = page.getByRole("navigation", { name: "Workspace" });
    await nav.getByRole("link", { name: "My data" }).click();
    await page.getByText("Nothing here yet.").waitFor();
    await shot("empty");
    await seed();
    await page.reload();
    const btc = page.getByRole("region", { name: "BTC/USDT perpetual" });
    const trades = btc.getByRole("button", { name: /Trades, Binance/ });
    await trades.getByText("179 of 181 days").waitFor();
    assert.match(
      (await trades.getAttribute("aria-label"))!,
      /2 days missing, Original only, 21\.3 GB/,
    );
    await page.getByText("1 set has missing days.").waitFor();
    // Weekends are not missing, nor a day the source did not have.
    await page.getByText("4 days", { exact: true }).waitFor();
    assert.equal(await page.locator(".md-lines .md-gap").count(), 1);
    await themes("market");

    const total = await page.getByText(/ used, /).textContent();
    const by = page.getByRole("group", { name: "Group by" });
    for (const name of ["Kind of data", "Source", "Project"]) {
      await by.getByRole("button", { name }).click();
      await shot("by-" + name.toLowerCase().replaceAll(" ", "-"));
    }
    // Used in two projects: under both, and counted once.
    assert.equal(
      await page.getByRole("button", { name: /Trades, Binance/ }).count(),
      2,
    );
    assert.equal(await page.getByText(/ used, /).textContent(), total);

    // The filters work together, are in the address and survive a reload.
    await page.getByLabel("Any source").selectOption("Binance");
    await page.getByLabel("Any state").selectOption("Missing days");
    await page.getByLabel("Has data on").fill("2026-03-13");
    await page.waitForURL(
      /by=project&source=binance&state=gaps&day=2026-03-13/,
    );
    await page.reload();
    await page.getByText("1 of 8 shown").waitFor({ state: "attached" });
    await shot("filters");
    await page.getByLabel("Has data on").fill("2026-03-14");
    await page.getByText("Nothing matches these filters.").waitFor();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.waitForURL(/\/my-data\?by=project$/);
    await page.goBack();
    await page.getByText("Nothing matches these filters.").waitFor();
    await by.getByRole("button", { name: "Market" }).click();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByLabel("Search my data").fill("bybit bars");
    await page.getByText("1 of 8 shown").waitFor({ state: "attached" });
    await page.getByLabel("Search my data").fill("");
    await page.getByText("8 of 8 shown").waitFor({ state: "attached" });

    // With the keyboard: a row, then the next one.
    await btc.getByRole("button", { name: /Funding/ }).focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await page.waitForURL(/open=raw\/binance\/linear\/btcusdt\/order-book/);
    const focused = () =>
      page.evaluate(() => document.activeElement?.getAttribute("aria-label"));
    assert.match((await focused())!, /Order book/);

    // An old address opens the same dataset, also by its standard format.
    await go("/data-sources/mine/canonical/bybit/linear/ethusdt/trades");
    await page.waitForURL(/\/my-data\?open=canonical\/bybit/);
    await page
      .getByRole("button", {
        name: /ETH\/USDT perpetual, Trades/,
        pressed: true,
      })
      .waitFor();

    // Narrow: the list alone, then the chosen dataset alone.
    await page.setViewportSize({ width: 390, height: 844 });
    await go("/my-data");
    await trades.waitFor();
    await fits();
    await shot("narrow");
    await trades.click();
    await page.getByRole("button", { name: "Back to the list" }).waitFor();
    assert.equal(await trades.isVisible(), false);
    await fits();
    await page.getByRole("button", { name: "Back to the list" }).click();
    await trades.waitFor();
    assert.equal(outside(), 0);
  }),
);

test("two thousand datasets stay quick", { timeout: 110_000 }, () =>
  studio(async ({ page, seed, go }) => {
    await seed("2000");
    await go("/my-data");
    const status = page.getByText("2008 of 2008 shown");
    await status.waitFor({ state: "attached" });
    const took = async (work: () => Promise<unknown>) => {
      const began = performance.now();
      await work();
      return performance.now() - began;
    };
    const filter = await took(async () => {
      await page.getByLabel("Any source").selectOption("Kraken");
      await page.getByText("2000 of 2008 shown").waitFor({ state: "attached" });
    });
    const group = await took(async () => {
      await page.getByRole("button", { name: "Kind of data" }).click();
      await page.getByRole("region", { name: "Trades" }).waitFor();
    });
    // Generous for a busy computer; each takes a fraction of a second.
    assert.ok(filter < 3000 && group < 3000, `${filter} ${group}`);
    await page.getByRole("button", { name: "Show 200 more" }).click();
    assert.equal(await page.locator(".md-row").count(), 400);
  }),
);

test("one dataset: notebook, days, format, files", { timeout: 110_000 }, () =>
  studio(async ({ page, home, seed, shot, fits, go, outside }) => {
    await seed();
    await go("/my-data?open=raw/binance/linear/btcusdt/trades");
    const panel = page.getByRole("complementary", { name: "Chosen data" });
    await panel.getByRole("heading", { name: "Trades" }).waitFor();
    await panel.getByText("1 January to 30 June 2026").waitFor();
    await panel
      .getByRole("listitem", { name: "2 days missing" })
      .getByText(/^14 and 15 March 2026, about 238 MB\. .* free\.$/)
      .waitFor();
    await panel
      .getByText(/converter for Binance trades isn’t ready yet/)
      .waitFor();
    assert.equal(
      await panel.getByRole("button", { name: "Convert" }).count(),
      0,
    );
    await panel.getByRole("link", { name: /funding.study/i }).waitFor();
    await shot("panel");
    // Opening asked nobody. A click does, and a source that is away is no error.
    assert.equal(outside(), 0);
    await panel.getByRole("button", { name: "Look for newer days" }).click();
    await panel
      .getByText(/Asking Binance|could not be reached/)
      .first()
      .waitFor();
    // The page goes on meanwhile.
    await panel.getByText("Files and source").click();
    await panel.getByText("Version 1: 179 files").waitFor();
    await panel
      .getByText("Your data is unchanged.")
      .waitFor({ timeout: 60_000 });
    assert.ok(outside() > 0);

    // A new notebook in a chosen project, and the same in one that exists.
    await panel.getByRole("button", { name: "Use in a notebook" }).click();
    const form = panel.getByRole("form", { name: "Use in a notebook" });
    await form.getByLabel("Project").selectOption({ index: 1 });
    await form.getByRole("button", { name: "Create the notebook" }).click();
    await form.getByText("Added.").waitFor();
    await form
      .getByLabel("Notebook", { exact: true })
      .selectOption({ index: 1 });
    await form.getByRole("button", { name: "Add to this notebook" }).click();
    await form.getByText(/Added as trades_1|already loads it/).waitFor();
    await shot("panel-notebook");

    // The rules of a source stay visible.
    await page
      .getByRole("button", { name: /^AAPL, Bars/ })
      .first()
      .click();
    await panel.getByText("For your own research only.").waitFor();
    await panel.getByText("Original and standard format").waitFor();
    // A day the source did not have, and first rows from inside a zip.
    await page.getByRole("button", { name: /Mark price/ }).click();
    await panel
      .getByText(
        "The source had nothing for 3 November 2026 when we asked on 20 December 2026.",
      )
      .waitFor();
    await panel.getByText("87421.10").waitFor();

    // Moved files: look, see what was found, and only then save.
    await promisify(execFile)("mv", [
      join(home, "own files", "recording"),
      join(home, "moved here"),
    ]);
    await page.reload();
    await page.getByLabel("Any state").selectOption("Files not found");
    await page.getByRole("button", { name: /My recording/ }).click();
    await panel.getByRole("button", { name: "Find the files" }).click();
    await panel.getByRole("button", { name: "moved here/" }).click();
    await panel.getByText("30 files").waitFor();
    await shot("find-files");
    await panel.getByRole("button", { name: "Look in this folder" }).click();
    await panel
      .getByText(/None of them|found/)
      .first()
      .waitFor();

    // My own files, added from a small form.
    await promisify(execFile)("sh", [
      "-c",
      `mkdir "${home}/notes" && echo 1,2 > "${home}/notes/a.csv"`,
    ]);
    await go("/my-data");
    await page.getByRole("button", { name: "Add my own files" }).click();
    const add = page.getByRole("region", { name: "Add my own files" });
    await add.getByRole("button", { name: "notes/" }).click();
    await add.getByRole("button", { name: "Use this folder" }).click();
    await add.getByLabel("Name").fill("Night notes");
    await add.getByLabel("Kind").selectOption("Something else");
    await shot("add-own");
    await add.getByRole("button", { name: "Add", exact: true }).click();
    await page.waitForURL(/open=raw\/my-files\/night-notes/);
    await panel.getByText("These are your own files").waitFor();

    await page.setViewportSize({ width: 390, height: 844 });
    await fits();
    await shot("panel-narrow");
  }),
);

test("delete: some days, everything, several", { timeout: 110_000 }, () =>
  studio(async ({ page, home, seed, shot, themes, fits, go, outside }) => {
    await seed();
    await go("/my-data?open=raw/bybit/linear/ethusdt/trades");
    const panel = page.getByRole("complementary", { name: "Chosen data" });
    await panel.getByRole("button", { name: "Delete…" }).click();
    const form = panel.getByRole("region", { name: "Delete" });
    const go_ = form.getByRole("button", { name: "Delete", exact: true });
    await form.getByLabel("Some days").waitFor();
    // Nothing is chosen beforehand, and nothing can be clicked yet.
    assert.equal(await form.locator("input:checked").count(), 0);
    assert.ok(await go_.isDisabled());
    await form.getByLabel("Some days").check();
    assert.equal(await form.getByLabel("First day").inputValue(), "");
    assert.ok(await go_.isDisabled());
    await form.getByLabel("First day").fill("2026-04-01");
    await form.getByLabel("Last day").fill("2026-04-10");
    await form.getByText("This deletes 20 files. 800 MB come back.").waitFor();
    await form.getByText("Standard format: 1 to 10 April 2026").waitFor();
    await form.getByText(/^Used in Night momentum/).waitFor();
    await form.getByText(/You can download it again/).waitFor();
    await themes("delete-days");
    await go_.click();
    await page.getByText("800 MB came back.").waitFor();
    const row = page.getByRole("button", {
      name: /ETH.USDT perpetual, Trades/,
    });
    await row.getByText("81 days").waitFor();
    await row.click();
    // Not an alarm, and offered again.
    await panel.getByText("10 days deleted by you").waitFor();
    assert.equal(await row.locator(".md-gap").count(), 0);
    await panel.getByText("Files and source").click();
    await panel
      .getByText(/Version 1.*Some of its files were deleted/)
      .first()
      .waitFor();

    // My own files are only taken off the list.
    await page.getByRole("button", { name: /My recording/ }).click();
    await panel.getByRole("button", { name: "Take off the list…" }).click();
    await form.getByText("No file is deleted.").waitFor();
    await form
      .getByRole("button", { name: "Take off the list", exact: true })
      .click();
    await page.getByText(/^My recording.*done/).waitFor();
    const { readdir } = await import("node:fs/promises");
    assert.equal(
      (await readdir(join(home, "own files", "recording"))).length,
      30,
    );

    // Several, only of what the filters show.
    await page.getByRole("button", { name: "Select several" }).click();
    const marked = page.getByRole("complementary", { name: "Selected data" });
    await marked.getByText("0 selected").waitFor();
    await page.getByRole("button", { name: /Funding, Binance/ }).click();
    await page.getByRole("button", { name: /Order book, Binance/ }).click();
    await page.getByRole("button", { name: /Mark price/ }).click();
    await marked.getByText("3 selected").waitFor();
    await marked.getByText(/This deletes 751 files/).waitFor();
    await shot("delete-several");
    await page.getByLabel("Any source").selectOption("Binance");
    await marked.getByText("2 selected").waitFor();
    await marked.getByText(/This deletes 747 files/).waitFor();
    await marked.getByRole("button", { name: "Delete", exact: true }).click();
    await page.getByText(/^2 sets: done/).waitFor();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByText("5 of 5 shown").waitFor({ state: "attached" });
    await shot("after-delete");

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "Select several" }).click();
    await page.getByRole("button", { name: /Mark price/ }).click();
    await marked.getByText("1 selected").waitFor();
    await fits();
    await shot("delete-narrow");
    assert.equal(outside(), 0);
  }),
);

test(
  "a saved result: the same files or the new ones",
  { timeout: 110_000 },
  () =>
    studio(async ({ page, seed, shot, themes, fits, go, outside }) => {
      await seed();
      await go("/my-data?open=raw/bybit/linear/ethusdt/trades");
      const part = page.getByRole("region", {
        name: "Notebooks that read other files now",
      });
      await part
        .getByText("This now reads 30 more days than the saved result.")
        .waitFor();
      await part.scrollIntoViewIfNeeded();
      await themes("same-files");
      const same = part.getByRole("button", { name: "Same files as before" });
      await same.focus();
      await page.keyboard.press("Enter");
      await part
        .getByText("Reads the same files as the saved result.")
        .waitFor();
      await part.getByRole("button", { name: "Use the new files" }).click();
      // Nothing is different any more, so nothing is said.
      await part.waitFor({ state: "detached" });

      // The result itself still knows its files.
      await go("/results");
      const main = page.getByRole("main");
      await main.getByRole("button", { name: /night.momentum/i }).click();
      await page.getByRole("button", { name: "Local snapshots" }).click();
      await page.getByRole("button", { name: "Verify files" }).click();
      await page.getByText(/This now reads 30 more days than/).waitFor();
      await page
        .getByRole("button", { name: "Use the same files again" })
        .click();
      await page
        .getByText(/first.ipynb reads the files of this result again/)
        .waitFor();
      await shot("result-files");
      await page.setViewportSize({ width: 390, height: 844 });
      await go("/my-data?open=raw/bybit/linear/ethusdt/trades");
      await part
        .getByText("Reads the same files as the saved result.")
        .waitFor();
      await fits();
      assert.equal(outside(), 0);
    }),
);
