/** Own cards, the text menu, notes and moving out and in, on the real Studio with no network. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, readFile } from "node:fs/promises";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { promisify } from "node:util";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "own cards, the text menu, notes and moving out and in",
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
    await promisify(execFile)(python, ["tests/papers_seed.py"], { env });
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

      // A card in ten seconds.
      await tab("My cards");
      await page.getByLabel("Question").first().fill("What is a maker rebate?");
      await page
        .getByLabel("Answer")
        .first()
        .fill("Money paid for adding orders, with a p-value nowhere.");
      await button("Add the card").click();
      await page.getByText("What is a maker rebate?").waitFor();
      await shot("my-cards");

      // Select text, by the mouse's doing, and explain it from the cards.
      const select = (text: string) =>
        page.evaluate((wanted) => {
          const walker = document.createTreeWalker(
            document.querySelector("main")!,
            NodeFilter.SHOW_TEXT,
          );
          while (walker.nextNode()) {
            const at = walker.currentNode.textContent!.indexOf(wanted);
            if (at < 0) continue;
            const range = document.createRange();
            range.setStart(walker.currentNode, at);
            range.setEnd(walker.currentNode, at + wanted.length);
            getSelection()!.removeAllRanges();
            getSelection()!.addRange(range);
            return;
          }
          throw new Error("not on the page: " + wanted);
        }, text);
      await select("p-value");
      await menu.waitFor();
      // The keyboard reaches it.
      await page.keyboard.press("Alt+p");
      await page.keyboard.press("Enter");
      await menu
        .getByText("These are your cards. No model was asked.")
        .waitFor();
      await shot("select-explain");
      await page.keyboard.press("Escape");
      await menu.waitFor({ state: "detached" });

      // A note, with its source, then learnt from with one click.
      await select("adding orders");
      await menu.getByRole("button", { name: "Add to notes" }).click();
      await menu.getByText("Saved to your notes.").waitFor();
      await menu.getByRole("button", { name: "Close" }).click();
      const notes = page
        .locator("section")
        .filter({ has: page.getByRole("heading", { name: "Notes" }) });
      await notes.getByText("adding orders", { exact: true }).waitFor();
      await notes.getByRole("button", { name: "Study this" }).click();
      await notes.getByRole("button", { name: "Add to study" }).click();
      await notes.getByText("Added. We ask you tomorrow.").waitFor();
      await page.getByText("What does “adding orders” mean?").waitFor();
      await page.getByLabel("Search your notes").fill("zzz");
      await page.getByText("No note matches.").waitFor();
      await page.getByLabel("Search your notes").fill("");

      // Add to study from the selection, writing the question.
      await select("Money paid");
      await menu.getByRole("button", { name: "Add to study" }).click();
      await menu.getByLabel("Your first question").fill("Who pays a rebate?");
      await shot("select-study");
      await menu.getByRole("button", { name: "Add to study" }).last().click();
      await menu.getByText("Added. We ask you tomorrow.").waitFor();
      await menu.getByRole("button", { name: "Close" }).click();
      await page.getByText("Who pays a rebate?").waitFor();

      // A paper says how much of it is on the map, and the line can be put away.
      await page.getByLabel("Question").first().fill("Spread");
      await button("Add the card").click();
      await nav.getByRole("link", { name: "Papers", exact: true }).click();
      await page
        .getByRole("region", { name: "Paper list" })
        .getByRole("button", { name: /Synthetic spread study/ })
        .click();
      const reader = page.getByRole("article", { name: "Selected paper" });
      await reader
        .getByText(/from your map (is|are) in this summary/)
        .waitFor();
      await shot("paper-line");
      await reader.getByRole("button", { name: "Do not show this" }).click();
      await reader
        .getByText(/from your map (is|are) in this summary/)
        .waitFor({ state: "detached" });
      await nav.getByRole("link", { name: "Practice", exact: true }).click();
      await tab("My cards");

      // To Anki: a file to import, asked only there, and taken back.
      const phone = page.getByRole("region", { name: "Anki, for your phone" });
      await phone.getByRole("checkbox", { name: "Your own cards" }).check();
      await phone.getByRole("button", { name: "Send to Anki" }).click();
      await phone.getByText(/cards? (is|are) in Anki/).waitFor();
      await page.getByText("In Anki", { exact: true }).first().waitFor();
      const [deck] = await Promise.all([
        page.waitForEvent("download"),
        phone.getByRole("link", { name: "Download the file for Anki" }).click(),
      ]);
      const bytes = await readFile(await deck.path());
      assert.equal(bytes.subarray(0, 2).toString(), "PK");
      await phone.scrollIntoViewIfNeeded();
      await shot("anki");
      await phone.getByText("Cards in Anki").click();
      await phone.getByRole("button", { name: "Take all back" }).click();
      await phone
        .getByRole("link", { name: "Download the file for Anki" })
        .waitFor({ state: "detached" });

      // Out to a file, and the same file back in adds nothing.
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("link", { name: "Save everything to a file" }).click(),
      ]);
      const saved = await download.path();
      const content = JSON.parse(await readFile(saved, "utf8"));
      assert.equal(content.finthesis_practice, 1);
      assert.equal(content.notes.length, 1);
      await page.getByLabel("Take in a file").setInputFiles(saved);
      await page
        .getByText("Taken in. Ideas and cards: 0. Answers: 0. Notes: 0.")
        .waitFor();

      // Narrow and light, still inside the window.
      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(
        () => (document.documentElement.dataset.theme = "light"),
      );
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await select("maker rebate");
      await menu.waitFor();
      const box = (await menu.boundingBox())!;
      assert.ok(box.x >= 0 && box.x + box.width <= 390);
      await shot("narrow-menu");

      assert.equal(outside, 0, "nothing tried to leave this computer");
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill();
      await exit;
      proxy.close();
    }
  },
);
