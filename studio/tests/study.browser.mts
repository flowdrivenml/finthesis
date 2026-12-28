/** The Study page on the real Studio. A proxy counts anything that tries to leave. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test("read the study, keep a note, open it", { timeout: 180_000 }, async () => {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  let outside = 0;
  const proxy = createServer((socket) => {
    outside++;
    socket.destroy();
  });
  await once(proxy.listen(0, "127.0.0.1"), "listening");
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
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
      viewport: { width: 1440, height: 1100 },
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(20_000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const shot = async (name: string) => {
      await page.evaluate(() => scrollTo(0, 0));
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
          fullPage: true,
        });
    };
    const fits = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    await page.goto(address);
    const nav = page.getByRole("navigation", { name: "Workspace" });
    await nav.getByRole("link", { name: "Study" }).click();
    await page.getByRole("heading", { name: "Study", level: 1 }).waitFor();
    const named = page.getByRole("region", {
      name: "Named by several sources",
    });
    const picks = page.getByRole("region", { name: "Our picks" });
    await named.getByRole("button", { name: /López de Prado/ }).click();
    await page
      .getByRole("heading", { name: "Why this person is here" })
      .waitFor();
    await picks.getByRole("button", { name: /Maureen O'Hara/ }).waitFor();
    await fits();
    await shot("study-person");

    // A note stays after a reload.
    await page.getByLabel("My notes (only on this computer)").fill("chapter 2");
    await page.getByRole("button", { name: "Save note" }).click();
    await page.getByRole("button", { name: "Later" }).click();
    await page.reload();
    await page.getByRole("button", { name: "Later", pressed: true }).waitFor();
    assert.equal(
      await page.getByLabel("My notes (only on this computer)").inputValue(),
      "chapter 2",
    );

    await page.getByRole("button", { name: "Follow new papers" }).click();
    assert.equal(
      await page.getByLabel("Author to follow").inputValue(),
      "Marcos López de Prado",
    );
    await page.keyboard.press("Escape");

    // By keyboard: the tab, then a book.
    await page
      .getByRole("button", { name: "Books", exact: true })
      .press("Enter");
    const used = page.getByRole("region", {
      name: "Used by at least three universities",
    });
    await used
      .getByRole("button", { name: /Empirical Market Microstructure/ })
      .press("Enter");
    await page
      .getByRole("heading", { name: "Why this book is here" })
      .waitFor();
    await page.waitForURL(/tab=books.*id=hasbrouck/);
    await picks
      .getByRole("button", { name: /Advances in Financial Machine Learning/ })
      .waitFor();
    await shot("study-book");

    // Without data, the page offers Get data with the choices filled.
    await page.getByRole("button", { name: "Try it in a notebook" }).click();
    await page.getByText("Make a project first.").waitFor();
    await page.keyboard.press("Escape");

    await page.getByRole("button", { name: "How we chose" }).click();
    await page.getByText("we found no university course").waitFor();
    await shot("study-how");
    await page.getByRole("button", { name: "Report a problem" }).click();
    await page.getByRole("dialog").waitFor();
    await page.keyboard.press("Escape");

    await page.evaluate(
      () => (document.documentElement.dataset.theme = "light"),
    );
    await shot("study-how-light");

    await page.setViewportSize({ width: 390, height: 800 });
    await page.getByRole("button", { name: "People", exact: true }).click();
    await fits();
    await shot("study-narrow-list");
    await named.getByRole("button", { name: /Robert F. Engle/ }).click();
    await page.getByRole("button", { name: "Back to the list" }).waitFor();
    await fits();
    await shot("study-narrow-person");

    // Nothing has left this computer, and no notebook was made unasked.
    assert.equal(outside, 0);
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill();
    await exit;
    proxy.close();
  }
});
