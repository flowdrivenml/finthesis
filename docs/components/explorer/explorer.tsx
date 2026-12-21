"use client";
import { useRef, useState } from "react";
import Link from "next/link";
import { Mark } from "../diagrams/mark";
import { Inputs } from "./inputs";
import { Wires } from "./wires";
import { Context, Configuration, Retained, type Focus } from "./details";
import {
  scenarios,
  operations,
  sources,
  stages,
  connections,
  startWith,
  evaluate,
  type Workflow,
  type Stage,
  type Output,
  type Source,
  type Editor,
} from "./model";

const nodes = {
  normalized: [
    "normalization",
    "Map source events to a canonical schema.",
    "Per-stream files",
  ],
  merged: ["merge", "Order compatible streams together.", "Merged publication"],
  converted: [
    "conversion",
    "Add valuations in a common quote currency.",
    "Indexed output",
  ],
  research: ["research", "Explore selected data with Python and Polars.", ""],
} as const;

export default function Explorer() {
  const initial = "Multi-instrument";
  const [preset, setPreset] = useState(initial);
  const [workflow, setWorkflow] = useState(scenarios[initial]);
  const [selected, select] = useState<Output>();
  const [editor, setEditor] = useState<Editor>("marimo");
  const [focus, inspect] = useState<Focus>();
  const trigger = useRef<HTMLButtonElement | null>(null);
  function showDetails(id: Focus, button: HTMLButtonElement) {
    trigger.current = button;
    inspect(focus === id ? undefined : id);
  }
  const { source, enabled, inputs, target } = workflow;
  const plan = evaluate(workflow);
  const output =
    selected && plan.available.includes(selected) ? selected : plan.last;
  const edges = connections(plan, output);
  function change(next: Partial<Workflow>) {
    setWorkflow({ ...workflow, ...next });
    setPreset("");
    select(undefined);
  }
  function choose(name: string) {
    setWorkflow(scenarios[name]);
    setPreset(name);
    select(undefined);
    inspect(undefined);
  }
  function toggle(stage: Stage) {
    change({
      enabled: enabled.includes(stage)
        ? enabled.filter((id) => id !== stage)
        : [...enabled, stage],
    });
  }
  const summaries = {
    raw: source === "local" ? "Managed recordings" : "Verified raw archives",
    normalized: "Separate normalized files",
    merged: "One merged publication",
    converted:
      source === "converted"
        ? "Indexed output · " + target
        : inputs.every((i) => i.quote === target)
          ? target + " · Identity valuation at rate 1 · Linux publication"
          : "Target " +
            target +
            " · Requires eligible reference trades and Linux",
  };
  const locked = plan.initial === "raw" ? -1 : stages.indexOf(plan.initial);
  return (
    <>
      <nav className="we-presets" aria-label="Example scenarios">
        {Object.keys(scenarios).map((name) => (
          <button
            key={name}
            onClick={() => choose(name)}
            aria-pressed={preset === name}
          >
            {name}
          </button>
        ))}
      </nav>
      <section className="we-box" aria-label="Workflow Explorer">
        <div className="we-bar we-spread">
          <label className="we-row">
            Start with
            <select
              value={source}
              onChange={(e) => {
                change(startWith(e.target.value as Source, workflow));
                inspect(undefined);
              }}
            >
              {(Object.keys(sources) as Source[]).map((id) => (
                <option key={id} value={id}>
                  {sources[id][0]}
                </option>
              ))}
            </select>
          </label>
          <div className="we-row we-switches">
            {stages.map((id, i) => (
              <button
                key={id}
                role="switch"
                data-stage={id}
                aria-checked={enabled.includes(id)}
                disabled={i <= locked}
                title={
                  i <= locked
                    ? "Already reflected in the starting data"
                    : undefined
                }
                onClick={() => toggle(id)}
              >
                <span />
                {operations[id]}
              </button>
            ))}
          </div>
          <button
            onClick={() => {
              choose(initial);
              setEditor("marimo");
            }}
          >
            Reset ↺
          </button>
        </div>
        <div className="we-board">
          <Wires edges={edges} />
          <Inputs
            key={source}
            workflow={workflow}
            change={(inputs) => change({ inputs })}
            count={plan.count}
            expanded={focus === "inputs"}
            inspect={(button) => showDetails("inputs", button)}
          />
          {([...stages, "research"] as const).map((id, i) => {
            const research = id === "research";
            const active = research ? output !== "raw" : enabled.includes(id);
            const issue = research ? undefined : plan.errors[id];
            const [icon, description, result] = nodes[id];
            let status = "Skipped";
            if (research) status = active ? "View" : "Storage";
            else if (issue) status = "Needs input";
            else if (active) status = "Enabled";
            else if (i <= locked) status = i === locked ? "Input" : "Prior";
            return (
              <section
                key={id}
                className="we-node"
                data-stage={id}
                data-port={id}
                data-state={issue ? "blocked" : active ? "active" : "off"}
              >
                <button
                  className="we-inspect"
                  aria-label={operations[id] + " details · " + status}
                  aria-expanded={focus === id}
                  onClick={(event) => showDetails(id, event.currentTarget)}
                >
                  <span className="we-spread">
                    <span className="we-icon">
                      <Mark role={icon} />
                    </span>
                    <span className="we-tag">{status}</span>
                  </span>
                  <strong>{operations[id]}</strong>
                  <span className="we-description">{description}</span>
                  {active && !issue && (
                    <span className="we-status">
                      {research ? editor : result}
                    </span>
                  )}
                </button>
                {id === "converted" && active && (
                  <select
                    aria-label="Target currency"
                    value={target}
                    onChange={(e) => change({ target: e.target.value })}
                  >
                    {["USDT", "USDC", "USD", "BTC", "ETH"].map((q) => (
                      <option key={q}>{q}</option>
                    ))}
                  </select>
                )}
              </section>
            );
          })}
        </div>
        <div className="we-summary we-spread" aria-live="polite">
          <div>
            <strong>
              {inputs.length} instrument{inputs.length === 1 ? "" : "s"} ·{" "}
              {plan.count} stream{plan.count === 1 ? "" : "s"}
            </strong>
            <span> / </span>
            {summaries[plan.last]}
          </div>
          <small>SQLite · metadata　/　Parquet · events</small>
          {Object.keys(plan.errors).length > 0 && (
            <div className="we-errors">
              {stages.map(
                (stage) =>
                  plan.errors[stage] && (
                    <p key={stage}>
                      <strong>{operations[stage]}</strong> ·{" "}
                      {plan.errors[stage]}
                    </p>
                  ),
              )}
            </div>
          )}
        </div>
        {focus && (
          <Context
            focus={focus}
            workflow={workflow}
            close={() => {
              inspect(undefined);
              trigger.current?.focus();
            }}
          />
        )}
        <Retained
          workflow={workflow}
          plan={plan}
          output={output}
          choose={select}
          editor={editor}
          setEditor={setEditor}
        />
        <Configuration workflow={workflow} plan={plan} />
      </section>
      <footer className="we-spread">
        <p>
          Illustrative workflow. No data is downloaded or processed here.{" "}
          <Link href="/reference/acquisition-sources">
            Check source coverage →
          </Link>
        </p>
        <Link href="/getting-started/quickstart">Open Quick Start →</Link>
      </footer>
    </>
  );
}
