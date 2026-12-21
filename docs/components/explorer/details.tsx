import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  editors,
  operations,
  sources,
  type Workflow,
  type Plan,
  type Output,
  type Editor,
} from "./model";
import { recipes } from "./recipes";

const descriptions = {
  normalized: [
    "Verified raw copies, format profiles and instrument specifications",
    "Forge resolves the inputs and stream ranks. The Engine publishes canonical trade and depth files, which Forge verifies and registers.",
    "/workflows/normalization",
  ],
  merged: [
    "Registered normalized primary files",
    "Merge orders events across instruments and venues in one publication. The selected files need a shared instrument namespace, compatible intervals and complete depth dependencies. Chronological order follows event time. Causal order can preserve dependencies across timestamp regressions.",
    "/workflows/merge",
  ],
  converted: [
    "A complete registered merge and a target quote",
    "Conversion adds valuations and indexes the verified result. Automatic selection uses observed trades. Competing routes may require ranking evidence. Equal quotes use rate 1. This model checks routes up to three legs within the merge. Missing or stale prices can leave valuations unavailable. Publishing requires Linux.",
    "/workflows/conversion",
  ],
  research: [
    "A registered primary file, merged publication or indexed conversion",
    "Review the stream, registry and half-open interval in Studio. Run the setup cell locally to reopen the selection with the FinThesis research API.",
    "/research/reviewed-selection",
  ],
};
export type Focus = keyof typeof operations | "inputs";
export function Context({
  workflow,
  focus,
  close,
}: {
  workflow: Workflow;
  focus: Focus;
  close: () => void;
}) {
  const details = useRef<HTMLElement>(null);
  useEffect(() => {
    details.current?.querySelector("button")?.focus({ preventScroll: true });
    details.current?.scrollIntoView({ block: "nearest" });
  }, [focus]);
  const source = sources[workflow.source];
  const [title, inputs, body, href] =
    focus === "inputs"
      ? [source[1], source[0], source[2], source[3]]
      : [operations[focus], ...descriptions[focus]];
  return (
    <section
      ref={details}
      onKeyDown={(event) => {
        if (event.key === "Escape") close();
      }}
      className="we-context"
      data-stage={focus}
      aria-live="polite"
    >
      <div className="we-spread">
        <h2>{title}</h2>
        <button onClick={close}>Close details ×</button>
      </div>
      <strong>{inputs}</strong>
      <p>
        {body} <Link href={href}>Read the guide →</Link>
      </p>
    </section>
  );
}
export function Retained({
  workflow,
  plan,
  output,
  choose,
  editor,
  setEditor,
}: {
  workflow: Workflow;
  plan: Plan;
  output: Output;
  choose: (output: Output) => void;
  editor: Editor;
  setEditor: (editor: Editor) => void;
}) {
  const local = workflow.source === "local";
  const labels = {
    raw: local ? "Registered recordings" : "Raw archives",
    normalized: "Normalized",
    merged: "Merged",
    converted: "Converted",
  };
  const text = {
    raw: local
      ? "Registration preserves the source identity and fingerprints. Check the managed copies in Storage before normalization."
      : "Inspect archive revisions and checksums in Storage. The reviewed notebook workflow starts with registered Parquet data.",
    normalized:
      "Select a registered primary file and a time interval. Query individual streams with Polars or read Apache Arrow batches.",
    merged:
      "Select a stream by publication and stream ID. The shared timeline preserves each instrument and venue.",
    converted:
      "Use the indexed output reference to inspect " +
      workflow.target +
      " valuations. Check conversion status alongside the original observations.",
  };
  const links = {
    raw: "storage",
    normalized: "normalization",
    merged: "merge",
    converted: "conversion",
  };
  return (
    <div className="we-retained">
      <div>
        <h2 className="we-label">Explore retained data</h2>
        <div role="group" aria-label="Retained outputs" className="we-row">
          {plan.available.map((id) => (
            <button
              key={id}
              aria-pressed={id === output}
              onClick={() => choose(id)}
            >
              {labels[id]}
            </button>
          ))}
        </div>
        <label className="we-row">
          Research environment
          <select
            value={editor}
            disabled={output === "raw"}
            onChange={(e) => setEditor(e.target.value as Editor)}
          >
            {Object.keys(editors).map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="we-result" aria-live="polite">
        <h2>
          {output === "raw"
            ? "Keep the raw inputs"
            : labels[output] +
              " data " +
              (editor === "Python API"
                ? "with the Python API"
                : "in " + editor)}
        </h2>
        <p>{text[output]}</p>
        <div className="we-row">
          <Link href={"/workflows/" + links[output]}>
            Read the {links[output]} guide →
          </Link>
          {output !== "raw" && (
            <Link href={editors[editor]}>{editor} guide →</Link>
          )}
        </div>
      </div>
    </div>
  );
}

// Only the two line forms emitted by recipes() need styling. Copy always
// uses the source string, independent of wrapping and token presentation.
function RecipeLine({ line }: { line: string }) {
  const split = line.indexOf(" = ");
  if (split < 0) return <span className="we-section">{line}</span>;
  const value = line.slice(split + 3);
  return (
    <>
      <span className="we-key">{line.slice(0, split)}</span>
      {" = "}
      <span className={/^\d/.test(value) ? "we-number" : "we-value"}>
        {value}
      </span>
    </>
  );
}
function Recipe({ name, text }: { name: string; text: string }) {
  const [copied, confirm] = useState(false);
  const [failed, fail] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      confirm(true);
      fail(false);
      setTimeout(() => confirm(false), 2000);
    } catch {
      fail(true);
    }
  }
  return (
    <div className="we-recipe">
      <div className="we-spread">
        <Link href={"/reference/configuration/" + name.toLowerCase()}>
          {name} · TOML ↗
        </Link>
        <button aria-live="polite" onClick={copy}>
          {copied ? "Copied" : "Copy recipe"}
        </button>
      </div>
      {failed && <p role="alert">Select and copy the text below.</p>}
      <pre tabIndex={0}>
        <code>
          {text
            .trimEnd()
            .split("\n")
            .map((line, i) => (
              <span key={i}>
                <RecipeLine line={line} />
                {"\n"}
              </span>
            ))}
        </code>
      </pre>
    </div>
  );
}
export function Configuration({
  workflow,
  plan,
}: {
  workflow: Workflow;
  plan: Plan;
}) {
  const files = recipes(workflow, plan);
  if (files.length === 0) {
    if (workflow.source === "exchange") return null;
    const local = workflow.source === "local";
    return (
      <details className="we-config">
        <summary>
          {local ? "Registration and profiles" : "Required identifiers"}
        </summary>
        <p>
          {local ? (
            <>
              Registration needs real file paths, source keys and format
              profiles. See the{" "}
              <Link href="/examples/catalogue">
                AAPL trade and depth example
              </Link>
              .
            </>
          ) : (
            <>
              Use{" "}
              {workflow.source === "merged"
                ? "the registry publication ID"
                : workflow.source === "converted"
                  ? "the full indexed output reference"
                  : "the registered primary-file IDs"}{" "}
              from <Link href="/workflows/inspection/datasets">Datasets</Link>{" "}
              in the same registry. A committed output keeps its original
              membership.
            </>
          )}
        </p>
      </details>
    );
  }
  return (
    <details className="we-config">
      <summary>
        Preview {files.length > 1 ? "recipes" : "recipe"} · TOML
      </summary>
      <p>
        {files.length > 1
          ? "Save the same request in the acquisition and normalization libraries. Acquire the archives before running normalization."
          : plan.last === "raw"
            ? "The acquisition recipe selects whole archives that overlap the requested interval."
            : "The pipeline runs acquisition, normalization and merge" +
              (plan.last === "converted"
                ? ", then conversion with a 60-second reference age limit."
                : ".")}{" "}
        Dates follow the{" "}
        <Link href="/getting-started/quickstart">Bybit Quick Start</Link>. Check
        availability, profiles and specifications locally.
      </p>
      {files.map((file) => (
        <Recipe key={file.name + file.text} {...file} />
      ))}
    </details>
  );
}
