/** Start with a question: what it needs, the panel, and the notebook, on invented sources. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };

test("a question becomes a notebook", { timeout: 170_000 }, () =>
  studio(async ({ page, home, python, shot, themes, fits, go, outside }) => {
    const asked = () =>
      existsSync(join(home, "asked.txt"))
        ? readFileSync(join(home, "asked.txt"), "utf8").trim().split("\n")
        : [];
    await Promise.all([python("order_seed.py"), python("instruments_seed.py")]);
    await go("/instruments?coin=BTC");
    const table = page.getByRole("table", { name: "Instruments" });
    await table
      .getByRole("row", { name: /BTC\/USDT\s*BTCUSDT\s*You have data/ })
      .getByRole("button", { name: /BTCUSDT/ })
      .click();
    const details = page.getByRole("complementary", { name: "Details" });
    const start = details.getByRole("region", {
      name: "Start with a question",
    });
    const item = (name: string) => start.getByRole("listitem", { name });

    // A click says what it needs, and asks nobody.
    const funding = item("Does funding say anything about the next day?");
    await funding.getByRole("button", { name: /^Does funding/ }).click();
    await funding.getByText("Bars, every 1h").waitFor();
    assert.equal(await funding.getByText("Not here yet").count(), 2);
    assert.equal(
      await funding.getByRole("button", { name: /^Open/ }).count(),
      0,
    );
    await themes("needs");

    // One at a time, also from the keyboard.
    const busiest = item("When is this market the busiest?");
    await busiest.getByRole("button", { name: /^When is/ }).focus();
    await page.keyboard.press("Enter");
    await busiest.getByText("Not here yet").waitFor();
    assert.equal(await start.getByText("Not here yet").count(), 1);
    await busiest.getByRole("button", { name: "Get what is missing" }).click();

    // The panel has the kind, the dates and the notebook filled in.
    const panel = page.locator("aside.or");
    await panel
      .getByRole("heading", { name: "When is this market the busiest?" })
      .waitFor();
    assert.ok(await panel.getByRole("button", { name: /^Bars/ }).isDisabled());
    await panel.getByRole("button", { name: "Check the size" }).waitFor();
    assert.deepEqual(asked(), []);
    await panel.getByRole("button", { name: "Check the size" }).click();
    const get = panel.getByRole("button", { name: /^Get / }).last();
    await get.waitFor({ timeout: 60_000 });
    await themes("panel");
    assert.ok(!asked().some((line) => /GET .*\.zip$/.test(line)));
    await get.click();
    await panel.getByText("Started. You can keep working.").waitFor();
    await panel.getByText("Open notebook").waitFor({ timeout: 60_000 });
    await shot("done");

    // Now there are days of it, so it opens without the panel.
    await panel.getByRole("button", { name: "Close Get data" }).click();
    await busiest.getByRole("button", { name: /^When is/ }).waitFor();
    if (!(await busiest.getByText(/^You have/).count()))
      await busiest.getByRole("button", { name: /^When is/ }).click();
    await busiest.getByText(/^You have \d+ of \d+ days$/).waitFor();
    await shot("some");
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await shot("narrow");
    await page.setViewportSize({ width: 1440, height: 900 });
    const before = asked().length;
    await busiest
      .getByRole("button", { name: "Open it with these days" })
      .click();
    await page.waitForURL(/\/notebooks\/.*busiest-binance-btcusdt/);
    assert.equal(asked().length, before);
    assert.equal(outside(), 0);
  }, sources),
);
