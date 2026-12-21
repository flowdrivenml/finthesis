import { Fragment } from "react";
import { parseCodeBlockAttributes } from "fumadocs-core/mdx-plugins/codeblock-utils";
import { CodePanel } from "./code-controls";
import { isShell, testingCommands, tokenize } from "./highlight";

const labels: Record<string, string> = {
  pycon: "Python console",
  python: "Python",
  rust: "Rust",
  text: "Text",
  output: "Output",
  schema: "Schema",
  syntax: "Syntax",
  diff: "Diff",
};
export async function Example({
  language,
  source,
  meta = "",
}: {
  language: string;
  source: string;
  meta?: string;
}) {
  const { attributes, rest } = parseCodeBlockAttributes(meta);
  const shell = isShell(language);
  const syntax = language === "text" && /^(?:ft|finthesis) /.test(source);
  if (language === "text" && !meta && /^[\w./<>-]+$/.test(source))
    return (
      <div className="file-ref">
        <code>{source}</code>
      </div>
    );
  const prompt =
    language === "pycon"
      ? "python"
      : shell && /^\$ /m.test(source)
        ? "shell"
        : undefined;
  const label = syntax
    ? "CLI syntax"
    : shell
      ? "Shell"
      : (labels[language] ?? language.toUpperCase());
  const lines = source.split("\n").length;
  const ranges = rest
    .match(/\{([\d,-]+)\}/)?.[1]
    .split(",")
    .map((item) => item.split("-").map(Number));
  async function render(text: string) {
    const rows = await tokenize(text, syntax ? "bash" : language);
    return (
      <code data-numbers={"numbers" in attributes || lines >= 15}>
        {rows.map((tokens, i) => {
          const highlighted = ranges?.some(
            ([start, end = start]) => i + 1 >= start && i + 1 <= end,
          );
          const diff = language === "diff" ? tokens[0]?.content[0] : undefined;
          return (
            <Fragment key={i}>
              {i > 0 && "\n"}
              <span
                className="line"
                data-highlight={highlighted}
                data-change={diff}
              >
                {tokens.map(({ content, color, offset }) =>
                  color && color !== "var(--shiki-foreground)" ? (
                    <span key={offset} style={{ color }}>
                      {content}
                    </span>
                  ) : (
                    content
                  ),
                )}
              </span>
            </Fragment>
          );
        })}
      </code>
    );
  }
  return (
    <CodePanel
      label={label}
      title={attributes.title?.toString()}
      description={attributes.description?.toString()}
      wrap={"wrap" in attributes}
      long={lines > 26}
      prompt={prompt}
      testingExample={
        shell && "registry" in attributes
          ? await render(testingCommands(source))
          : undefined
      }
    >
      {await render(source)}
    </CodePanel>
  );
}
