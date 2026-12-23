import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { tokenize, type Language } from "./tokenize";

export type { Language };

/** Highlighted tokens split into lines, so long strings keep their color. */
export function highlightLines(
  code: string,
  language: Language,
): ReactNode[][] {
  const lines: ReactNode[][] = [[]];
  tokenize(code, language).forEach(([kind, text], index) => {
    text.split("\n").forEach((part, piece) => {
      if (piece) lines.push([]);
      if (!part) return;
      lines[lines.length - 1].push(
        kind ? (
          <span key={index + ":" + piece} className={"tk-" + kind}>
            {part}
          </span>
        ) : (
          part
        ),
      );
    });
  });
  return lines;
}

export function CopyButton({
  text,
  label,
  caption = "Copy",
}: {
  text: string;
  label: string;
  caption?: string;
}) {
  const [state, set] = useState("");
  return (
    <button
      type="button"
      className="tpl-copy"
      aria-label={label}
      onClick={() => {
        navigator.clipboard.writeText(text).then(
          () => set("Copied"),
          () => set("Copy failed"),
        );
        window.setTimeout(() => set(""), 1600);
      }}
    >
      {state === "Copied" ? <Check size={14} /> : <Copy size={14} />}
      <span role="status">{state || caption}</span>
    </button>
  );
}

const COLLAPSED = 30;

export function CodeBlock({
  code,
  language,
  numbers = true,
  label,
}: {
  code: string;
  language: Language;
  numbers?: boolean;
  label: string;
}) {
  const [open, setOpen] = useState(false);
  const lines = highlightLines(code.replace(/\n+$/, ""), language);
  const long = lines.length > COLLAPSED + 8;
  const shown = long && !open ? lines.slice(0, COLLAPSED) : lines;
  return (
    <div className="tpl-code">
      <CopyButton text={code} label={"Copy " + label} />
      <pre tabIndex={0} aria-label={label}>
        <code>
          {shown.map((line, index) => (
            <span key={index} className="tpl-line">
              {numbers && (
                <span className="tpl-number" aria-hidden="true">
                  {index + 1}
                </span>
              )}
              <span>{line.length ? line : " "}</span>
            </span>
          ))}
        </code>
      </pre>
      {long && (
        <button
          type="button"
          className="tpl-expand"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? "Collapse" : `Show all ${lines.length} lines`}
        </button>
      )}
    </div>
  );
}
