/** Tradoor on the Apps page, with a fake docker program. No containers, images or
 * network: the fake serves only the health check and one page on this computer. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import {
  chmod,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

test(
  "install, open, stop and remove Tradoor",
  { timeout: 120_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const bin = join(home, "bin");
    const fake = join(home, "docker");
    await mkdir(bin);
    await mkdir(fake);
    await writeFile(
      join(bin, "docker"),
      `#!${python}\n` +
        (await readFile(
          "../forge/tests/integration/studio_apps/fake_docker.py",
          "utf8",
        )),
    );
    await chmod(join(bin, "docker"), 0o755);
    const env = {
      HOME: home,
      FINTHESIS_TEST_EMPTY: "1",
      FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
      PATH: bin + ":/usr/bin:/bin",
      FAKE_DOCKER_DIR: fake,
      XDG_DATA_HOME: join(home, "own"),
      PYTHONPATH: resolve(".."),
      FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
      UV_OFFLINE: "1",
      HTTPS_PROXY: "http://127.0.0.1:9",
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
      const context = await browser.newContext({
        viewport: { width: 1440, height: 1000 },
        reducedMotion: "reduce",
        permissions: ["clipboard-read", "clipboard-write"],
      });
      const page = await context.newPage();
      page.setDefaultTimeout(15_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true }).first();
      const opens = async (act: () => Promise<unknown>): Promise<Page> => {
        const waiting = page.waitForEvent("popup");
        await act();
        const tab = await waiting;
        await tab.waitForURL(/^http:\/\/localhost:\d+\/$/);
        await tab.getByRole("heading", { name: "Fake terminal" }).waitFor();
        return tab;
      };

      await page.goto(address);
      await page
        .getByRole("navigation", { name: "Workspace" })
        .getByRole("link", { name: "Apps", exact: true })
        .click();
      await button("Trading").click();
      const goals = page.getByRole("region", { name: "Browse by goal" });
      const website = goals.getByRole("link", {
        name: /Use the website instead/,
      });
      assert.equal(
        await website.getAttribute("href"),
        "https://tradoorterminal.com",
      );
      assert.equal(await website.getAttribute("target"), "_blank");
      await shot("1-not-installed");

      // Keyboard only: review, then install.
      await button("Install: Tradoor Terminal").focus();
      await page.keyboard.press("Enter");
      const dialog = page.getByRole("dialog");
      await dialog.getByText(/reachable from this computer only/).waitFor();
      await dialog.getByText(/partner code/).waitFor();
      await shot("2-review");
      await dialog
        .getByRole("button", { name: "Install", exact: true })
        .focus();
      await page.keyboard.press("Enter");
      await goals
        .getByRole("button", { name: "Open Tradoor Terminal" })
        .waitFor();
      await shot("3-installed");

      await goals
        .getByRole("button", { name: "Open Tradoor Terminal" })
        .click();
      await page
        .getByRole("dialog")
        .getByText(/can place real orders/)
        .waitFor();
      await shot("4-notice");
      const first = await opens(() => button("Open Tradoor Terminal").click());
      // Studio's own sign-in cookie must never reach the other server.
      const sent = await context.cookies(first.url());
      assert.deepEqual(
        sent.filter((cookie) => cookie.name.startsWith("finthesis-")),
        [],
      );
      await first.close();

      const menu = goals.getByLabel("More about Tradoor Terminal");
      await menu.click();
      await goals.getByRole("button", { name: "Copy login password" }).click();
      await goals.getByRole("button", { name: "Password copied" }).waitFor();
      const password = await page.evaluate(() =>
        navigator.clipboard.readText(),
      );
      assert.ok(password.length >= 12);
      assert.ok(!(await page.content()).includes(password));
      await shot("5-menu");
      await goals.getByRole("button", { name: "Pin to sidebar" }).click();
      await menu.click();
      await goals.getByRole("button", { name: "Stop", exact: true }).click();
      await goals
        .getByRole("button", { name: "Start and open: Tradoor Terminal" })
        .waitFor();

      // One click in the sidebar starts it and opens it.
      const pinned = page
        .getByRole("navigation", { name: "Workspace" })
        .getByRole("link", { name: "Terminal", exact: true });
      await (await opens(() => pinned.click())).close();
      await goals
        .getByRole("button", { name: "Open Tradoor Terminal" })
        .waitFor();

      await page.setViewportSize({ width: 390, height: 844 });
      for (const theme of ["dark", "light"]) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value;
        }, theme);
        await shot("6-narrow-" + theme);
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
      }
      await menu.click();
      await goals.getByRole("button", { name: "Remove…" }).click();
      await page
        .getByRole("dialog")
        .getByText(/disable them at the/)
        .waitFor();
      await shot("7-remove");
      await button("Remove, keep data").click();
      await goals
        .getByRole("button", { name: "Install: Tradoor Terminal" })
        .waitFor();
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
      child.kill("SIGINT");
      await exit;
      const pid = await readFile(join(fake, "pid"), "utf8").catch(() => "");
      if (pid) process.kill(Number(pid), "SIGKILL");
      await rm(home, { recursive: true, force: true });
    }
  },
);
