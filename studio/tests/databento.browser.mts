/** The Databento page with invented answers: one price, one click, one purchase. */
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

test("buying from Databento", { timeout: 180_000 }, async () => {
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
          fullPage: true,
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

    let bought = 0;
    let asked = 0;
    let state = "ordered";
    const order = () => ({
      id: "invented",
      market: "US futures (CME)",
      what: "ES.c.0, trades",
      first: "2026-03-02",
      last: "2026-03-02",
      price: 2.59,
      state,
      message:
        state === "done" ? "Done." : "Databento is preparing your files.",
      until: "",
      running: state !== "done",
    });
    await page.route("**/api/v1/databento**", async (route) => {
      const path = new URL(route.request().url()).pathname.replace(
        "/api/v1/databento",
        "",
      );
      if (route.request().method() === "POST") asked++;
      if (path === "/markets")
        return route.fulfill({
          json: { markets: [{ code: "GLBX.MDP3", name: "US futures (CME)" }] },
        });
      if (path === "/market")
        return route.fulfill({
          json: {
            schemas: ["trades"],
            first: "2018-05-01",
            last: "2026-12-28",
          },
        });
      if (path === "/quote")
        return route.fulfill({
          json: {
            id: "quote",
            price: 2.59,
            first: "2026-03-02",
            last: "2026-03-02",
            later: 0,
            bytes: 120_000_000,
            free: 50_000_000_000,
            problems: ["2 Mar 2026: degraded"],
            notes: [
              "A front contract changes to the next one over time, and the price jumps then.",
            ],
            limit: null,
          },
        });
      if (path === "/buy") {
        bought++;
        return route.fulfill({ json: order() });
      }
      return route.fulfill({
        json: { connected: true, limit: null, orders: bought ? [order()] : [] },
      });
    });
    await page.evaluate(() => {
      history.pushState(null, "", "/data-sources/databento?data=trades");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await page.getByRole("heading", { name: "Databento" }).waitFor();
    await page.getByText("Set a monthly limit at Databento first.").waitFor();
    // Opening the page asks Databento nothing.
    assert.equal(asked, 0);
    await page.getByRole("button", { name: "See markets" }).click();
    await page
      .getByRole("combobox", { name: /^Market/ })
      .selectOption("GLBX.MDP3");
    await page.getByLabel("Product, such as ES").fill("ES");
    await page.getByRole("button", { name: "See the price" }).click();
    const price = page.getByRole("region", { name: "Price" });
    await price.getByRole("heading", { name: "About $2.59" }).waitFor();
    await price.getByText("2 Mar 2026: degraded").waitFor();
    await shot("databento-price");
    assert.equal(bought, 0);
    // Any change takes the price and its button away.
    await page.getByLabel("Product, such as ES").fill("NQ");
    assert.equal(await price.count(), 0);
    await page.getByRole("button", { name: "See the price" }).click();
    await price.getByRole("button", { name: "Buy for about $2.59" }).dblclick();
    const orders = page.getByRole("region", { name: "Your orders" });
    await orders.getByText("Waiting for Databento").waitFor();
    await shot("databento-waiting");
    assert.equal(bought, 1);
    assert.equal(await price.count(), 0);
    state = "done";
    await orders.getByRole("status").getByText("Done.").waitFor();
    await shot("databento-done");
    await page.setViewportSize({ width: 390, height: 800 });
    await fits();
    await shot("databento-narrow");
    assert.equal(bought, 1);
    assert.equal(outside, 0);
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
