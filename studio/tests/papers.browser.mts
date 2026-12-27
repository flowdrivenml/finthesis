/** The Papers page on made-up stored papers. No network. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "read, save, hide, undo, sort and follow on Papers",
  { timeout: 120_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const env = {
      HOME: home,
      PATH: "/usr/bin:/bin",
      FINTHESIS_TEST_EMPTY: "1",
      FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
      XDG_DATA_HOME: join(home, "own"),
      XDG_CACHE_HOME: join(home, "cache"),
      PYTHONPATH: resolve(".."),
      FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
      UV_OFFLINE: "1",
      // Nothing may leave this computer: any request would fail here.
      HTTPS_PROXY: "http://127.0.0.1:9",
      NO_PROXY: "127.0.0.1,localhost",
    };
    await promisify(execFile)(python, ["tests/papers_seed.py"], { env });
    const child = spawn(python, ["tests/fixture.py"], {
      env,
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
      const context = await browser.newContext({
        viewport: { width: 1440, height: 1000 },
        reducedMotion: "reduce",
        permissions: ["clipboard-read", "clipboard-write"],
      });
      const page = await context.newPage();
      page.setDefaultTimeout(15_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      const button = (name: string | RegExp) =>
        page.getByRole("button", { name, exact: true }).first();
      const list = page.getByRole("region", { name: "Paper list" });
      const reader = page.getByRole("article", { name: "Selected paper" });
      const titles = () => list.locator("li strong").allTextContents();
      const shows = async (expected: string[]) => {
        const wanted = expected.join("|");
        for (let i = 0; i < 100; i++) {
          if ((await titles()).join("|") === wanted) return;
          await page.waitForTimeout(50);
        }
        assert.deepEqual(await titles(), expected);
      };
      const queue = "Synthetic queue position study";
      const spread = "Synthetic spread study";
      const working = "Synthetic <b>working paper</b> without abstract";

      await page.goto(address);
      await page
        .getByRole("navigation", { name: "Workspace" })
        .getByRole("link", { name: "Papers", exact: true })
        .click();
      await shows([queue, working, spread]);
      await reader.getByRole("heading", { name: queue }).waitFor();
      await reader.getByText("Preprint, not peer reviewed").waitFor();
      await reader.getByText("Not counted yet").waitFor();
      await page.getByText("You follow nothing yet").waitFor();
      await shot("1-feed-dark");

      // Sorting, filtering and searching, all kept in the address.
      await page.getByLabel("Sort").selectOption("newest");
      await shows([spread, working, queue]);
      assert.match(page.url(), /sort=newest/);
      await page.getByLabel("Sort").selectOption("oldest");
      await shows([queue, working, spread]);
      await page
        .getByRole("combobox", { name: "Source", exact: true })
        .selectOption("repec");
      await shows([working]);
      // Downloaded text is shown as text, and a missing abstract is said.
      await list.getByRole("button", { name: /without abstract/ }).click();
      await reader.getByText("No abstract from this source").waitFor();
      await reader.getByText("Working paper, not peer reviewed").waitFor();
      assert.equal(await page.locator(".papers b").count(), 0);
      await page.reload();
      await shows([working]);
      await reader.getByText("No abstract from this source").waitFor();
      await page
        .getByRole("combobox", { name: "Source", exact: true })
        .selectOption("");
      await page.getByLabel("Sort").selectOption("best");
      await page
        .getByRole("searchbox", { name: "Search papers" })
        .fill("spread");
      await shows([spread]);
      await page.getByRole("searchbox", { name: "Search papers" }).fill("");

      // Hide at once, undo, and hide again for good. All by keyboard.
      await list.getByRole("button", { name: /spread study/ }).focus();
      await page.keyboard.press("Enter");
      await reader.getByRole("heading", { name: spread }).waitFor();
      await reader.getByRole("button", { name: "Hide" }).press("Enter");
      await shows([queue, working]);
      await button("Undo").press("Enter");
      await shows([queue, working, spread]);
      await list.getByRole("button", { name: /spread study/ }).click();
      await reader.getByRole("button", { name: "Hide" }).click();
      await shows([queue, working]);
      await page.reload();
      await shows([queue, working]);
      await button("Hidden").click();
      await shows([spread]);
      await reader.getByRole("button", { name: "Restore" }).click();
      await shows([]);
      await button("For you").click();
      await shows([queue, working, spread]);

      // Save, set the status and write a note.
      await reader.getByRole("button", { name: "Add to reading list" }).click();
      await reader.getByLabel("Read status").selectOption("reading");
      await reader.getByLabel("Your notes").fill("Check the sample.");
      await reader.getByLabel("Your notes").blur();
      await list.getByText("In reading list").waitFor();
      await reader.getByRole("button", { name: "Copy citation" }).click();
      await reader.getByText("Citation copied").waitFor();
      assert.match(
        await page.evaluate(() => navigator.clipboard.readText()),
        /^Test Author, Second Author \(2026\)\. Synthetic queue/,
      );
      await page.getByRole("button", { name: /^Reading list/ }).click();
      await shows([queue]);
      await page.reload();
      await reader.getByLabel("Your notes").waitFor();
      assert.equal(
        await reader.getByLabel("Your notes").inputValue(),
        "Check the sample.",
      );
      await button("With code").click();
      await shows([queue]);
      await reader.getByRole("link", { name: "example/queue" }).waitFor();
      await button("For you").click();

      await button("Sources").click();
      const sources = page.getByRole("region", { name: "Sources" });
      await sources
        .getByText("Thank you to arXiv for use of its open access")
        .waitFor();
      await shot("2-sources");
      await button("Sources").click();

      // Classics are apart, counted, and never in the new feed.
      const classic = "Synthetic classic article";
      await button("Classics").click();
      await shows([classic]);
      await reader.getByText("1,234, counted by Crossref").waitFor();
      await reader.getByRole("link", { name: "Open journal page" }).waitFor();
      await shot("8-classics");
      await button("For you").click();
      await shows([queue, working, spread]);

      // Switching a source off hides its papers and keeps what was saved.
      await button("Sources").click();
      await sources.getByLabel("arXiv").uncheck();
      await shows([working]);
      await page.getByRole("button", { name: /^Reading list/ }).click();
      await shows([queue]);
      await button("For you").click();
      await sources.getByLabel("arXiv").check();
      await shows([queue, working, spread]);
      // An unsafe feed address is refused with a reason.
      await sources.getByLabel("Feed address").fill("https://127.0.0.1/feed");
      await sources.getByRole("button", { name: "Preview feed" }).click();
      await sources.getByText("Studio does not read addresses").waitFor();
      await button("Sources").click();

      // Code is listed with how it was found; GitHub is asked only on a click.
      await list.getByRole("button", { name: /queue position/ }).click();
      await reader
        .getByText(/Found because it is linked in the paper’s abstract/)
        .waitFor();
      await reader.getByRole("button", { name: "Open in Discover" }).click();
      await reader.getByRole("alert").waitFor();

      // Start research makes a project, then a notebook, using the keyboard.
      await reader.getByRole("button", { name: "Start research" }).focus();
      await page.keyboard.press("Enter");
      const research = page.getByRole("dialog");
      await research.getByLabel("Project name").fill("queue study");
      await research.getByLabel("Project name").press("Enter");
      await research.getByText("Make a project first.").waitFor({
        state: "hidden",
      });
      await shot("9-start-research");
      await research.getByLabel("Notebook name").press("Enter");
      await research.getByText(/^Created notebooks\/synthetic-queue/).waitFor();
      // The same name again is refused, not overwritten.
      await research.getByRole("button", { name: "Close" }).click();
      await reader.getByRole("button", { name: "Start research" }).click();
      await research.getByRole("button", { name: "Create notebook" }).click();
      await research.getByRole("alert").waitFor();
      await page.keyboard.press("Escape");
      await research.waitFor({ state: "hidden" });

      // Follow an author, then find their papers under Following.
      await reader.getByLabel("Follow an author").selectOption("Second Author");
      await button("Following").click();
      await button("Author: Second Author").click();
      await list.getByRole("button", { name: /queue position/ }).waitFor();
      await shot("10-following");
      await button("Stop following Second Author").click();
      await page.getByText("Open a paper to follow an author").waitFor();
      await button("For you").click();

      // Following narrows "For you" and says why a paper is there.
      await button("Choose what you follow").click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel(/Market microstructure/i).check();
      await shot("3-follow");
      await dialog.getByRole("button", { name: "Done" }).click();
      await reader.getByText(/^You follow Market/).waitFor();

      // Ctrl K finds the page.
      await page.keyboard.press("Control+k");
      await page.getByRole("dialog").getByRole("combobox").fill("papers");
      await page
        .getByRole("dialog")
        .getByRole("option", { name: /Papers/ })
        .first()
        .waitFor();
      await page.keyboard.press("Escape");

      await page.evaluate(() => (localStorage.theme = "light"));
      await page.reload();
      await reader.getByRole("heading").first().waitFor();
      await shot("4-feed-light");

      // A small screen shows the list, then the paper with a way back.
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(new URL("/papers", page.url()).href);
      await list.getByRole("button", { name: /queue position/ }).waitFor();
      assert.equal(await reader.isVisible(), false);
      const wide = () =>
        page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth,
        );
      assert.ok((await wide()) <= 0, "The list fits 390 px.");
      await shot("5-phone-list-light");
      await list.getByRole("button", { name: /queue position/ }).click();
      await reader.getByRole("heading", { name: queue }).waitFor();
      assert.equal(await list.isVisible(), false);
      assert.ok((await wide()) <= 0, "The reader fits 390 px.");
      await shot("6-phone-reader-light");
      await reader.getByRole("button", { name: "Back" }).click();
      await list.getByRole("button", { name: /queue position/ }).waitFor();
      await page.evaluate(() => (localStorage.theme = "dark"));
      await page.reload();
      await list.getByRole("button", { name: /queue position/ }).waitFor();
      await shot("7-phone-list-dark");
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill("SIGINT");
      await exit;
    }
  },
);
