/**
 * A deliberately small Markdown renderer. It builds React elements only, so
 * notebook text can never become HTML. Images and remote resources are not loaded.
 */
import type { ReactNode } from "react";
import { CodeBlock } from "./highlight";

const INLINE =
  /(`+)([\s\S]*?)\1|!\[([^\]]*)\]\([^)]*\)|\[((?:[^\][]|\[[^\]]*\])*)\]\(\s*([^)\s]+)[^)]*\)|\*\*([\s\S]+?)\*\*|__([\s\S]+?)__|\*([^*\s][^*]*?)\*|\b_([^_\s][^_]*?)_\b|\$([^$\n]+)\$/g;

export function inline(text: string): ReactNode[] {
  const result: ReactNode[] = [];
  let last = 0;
  let key = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) result.push(text.slice(last, m.index));
    if (m[1]) result.push(<code key={key++}>{m[2]}</code>);
    else if (m[3] !== undefined)
      result.push(<em key={key++}>[Image: {m[3] || "not shown"}]</em>);
    else if (m[5] !== undefined)
      result.push(
        /^(https?:|mailto:)/i.test(m[5]) ? (
          <a key={key++} href={m[5]} target="_blank" rel="noreferrer">
            {inline(m[4])}
          </a>
        ) : (
          <span key={key++}>{inline(m[4])}</span>
        ),
      );
    else if (m[6] ?? m[7])
      result.push(<strong key={key++}>{inline(m[6] ?? m[7])}</strong>);
    else if (m[8] ?? m[9])
      result.push(<em key={key++}>{inline(m[8] ?? m[9])}</em>);
    else result.push(<code key={key++}>{m[10]}</code>);
    last = m.index + m[0].length;
  }
  if (last < text.length) result.push(text.slice(last));
  return result;
}

const cells = (row: string) =>
  row
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((cell) => cell.trim());
const BLOCK = /^(#{1,6}\s|```|~~~|>|\s*([-*+]|\d+[.)])\s|\$\$)/;

export function headings(text: string): { level: number; title: string }[] {
  return [
    ...text.replace(/```[\s\S]*?```/g, "").matchAll(/^(#{1,3})\s+(.+)$/gm),
  ].map((m) => ({
    level: m[1].length,
    title: m[2].replace(/[`*_#]/g, "").trim(),
  }));
}

export function Markdown({ text, anchor }: { text: string; anchor: string }) {
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let heading = 0;
  while (i < lines.length) {
    const line = lines[i];
    const key = blocks.length;
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = line.match(/^\s*(```|~~~|\$\$)\s*(\w*)/);
    if (fence) {
      const body: string[] = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++)
        body.push(lines[i]);
      i++;
      blocks.push(
        <CodeBlock
          key={key}
          code={body.join("\n")}
          language={/^(py|python)$/.test(fence[2]) ? "python" : "text"}
          numbers={false}
          label={fence[1] === "$$" ? "math expression" : "code example"}
        />,
      );
      continue;
    }
    const title = line.match(/^(#{1,6})\s+(.*?)\s*#*$/);
    if (title) {
      // The dialog owns h1 and h2.
      const Tag = `h${Math.min(title[1].length + 2, 6)}` as "h3";
      blocks.push(
        <Tag
          key={key}
          id={title[1].length <= 3 ? `${anchor}-${heading++}` : undefined}
          className={"md-h" + title[1].length}
        >
          {inline(title[2])}
        </Tag>,
      );
      i++;
      continue;
    }
    if (
      line.includes("|") &&
      /^\s*\|?[\s:|-]+-[\s:|-]*$/.test(lines[i + 1] ?? "")
    ) {
      const head = cells(line);
      const rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++)
        rows.push(cells(lines[i]));
      blocks.push(
        <div key={key} className="tpl-table" tabIndex={0}>
          <table>
            <thead>
              <tr>
                {head.map((c, n) => (
                  <th key={n} scope="col">
                    {inline(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, r) => (
                <tr key={r}>
                  {row.map((c, n) => (
                    <td key={n}>{inline(c)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (line.startsWith(">")) {
      const quote: string[] = [];
      for (; i < lines.length && lines[i].startsWith(">"); i++)
        quote.push(lines[i].replace(/^>\s?/, ""));
      blocks.push(<blockquote key={key}>{inline(quote.join(" "))}</blockquote>);
      continue;
    }
    const item = /^\s*([-*+]|\d+[.)])\s+(.*)$/;
    const first = line.match(item);
    if (first) {
      const ordered = /\d/.test(first[1]);
      const items: string[] = [];
      while (i < lines.length) {
        const next = lines[i].match(item);
        if (next) items.push(next[2]);
        else if (/^\s{2,}\S/.test(lines[i]))
          items[items.length - 1] += " " + lines[i].trim();
        else break;
        i++;
      }
      const List = ordered ? "ol" : "ul";
      blocks.push(
        <List key={key}>
          {items.map((value, n) => (
            <li key={n}>{inline(value)}</li>
          ))}
        </List>,
      );
      continue;
    }
    const paragraph = [line];
    for (i++; i < lines.length && lines[i].trim() && !BLOCK.test(lines[i]); i++)
      paragraph.push(lines[i]);
    blocks.push(<p key={key}>{inline(paragraph.join(" "))}</p>);
  }
  return <div className="tpl-markdown">{blocks}</div>;
}
