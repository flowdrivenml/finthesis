/** What is inside the data, before and after a download, on invented sources. */
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { promisify } from "node:util";
import { studio } from "./studio-harness.mts";

const sources = { FINTHESIS_TEST_SOURCES: "1" };

test("before and after a download", { timeout: 110_000 }, () =>
  studio(async ({ page, home, python, shot, themes, fits, go, outside }) => {
    const asked = () =>
      existsSync(join(home, "asked.txt"))
        ? readFileSync(join(home, "asked.txt"), "utf8").trim().split("\n")
        : [];
    await Promise.all([python("order_seed.py"), python("instruments_seed.py")]);

    // On the Get data page, for each source, without asking any of them.
    await go("/get-data?kind=bars");
    const binance = page.getByRole("listitem", { name: "Binance" });
    await binance.getByText("What’s inside").click();
    await binance.getByText("1,440 rows").waitFor();
    await binance.getByText("one for each minute").waitFor();
    await binance.getByText("When the bar starts, UTC").waitFor();
    await binance.getByText("about 2.6 to 4 times larger").waitFor();
    await binance.getByText("1,440 in each file").waitFor();
    await shot("get-data");
    await go("/data-sources/cryptohftdata?data=liquidations");
    await page.getByText("What’s inside").click();
    await page.getByText("one forced closing").waitFor();
    await shot("source-page");

    // In the panel: the words at once, the numbers after the size was asked.
    await go("/my-data?open=raw/binance/linear/btcusdt/trades");
    const chosen = page.getByRole("complementary", { name: "Chosen data" });
    await chosen.getByRole("button", { name: "Get the missing days" }).click();
    const panel = page.getByRole("complementary", { name: "Get data" });
    const name = (text: string | RegExp) =>
      panel.getByRole("button", { name: text, exact: true });
    await name("Bars").click();
    await name("Every trade").click();
    await name("Last 30 days").click();
    // Two kinds are chosen for a moment, and each says what it is.
    const words = () =>
      panel.locator("summary", { hasText: /^What’s inside$/ });
    await words().click();
    await panel.getByText("one for each day").waitFor();
    assert.deepEqual(asked(), []);
    await name("Check the size").click();
    await panel.getByText(/^(29|30) ZIP files$/).waitFor();
    await panel.getByText(/^(41,760|43,200)$/).waitFor();
    await panel.getByText("Small. It opens in a second or two.").waitFor();
    await words().scrollIntoViewIfNeeded();
    await themes("panel-small");
    await name("Bars").click();
    await name("Best price").click();
    await name("Check the size").click();
    await words().click();
    await panel.getByText(/about .* billion/).waitFor();
    await panel.getByText(/of memory|your memory/).waitFor();
    await words().scrollIntoViewIfNeeded();
    await themes("panel-huge");

    // One small download: it says Done for a moment, and is counted by itself.
    await name("Best price").click();
    await name("Bars").click();
    await name("One day").click();
    await name("Just download").click();
    await name("Check the size").click();
    await name(/^Get /).click();
    await panel.getByRole("link", { name: "Open", exact: true }).waitFor();
    await go("/my-data?open=raw/binance/linear/btcusdt/bars-1m");
    const inside = chosen.getByRole("region", { name: "What’s inside" });
    const tab = (text: string) => inside.getByRole("tab", { name: text });
    await inside.getByText("First price, in USDT").waitFor();
    const columns = inside.getByRole("list", { name: "Columns" });
    assert.equal(await columns.getByRole("listitem").count(), 7);
    await inside.scrollIntoViewIfNeeded();
    await themes("tab-columns");
    await inside.getByRole("button", { name: "Show all 12" }).click();
    assert.equal(await columns.getByRole("listitem").count(), 12);
    await inside.getByRole("button", { name: "Show fewer" }).click();

    // The tabs with the keyboard.
    await tab("Columns").focus();
    await page.keyboard.press("ArrowRight");
    await inside.getByText(/^\d.*, 1,440 rows$/).waitFor();
    await inside.getByText(/Inside: BTCUSDT-1m-.*\.csv/).waitFor();
    await inside.getByRole("button", { name: "Open folder" }).waitFor();
    await inside.scrollIntoViewIfNeeded();
    await themes("tab-files");
    await page.keyboard.press("ArrowRight");
    await inside.getByText("None. Every row is there").waitFor();
    await inside.getByText(/matched the checksum of its source/).waitFor();
    await inside.scrollIntoViewIfNeeded();
    await themes("tab-summary");
    assert.equal(
      await inside.getByRole("button", { name: "Count the rows" }).count(),
      0,
    );

    // Newer days: the finished download does not stay in the middle.
    await go("/my-data?open=raw/binance/linear/btcusdt/trades");
    await chosen.getByText("What you have").waitFor();
    assert.equal(await chosen.locator(".gd-jobs").count(), 0);
    await chosen.getByRole("button", { name: "Look for newer days" }).click();
    await chosen.getByRole("button", { name: "Get the newer days" }).click();
    const done = chosen.getByText("Done.", { exact: true });
    await done.waitFor({ timeout: 40_000 });
    await shot("done");
    assert.equal(await chosen.locator(".gd-jobs").count(), 0);
    await done.waitFor({ state: "detached" });

    await page.setViewportSize({ width: 390, height: 844 });
    await inside.scrollIntoViewIfNeeded();
    await fits();
    await shot("narrow");
    assert.equal(outside(), 0);
  }, sources),
);

