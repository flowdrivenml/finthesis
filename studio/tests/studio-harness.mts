/** A real Studio in an empty temporary home. A proxy counts what tries to leave. */
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp } from "node:fs/promises";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { promisify } from "node:util";
import { chromium, type Page } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");

export type Studio = {
  page: Page;
  home: string;
  /** Requests that tried to leave this computer. */
  outside: () => number;
  seed: (...args: string[]) => Promise<string[]>;
  /** Runs one of the seeding scripts beside this file. */
  python: (script: string, ...args: string[]) => Promise<string>;
  shot: (name: string) => Promise<void>;
  themes: (name: string) => Promise<void>;
  fits: () => Promise<void>;
  go: (path: string) => Promise<unknown>;
};

export async function studio(
  work: (studio: Studio) => Promise<void>,
  more: Record<string, string> = {},
) {
  const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
  let left = 0;
  const proxy = createServer((socket) => {
    left++;
    socket.destroy();
  });
  await once(proxy.listen(0, "127.0.0.1"), "listening");
  const env = {
    HOME: home,
    PATH: "/usr/bin:/bin",
    FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
    FINTHESIS_TEST_EMPTY: "1",
    PYTHONPATH: resolve(".."),
    FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
    UV_OFFLINE: "1",
    HTTPS_PROXY: "http://127.0.0.1:" + (proxy.address() as AddressInfo).port,
    NO_PROXY: "127.0.0.1,localhost",
    ...more,
  };
  const child = spawn(python, ["tests/fixture.py"], {
    env,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const exit = once(child, "exit");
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
    const browser = await chromium.launch();
    try {
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1240 },
        reducedMotion: "reduce",
      });
      page.setDefaultTimeout(15_000);
      const failures: string[] = [];
      page.on("pageerror", (error) => failures.push(error.message));
      const shot = async (name: string) => {
        await page.evaluate(() => document.fonts.ready);
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, name + ".png"),
          });
      };
      await page.goto(address);
      await page.getByRole("navigation", { name: "Workspace" }).waitFor();
      try {
        await work({
          page,
          home,
          outside: () => left,
          python: async (script, ...args) =>
            (
              await promisify(execFile)(
                python,
                [script.endsWith(".py") ? "tests/" + script : script, ...args],
                { env },
              )
            ).stdout,
          seed: async (...args) =>
            (
              await promisify(execFile)(
                python,
                ["tests/my_data_seed.py", ...args],
                { env },
              )
            ).stdout
              .trim()
              .split("\n"),
          shot,
          themes: async (name) => {
            for (const theme of ["light", "dark"]) {
              await page.evaluate(
                (value) => (document.documentElement.dataset.theme = value),
                theme,
              );
              await shot(`${name}-${theme}`);
            }
          },
          fits: async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
            ),
          go: (path) => page.goto(new URL(path, page.url()).href),
        });
      } catch (error) {
        await shot("failed");
        throw error;
      }
      assert.deepEqual(failures, []);
    } finally {
      await browser.close();
    }
  } finally {
    child.kill("SIGINT");
    await exit;
    proxy.close();
  }
}
