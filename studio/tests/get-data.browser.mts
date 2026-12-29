/** Get data on a saved instrument list. A proxy counts anything that tries to leave. */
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

test("choose trades and get them", { timeout: 180_000 }, async () => {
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
    await promisify(execFile)(python, ["tests/instruments_seed.py"], { env });
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(20_000);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    const shot = async (name: string) => {
      await page.evaluate(() => scrollTo(0, 0));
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
    await nav.getByRole("link", { name: "Get data" }).click();
    await page.getByRole("heading", { name: "Get data" }).waitFor();
    const kinds = page.getByRole("navigation", { name: "Kind of data" });
    assert.equal(
      await kinds
        .getByRole("button", { name: /Every trade/ })
        .getAttribute("aria-pressed"),
      "true",
    );
    await page.getByText("Choose an instrument to get its data.").waitFor();

    await page.getByRole("searchbox", { name: "Instruments" }).fill("btc usdt");
    const matches = page.getByRole("list", { name: "Matching instruments" });
    await matches
      .getByRole("button", { name: /^BTC\/USDT perpetual \d/ })
      .click();
    await page.waitForURL(/i=BTC/);
    const sources = page.getByRole("region", { name: "Sources" });
    const okx = sources.getByRole("listitem", { name: "OKX" });
    await okx.getByText("files by family").waitFor();
    await page.getByRole("button", { name: "Last 7 days" }).click();
    await page.waitForURL(/from=\d{4}/);
    await page.getByRole("radio", { name: "Just download" }).check();

    // The choices are in the address and survive a reload.
    await page.reload();
    await page
      .getByRole("button", { name: "Remove BTC/USDT perpetual" })
      .waitFor();
    assert.ok(
      await page.getByRole("radio", { name: "Just download" }).isChecked(),
    );
    // Nothing has left this computer yet.
    assert.equal(outside, 0);
    await shot("get-data-dark");

    // No source can be reached here; the line says so and can be continued.
    await sources
      .getByRole("listitem", { name: "Bybit" })
      .getByRole("button", { name: "Get", exact: true })
      .click();
    const downloads = page.getByRole("region", { name: "Downloads" });
    await downloads.getByRole("button", { name: "Continue" }).waitFor();
    assert.ok(outside > 0);
    await shot("get-data-failed");
    await downloads.getByRole("button", { name: "Clear" }).click();
    await downloads.waitFor({ state: "detached" });

    await page.evaluate(
      () => (document.documentElement.dataset.theme = "light"),
    );
    await shot("get-data-light");

    // When nothing has it, the page says which market does.
    const chosen = page.url();
    await page.goto(
      new URL(
        "/get-data?kind=funding&i=" + encodeURIComponent("BTC|USDT|spot||"),
        chosen,
      ).href,
    );
    await page
      .getByText(/There is data from .* for perpetual markets/)
      .waitFor();
    await page.goto(chosen);

    // A US stock under Bars: Alpaca, which needs a free key first.
    await page.goto(
      new URL(
        "/get-data?kind=bars&i=" + encodeURIComponent("stock|AAPL"),
        chosen,
      ).href,
    );
    const alpaca = page
      .getByRole("region", { name: "Sources" })
      .getByRole("listitem", { name: "Alpaca" });
    await alpaca.getByText("Free key", { exact: true }).waitFor();
    assert.ok(
      await alpaca
        .getByRole("button", { name: "Get", exact: true })
        .isDisabled(),
    );
    await shot("alpaca-get-data");
    await alpaca.getByRole("button", { name: "Connect" }).click();
    await page.getByRole("heading", { name: "Connect", level: 1 }).waitFor();
    await page.getByText("Do not share or publish this data.").waitFor();
    await page.goto(chosen);

    // A notebook that saved what it showed of Alpaca's data warns before it travels.
    const seeded = await promisify(execFile)(
      python,
      [
        "-c",
        `import json, os
from pathlib import Path
from forge.lab import projects
from forge.startup.context import build_context
root = Path(os.environ["FINTHESIS_PROJECT_ROOT"])
project = projects.initialize(build_context(project_root=root).paths, "shares")
cell = {"id": "a", "cell_type": "code", "metadata": {}, "execution_count": 1,
        "source": "data('alpaca/stock/aapl/bars-1d')",
        "outputs": [{"output_type": "stream", "name": "stdout", "text": "1"}]}
folder = project.directory / "notebooks"
folder.mkdir(exist_ok=True)
(folder / "seen.ipynb").write_text(json.dumps(
    {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [cell]}))
print(project.id)`,
      ],
      { env },
    );
    await page.goto(
      new URL(
        `/notebooks/${seeded.stdout.trim()}?show=notebooks/seen.ipynb`,
        chosen,
      ).href,
    );
    await page.getByText("saved outputs with Alpaca data").waitFor();
    await shot("alpaca-outputs");
    await page
      .getByRole("button", { name: "Make a copy without outputs" })
      .click();
    await page.getByText("Share seen-without-outputs.ipynb").waitFor();
    await page.goto(chosen);

    // With the keyboard: a kind, then on to the next control.
    await kinds.getByRole("button", { name: /^Bars/ }).focus();
    await page.keyboard.press("Enter");
    await page.waitForURL(/kind=bars/);
    await page.keyboard.press("Tab");
    await page.keyboard.press("Space");
    await page.waitForURL(/kind=mark-index/);

    // Every kind and topic opens, and the choice is in the address.
    const buttons = kinds.getByRole("button");
    const total = await buttons.count();
    assert.ok(total >= 19);
    for (let index = 0; index < total; index++) {
      await buttons.nth(index).click();
      await page.getByRole("region", { name: "What and when" }).waitFor();
    }
    for (const name of ["Price levels", "Financial statements", "Inflation"]) {
      await kinds.getByRole("button", { name: new RegExp("^" + name) }).click();
      await page.getByRole("region", { name: "Sources" }).waitFor();
      await page.getByText("Looking for OpenBB").waitFor({ state: "detached" });
      const slug = name.toLowerCase().replaceAll(" ", "-");
      await page.evaluate(
        () => (document.documentElement.dataset.theme = "dark"),
      );
      await shot(slug + "-dark");
      await page.evaluate(
        () => (document.documentElement.dataset.theme = "light"),
      );
      await shot(slug + "-light");
    }
    await page.reload();
    await page.getByText("These numbers are often corrected later.").waitFor();
    await page.getByRole("button", { name: "Install OpenBB" }).waitFor();

    await page.goto(new URL("/data-sources/mine", page.url()).href);
    await page.waitForURL(/\/my-data$/);
    await page.getByRole("heading", { name: "My data" }).first().waitFor();
    await page.goto(new URL("/data-sources", page.url()).href);
    await page.getByRole("heading", { name: "Get data" }).waitFor();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(
      new URL("/get-data?i=BTC%7CUSDT%7Cspot%7C%7C", page.url()).href,
    );
    await page.getByRole("button", { name: "Remove BTC/USDT spot" }).waitFor();
    await fits();
    await shot("get-data-narrow");
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
});
