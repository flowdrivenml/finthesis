/** The panel for ordering data, on invented sources: from My data. */
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };

test("missing and older days through the panel", { timeout: 110_000 }, () =>
  studio(async ({ page, home, python, themes, fits, go, outside }) => {
    const asked = () =>
      existsSync(join(home, "asked.txt"))
        ? readFileSync(join(home, "asked.txt"), "utf8").trim().split("\n")
        : [];
    await Promise.all([python("order_seed.py"), python("instruments_seed.py")]);
    await go("/my-data?open=raw/binance/linear/btcusdt/trades");
    const chosen = page.getByRole("complementary", { name: "Chosen data" });
    await chosen.getByRole("button", { name: "Get the missing days" }).click();
    const panel = page.getByRole("complementary", { name: "Get data" });
    const name = (text: string | RegExp) =>
      panel.getByRole("button", { name: text, exact: true });
    assert.equal(
      await name("Missing days").getAttribute("aria-pressed"),
      "true",
    );
    await panel.getByText("2 days", { exact: true }).waitFor();
    await panel.getByText("Published about 2 days late.").waitFor();

    // Every choice is free: no source has been asked.
    await name("Last 30 days").click();
    await panel.getByText("26 days. You already have 4").waitFor();
    await name("Bars").click();
    await panel.getByLabel("One bar every").selectOption("1h");
    await name("Bars").click();
    await panel.getByLabel("Last day").fill("2020-01-01");
    await panel.getByText("The first day must come before the last.").waitFor();
    assert.ok(await panel.locator(".primary").isDisabled());
    await name("Last 30 days").click();
    await name("Check the size").waitFor();
    await themes("before");
    assert.deepEqual(asked(), []);

    await name("Check the size").click();
    await name(/^Get (about )?1\.\d GB$/).waitFor();
    assert.ok(!asked().some((line) => /GET .*\.zip$/.test(line)));
    await themes("after");
    // Any change asks for the size again.
    await name("Last 7 days").click();
    await name("Check the size").waitFor();
    await name("Just download").click();
    await name("One day").click();
    await name("Check the size").click();
    await name(/^Get (about )?70 MB$/).click();
    await panel.getByText("Started. You can keep working.").waitFor();
    await themes("started");

    // The same things, filled in on the page with everything.
    await panel.getByRole("link", { name: "More choices" }).click();
    await page.waitForURL(/get-data\?.*kind=trades/);
    await page
      .getByRole("button", { name: "Remove BTC/USDT perpetual" })
      .waitFor();
    await page.goBack();
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    assert.equal(outside(), 0);
  }, sources),
);
