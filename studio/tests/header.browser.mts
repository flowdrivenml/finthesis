/** The header: optional GitHub sign-in and "Report a problem". */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { test } from "node:test";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
const PRIVATE = "/home/someone/research/alpha/trades.csv";

test(
  "sign in and report a problem from any page",
  { timeout: 180_000 },
  async () => {
    const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
    const child = spawn(python, ["tests/fixture.py"], {
      env: {
        HOME: home,
        PATH: "/usr/bin:/bin",
        FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
        PYTHONPATH: resolve(".."),
        FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
        UV_OFFLINE: "1",
        HTTPS_PROXY: "http://127.0.0.1:9",
        NO_PROXY: "127.0.0.1,localhost",
      },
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
        viewport: { width: 1440, height: 900 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(20_000);
      const failures: string[] = [];
      const outside: string[] = [];
      const posts: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      page.on("request", (request) => {
        const url = new URL(request.url());
        if (!["127.0.0.1", "localhost"].includes(url.hostname))
          outside.push(url.href);
        if (request.method() !== "GET") posts.push(url.pathname);
      });
      await page.goto(address);
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      const header = page.getByRole("banner");
      const signIn = header.getByRole("button", {
        name: "Sign in with GitHub",
      });
      const shot = async (name: string) => {
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      const help = async () => {
        await header.getByLabel("Help").click();
        await header.getByRole("button", { name: "Report a problem" }).click();
        return page.getByRole("dialog", { name: "Report a problem" });
      };
      // Signed out, on several pages, with nothing sent anywhere.
      for (const path of ["/", "/notebooks", "/discover", "/diagnostics"]) {
        await page.goto(new URL(path, page.url()).href);
        await signIn.waitFor();
      }
      // Diagnostics is the one place that names the environment.
      await page
        .getByRole("cell", { name: "Testing" })
        .or(page.getByText("Testing", { exact: true }))
        .first()
        .waitFor();
      assert.equal(await header.getByText("testing").count(), 0);
      assert.deepEqual(
        posts.filter((p) => p.includes("/discover/login")),
        [],
      );

      for (const [width, theme] of [
        [1440, "dark"],
        [1440, "light"],
        [400, "light"],
        [400, "dark"],
      ] as const) {
        await page.setViewportSize({ width, height: 800 });
        const toggle = header.getByRole("button", {
          name: `Switch to ${theme} theme`,
        });
        if (await toggle.count()) await toggle.click();
        await signIn.waitFor();
        await shot(`header-${theme}-${width}`);
        const dialog = await help();
        await dialog.getByLabel("Title").fill("Chart is empty");
        await dialog.getByLabel("What happened").fill("See " + PRIVATE);
        await shot(`report-${theme}-${width}`);
        const next = dialog.getByRole("link", { name: "Continue on GitHub" });
        const url = new URL((await next.getAttribute("href"))!);
        assert.equal(url.hostname, "github.com");
        assert.equal(url.searchParams.get("template"), "bug.yml");
        assert.match(url.searchParams.get("environment")!, /Diagnostics page/);
        assert.ok(!url.href.includes("someone"), url.href);
        assert.equal(await next.getAttribute("target"), "_blank");
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
        await dialog.getByRole("button", { name: "Close" }).click();
      }

      // Long text cannot go in a link.
      let dialog = await help();
      await dialog.getByLabel("What happened").fill("word ".repeat(2000));
      await dialog.getByRole("button", { name: "Copy text" }).waitFor();
      await dialog.getByRole("link", { name: "Open an empty form" }).waitFor();
      await dialog.getByRole("button", { name: "Close" }).click();

      // An error message offers the same form, without what it was about.
      await page.evaluate(() => {
        const alert = document.createElement("p");
        alert.setAttribute("role", "alert");
        alert.textContent = "Cannot read '/home/someone/x' for this run.";
        document.querySelector("main")!.prepend(alert);
      });
      await page
        .getByRole("alert")
        .getByRole("button", { name: "Report a problem" })
        .first()
        .click();
      dialog = page.getByRole("dialog", { name: "Report a problem" });
      assert.equal(
        await dialog.getByLabel("What happened").inputValue(),
        "Studio showed: Cannot read '…' for this run.",
      );
      await dialog.getByRole("button", { name: "Close" }).click();

      // Login not set up: the button is absent.
      await page.route("**/api/v1/discover/login", (route) =>
        route.fulfill({ json: { available: false } }),
      );
      await page.reload();
      await header.getByLabel("Help").waitFor();
      assert.equal(await signIn.count(), 0);

      // Signed in: name, menu and revoke link.
      await page.unroute("**/api/v1/discover/login");
      await page.route("**/api/v1/discover/login", (route) =>
        route.fulfill({
          json: {
            available: true,
            state: "connected",
            username: "test-reader",
            persistent: true,
            core_remaining: 4999,
            revoke_url:
              "https://github.com/settings/connections/applications/x",
          },
        }),
      );
      await page.reload();
      await header.getByLabel("GitHub: test-reader").click();
      const menu = header.getByRole("group", { name: "GitHub login" });
      await menu.getByRole("button", { name: "My stars" }).waitFor();
      await menu.getByText("4999 other requests left.").waitFor();
      await menu.getByRole("button", { name: "Disconnect" }).waitFor();
      await menu.getByRole("link", { name: "GitHub’s settings" }).waitFor();
      await shot("signed-in");
      await page.keyboard.press("Escape");
      await menu.getByRole("button", { name: "My stars" }).waitFor({
        state: "hidden",
      });

      assert.deepEqual(failures, []);
      assert.deepEqual(outside, []);
    } finally {
      await browser.close();
      child.kill("SIGINT");
      await exit;
    }
  },
);
