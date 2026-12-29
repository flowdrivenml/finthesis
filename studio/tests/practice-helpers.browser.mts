/** Helpers on the real Studio, with a pretend Ollama on this computer and no network. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { createServer as createHttp } from "node:http";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "helpers: off until chosen, after my answer, and only what I keep",
  { timeout: 180_000 },
  async () => {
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
      XDG_DATA_HOME: join(home, "own"),
      XDG_CACHE_HOME: join(home, "cache"),
    };
    const asked: string[] = [];
    const ollama = createHttp((request, response) => {
      let body = "";
      request.on("data", (part) => (body += part));
      request.on("end", () => {
        asked.push(request.url!);
        response.setHeader("content-type", "application/json");
        if (request.url === "/api/tags")
          return response.end(
            JSON.stringify({
              models: [
                { name: "pretend:small", size: 2_000_000_000 },
                { name: "pretend:cloud", size: 0 },
              ],
            }),
          );
        const form = JSON.parse(body).format.properties;
        const content = form.cards
          ? {
              cards: [
                {
                  question: "What is <b>luck</b>? http://x.test",
                  answer: "Chance.",
                },
              ],
            }
          : { explanation: "Put another way: chance alone rarely does this." };
        response.end(
          JSON.stringify({ message: { content: JSON.stringify(content) } }),
        );
      });
    });
    await once(ollama.listen(0, "127.0.0.1"), "listening");
    const port = (ollama.address() as AddressInfo).port;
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
        viewport: { width: 1440, height: 1100 },
        reducedMotion: "reduce",
        acceptDownloads: true,
      });
      page.setDefaultTimeout(20_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      await page.goto(address);
      const nav = page.getByRole("navigation", { name: "Workspace" });
      await nav.getByRole("link", { name: "Practice", exact: true }).click();
      const button = (name: string | RegExp) =>
        page.getByRole("button", { name, exact: typeof name === "string" });
      const tab = (name: string) =>
        page
          .getByRole("navigation", { name: "Practice" })
          .getByRole("button", { name })
          .click();
      const menu = page.getByRole("dialog", { name: "Selected text" });

      await tab("Helpers");
      await page
        .getByText("Everything in Practice works without one.")
        .waitFor();
      assert.equal(asked.length, 0, "nothing is asked before a click");
      await button("A model on this computer (Ollama)").click();
      await page.getByLabel("Port").fill(String(port));
      assert.equal(asked.length, 0);
      await button("Look for models").click();
      await page.getByText("2 GB").waitFor();
      await page.getByText("1 model is not offered").waitFor();
      assert.equal(await page.getByText("pretend:cloud").count(), 0);
      await button("Use").click();
      await page.getByText("Chosen: pretend:small").waitFor();
      for (const may of [/Explain things another way/, /Suggest new cards/]) {
        const box = page.getByRole("checkbox", { name: may });
        assert.equal(await box.isChecked(), false);
        await box.click();
        await page.waitForFunction(
          (element) => (element as HTMLInputElement).checked,
          await box.elementHandle(),
        );
      }
      await shot("helpers");
      await page.getByText("Claude Code, Codex and others").waitFor();
      await button("Copy a prompt").waitFor();

      // Only after my answer is there anything to click.
      await tab("Today");
      await page.getByLabel("Your answer").waitFor();
      assert.equal(await button("Explain it another way").count(), 0);
      await button("I don\u2019t know").click();
      const before = asked.length;
      await button("Explain it another way").click();
      await page.getByText("From your local model. It can be wrong.").waitFor();
      await page.getByText("Put another way").waitFor();
      await shot("helper-explains");
      assert.ok(asked.length > before);
      await button("Suggest cards like this").click();
      await page.getByText("1 card is waiting for you").waitFor();
      await button(/Forgot/).click();

      // It waits, as plain text, until I keep it.
      await tab("My cards");
      const waiting = page.getByRole("region", { name: "Waiting for you" });
      await waiting.getByText("From your local model").waitFor();
      assert.equal(await waiting.locator("b, a").count(), 0);
      await shot("waiting-for-you");
      await waiting.getByRole("button", { name: "Keep" }).click();
      await waiting.waitFor({ state: "detached" });
      await page.getByText("What is <b>luck</b>? http://x.test").waitFor();

      // A company is told only after my yes; nothing was sent to get here.
      await tab("Helpers");
      await button("A company\u2019s model, with my key").click();
      await page.getByLabel("Address").fill("https://api.example.com/v1");
      await page.getByLabel("Model name").fill("some-model");
      await button("Save").click();
      await page
        .getByText("The text you select goes to api.example.com.")
        .waitFor();
      await shot("helper-consent");
      await button("I agree").click();
      await page.getByText("You agreed.").waitFor();
      await page.setViewportSize({ width: 390, height: 844 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      assert.equal(outside, 0, "nothing tried to leave this computer");
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill();
      await exit;
      proxy.close();
      ollama.close();
    }
  },
);
