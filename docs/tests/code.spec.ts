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
  expect(color("ft")).toBe("var(--yesno)");
  expect(color("show")).toBe("var(--time)");
  expect(color("RUN_ID")).toBe("var(--placeholder)");
  expect(color("--recipe")).toBe("var(--word)");
  expect(color("# --skip")).toBe("var(--shiki-token-comment)");
  expect(color('"ft foo"')).toBe("var(--shiki-token-string-expression)");
  const [command] = await tokenize("ft --json runs list --limit=5", "bash");
  expect(command.find((token) => token.content === "runs")?.color).toBe(
    "var(--time)",
  );
  expect(command.at(-1)?.color).toBe("var(--shiki-token-constant)");
  expect(command.map((token) => token.content).join("")).toBe(
    "ft --json runs list --limit=5",
  );
  const [full] = await tokenize("finthesis runs list", "bash");
  expect(full[0].color).toBe("var(--yesno)");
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
  expect(rows[0][0].color).toBe("var(--yesno)");
  expect(rows[1][0].color).toBe("var(--time)");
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
