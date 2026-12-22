import { useMemo, useState } from "react";
import { Check, Copy, Download, Maximize2, Minimize2 } from "lucide-react";
import "./PythonPreview.css";

type Token = {
  kind: "plain" | "kw" | "str" | "comment" | "num" | "builtin" | "dec";
  text: string;
};

const KEYWORDS = new Set([
  "and",
  "as",
  "assert",
  "async",
  "await",
  "break",
  "class",
  "continue",
  "def",
  "del",
  "elif",
  "else",
  "except",
  "finally",
  "for",
  "from",
  "global",
  "if",
  "import",
  "in",
  "is",
  "lambda",
  "nonlocal",
  "not",
  "or",
  "pass",
  "raise",
  "return",
  "try",
  "while",
  "with",
  "yield",
  "True",
  "False",
  "None",
]);

const BUILTINS = new Set([
  "asyncio",
  "print",
  "len",
  "str",
  "int",
  "float",
  "bool",
  "dict",
  "list",
  "tuple",
  "set",
  "Path",
  "RuntimeError",
  "ValueError",
]);

function tokenizeLine(line: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < line.length) {
    const ch = line[i];
    // Comment
    if (ch === "#") {
      tokens.push({ kind: "comment", text: line.slice(i) });
      break;
    }
    // Decorator
    if (ch === "@" && i === line.search(/\S/)) {
      const m = line.slice(i).match(/^@[A-Za-z_][A-Za-z0-9_.]*/);
      if (m) {
        tokens.push({ kind: "dec", text: m[0] });
        i += m[0].length;
        continue;
      }
    }
    // String literal (single/double/triple)
    if (ch === "'" || ch === '"') {
      const triple = line.slice(i, i + 3) === ch.repeat(3);
      const quote = triple ? ch.repeat(3) : ch;
      let j = i + quote.length;
      while (j < line.length) {
        if (line[j] === "\\") {
          j += 2;
          continue;
        }
        if (line.slice(j, j + quote.length) === quote) {
          j += quote.length;
          break;
        }
        j++;
      }
      tokens.push({ kind: "str", text: line.slice(i, j) });
      i = j;
      continue;
    }
    // Number
    if (/\d/.test(ch)) {
      const m = line.slice(i).match(/^(?:\d+\.\d*|\d+)(?:[eE][+-]?\d+)?/);
      if (m) {
        tokens.push({ kind: "num", text: m[0] });
        i += m[0].length;
        continue;
      }
    }
    // Identifier / keyword
    if (/[A-Za-z_]/.test(ch)) {
      const m = line.slice(i).match(/^[A-Za-z_][A-Za-z0-9_]*/);
      if (m) {
        const word = m[0];
        const kind = KEYWORDS.has(word)
          ? "kw"
          : BUILTINS.has(word)
            ? "builtin"
            : "plain";
        tokens.push({ kind, text: word });
        i += word.length;
        continue;
      }
    }
    // Plain character run
    tokens.push({ kind: "plain", text: ch });
    i++;
  }
  return tokens;
}

export function PythonPreview({
  code,
  downloadCode,
  filename = "workflow.py",
  title = "Python",
}: {
  code: string;
  downloadCode?: string;
  filename?: string;
  title?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);

  const lines = useMemo(
    () => code.replace(/\n$/, "").split("\n").map(tokenizeLine),
    [code],
  );

  async function handleCopy() {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div className={"py-preview " + (expanded ? "is-expanded" : "")}>
      <div className="py-preview-bar">
        <span className="py-preview-title">{title}</span>
        <div className="row">
          <button type="button" onClick={() => void handleCopy()}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? "Copied" : "Copy Python"}
          </button>
          <a
            className="op-link py-download"
            href={
              "data:text/x-python;charset=utf-8," +
              encodeURIComponent(downloadCode ?? code)
            }
            download={filename}
          >
            <Download size={14} /> Download .py
          </a>
          <button
            type="button"
            className="icon"
            aria-label={expanded ? "Collapse preview" : "Expand preview"}
            title={expanded ? "Collapse preview" : "Expand preview"}
            onClick={() => setExpanded((v) => !v)}
          >
            {expanded ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          </button>
        </div>
      </div>
      <div
        className="py-preview-body"
        role="region"
        aria-label="Python code preview"
      >
        <table className="py-code-table">
          <tbody>
            {lines.map((tokens, idx) => (
              <tr key={idx}>
                <td className="py-ln" aria-hidden="true">
                  {idx + 1}
                </td>
                <td className="py-line">
                  {tokens.length
                    ? tokens.map((t, k) =>
                        t.kind === "plain" ? (
                          t.text
                        ) : (
                          <span key={k} className={`tok-${t.kind}`}>
                            {t.text}
                          </span>
                        ),
                      )
                    : "\n"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
