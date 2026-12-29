import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import {
  chmod,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  writeFile,
} from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

// With FINTHESIS_TEST_CARGO=1 Rust is built too, which lets Cargo fetch packages.
const cargo = !!process.env.FINTHESIS_TEST_CARGO;
const python = process.env.PYTHON || "../forge/.venv/bin/python";
const home = await mkdtemp(join(tmpdir(), "finthesis-studio-"));
// A stand-in for VS Code that only writes down what it was asked to open.
const bin = join(home, "stand in");
const opened = join(home, "opened.txt");
await mkdir(bin);
await writeFile(
  join(bin, "code"),
  `#!/bin/sh\nprintf '%s\\n' "$@" >> "${opened}"\n`,
);
await chmod(join(bin, "code"), 0o755);
const env: Record<string, string | undefined> = {
  HOME: home,
  FINTHESIS_TEST_EMPTY: "1",
  FINTHESIS_TEST_ASSETS: process.env.FINTHESIS_TEST_ASSETS,
  PATH: `${bin}:${process.env.PATH}`,
  // A screen that is not there, so that apps are offered and none can appear.
  DISPLAY: ":97",
  PYTHONPATH: resolve(".."),
  FINTHESIS_PROJECT_ROOT: join(home, "empty checkout"),
  CARGO_HOME: process.env.CARGO_HOME,
  RUSTUP_HOME: process.env.RUSTUP_HOME || join(homedir(), ".rustup"),
};
const child = spawn(python, ["tests/fixture.py"], {
  env,
  stdio: ["ignore", "pipe", "inherit"],
});
const exit = once(child, "exit");
try {
  const output = createInterface({ input: child.stdout });
  let address = "";
  for await (const line of output) {
    const prefix = "Open once (valid for 2 minutes): ";
    if (line.startsWith(prefix)) {
      address = line.slice(prefix.length);
      break;
    }
  }
  assert.ok(address);
  execFileSync(python, ["tests/programs_seed.py"], { env });
  const research = join(home, "empty checkout", "research", "momentum_study");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      reducedMotion: "reduce",
    });
    const failures: string[] = [];
    page.on("pageerror", (err) => failures.push(err.message));
    page.setDefaultTimeout(cargo ? 180000 : 20000);
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const snap = async (name: string) => {
      await page.evaluate(() => document.fonts.ready);
      if (process.env.CAPTURE_DIR)
        await page.screenshot({
          path: join(process.env.CAPTURE_DIR, name + ".png"),
          fullPage: true,
        });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        name,
      );
    };
    const panel = page.getByRole("region", { name: "Chosen code" });
    const form = page.getByRole("form", { name: "New code" });
    await page.goto(address);
    await page.getByRole("link", { name: "Projects", exact: true }).click();
    await page
      .getByRole("button", { name: /^Momentum study/ })
      .first()
      .click();
    await button("Open Momentum study").click();

    // The old address of the tab still opens it.
    await page.getByRole("heading", { name: "Research path" }).waitFor();
    const dashboard = page.url().split("?")[0];
    await page
      .getByRole("navigation", { name: "Project sections" })
      .getByRole("link", { name: "Code", exact: true })
      .click();
    await page.getByRole("heading", { name: "Code", exact: true }).waitFor();
    assert.ok(dashboard.includes("/projects/"));

    // Something else: the person's own command, made and run with the keyboard.
    await button("New code").focus();
    await page.keyboard.press("Enter");
    await form
      .getByText(/first build downloads|is not on this computer/)
      .waitFor();
    assert.equal(await form.getByRole("button", { name: /C\+\+/ }).count(), 0);
    await form.getByRole("button", { name: "SQL", exact: true }).click();
    await form.getByLabel("Name").fill("Volume by hour");
    await form.getByRole("checkbox", { name: /demo\/btc-usdt\/bars/ }).check();
    await snap("new-code");
    await form.getByRole("button", { name: "Make it" }).focus();
    await page.keyboard.press("Enter");
    await panel.getByRole("heading", { name: "Volume by hour" }).waitFor();
    await panel.getByText("Not run yet.", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Run", exact: true }).click();
    await panel.getByRole("heading", { name: "It worked" }).waitFor();
    await panel.getByText("100 rows", { exact: false }).first().waitFor();
    await panel.getByRole("button", { name: "Run 1" }).waitFor();
    await snap("sql-run");

    // A mistake is said with its file and line.
    const query = join(research, "code", "Volume-by-hour", "query.sql");
    const good = await readFile(query, "utf8");
    await writeFile(query, "SELECT\n  nope\nFROM bars;\n");
    await panel.getByRole("button", { name: "Run", exact: true }).click();
    await panel
      .getByRole("heading", { name: "It stopped with an error" })
      .waitFor();
    await panel.getByText(", line 2.", { exact: false }).waitFor();
    await writeFile(query, good);
    // The error opens at its line, and that app stays the first one offered.
    await panel.getByRole("button", { name: "Show in VS Code" }).click();
    let asked = "";
    for (let i = 0; i < 100 && !/query\.sql:\d+:\d+/.test(asked); i++) {
      await page.waitForTimeout(100);
      asked = await readFile(opened, "utf8").catch(() => "");
    }
    assert.match(asked, /--goto\n.*query\.sql:\d+:\d+/);
    const openIn = panel.getByRole("group", { name: "Open in" });
    assert.equal(
      await openIn.getByRole("button").first().innerText(),
      "VS Code",
    );
    await snap("open-in");

    // Measuring keeps five more runs and says the median and spread.
    await panel.getByRole("button", { name: "Run", exact: true }).click();
    await panel.getByRole("button", { name: "Run 3", exact: true }).waitFor();
    await panel.getByRole("heading", { name: "It worked" }).waitFor();
    await button("Measure again 5 times").click();
    await panel.getByRole("button", { name: "Run 8", exact: true }).waitFor();
    await panel.getByText("over the last 5 runs", { exact: false }).waitFor();

    // Two runs of the same code give the same answer.
    await button("Same answer? Compare").click();
    const compare = page.getByRole("region", { name: "Same answer?" });
    const pick = async (first: number, second: number) => {
      for (const [label, run] of [
        ["First", first],
        ["Second", second],
      ] as const)
        await compare.getByLabel(label, { exact: true }).selectOption({
          label: `Volume by hour, run ${run}: result.parquet`,
        });
      await compare.getByRole("button", { name: "Compare" }).click();
    };
    await pick(7, 8);
    await compare
      .getByRole("heading", { name: "Same answer", exact: true })
      .waitFor();
    await compare.getByText("All 100 rows were compared.").waitFor();
    await compare
      .getByText("Tolerance 0.000000001", { exact: false })
      .waitFor();
    await snap("same-answer");
    await compare.getByRole("button", { name: "Close" }).click();

    // A changed query gives a different one, with the rows that differ.
    await writeFile(query, good.replace("LIMIT 100", "LIMIT 99"));
    await panel.getByRole("button", { name: "Run", exact: true }).click();
    await panel.getByRole("button", { name: "Run 9", exact: true }).waitFor();
    await panel.getByRole("heading", { name: "It worked" }).waitFor();
    await button("Same answer? Compare").click();
    await pick(8, 9);
    await compare.getByRole("heading", { name: "Different answer" }).waitFor();
    await compare.getByText("1 row is only in", { exact: false }).waitFor();
    await snap("different-answer");
    await compare.getByRole("button", { name: "Close" }).click();
    await writeFile(query, good);

    // The guide is shown before it is added, and removing takes it out again.
    await button("Guide for coding agents").click();
    const guide = page.getByRole("region", { name: "Guide for coding agents" });
    await guide.getByLabel("Text for AGENTS.md").waitFor();
    await assert.rejects(readFile(join(research, "AGENTS.md")));
    await snap("guide");
    await guide.getByRole("button", { name: "Add the guide" }).click();
    await guide.getByText("The guide is in the project.").waitFor();
    assert.match(
      await readFile(join(research, "AGENTS.md"), "utf8"),
      /demo\/btc-usdt\/bars/,
    );
    await guide.getByRole("button", { name: "Remove the guide" }).click();
    await guide.getByRole("button", { name: "Add the guide" }).waitFor();
    await assert.rejects(readFile(join(research, "AGENTS.md")));
    await guide.getByRole("button", { name: "Close" }).click();

    await panel.getByRole("button", { name: "Run 1" }).click();
    await panel.getByRole("heading", { name: "It worked" }).waitFor();

    // Stop, and deleting a run says what it frees.
    await button("New code").click();
    await form.getByRole("button", { name: "Something else" }).click();
    await form.getByLabel("Name").fill("slow one");
    await form.getByLabel("Run command").fill("sleep 600");
    await form.getByRole("button", { name: "Make it" }).click();
    await panel.getByRole("heading", { name: "slow one" }).waitFor();
    await panel.getByRole("button", { name: "Run", exact: true }).click();
    await panel.getByRole("button", { name: "Stop" }).waitFor();
    // It goes on while another page is open.
    await page.reload();
    await page.getByRole("button", { name: /slow one/ }).click();
    await panel.getByRole("button", { name: "Stop" }).click();
    await panel.getByRole("heading", { name: "Stopped" }).waitFor();
    await panel.getByRole("button", { name: "Delete this run" }).click();
    await panel.getByText(/This frees \d/).waitFor();
    await panel.getByRole("button", { name: "Delete", exact: true }).click();
    await panel.getByText("Not run yet.", { exact: false }).waitFor();

    if (cargo) {
      await button("New code").click();
      await form.getByRole("button", { name: "Rust", exact: true }).click();
      await form.getByLabel("Name").fill("momentum-fast");
      await form
        .getByRole("checkbox", { name: /demo\/btc-usdt\/bars/ })
        .check();
      await snap("rust-new");
      await form.getByRole("button", { name: "Make it" }).click();
      await panel.getByRole("heading", { name: "momentum-fast" }).waitFor();
      await snap("rust-before-run");
      await panel.getByRole("button", { name: "Run", exact: true }).click();
      await panel.getByRole("heading", { name: "It worked" }).waitFor();
      await panel.getByText("100 rows", { exact: false }).first().waitFor();
      await snap("rust-run");
      const main = join(research, "code", "momentum-fast", "src", "main.rs");
      const source = await readFile(main, "utf8");
      await writeFile(
        main,
        source.replace("Ok(())", "let a = vec![1]; let b = a; drop(a); Ok(())"),
      );
      await panel.getByRole("button", { name: "Run", exact: true }).click();
      await panel.getByRole("heading", { name: "It didn’t build" }).waitFor();
      await panel
        .getByText("used after it was moved", { exact: false })
        .waitFor();
      await snap("rust-build-error");
      await writeFile(main, source);
    }

    // Narrow and light.
    await page.setViewportSize({ width: 390, height: 900 });
    await page.getByRole("button", { name: /Volume by hour/ }).click();
    await panel.getByRole("heading", { name: "Volume by hour" }).waitFor();
    await snap("narrow");
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.evaluate(() => {
      document.documentElement.dataset.theme = "light";
    });
    await snap("light");

    // Old links say "notebooks".
    await page.goto(page.url().split("?")[0] + "?tab=notebooks");
    await page.getByRole("heading", { name: "Code", exact: true }).waitFor();

    // My data offers Rust and SQL beside the notebook.
    await page.goto(
      new URL("/my-data?open=canonical/demo/btc-usdt/bars", page.url()).href,
    );
    await button("Use in SQL").click();
    await page
      .getByRole("form", { name: "Use in a program" })
      .getByRole("button", { name: "Continue" })
      .click();
    await form
      .getByRole("checkbox", { name: /demo\/btc-usdt\/bars/ })
      .waitFor();
    assert.ok(
      await form
        .getByRole("checkbox", { name: /demo\/btc-usdt\/bars/ })
        .isChecked(),
    );
    assert.deepEqual(failures, []);
  } finally {
    await browser.close();
  }
} finally {
  child.kill("SIGINT");
  await exit;
  await rm(home, { recursive: true, force: true });
}
