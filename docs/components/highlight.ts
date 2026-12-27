import {
  createCssVariablesTheme,
  createHighlighterCore,
  type ThemedToken,
} from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";
import bash from "shiki/langs/shellscript.mjs";
import python from "shiki/langs/python.mjs";
import toml from "shiki/langs/toml.mjs";
import json from "shiki/langs/json.mjs";
import jsonl from "shiki/langs/jsonl.mjs";
import rust from "shiki/langs/rust.mjs";
import sql from "shiki/langs/sql.mjs";
import yaml from "shiki/langs/yaml.mjs";
import csv from "shiki/langs/csv.mjs";
import diff from "shiki/langs/diff.mjs";

const theme = createCssVariablesTheme({ fontStyle: false });
for (const [color, scope] of Object.entries({
  yesno: [
    "meta.group.toml",
    "entity.name.section.toml",
    "punctuation.separator.key-value.toml",
    "keyword.operator",
  ],
  time: [
    "variable.other.key.toml",
    "support.type.property-name.json",
    "entity.name.tag.yaml",
  ],
  up: ["entity.name.type", "support.type", "storage.type.primitive"],
}))
  theme.tokenColors?.push({
    scope,
    settings: {
      foreground: "var(--" + (color === "up" ? "up-text" : color) + ")",
    },
  });

// One server-side grammar set for both the homepage and Markdown. The
// installed Fumadocs rehypeCode uses Pierre, not the Shiki grammar engine.
const highlighter = createHighlighterCore({
  themes: [theme],
  langs: [bash, python, toml, json, jsonl, rust, sql, yaml, csv, diff],
  engine: createJavaScriptRegexEngine(),
});

export function isShell(language: string) {
  return /^(bash|sh|shell|shellscript)$/.test(language);
}

// Work on complete TextMate tokens, never raw HTML. Only an actual command
// named ft or finthesis starts a command group. Leave quoted strings and substitutions
// to the shell grammar, including when a command spans lines.
function decorateCommands(lines: ThemedToken[][]) {
  let words = 0,
    active = false;
  for (const line of lines) {
    for (const [index, token] of line.entries()) {
      const { content, color } = token;
      if (color === "var(--shiki-token-function)") {
        active = content === "ft" || content === "finthesis";
        words = 0;
        if (active) token.color = "var(--yesno)";
      } else if (active && color === "var(--shiki-token-string)") {
        if (/^--?[\w-]+(?:=|$)/.test(content)) {
          token.color = "var(--word)";
          if (content !== "--json") words = 2;
          const equals = content.indexOf("=");
          if (equals !== -1) {
            const value = content.slice(equals + 1);
            token.content = content.slice(0, equals + 1);
            if (value)
              line.splice(index + 1, 0, {
                ...token,
                content: value,
                offset: token.offset + equals + 1,
                color: /^-?\d+(?:\.\d+)?$/.test(value)
                  ? "var(--shiki-token-constant)"
                  : "var(--shiki-token-string)",
              });
          }
        } else if (/^[A-Z][A-Z0-9_]*$/.test(content)) {
          token.color = "var(--placeholder)";
          words = 2;
        } else if (words++ < 2 && /^[a-z][a-z-]*$/.test(content)) {
          token.color = "var(--time)";
        }
      }
    }
    if (!line.at(-1)?.content.endsWith("\\")) active = false;
  }
}
export async function tokenize(source: string, language: string) {
  const grammar = await highlighter;
  const requested = isShell(language)
    ? "shellscript"
    : language === "pycon"
      ? "python"
      : language === "yml"
        ? "yaml"
        : language;
  const lang = grammar.getLoadedLanguages().includes(requested)
    ? requested
    : "text";
  const { tokens } = grammar.codeToTokens(source, { lang, theme: theme.name! });
  if (lang === "shellscript") decorateCommands(tokens);
  return tokens;
}

export function testingCommands(source: string) {
  return source
    .split("\n")
    .map((line) => {
      if (!line.trim()) return line;
      if (
        !/^(?:ft|finthesis) (--json )?(runs (list|show|logs|report)|datasets (list|show|streams|schema|head|lineage|verify|timeline show))\b[\w .-]*$/.test(
          line,
        ) ||
        /--(testing|production)\b/.test(line)
      )
        throw Error(
          "Registry selector requires simple, read-only default inspection commands: " +
            line,
        );
      return line + " --testing";
    })
    .join("\n");
}