test("data that was here before, and one's own", { timeout: 110_000 }, () =>
  studio(async ({ page, home, seed, shot, go, outside }) => {
    await seed();
    await go("/my-data?open=raw/bybit/linear/ethusdt/mark-1m");
    const chosen = page.getByRole("complementary", { name: "Chosen data" });
    const inside = chosen.getByRole("region", { name: "What’s inside" });
    // Older data is not read until someone asks.
    await inside.getByRole("tab", { name: "Summary" }).click();
    await inside.getByText("Not counted yet").first().waitFor();
    await inside.getByText(/Not yet\. Counting the rows/).waitFor();
    await inside.getByRole("button", { name: "Count the rows" }).click();
    await inside.getByText(/Every file opens to its end/).waitFor();
    assert.equal(await inside.getByText("Not counted yet").count(), 0);

    // Hundreds of files come page by page, and a broken one is only named.
    await go("/my-data?open=raw/binance/linear/btcusdt/trades");
    await inside.getByRole("tab", { name: "Files" }).click();
    const files = inside
      .getByRole("list", { name: "Files" })
      .getByRole("listitem");
    await inside.getByRole("button", { name: "Show more, 50 of 179" }).click();
    await inside
      .getByRole("button", { name: "Show more, 100 of 179" })
      .waitFor();
    assert.equal(await files.count(), 100);
    await inside
      .getByText(/may be broken/)
      .first()
      .waitFor();
    await shot("many-files");

    // Nobody can say what my own columns mean.
    await promisify(execFile)("sh", [
      "-c",
      `mkdir "${home}/notes" && printf 'mood,note\\n3,calm\\n' > "${home}/notes/a.csv"`,
    ]);
    await go("/my-data");
    await page.getByRole("button", { name: "Add my own files" }).click();
    const add = page.getByRole("region", { name: "Add my own files" });
    await add.getByRole("button", { name: "notes/" }).click();
    await add.getByRole("button", { name: "Use this folder" }).click();
    await add.getByLabel("Name").fill("Night notes");
    await add.getByLabel("Kind").selectOption("Something else");
    await add.getByRole("button", { name: "Add", exact: true }).click();
    await page.waitForURL(/open=raw\/my-files\/night-notes/);
    const unknown = inside.getByText("We don’t know what this column means");
    await unknown.first().waitFor();
    assert.equal(await unknown.count(), 2);
    await shot("own-files");
    rmSync(join(home, "notes"), { recursive: true });
    assert.equal(outside(), 0);
  }),
);
