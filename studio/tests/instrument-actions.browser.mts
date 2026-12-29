/** Get, use, save and compare on the Instruments page, on invented sources. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };

test("the rows, details, saved and several", { timeout: 170_000 }, () =>
  studio(async ({ page, home, python, shot, themes, fits, go, outside }) => {
    const asked = () =>
      existsSync(join(home, "asked.txt"))
        ? readFileSync(join(home, "asked.txt"), "utf8").trim().split("\n")
        : [];
    await Promise.all([
      python("order_seed.py"),
      python("instruments_seed.py"),
      python("markets_seed.py"),
    ]);
    let reads = 0;
    page.on("request", (request) => {
      if (request.url().endsWith("/instruments/mine")) reads++;
    });
    await go("/instruments?coin=BTC");
    const table = page.getByRole("table", { name: "Instruments" });
    const row = (name: RegExp) => table.getByRole("row", { name }).first();
    const perp = row(/BTC\/USDT\s*BTCUSDT\s*You have data/);
    await perp.waitFor();
    // Only the market there is data of, not the same symbol elsewhere.
    assert.equal(await table.getByText("You have data").count(), 1);
    assert.equal(reads, 1);

    // Pointing at a row shows its buttons and moves nothing.
    const edge = async () =>
      (await table
        .getByRole("columnheader", { name: "Exchange" })
        .boundingBox())!.x;
    const at = await edge();
    await perp.hover();
    assert.ok(await perp.getByRole("button", { name: "Get data" }).isVisible());
    assert.equal(await edge(), at);
    await themes("hover");

    // The bookmark, and the views.
    await perp.getByRole("button", { name: "Saved" }).click();
    const views = page.getByRole("group", { name: "Which instruments" });
    await views.getByRole("button", { name: "Saved" }).click();
    await page.getByText("1 instruments", { exact: true }).waitFor();
    await shot("saved");
    await page.reload();
    await page.getByText("1 instruments", { exact: true }).waitFor();
    await views.getByRole("button", { name: "With my data" }).click();
    await page.waitForURL(/view=mine/);
    await perp.waitFor();
    await views.getByRole("button", { name: "All", exact: true }).click();

    // The details begin with the data.
    await perp.getByRole("button", { name: /BTCUSDT/ }).click();
    const details = page.getByRole("complementary", { name: "Details" });
    const data = details.getByRole("region", { name: "Data" });
    const trades = data.getByRole("listitem", { name: "Every trade" });
    await trades.getByText(/ to .* 20\d\d/).waitFor();
    await themes("details");
    await trades.getByRole("button", { name: /^Use/ }).click();
    await trades.getByRole("form", { name: "Use in a notebook" }).waitFor();
    await trades.getByRole("button", { name: "Get every trade" }).click();
    const panel = page.locator("aside.or");
    await panel.getByText("26 days. You already have 4").waitFor();
    await panel.getByRole("button", { name: "Close Get data" }).click();
    await details.waitFor();

    // Several, through a filter that hides one of them.
    const tick = (name: RegExp) => page.getByRole("checkbox", { name });
    await tick(/^Select BTC\/USDT perpetual, Binance$/).check();
    await tick(/^Select BTC\/USDT, Binance$/).check();
    const bar = page.getByRole("region", { name: "Chosen instruments" });
    await bar.getByText("2 chosen").waitFor();
    await page.getByLabel("Type").selectOption("perpetual");
    await bar.getByText("1 not on this page now").waitFor();
    await tick(/^Select BTC\/USDT perpetual, Bybit$/).check();
    await bar.getByRole("button", { name: "Get data for 3" }).click();
    await panel.getByRole("heading", { name: "Get data for 3" }).waitFor();
    await panel.getByText("1 of them is not on this page now.").waitFor();
    await panel.getByRole("button", { name: "Last 7 days" }).click();
    await themes("several-before");
    // Hovering, ticking, filtering, saving and choosing have asked nobody.
    assert.deepEqual(asked(), []);
    await panel.getByRole("button", { name: "Check the size" }).click();
    await panel.getByText("Size unknown").waitFor({ timeout: 60_000 });
    await panel
      .getByRole("button", { name: /^Get .* and 1 of unknown size$/ })
      .waitFor();
    await themes("several-after");
    assert.ok(!asked().some((line) => /GET .*\.zip$/.test(line)));

    // Compare the two that have files.
    await tick(/^Select BTC\/USDT perpetual, Bybit$/).uncheck();
    await bar.getByRole("button", { name: "Compare in a notebook" }).click();
    await panel.getByRole("heading", { name: "Compare 2" }).waitFor();
    await panel.getByRole("button", { name: "Last 7 days" }).click();
    await panel.getByRole("button", { name: "Check the size" }).click();
    await panel.getByRole("button", { name: /^Get / }).last().click();
    await panel.getByText("Started. You can keep working.").waitFor();
    await panel.getByText("Open notebook").waitFor({ timeout: 40_000 });
    await shot("compare-done");
    await bar.getByRole("button", { name: "Clear" }).click();

    // No source: a request the person sends, or not.
    await python(
      "-c",
      `import asyncio
from pathlib import Path
from forge.tests.unit.instruments.exchange_answers import run
asyncio.run(run(Path.home() / "empty checkout" / "data", "bitget"))`,
    );
    await go("/instruments?exchange=bitget&type=future");
    const dated = row(/ETHCMH27/);
    await dated.hover();
    await dated.getByText("No source yet").waitFor();
    const request = dated.getByRole("link", { name: "Ask for it" });
    const address = new URL((await request.getAttribute("href"))!);
    assert.equal(address.host, "github.com");
    assert.equal(
      address.searchParams.get("title"),
      "Data of ETH/USD 26 Mar 2027 future from Bitget",
    );
    await shot("no-source");
    await go("/instruments?market=stocks");
    const stocks = page.getByRole("table", { name: "Stocks" });
    const apple = stocks.getByRole("row", { name: /AAPL/ });
    await apple.hover();
    await apple.getByRole("button", { name: "Get data" }).click();
    await panel.getByText("Needs your own free Alpaca key").waitFor();
    await shot("stock");

    // With the keyboard alone.
    await panel.getByRole("button", { name: "Close Get data" }).click();
    await apple.getByRole("checkbox").focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    assert.equal(
      await page.evaluate(() => document.activeElement?.textContent),
      "Get data",
    );
    await page.keyboard.press("Enter");
    await panel.waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await shot("narrow");
    assert.equal(outside(), 0);
  }, sources),
);
