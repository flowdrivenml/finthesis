/** The Standard format tab of Get data. Nothing here asks the internet. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { adapters } from "./standard-program.mts";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };

test("the table, a box and one trade", { timeout: 110_000 }, () =>
  studio(
    async ({ page, themes, fits, go, outside }) => {
      await go("/get-data");
      await page.getByText("For trading programs").waitFor();
      const tabs = page.getByRole("navigation", { name: "Get data" });
      await tabs.getByRole("link", { name: "Standard format" }).focus();
      await page.keyboard.press("Enter");
      const box = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const card = page.getByRole("region", { name: "Chosen" });
      await box("Trades, Binance: Ready").waitFor();
      await card
        .getByRole("heading", { name: "Trades from Binance" })
        .waitFor();
      await card.getByText(/^A test can look better than real/).waitFor();
      await themes("standard-table");

      // By keyboard alone.
      await box("Trades, Bybit: Next").focus();
      await page.keyboard.press("Enter");
      await card.getByRole("heading", { name: "Trades from Bybit" }).waitFor();
      assert.equal(await card.getByText("Checked when we build it").count(), 2);
      await card.getByRole("button", { name: "Get the original" }).waitFor();
      await box("Funding, Alpaca: Not offered").click();
      await card.getByText(/does not offer this/).waitFor();
      assert.equal(await card.getByRole("button").count(), 0);

      const show = page.getByRole("group", { name: "Show" });
      await show.getByRole("button", { name: "Ready" }).click();
      assert.equal(await box("Trades, Bybit: Next").textContent(), "");
      assert.equal(await box("Trades, Binance: Ready").textContent(), "Ready");
      await show.getByRole("button", { name: "Planned" }).click();
      assert.equal(await box("Trades, Bybit: Next").textContent(), "Next");
      assert.equal(await box("Trades, Binance: Ready").textContent(), "");
      await show.getByRole("button", { name: "All" }).click();

      const trade = page.getByRole("region", {
        name: "One trade, two sources",
      });
      await trade.getByText("This trade is invented").waitFor();
      await trade.getByText("is_buyer_maker").waitFor();
      await trade.getByRole("button", { name: "Standard format" }).click();
      assert.equal(await trade.getByText("event_time").count(), 2);
      await page.getByText("All formats and their columns").click();
      await page
        .getByRole("region", { name: "Liquidations" })
        .getByText("liquidation_id")
        .waitFor();
      await page.setViewportSize({ width: 390, height: 800 });
      await fits();
      await themes("standard-table-narrow");
      await page.setViewportSize({ width: 1440, height: 1240 });

      await box("Trades, Binance: Ready").click();
      await card.getByRole("button", { name: "Get this data" }).click();
      await page.getByText("Only Binance.", { exact: false }).first().waitFor();
      assert.ok(
        await page.getByLabel("Original and Standard format").isChecked(),
      );
      const list = page.getByRole("region", { name: "Sources" });
      assert.equal(await list.getByRole("listitem").count(), 1);
      await list.getByText("Standard format", { exact: true }).waitFor();
      await list.getByRole("button", { name: "Show every source" }).click();
      await list.getByRole("listitem", { name: "Bybit" }).waitFor();
      assert.equal(outside(), 0);
    },
    { ...sources, FINTHESIS_ADAPTERS: adapters() },
  ),
);

test(
  "without the program nothing it makes is ready",
  { timeout: 110_000 },
  () =>
    studio(async ({ page, themes, go, outside }) => {
      await go("/get-data?tab=standard");
      const card = page.getByRole("region", { name: "Chosen" });
      await page
        .getByRole("button", { name: "Trades, Binance: Needs a small program" })
        .waitFor();
      await card
        .getByText("The Standard format needs a small program", { exact: true })
        .click();
      await card.getByText(/^It is called/).waitFor();
      await card.getByRole("button", { name: "Get the original" }).waitFor();
      await themes("standard-table-no-program");
      assert.equal(outside(), 0);
    }, sources),
);
