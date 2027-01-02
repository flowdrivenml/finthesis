/** Binance trades in the Standard format: converted, ordered, used. Invented sources. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { adapters } from "./standard-program.mts";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };
const TRADES = "/my-data?open=raw/binance/linear/btcusdt/trades";

test(
  "what is here gets the Standard format in My data",
  { timeout: 110_000 },
  () =>
    studio(
      async ({ page, python, themes, fits, go, outside }) => {
        await python("order_seed.py");
        await go(TRADES);
        const panel = page.getByRole("complementary", { name: "Chosen data" });
        const format = panel.getByRole("region", { name: "Format" });
        await format.getByText("Original only").waitFor();
        await format
          .getByText(
            /^It needs .* more, by our estimate\. .* stays as it is\.$/,
          )
          .waitFor();
        await themes("my-data-before");

        // Only the first day, by keyboard alone.
        await format.getByLabel("Only some days").focus();
        await page.keyboard.press("Space");
        const first = await format.getByLabel("First day").inputValue();
        await format.getByLabel("Last day").fill(first);
        await format
          .getByRole("button", { name: "Make Standard format" })
          .focus();
        await page.keyboard.press("Enter");
        await format.getByText("Partly converted").waitFor();
        await format
          .getByText(/^In the Standard format: .*Not yet: /)
          .waitFor();

        await format.getByLabel("Only some days").uncheck();
        await format
          .getByRole("button", { name: "Make Standard format" })
          .click();
        await format.getByText("Original and Standard format").waitFor();
        await format
          .getByText(/rows from 4 files\. .* same as in the Original/)
          .waitFor();
        await format
          .getByText(/^Only the Original has the amount paid/)
          .waitFor();
        await themes("my-data-after");

        // Both ways of using it say which format they read.
        await panel.getByRole("button", { name: "Use in Rust" }).click();
        await panel.getByText("It reads the Standard format.").waitFor();
        await panel.getByRole("button", { name: "Use in Rust" }).click();
        await panel.getByRole("button", { name: "Use in a notebook" }).click();
        const form = panel.getByRole("form", { name: "Use in a notebook" });
        await form.getByText("It reads the Standard format.").waitFor();
        await form.getByLabel("Format").selectOption("Original");
        await form.getByText("It reads the Original.").waitFor();
        await form.getByLabel("Format").selectOption("Standard format");
        await form.getByRole("button", { name: "Create the notebook" }).click();
        await form.getByText(/^Added/).waitFor();
        await page.setViewportSize({ width: 390, height: 800 });
        await fits();
        assert.equal(outside(), 0);
      },
      { ...sources, FINTHESIS_ADAPTERS: adapters() },
    ),
);

test("both formats in one order", { timeout: 110_000 }, () =>
  studio(
    async ({ page, python, themes, fits, go }) => {
      await python("order_seed.py");
      await python("instruments_seed.py");
      await go(TRADES);
      await page.getByRole("button", { name: "Get the missing days" }).click();
      const panel = page.getByRole("complementary", { name: "Get data" });
      const name = (text: string | RegExp) =>
        panel.getByRole("button", { name: text, exact: true });
      await panel.getByText("The source’s own files, unchanged.").waitFor();
      await name("Original and Standard format").click();
      await panel
        .getByText(/Only it has the amount paid and, for spot/)
        .waitFor();
      await name("One day").click();
      await name("Just download").click();
      await name("Check the size").click();
      await name(/^Get (about )?70 MB$/).waitFor();
      await panel
        .getByText(
          /^The Standard format needs about .* more, by our estimate\./,
        )
        .waitFor();
      await themes("order-both");
      await page.setViewportSize({ width: 390, height: 800 });
      await fits();
      await page.setViewportSize({ width: 1440, height: 1240 });
      await name(/^Get (about )?70 MB$/).click();
      await panel.getByText(/The Standard format is here too\./).waitFor();

      // What is here already is only converted: its days have no download.
      await go(TRADES);
      const format = page.getByRole("region", { name: "Format" });
      await format.getByText("Partly converted").waitFor();

      // The page with everything asks with the size first.
      await go("/get-data?kind=trades&i=BTC|USDT|perpetual|USDT|");
      const both = page.getByLabel("Original and Standard format");
      assert.ok(await both.isChecked());
      await page.getByText(/^Only Binance, Bybit\s*\. You see the size/).waitFor();
      await themes("get-data-format");
      await page.getByLabel("Just download").check();
      const binance = page.getByRole("listitem", {
        name: "Binance",
        exact: true,
      });
      await binance.getByRole("button", { name: "Try one day" }).click();
      const downloads = page.getByRole("region", { name: "Downloads" });
      await downloads
        .getByText(/The Standard format is here/)
        .first()
        .waitFor();
    },
    { ...sources, FINTHESIS_ADAPTERS: adapters() },
  ),
);

test(
  "without the program the original works, and the steps are there",
  { timeout: 110_000 },
  () =>
    studio(async ({ page, python, themes, go, outside }) => {
      await python("order_seed.py");
      await go(TRADES);
      const format = page.getByRole("region", { name: "Format" });
      await format
        .getByText(/converter for Binance trades isn’t ready yet/)
        .waitFor();
      assert.equal(
        await format
          .getByRole("button", { name: "Make Standard format" })
          .count(),
        0,
      );
      await format
        .getByText("The Standard format needs a small program")
        .click();
      await format.getByText(/^It is called/).waitFor();
      await format.getByText(/It has not been published/).waitFor();
      await themes("no-program");
      await page.getByRole("button", { name: "Get the missing days" }).click();
      const panel = page.getByRole("complementary", { name: "Get data" });
      await panel
        .getByText("The Standard format needs a small program")
        .waitFor();
      await panel.getByRole("button", { name: "Check the size" }).click();
      await panel.getByRole("button", { name: /^Get (about )?1/ }).waitFor();
      assert.equal(outside(), 0);
    }, sources),
);
