/** The Instruments page on recorded answers. A proxy counts anything that tries to leave. */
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
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test("find instruments and their details", { timeout: 180_000 }, async () => {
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

    // First visit: one sentence and one button, and nothing has gone out.
    const get = page.getByRole("button", { name: "Get the list" });
    await get.waitFor();
    await page.getByText("free and needs no account").waitFor();
    assert.equal(outside, 0);
    await shot("first");

    // The button asks the exchanges. None can be reached here.
    await get.click();
    const job = page.getByRole("region", { name: "Refresh" });
    await job.getByText("could not be reached").first().waitFor();
    await get.waitFor();
    assert.ok(outside > 0);

    await promisify(execFile)(python, ["tests/instruments_seed.py"], { env });
    outside = 0;
    await page.reload();
    const table = page.getByRole("table", { name: "Instruments" });
    await table.waitFor();
    await page.getByText("more than a day old").waitFor();
    await page
      .getByRole("alert")
      .getByText("last refresh of OKX did not finish")
      .waitFor();
    assert.equal(await page.getByRole("columnheader").count(), 4);
    await shot("list");

    const count = page.getByRole("status").filter({ hasText: "instruments" });
    const total = await count.innerText();
    await page.getByLabel("Search a coin or symbol").fill("btc usdt");
    await page.waitForURL(/search=btc/);
    await page.getByLabel("Type").selectOption("perpetual");
    await page.waitForURL(/type=perpetual/);
    await table.getByText("Spot").first().waitFor({ state: "detached" });
    assert.notEqual(await count.innerText(), total);

    // A filter on a common detail: a column, and a count of what has no value.
    await page.getByRole("button", { name: "Add a filter" }).click();
    const adding = page.getByRole("dialog", { name: "Add a filter" });
    await adding
      .getByRole("button", { name: "Maximum leverage", exact: true })
      .click();
    await page.getByLabel("Value of Maximum leverage").fill("50");
    await page.waitForURL(/max_leverage%7Ege%7E50/);
    await page.getByText("more left out, because").waitFor();
    await table
      .getByRole("columnheader", { name: "Maximum leverage" })
      .waitFor();
    await shot("filtered");
    // Back and reload keep the filters.
    await page.reload();
    await table.waitFor();
    assert.equal(
      await page.getByLabel("Value of Maximum leverage").inputValue(),
      "50",
    );

    // Details, the exchange's own fields, what changed, and where else it is.
    await page
      .getByRole("button", { name: /^BTC\/USDT/ })
      .first()
      .click();
    const details = page.getByRole("complementary", { name: "Details" });
    await table
      .getByRole("button", { name: /BTCUSDT/ })
      .nth(1)
      .click();
    await details.getByText("Maximum leverage", { exact: true }).waitFor();
    await details.getByRole("button", { name: /Everything \(\d+\)/ }).click();
    await details.getByLabel("Find in these details").fill("tickSize");
    await details
      .getByText(/tickSize/)
      .first()
      .waitFor();
    // In plain words first, with the exchange's name and exact value beside it.
    await details.locator("dt", { hasText: "Price step" }).first().waitFor();
    await shot("details");

    await page.getByRole("button", { name: "Remove Maximum leverage" }).click();
    await page.getByRole("button", { name: "Clear all" }).click();
    await page.waitForURL((url) => !url.search.includes("search="));

    // A choice made while a box is still being typed in loses neither.
    await page.getByLabel("Coin", { exact: true }).fill("btc");
    await page.getByLabel("Type").selectOption("perpetual");
    await page.waitForURL(
      (url) =>
        url.searchParams.get("coin") === "BTC" &&
        url.searchParams.get("type") === "perpetual",
    );
    await page.getByRole("button", { name: "Clear all" }).click();
    await page.waitForURL((url) => !url.searchParams.has("coin"));
    await page.waitForFunction(
      () =>
        document.querySelector<HTMLInputElement>(
          'input[list="instrument-coins"]',
        )?.value === "",
    );

    // Choosing columns is remembered.
    await page.getByRole("button", { name: "Choose columns" }).click();
    await page
      .getByRole("dialog", { name: "Choose columns" })
      .getByRole("checkbox", { name: "Price step" })
      .check();
    await page.getByRole("button", { name: "Done" }).click();
    await table.getByRole("columnheader", { name: "Price step" }).waitFor();
    await page.reload();
    await table.getByRole("columnheader", { name: "Price step" }).waitFor();

    // Sorting by a heading.
    await table.getByRole("button", { name: "Exchange" }).click();
    await page.waitForURL(/sort=exchange/);

    // Options are one row for each exchange and coin.
    await page.getByLabel("Type").selectOption("option");
    const group = table.getByRole("button", { name: /BTC options/ }).first();
    await group.click();
    await table
      .getByRole("button", { name: /strikes/ })
      .first()
      .click();
    const strikes = table.getByRole("table", { name: /Options expiring/ });
    await strikes.getByRole("button").first().click();
    await details.getByRole("button", { name: "Copy symbol" }).waitFor();
    await shot("options");

    // The panel: search by meaning, a ready-made set and Undo, order by keyboard.
    await page.goto(new URL("/instruments", page.url()).href);
    await page.getByRole("button", { name: "Choose columns" }).click();
    const panel = page.getByRole("dialog", { name: "Choose columns" });
    const yours = panel.getByRole("region", { name: "Your columns" });
    const chosen = () => yours.locator("li span").allInnerTexts();
    const had = await chosen();
    await panel.getByLabel("Find a detail").fill("stop order");
    await panel.getByRole("checkbox", { name: "Trailing stop" }).waitFor();
    await panel.getByLabel("Find a detail").fill("levrage");
    await panel.getByRole("checkbox", { name: "Maximum leverage" }).waitFor();
    await panel.getByLabel("Find a detail").fill("");
    await panel
      .getByRole("button", { name: "Leverage and fees" })
      .first()
      .click();
    assert.deepEqual(await chosen(), [
      "Exchange",
      "Type",
      "Maximum leverage",
      "Hours between funding",
      "Maker fee",
      "Taker fee",
    ]);
    await panel.getByRole("button", { name: /^Undo/ }).click();
    assert.deepEqual(await chosen(), had);
    await yours.getByRole("button", { name: "Move Type up" }).focus();
    await page.keyboard.press("Enter");
    assert.equal((await chosen())[0], "Type");
    await panel.getByLabel("Find a detail").fill("tick size");
    assert.equal(await panel.getByText("priceFilter.tickSize").count(), 0);
    await panel.getByLabel("Show the exchange’s own names").check();
    await panel.getByText("priceFilter.tickSize").first().waitFor();
    await panel.getByRole("table", { name: "Preview" }).waitFor();
    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value;
      }, theme);
      await shot("columns-" + theme);
    }
    await page.setViewportSize({ width: 390, height: 800 });
    assert.ok(
      await panel.evaluate((e) => e.scrollWidth <= e.clientWidth),
      "the panel fits a narrow screen",
    );
    await shot("columns-narrow");
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.keyboard.press("Escape");
    await panel.waitFor({ state: "detached" });
    assert.equal(
      await table.getByRole("columnheader").nth(1).innerText(),
      "Type\n?",
    );

    // A list saved before the plain names keeps its columns.
    await page.evaluate(() => {
      localStorage.removeItem("instrument-table");
      localStorage.setItem(
        "instrument-columns",
        JSON.stringify(["option", "bybit:leverageFilter.maxLeverage"]),
      );
    });
    await page.reload();
    for (const name of [
      "Exchange",
      "Status",
      "Call or put",
      "Maximum leverage (Bybit)",
    ])
      await table.getByRole("columnheader", { name }).waitFor();

    // More exchanges: nothing to choose from until CCXT is installed.
    await page.goto(new URL("/instruments", page.url()).href);
    await page.getByRole("button", { name: "Add exchanges" }).click();
    const more = page.getByRole("region", { name: "Add exchanges" });
    await more.getByText("CCXT is not installed yet").waitFor();
    await more.getByRole("button", { name: "Create an environment" }).waitFor();
    await more.getByRole("button", { name: "Close" }).click();

    await promisify(execFile)(python, ["tests/ccxt_seed.py"], { env });
    await page.reload();
    await page.getByRole("button", { name: "Add exchanges" }).click();
    const popular = more.getByRole("region", { name: "Popular" });
    await popular
      .getByRole("checkbox", { name: "Kraken", exact: true })
      .check();
    await more.getByLabel("Search exchanges").fill("zonda");
    await more.getByRole("checkbox", { name: "zonda" }).check();
    await shot("add");
    await more.getByRole("button", { name: "Add 2 exchanges" }).click();
    await job.getByText("needs a login").waitFor();
    await job.getByText("1 instruments").waitFor();

    // Its records are marked as coming through CCXT.
    await page
      .getByRole("combobox", { name: /^Exchange/ })
      .selectOption("kraken");
    await page
      .getByRole("status")
      .filter({ hasText: /^1 instruments$/ })
      .waitFor();
    await table.getByRole("button", { name: /BTCUSDT/ }).click();
    await details.getByText("Through CCXT 4.5.99").waitFor();
    await shot("through-ccxt");

    await page.getByRole("button", { name: "Add exchanges" }).click();
    await more.getByRole("button", { name: "Remove Kraken" }).click();
    await popular
      .getByRole("checkbox", { name: "Kraken", exact: true })
      .waitFor();

    // What's new, from the saved history: the change the earlier refresh found.
    await page.goto(new URL("/instruments?status=any", page.url()).href);
    await page.getByRole("button", { name: "What’s new" }).click();
    await page.waitForURL(/tab=new/);
    await page.getByText("History starts with the first refresh").waitFor();
    await page.getByRole("button", { name: "30 days" }).click();
    const changed = page.getByRole("region", { name: "Changed" });
    await page.getByRole("region", { name: "New", exact: true }).waitFor();
    await shot("whats-new");
    await changed
      .getByRole("button", { name: /BTCUSDT/ })
      .first()
      .click();
    await details.getByText("What changed").waitFor();
    await page.getByRole("button", { name: "Since the last refresh" }).click();
    await page.waitForURL(/period=last/);
    await page.getByRole("button", { name: "All instruments" }).click();
    await table.waitFor();

    // Nothing went out while looking around.
    assert.equal(outside, 0);
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await shot("narrow");
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
