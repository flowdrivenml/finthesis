import { useMemo, useState } from "react";
import { CopyButton, highlightLines } from "./highlight";
import type { Preview } from "./model";

const HIGHLIGHT_LIMIT = 200_000;

export function SourceView({ preview }: { preview: Preview }) {
  const source = preview.source;
  const language =
    source.length > HIGHLIGHT_LIMIT
      ? "text"
      : preview.editor === "marimo"
        ? "python"
        : "json";
  const lines = useMemo(
    () => highlightLines(source, language),
    [source, language],
  );
  const raw = useMemo(() => source.toLowerCase().split("\n"), [source]);
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState(0);
  const matches = query
    ? raw.flatMap((line, i) => (line.includes(query.toLowerCase()) ? [i] : []))
    : [];
  function jump(index: number) {
    if (!matches.length) return;
    const next = (index + matches.length) % matches.length;
    setCurrent(next);
    document
      .getElementById("tpl-source-" + matches[next])
      ?.scrollIntoView({ block: "center" });
  }
  return (
    <div className="tpl-source">
      <div className="between">
        <span className="muted">
          {preview.editor === "marimo"
            ? "Original Python source"
            : "Original notebook JSON"}{" "}
          · {lines.length} lines · read only
        </span>
        <div className="row">
          <input
            type="search"
            aria-label="Search source"
            placeholder="Search source"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setCurrent(-1);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") jump(current + (e.shiftKey ? -1 : 1));
            }}
          />
          {query && (
            <>
              <span className="muted" role="status">
                {matches.length} matching lines
              </span>
              <button type="button" onClick={() => jump(current + 1)}>
                Next match
              </button>
            </>
          )}
          <CopyButton text={source} label="Copy source" />
        </div>
      </div>
      <pre tabIndex={0} aria-label="Notebook source">
        <code>
          {lines.map((line, index) => (
            <span
              key={index}
              id={"tpl-source-" + index}
              className={
                "tpl-line" + (matches.includes(index) ? " tpl-match" : "")
              }
            >
              <span className="tpl-number" aria-hidden="true">
                {index + 1}
              </span>
              <span>{line.length ? line : " "}</span>
            </span>
          ))}
        </code>
      </pre>
    </div>
  );
}
