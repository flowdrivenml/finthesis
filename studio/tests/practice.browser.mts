/** Practice on the real Studio with no network: a proxy counts anything that tries to leave. */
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

test(
  "practise, see what is known, without anything leaving",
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
        viewport: { width: 1440, height: 1100 },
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
      await nav.getByRole("link", { name: "Practice", exact: true }).click();
      await page.getByRole("heading", { name: "Practice", level: 1 }).waitFor();
      const button = (name: string | RegExp) =>
        page.getByRole("button", { name, exact: typeof name === "string" });
      const tab = (name: string) =>
        page
          .getByRole("navigation", { name: "Practice" })
          .getByRole("button", { name })
          .click();

      // A number: nonsense is refused, then an answer, then ours.
      const answer = page.getByLabel("Your answer");
      await answer.waitFor();
      await shot("today-number");
      assert.equal(
        await page.getByRole("button", { name: /Knew it/ }).count(),
        0,
      );
      await answer.fill("a lot");
      await answer.press("Enter");
      await page.getByText("That is not a number").waitFor();
      await answer.fill("12345");
      await answer.press("Enter");
      await page.getByRole("heading", { name: "Not quite" }).waitFor();
      assert.equal(
        await page.getByRole("button", { name: /Knew it/ }).count(),
        0,
      );
      await shot("today-number-wrong");
      await button(/Forgot/).press("Enter");

      // Words, by keyboard, then the set is done and can be undone.
      await page.getByRole("heading", { name: /p = 0.03/ }).waitFor();
      await page
        .getByLabel("Your answer")
        .fill("Luck alone would rarely do this.");
      await button("Show the answer").press("Enter");
      await page
        .getByRole("heading", { name: "Compare it with yours" })
        .waitFor();
      await shot("today-say");
      await button(/Knew it/).click();
      await page.getByRole("heading", { name: "Done for today" }).waitFor();
      await shot("today-done");
      await button("Undo the last answer").click();
      await page.getByRole("heading", { name: /p = 0.03/ }).waitFor();
      await page.getByLabel("Your answer").fill("Again.");
      await button("Show the answer").click();
      await button(/Knew it/).click();
      await page.getByRole("heading", { name: "Done for today" }).waitFor();
      await button("I did it").click();
      await button("Done").waitFor();

      // Every other kind of question, from Subjects.
      const ask = async (subject: RegExp, row: RegExp) => {
        await tab("Subjects");
        await page
          .getByRole("listitem")
          .filter({ has: page.getByRole("heading", { name: subject }) })
          .getByRole("button", { name: /^Show \d+ question/ })
          .click();
        await page
          .getByRole("listitem")
          .filter({ hasText: row })
          .last()
          .getByRole("button", { name: "Ask me now" })
          .click();
      };
      await tab("Subjects");
      await page.getByText("Math in papers").waitFor();
      await shot("subjects");
      await ask(/Math in papers/, /argmin/);
      await page.getByRole("button", { name: "beta hat" }).click();
      await page.getByText("The hat means worked out from data").waitFor();
      assert.ok((await page.locator(".katex").count()) > 3);
      assert.ok(
        await page.evaluate(() =>
          document.fonts.ready.then(() =>
            document.fonts.check("16px KaTeX_Main"),
          ),
        ),
      );
      await page.getByLabel("Your answer").fill("Least squares.");
      await shot("kind-formula");
      await ask(/Math in papers/, /Sum sign/);
      await page
        .getByRole("group", { name: "Choose a line" })
        .getByRole("button")
        .first()
        .click();
      await button("Check").click();
      await page.getByRole("button", { name: /Forgot/ }).waitFor();
      await shot("kind-code");
      await ask(/Finding bugs/, /This test looks into the future/);
      await button("profit = signal * ret").click();
      await button("Check").click();
      await page.getByRole("heading", { name: "Right" }).waitFor();
      await shot("kind-mistake");
      await button(/Knew it/).click();
      await ask(/Words/, /Word/);
      await shot("kind-word");

      // The map: states and why, an own idea, a claim, and a merge with its undo.
      await tab("What I know");
      await page
        .getByRole("heading", { name: "p-value", level: 2 })
        .or(page.getByRole("button", { name: /^p-value/ }))
        .first()
        .waitFor();
      await button("Add an idea").click();
      await page
        .getByRole("textbox", { name: "Name", exact: true })
        .fill("Kurtosis");
      await page
        .getByLabel("In your words")
        .first()
        .fill("How heavy the tails are.");
      await button("Add").click();
      await page.getByRole("heading", { name: "Kurtosis", level: 2 }).waitFor();
      await page.getByText("Saved, but never asked.").waitFor();
      await button("I already know this").click();
      await page.getByText("It counts after your next right answer").waitFor();
      await button(/^p-value/).click();
      await page.getByRole("heading", { name: "p-value", level: 2 }).waitFor();
      await shot("what-i-know");
      await button(/^Kurtosis/).click();
      await page.getByRole("heading", { name: "Kurtosis", level: 2 }).waitFor();
      await page.getByRole("heading", { name: "Kurtosis", level: 2 }).waitFor();
      await page.getByText("Merge with another idea").click();
      await page.getByLabel(/^Merge with another idea: Find/).fill("p-va");
      await button("Merge into p-value").click();
      await button(/^p-value/).click();
      await button("Undo the merge of Kurtosis").click();
      await button(/^Kurtosis/).waitFor();
      await button(/^Kurtosis/).click();
      await page.getByRole("heading", { name: "Kurtosis", level: 2 }).waitFor();
      await button("Ask me now").click();
      await page.getByRole("heading", { name: /What is “Kurtosis”/ }).waitFor();
      await page.getByLabel("Your answer").fill("Tails.");
      await button("Show the answer").click();
      await button(/Knew it/).click();
      await page.getByText("You said you already knew it").waitFor();

      await page.evaluate(
        () => (document.documentElement.dataset.theme = "light"),
      );
      await shot("light-what-i-know");
      await page.setViewportSize({ width: 390, height: 844 });
      await fits();
      await tab("Today");
      await page.getByRole("heading", { name: "Done for today" }).waitFor();
      await fits();
      await shot("narrow-today");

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
