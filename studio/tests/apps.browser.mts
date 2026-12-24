/** The Apps page against a real server with a fake computer: its own desktop
 * files, icons and programs. Nothing is installed and nothing leaves it. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { chmod, mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const python = resolve(process.env.PYTHON || "../forge/.venv/bin/python");
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
const bin = join(home, "bin");
const share = join(home, "share");
await mkdir(bin);
await mkdir(join(share, "applications"), { recursive: true });
await mkdir(join(share, "icons/hicolor/scalable/apps"), { recursive: true });

async function program(name: string, body: string) {
  await writeFile(join(bin, name), "#!/bin/sh\n" + body);
  await chmod(join(bin, name), 0o755);
}
await program("code", "exit 0\n");
await program("lazygit", "exit 0\n");
await program("xdg-terminal-exec", "exit 0\n");
// Knows the Flathub remote, then fails the way an offline machine does.
await program(
  "flatpak",
  'if [ "$1" = remotes ]; then echo flathub; exit 0; fi\n' +
    "echo 'Looking for matches…'\n" +
    "echo 'error: Could not resolve host: dl.flathub.org' >&2\nexit 1\n",
);
await writeFile(
  join(share, "applications/code.desktop"),
  "[Desktop Entry]\nType=Application\nName=Visual Studio Code\n" +
    "Exec=code %F\nIcon=fake-code\nCategories=Development;\n",
);
// A script inside an SVG must stay inert: icons are only ever <img>.
await writeFile(
  join(share, "icons/hicolor/scalable/apps/fake-code.svg"),
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">' +
    '<rect width="8" height="8" rx="1.5" fill="#2f7fd0"/>' +
    '<path d="M3 2 1 4l2 2M5 2l2 2-2 2" fill="none" stroke="#fff"/>' +
    "<script>window.parent.hacked=1</script></svg>",
);

const env = {
  HOME: home,
  FINTHESIS_TEST_EMPTY: "1",
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
  PATH: bin + ":/usr/bin:/bin",
  DISPLAY: ":99",
  XDG_DATA_HOME: join(home, "own"),
  XDG_DATA_DIRS: share,
  XDG_CURRENT_DESKTOP: "KDE",
  FINTHESIS_FLATPAK_SYSTEM: join(home, "flatpak"),
  FINTHESIS_SNAP_SHARE: join(home, "snap"),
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
  const run = spawn(
    python,
    ["-m", "forge.cli.main", "--json", "research", "init", "liquidity"],
    { env, stdio: "ignore" },
  );
  await once(run, "exit");
  const project = join(env.FINTHESIS_PROJECT_ROOT, "research/liquidity");
  await writeFile(join(project, "lib.rs"), "fn main() {}\n");
  await writeFile(join(project, "model.py"), "import torch\n");

  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1100 },
      reducedMotion: "reduce",
    });
    const failures: string[] = [];
    page.on("pageerror", (err) => failures.push(err.message));
    page.setDefaultTimeout(18000);
    const themes = async (name: string) => {
      await page.evaluate(() => document.fonts.ready);
      // Every icon has either loaded or given way to its symbol.
      await page.waitForFunction(() =>
        [...document.images].every(
          (image) =>
            image.complete && (image.naturalWidth || !image.isConnected),
        ),
      );
      for (const theme of ["dark", "light"]) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value;
        }, theme);
        if (process.env.CAPTURE_DIR)
          await page.screenshot({
            path: join(process.env.CAPTURE_DIR, `${name}-${theme}.png`),
          });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          name,
        );
      }
    };
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const region = (name: string) =>
      page.getByRole("region", { name, exact: true });

    await page.goto(address);
    await page
      .getByRole("navigation", { name: "Workspace" })
      .getByRole("link", { name: "Apps", exact: true })
      .click();
    const here = region("On your computer");
    await here.getByRole("button", { name: "Open VS Code" }).waitFor();
    await here.getByRole("button", { name: "Open Lazygit" }).waitFor();
    assert.equal(
      await page.getByRole("heading", { name: /^Suggested/ }).count(),
      0,
    );
    // Every picture on the page is an <img> or a symbol, never two letters.
    const icon = here.locator('img[src$="/apps/icon/vscode"]');
    await icon.waitFor();
    assert.equal(await page.evaluate(() => "hacked" in window), false);
    // Opened directly, an SVG icon is still sandboxed and may run nothing.
    const served = await page.request.get(
      new URL("/api/v1/apps/icon/vscode", page.url()).href,
    );
    assert.match(served.headers()["content-security-policy"], /sandbox/);
    assert.equal(await page.locator(".apps .app-icon svg script").count(), 0);
    await themes("apps-no-project");

    await page
      .getByRole("combobox", { name: "Research project" })
      .selectOption({ label: "liquidity" });
    const suggested = page.getByRole("region", {
      name: "Suggested for liquidity",
    });
    await suggested.getByText("This project uses PyTorch.").first().waitFor();
    assert.ok((await suggested.getByRole("listitem").count()) <= 3);
    await themes("apps-with-project");
    await suggested
      .getByRole("button", { name: "Do not suggest TensorBoard" })
      .click();
    await suggested.getByText("TensorBoard").waitFor({ state: "detached" });

    // Any eligible tool can go into an environment, chosen in the dialog.
    await page.getByRole("button", { name: "Speed", exact: true }).click();
    const goals = region("Browse by goal");
    await goals.getByLabel("More about py-spy").click();
    await goals.getByRole("button", { name: "Add to an environment…" }).click();
    const adding = page.getByRole("dialog");
    await adding
      .getByText("ft env create liquidity --package py-spy")
      .waitFor();
    await themes("apps-add-to-environment");
    await adding.getByLabel("Add to").selectOption("");
    await adding.getByText("uv tool install py-spy").waitFor();
    await page.keyboard.press("Escape");
    await adding.waitFor({ state: "detached" });

    await page.getByRole("button", { name: "FPGA", exact: true }).click();
    await region("Browse by goal").getByText("Verilator").waitFor();

    // Keyboard: search, then reach a result.
    await page.getByRole("searchbox", { name: "Search apps" }).fill("zed");
    await region("Results").getByText("Fast editor").waitFor();
    await themes("apps-search");

    // The exact command is shown before anything runs.
    await button("Install: Zed").click();
    const dialog = page.getByRole("dialog", { name: "Install Zed" });
    await dialog
      .getByText(
        "flatpak install --user --noninteractive -y flathub dev.zed.Zed",
      )
      .waitFor();
    await themes("apps-confirm");
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "detached" });
    assert.equal(await region("Install progress").count(), 0);
    await button("Install: Zed").click();
    await dialog.getByRole("button", { name: "Install", exact: true }).click();
    const progress = region("Install progress");
    await progress
      .getByText("The download failed.", { exact: false })
      .waitFor();
    await progress
      .getByText("Could not resolve host", { exact: false })
      .waitFor();
    await themes("apps-failed-install");

    // Offline: Flathub says so and the rest of the page still works.
    await button("Search Flathub").click();
    await page.getByRole("textbox", { name: "Flathub query" }).fill("database");
    await button("Search").click();
    await page
      .getByRole("alert")
      .filter({ hasText: "Flathub could not be reached" })
      .waitFor();
    await region("Results").getByText("Fast editor").waitFor();

    await page.setViewportSize({ width: 390, height: 900 });
    await page.getByRole("searchbox", { name: "Search apps" }).fill("");
    await themes("apps-390");
    assert.deepEqual(failures, []);
    console.log("Verified the Apps page.");
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
