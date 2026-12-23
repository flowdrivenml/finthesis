import { useState } from "react";
import { CodeBlock } from "./highlight";
import { headings, Markdown } from "./markdown";
import type { Preview } from "./model";

const PAGE = 40;
type Output = Preview["cells"][number]["outputs"];

function Outputs({ outputs }: { outputs: NonNullable<Output> }) {
  return outputs.map((output, index) => (
    <div key={index} className={"tpl-output " + output.kind}>
      <span className="tpl-kind">
        {output.kind === "error" ? "Saved error" : "Saved output"}
      </span>
      {output.kind === "image" ? (
        <img
          src={`data:${output.mime};base64,${output.data}`}
          alt="Saved notebook output"
        />
      ) : output.kind === "interactive" ? (
        <p className="muted">{output.text}</p>
      ) : (
        <pre tabIndex={0}>
          {output.text}
          {output.truncated &&
            "\n… shortened. Open the notebook for all of it."}
        </pre>
      )}
    </div>
  ));
}

export function NotebookView({ preview }: { preview: Preview }) {
  const [limit, setLimit] = useState(PAGE);
  const sections = preview.cells.flatMap((cell, index) =>
    cell.kind === "markdown"
      ? headings(cell.source).map((h, n) => ({
          ...h,
          id: `tpl-h-${index}-${n}`,
          index,
        }))
      : [],
  );
  return (
    <div className="tpl-document">
      {preview.diagnostics.map((message) => (
        <p key={message} className="tpl-notice" role="note">
          {message}
        </p>
      ))}
      {sections.length > 2 && (
        <details className="tpl-contents">
          <summary>Contents</summary>
          <ul>
            {sections.map((section) => (
              <li key={section.id} data-level={section.level}>
                <button
                  type="button"
                  onClick={() => {
                    setLimit(Math.max(limit, section.index + 1));
                    requestAnimationFrame(() =>
                      document
                        .getElementById(section.id)
                        ?.scrollIntoView({ block: "start" }),
                    );
                  }}
                >
                  {section.title}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
      {!preview.cells.length && !preview.diagnostics.length && (
        <p className="muted">This notebook has no cells yet.</p>
      )}
      {preview.cells.slice(0, limit).map((cell, index) => {
        const kind = cell.kind === "markdown" ? "Markdown" : "Python";
        const name = `Cell ${index + 1} · ${cell.kind === "raw" ? "Raw" : cell.kind === "unknown" ? "Unsupported" : kind}`;
        return (
          <section key={cell.id} className="tpl-cell" aria-label={name}>
            <div className="tpl-kind" aria-hidden="true">
              <span>{index + 1}</span>
              {cell.title && <span>{cell.title}</span>}
              {cell.kind !== "markdown" && <span>{name.split("· ")[1]}</span>}
              {cell.hidden && cell.kind !== "markdown" && (
                <span>Code hidden in marimo</span>
              )}
              {cell.execution_count != null && (
                <span>Run [{cell.execution_count}]</span>
              )}
            </div>
            {cell.dynamic && (
              <p className="tpl-notice">
                Parts in braces are filled in when the notebook runs.
              </p>
            )}
            {cell.kind === "markdown" ? (
              <Markdown text={cell.source} anchor={"tpl-h-" + index} />
            ) : cell.kind === "unknown" ? (
              <p className="muted">
                This cell type has no preview. See the Source tab.
              </p>
            ) : cell.source ? (
              <CodeBlock
                code={cell.source}
                language={cell.kind === "code" ? "python" : "text"}
                label={"cell " + (index + 1)}
              />
            ) : (
              <p className="tpl-empty">Empty cell. Your code goes here.</p>
            )}
            {!!cell.outputs?.length && <Outputs outputs={cell.outputs} />}
          </section>
        );
      })}
      {preview.cells.length > limit && (
        <button type="button" onClick={() => setLimit(limit + PAGE)}>
          Show more cells ({preview.cells.length - limit} remaining)
        </button>
      )}
    </div>
  );
}
