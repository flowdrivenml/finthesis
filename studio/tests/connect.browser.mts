/** The Connect page on the real Studio. Keys here are invented, and a text that
 * is no key is never sent. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { studio } from "./studio-harness.mts";

const SOURCES = [
  "Alpaca",
  "Databento",
  "Massive",
  "CryptoHFTData",
  "FRED",
  "EIA",
  "BLS",
  "CFTC",
  "Congress",
  "Kalshi",
];
const INVENTED = "PKINVENTEDKEY0001";

test("connect a source", { timeout: 180_000 }, async () => {
  await studio(
    async ({ page, go, shot, themes, fits, outside }) => {
      await page
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"]);
      let reads = 0;
      await page.exposeFunction("readOnce", () => reads++);
      await page.addInitScript(() => {
        const read = navigator.clipboard.readText.bind(navigator.clipboard);
        navigator.clipboard.readText = () => {
          void (window as unknown as { readOnce: () => void }).readOnce();
          return read();
        };
      });
      const sent: string[] = [];
      page.on("request", (request) => {
        if (request.method() === "POST") sent.push(request.url());
      });

      await go("/get-data");
      await page.getByRole("button", { name: "Sources and keys" }).waitFor();
      await page
        .getByRole("group", { name: "Sources" })
        .getByRole("link", { name: /^Connect/ })
        .click();
      await page.getByRole("heading", { name: "Connect", level: 1 }).waitFor();
      await page.getByText("Eight crypto sources already work").waitFor();
      const list = page.getByRole("navigation", { name: "Sources" });
      const steps = page.getByRole("region", { name: "Steps" });
      for (const name of SOURCES) {
        await list
          .getByRole("button", { name: new RegExp("^" + name) })
          .click();
        await steps
          .getByRole("heading", { name, level: 2, exact: true })
          .waitFor();
        await shot("connect-" + name.toLowerCase());
      }
      assert.ok(!(await page.textContent("body"))!.includes("Polymarket"));
      assert.equal(sent.length, 0);
      assert.equal(reads, 0, "opening and choosing never read the clipboard");

      // The next step is the green one.
      await list.getByRole("button", { name: /^Alpaca/ }).click();
      const open = steps.getByRole("link", { name: "Open sign-up" });
      assert.match((await open.getAttribute("class"))!, /primary/);
      await steps.getByRole("button", { name: "I have one" }).click();
      const keys = steps.getByRole("link", { name: "Open the key page" });
      assert.match((await keys.getAttribute("class"))!, /primary/);
      await steps.getByText("Do not share or publish this data.").waitFor();
      await steps.getByText("Works with Alpaca.").waitFor();

      // A password is made here, copied and shown, and nothing is sent.
      await steps
        .getByRole("button", { name: "Suggest a strong password" })
        .click();
      const password = await steps.locator("code").textContent();
      assert.match(password!, /^\w{5}-\w{5}-\w{5}-\w{5}$/);
      const clipboard = () => page.evaluate("navigator.clipboard.readText()");
      assert.equal(await clipboard(), password);
      assert.equal(sent.length, 0);
      reads = 0;

      const paste = steps.getByRole("button", { name: "Paste and connect" });
      await paste.click();
      await steps.getByRole("alert").getByText("so nothing was sent").waitFor();
      assert.equal(reads, 1);
      await page.evaluate('navigator.clipboard.writeText("")');
      await paste.click();
      await steps.getByText("Your clipboard is empty").waitFor();
      await page.evaluate(`navigator.clipboard.writeText("${INVENTED}")`);
      await paste.click();
      await steps.getByText("Now copy the secret key").waitFor();
      await shot("connect-alpaca-half");

      // A browser that refuses the clipboard gets an ordinary field.
      await page.evaluate(() => {
        navigator.clipboard.readText = () => Promise.reject(new Error("no"));
      });
      await paste.click();
      const field = steps.getByRole("form", { name: "Your Alpaca key" });
      await field.waitFor();
      assert.equal(await field.locator("input[type=password]").count(), 1);
      await themes("connect-field");
      assert.equal(outside(), 0, "nothing left this computer");

      // Massive asks for its rules before the key can be pasted.
      await list.getByRole("button", { name: /^Massive/ }).click();
      assert.ok(await paste.isDisabled());
      await steps.getByRole("checkbox").click();
      await steps.getByRole("region", { name: "Rules" }).waitFor({
        state: "detached",
      });
      assert.ok(await paste.isEnabled());

      // From a page where a key is missing, and back to it.
      const back = "/get-data?kind=bars&i=" + encodeURIComponent("stock|AAPL");
      await go(back);
      await page
        .getByRole("region", { name: "Sources" })
        .getByRole("listitem", { name: "Alpaca" })
        .getByRole("button", { name: "Connect" })
        .click();
      await steps
        .getByRole("heading", { name: "Alpaca", exact: true })
        .waitFor();
      // The pretend answer of an accepted key.
      let connected = false;
      await page.route("**/api/v1/connect", async (route) => {
        const answer = await route.fetch();
        const body = (await answer.json()) as {
          sources: { id: string; connected: boolean }[];
        };
        for (const source of body.sources)
          if (source.id === "alpaca") source.connected = connected;
        await route.fulfill({ json: body });
      });
      await page.route("**/api/v1/connect/alpaca", async (route) => {
        connected = true;
        await route.fulfill({
          json: {
            id: "alpaca",
            name: "Alpaca",
            gives: "US stocks and ETFs",
            tag: "Free",
            good: "Bars.",
            need: "Free.",
            domain: "alpaca.markets",
            pattern: "",
            connected: true,
            kept: true,
          },
        });
      });
      await page.evaluate(`navigator.clipboard.writeText("${INVENTED}")`);
      await paste.click();
      await steps.getByRole("heading", { name: "Connected" }).waitFor();
      await steps.getByRole("button", { name: "Get Apple" }).waitFor();
      await steps.getByRole("button", { name: "Clear the clipboard" }).click();
      await steps.getByText("The clipboard is empty now.").waitFor();
      assert.equal(await clipboard(), "");
      await shot("connect-connected");
      // Removing asks once.
      await steps.getByRole("button", { name: "Remove key" }).click();
      await steps.getByRole("button", { name: "Keep it" }).click();
      await steps.getByRole("button", { name: "Back to Get data" }).click();
      await page.waitForURL(/kind=bars/);

      await page.setViewportSize({ width: 390, height: 900 });
      await go("/connect?source=databento");
      await steps
        .getByRole("heading", { name: "Databento", exact: true })
        .waitFor();
      await steps.getByText("They ask for a card.").waitFor();
      await fits();
      await themes("connect-narrow");
      // The keyboard reaches every source.
      await list.getByRole("button", { name: /^Alpaca/ }).focus();
      await page.keyboard.press("Tab");
      await page.keyboard.press("Enter");
      await steps
        .getByRole("heading", { name: "Databento", exact: true })
        .waitFor();
      assert.equal(outside(), 0);
    },
    { PYTHON_KEYRING_BACKEND: "keyring.backends.null.Keyring" },
  );
});
