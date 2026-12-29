/** Kalshi's tab. A proxy counts anything that tries to leave; the answers are invented. */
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

test("prediction markets", { timeout: 180_000 }, async () => {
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
      viewport: { width: 1440, height: 1000 },
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(20_000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const shot = async (name: string) => {
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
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
    await nav.getByRole("link", { name: "Instruments" }).click();

    // Before the rules are accepted: the rules, and nothing else.
    let asked = 0;
    await page.route("**/get-data/more/kalshi/markets", async (route) => {
      asked++;
      await route.fulfill({
        json: {
          read: "2026-12-29",
          total: 1,
          found: [
            {
              symbol: "KXINVENTED-1",
              label: "Above 3%",
              type: "event",
              group: "Will the invented rate rise?",
              note: "closed 2026-12-01, result: yes",
            },
          ],
        },
      });
    });
    const tabs = page.getByRole("navigation", { name: "Markets" });
    await tabs.getByRole("button", { name: "Prediction markets" }).click();
    const rules = page.getByRole("region", { name: "Rules" });
    await rules.getByRole("checkbox").waitFor();
    assert.equal(
      await page.getByRole("button", { name: "Search Kalshi" }).count(),
      0,
    );
    assert.equal(await page.getByText("Polymarket").count(), 0);
    await shot("predictions-rules");
    assert.equal(asked, 0);

    await rules.getByRole("checkbox").click();
    const words = page.getByRole("searchbox", { name: "Words of a question" });
    await words.fill("invented rate");
    assert.equal(asked, 0);
    await page.getByRole("button", { name: "Search Kalshi" }).click();
    const found = page.getByRole("table", { name: "Found on Kalshi" });
    await found.getByText("Will the invented rate rise?").waitFor();
    await found.getByText("closed 2026-12-01, result: yes").waitFor();
    await found.getByText("For your own Kalshi trading only").waitFor();
    await found.getByRole("button", { name: "Bookmark" }).click();
    await page.getByRole("button", { name: "Save this search" }).click();
    await shot("predictions-found");

    // Both stay after a reload, and nothing is asked until a saved search is pressed.
    await page.reload();
    const marked = page.getByRole("table", { name: "Bookmarked" });
    await marked.getByText("Will the invented rate rise?").waitFor();
    assert.equal(asked, 1);
    await page
      .getByRole("button", { name: "invented rate", exact: true })
      .click();
    await found.waitFor();
    assert.equal(asked, 2);
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await shot("predictions-narrow");

    // Taking the yes back forgets what was saved under it.
    await rules.getByRole("button", { name: "Take it back" }).click();
    await rules.getByRole("checkbox").waitFor();
    assert.equal(await marked.count(), 0);
    assert.deepEqual(
      await page.evaluate(() =>
        Object.keys(localStorage).filter((key) => key.startsWith("kalshi-")),
      ),
      [],
    );
    assert.equal(outside, 0);
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
