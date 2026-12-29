/** Sharing research and finding others, on the real Studio. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { studio } from "./studio-harness.mts";

test("share a project, only after reading", { timeout: 240_000 }, () =>
  studio(async ({ page, python, go, outside, themes, fits }) => {
    await python("community_seed.py");
    const asked: string[] = [];
    page.on("request", (request) =>
      asked.push(request.url() + " " + (request.postData() ?? "")),
    );
    // GitHub is never reached: the new tab is closed before it loads.
    await page
      .context()
      .route("https://github.com/**", (route) => route.abort());
    await go("/projects");
    await page.getByRole("button", { name: "Open project" }).click();
    const open = page.getByRole("button", { name: "Share this research" });
    await open.focus();
    await page.keyboard.press("Enter");
    const share = page.getByRole("region", { name: "Share this research" });
    await share.getByLabel("Question", { exact: true }).waitFor();
    assert.equal(
      await share.getByLabel("Question", { exact: true }).inputValue(),
      "Test question about funding?",
    );
    assert.equal(
      await share
        .getByRole("button", { name: "Funding and liquidations" })
        .getAttribute("aria-pressed"),
      "true",
    );
    await share
      .getByText("Bybit, BTC/USDT perpetual, 1 day bars and funding", {
        exact: false,
      })
      .waitFor();
    await share
      .getByLabel("What you did")
      .fill("Sorted days. See /home/test-person/notes");
    await share.getByLabel("What came out").fill("Nothing. It did not work.");
    await share.getByText("Kept on this computer").waitFor();
    await themes("share");

    await share.getByRole("button", { name: "See the post" }).click();
    await share.getByText("Look at these first").waitFor();
    const send = share.getByRole("link", { name: "Copy and open GitHub" });
    assert.equal(await send.count(), 0);
    await share.getByLabel("I read it. It is fine to send.").check();
    await send.waitFor();

    // A key has no way past.
    await share.getByRole("button", { name: "Change it" }).click();
    await share
      .getByLabel("What you did")
      .fill("api_key = test0000test0000test");
    await share.getByRole("button", { name: "See the post" }).click();
    await share.getByText("A key or password is never passed over.").waitFor();
    assert.equal(await share.getByRole("checkbox").count(), 0);
    assert.equal(await send.count(), 0);
    await share.getByRole("button", { name: "Change it" }).click();
    await share.getByLabel("What you did").fill("Sorted all days by funding.");
    await share.getByRole("button", { name: "See the post" }).click();
    await share.getByText("We found no keys").waitFor();
    await themes("post");

    // A refused clipboard still leaves the text to copy by hand.
    await page.evaluate(() => {
      navigator.clipboard.writeText = () => Promise.reject(new Error("no"));
    });
    const tab = page.context().waitForEvent("page");
    await send.click();
    await (await tab).close();
    const text = share.getByLabel("Text of the post");
    await text.waitFor();
    assert.match(await text.inputValue(), /### What came out\n\nNothing/);
    const address = new URL((await send.getAttribute("href"))!);
    assert.equal(address.origin, "https://github.com");
    assert.equal(address.searchParams.get("category"), "research");
    assert.equal(
      address.searchParams.get("did"),
      "Sorted all days by funding.",
    );

    // The text stays when the window closes, until it is deleted.
    await share.getByRole("button", { name: "Close" }).click();
    await open.click();
    await share.getByLabel("What came out").waitFor();
    assert.equal(
      await share.getByLabel("What came out").inputValue(),
      "Nothing. It did not work.",
    );
    await page.setViewportSize({ width: 390, height: 900 });
    await fits();
    await themes("share-narrow");
    await page.setViewportSize({ width: 1440, height: 1240 });
    await share.getByRole("button", { name: "Delete this text" }).click();
    await share.waitFor({ state: "detached" });

    assert.equal(outside(), 0);
    assert.ok(
      asked.every(
        (line) =>
          line.startsWith("http://127.0.0.1") ||
          line.startsWith("https://github.com/flowdrivenml/finthesis/"),
      ),
      asked.join("\n"),
    );
  }),
);

const post = (number: number, more: object = {}) => ({
  kind: "research",
  topic: "Funding and liquidations",
  title: "Test post " + number,
  url: "https://github.com/flowdrivenml/finthesis/discussions/" + number,
  author: "test-author",
  date: "2026-01-01T00:00:00Z",
  replies: number,
  active: `2026-01-0${number}T00:00:00Z`,
  ...more,
});

test("look for others only after a click", { timeout: 240_000 }, () =>
  studio(async ({ page, python, go, outside, themes, fits }) => {
    await python("community_seed.py");
    const asked: string[] = [];
    page.on("request", (request) =>
      asked.push(
        request.method() + " " + request.url() + " " + request.postData(),
      ),
    );
    await go("/projects");
    await page.getByRole("button", { name: "Open project" }).click();
    const others = page.getByRole("region", { name: "Others on this topic" });
    const look = others.getByRole("button", { name: "Look for others" });
    await look.waitFor();
    assert.equal(outside(), 0, "nothing is asked before a click");
    await themes("others-before");

    // Offline: GitHub cannot be reached here, and the project stays whole.
    await look.click();
    await others.getByText("GitHub cannot be reached").waitFor();
    assert.equal(outside(), 1);
    await page.getByRole("heading", { name: "Research path" }).waitFor();

    // The list as Studio's server would hand it over, with invented test posts.
    const saved = {
      fetched: "2026-12-29T10:00:00Z",
      posts: [
        post(3, { kind: "question", title: "<img src=x onerror=alert(1)>" }),
        post(2, { kind: "partner" }),
        post(1),
        post(4, { url: "https://example.com/steal" }),
        post(5, { topic: "Risk", title: "Another topic" }),
      ],
    };
    await page.route("**/api/v1/community/look", (route) =>
      route.fulfill({ json: { saved } }),
    );
    await page.route("**/api/v1/community/posts", (route) =>
      route.fulfill({ json: { saved } }),
    );
    await look.click();
    await others.getByText("3 posts about funding and liquidations").waitFor();
    await others.getByText("<img src=x onerror=alert(1)>").waitFor();
    assert.equal(await others.locator("img").count(), 0);
    assert.equal(await others.getByRole("link").count(), 3);
    await themes("others");

    // Beside the share window, and the topic chosen there leads.
    await page.getByRole("button", { name: "Share this research" }).click();
    const share = page.getByRole("region", { name: "Share this research" });
    await share.getByLabel("What you did").fill("Test method.");
    await share.getByLabel("What came out").fill("Test outcome.");
    await themes("share-and-others");
    await share.getByRole("button", { name: "Order books" }).click();
    await others.getByText("You could be the first.").waitFor();
    await share.getByRole("button", { name: "Risk" }).click();
    await others.getByText("Another topic").waitFor();
    await page.setViewportSize({ width: 390, height: 900 });
    await fits();
    await themes("others-narrow");
    await page.setViewportSize({ width: 1440, height: 1240 });
    await share.getByRole("button", { name: "Delete this text" }).click();
    await share.waitFor({ state: "detached" });

    // One switch, by keyboard, and back again.
    await others.getByRole("button", { name: "Turn off everywhere" }).focus();
    await page.keyboard.press("Enter");
    await others.waitFor({ state: "detached" });
    await page.getByRole("link", { name: "Settings" }).last().click();
    const box = page.getByLabel("Show posts from others, in every project");
    assert.equal(await box.isChecked(), false);
    await box.focus();
    await page.keyboard.press("Space");
    await page.getByRole("link", { name: "Overview" }).last().click();
    await others.waitFor();

    assert.equal(outside(), 1, "only the one refused look left this computer");
    // The browser never asks anyone but Studio, and never names what is studied.
    for (const line of asked) {
      assert.match(line, /^(GET|POST) http:\/\/127\.0\.0\.1/);
      if (line.includes("/community/look"))
        assert.doesNotMatch(line, /funding|test-funding/i);
    }
  }),
);
