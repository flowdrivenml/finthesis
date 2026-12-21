import { expect, test } from "@playwright/test";
import { testingCommands, tokenize } from "../components/highlight";

test("the shell grammar retains quoted values, continuations and comments", async () => {
  const source =
    'ft runs show RUN_ID \\\n  --recipe "ft foo" --limit 5 "$HOME" escaped\\ value # --skip';
  const lines = await tokenize(source, "sh");
  expect(
    lines.map((line) => line.map((token) => token.content).join("")).join("\n"),
  ).toBe(source);
  const color = (word: string) =>
    lines.flat().find((t) => t.content === word)?.color;
  expect(color("ft")).toBe("var(--gold)");
  expect(color("show")).toBe("var(--cyan)");
  expect(color("RUN_ID")).toBe("var(--placeholder)");
  expect(color("--recipe")).toBe("var(--lavender)");
  expect(color("# --skip")).toBe("var(--shiki-token-comment)");
  expect(color('"ft foo"')).toBe("var(--shiki-token-string-expression)");
  const [command] = await tokenize("ft --json runs list --limit=5", "bash");
  expect(command.find((token) => token.content === "runs")?.color).toBe(
    "var(--cyan)",
  );
  expect(command.at(-1)?.color).toBe("var(--shiki-token-constant)");
  expect(command.map((token) => token.content).join("")).toBe(
    "ft --json runs list --limit=5",
  );
  const [full] = await tokenize("finthesis runs list", "bash");
  expect(full[0].color).toBe("var(--gold)");
  expect(testingCommands("finthesis runs list")).toBe(
    "finthesis runs list --testing",
  );
  expect(() => testingCommands("ft datasets delete --apply")).toThrow();
  expect(() => testingCommands("ft runs report RUN_ID --testing")).toThrow();
});

test("language aliases, configuration semantics and plain text fallback", async () => {
  for (const lang of ["text", "unknown"]) {
    const text = "x < y && [[ a ]]";
    expect((await tokenize(text, lang))[0].map((t) => t.content).join("")).toBe(
      text,
    );
  }
  const rows = await tokenize('[day]\nstart = "UTC"', "toml");
  expect(rows[0][0].color).toBe("var(--gold)");
  expect(rows[1][0].color).toBe("var(--cyan)");
  expect(rows[1].at(-1)?.color).toBe("var(--shiki-token-string-expression)");
  for (const [language, source] of Object.entries({
    bash: "ft studio",
    shell: "ft studio",
    python: "import math",
    pycon: ">>> import math",
    json: '{"k":true}',
    jsonl: '{"k":true}',
    rust: "fn main() {}",
    sql: "SELECT 1",
    yaml: "foo: 1",
    csv: "x,y",
    diff: "+abc",
  })) {
    const tokens = (await tokenize(source, language)).flat();
    expect(
      tokens.some((t) => t.color && t.color !== "var(--shiki-foreground)"),
      language,
    ).toBe(true);
  }
});

test("the selected inspection command is the only one copied", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("workflows/inspection/runs/");
  const command =
    "ft runs list --operation pipeline --recipe bybit_quickstart --limit 5";
  const panel = page
    .locator("figure.example")
    .filter({ hasText: command })
    .first();
  const pre = panel.locator("pre");
  const colors = () =>
    pre
      .locator(".line:first-child > span")
      .evaluateAll((nodes) =>
        nodes.map((node) => getComputedStyle(node).color),
      );
  const dark = await colors();
  expect(new Set(dark).size).toBeGreaterThanOrEqual(5);
  const copy = async (expected: string) => {
    expect(await pre.textContent()).toBe(expected);
    await panel.getByRole("button", { name: "Copy", exact: true }).click();
    await expect(panel.getByText("Copied", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      expected,
    );
  };
  await copy(command);
  await panel.getByRole("radio", { name: "Default" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(panel.getByRole("radio", { name: "Testing" })).toBeChecked();
  await copy(command + " --testing");
  await panel.getByRole("button", { name: "Wrap lines" }).click();
  await expect(pre).toHaveCSS("white-space", "pre-wrap");
  await page.evaluate(() => localStorage.setItem("theme", "light"));
  await page.reload();
  await expect(page.locator("html")).toHaveClass(/light/);
  expect(await colors()).not.toEqual(dark);
  await expect(pre).toHaveText(command);
});

test("copy excludes Python console prompts", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("research/discovery/");
  const panel = page
    .locator("figure.example")
    .filter({ hasText: "Python console" })
    .first();
  await panel.getByRole("button", { name: "Copy", exact: true }).click();
  await expect(panel.getByText("Copied", { exact: true })).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toContain(
    'page = await market.find_registered(\n    operation="merge", exchange="bybit",',
  );
  expect(copied).not.toMatch(/^(>>>|\.\.\.)/m);
});

test("CLI bookmarks retain the former fragment and display the current command", async ({
  page,
}) => {
  await page.goto("reference/cli/merge/#mf-merge-run");
  await expect(page.locator("h3#ft-merge-run")).toBeInViewport();
  await expect(page.locator("h3#ft-merge-run a")).toHaveText("ft merge run");
});
