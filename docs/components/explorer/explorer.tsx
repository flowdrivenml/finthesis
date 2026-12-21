"use client";
import { Integrity, Shield, areas, fragment, type Area } from "./integrity";
import { useEffect, useRef, useState } from "react";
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
    "Decode trades and rebuild book state.",
    "Canonical Parquet",
    "Gaps and duplicates",
    "Timestamps and units",
    "Integrity policies",
  ],
  merged: [
    "merge",
    "Order events without breaking dependencies.",
    "Merged timeline",
    "Input compatibility",
    "Causal ordering",
    "Replay order",
  ],
  converted: [
    "conversion",
    "Add quote values using eligible trades.",
    "Indexed output",
    "Reference age",
    "Source preservation",
    "Valuation checks",
  ],
  research: [
    "research",
    "Trace events back to their inputs.",
    "",
    "File fingerprints",
    "Stream provenance",
    "Trace a row",
  ],
} as const;

const suggestions: Record<string, Area> = {
  "Acquire only": "inputs",
  "Cross-exchange": "merged",
  "Quote conversion": "converted",
  "Your recordings": "inputs",
  "Reuse files": "merged",
  "Open a dataset": "research",
};

export default function Explorer() {
  const initial = "Multi-instrument";
  const [preset, setPreset] = useState(initial);
  const [workflow, setWorkflow] = useState(scenarios[initial]);
  const [selected, select] = useState<Output>();
  const [editor, setEditor] = useState<Editor>("marimo");
  const [focus, inspect] = useState<Focus>();
  const [area, activate] = useState<Area>("normalized");
  const [revision, reset] = useState(0);
  function openArea(id: Area, scroll = true) {
    activate(id);
    inspect(undefined);
    if (scroll)
      requestAnimationFrame(() => {
        document.getElementById(fragment(id))?.focus({ preventScroll: true });
        document.getElementById("integrity")?.scrollIntoView({
          block: "start",
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
            .matches
            ? "instant"
            : "smooth",
        });
      });
  }
  useEffect(() => {
    function follow() {
      const target = areas.find((a) => location.hash === "#" + fragment(a));
      if (target) openArea(target);
    }
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);
  const trigger = useRef<HTMLButtonElement | null>(null);
  function showDetails(id: Focus, button: HTMLButtonElement) {
    trigger.current = button;
    activate(
      id === "inputs" && !["exchange", "local"].includes(workflow.source)
        ? "publication"
        : id,
    );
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
    activate(suggestions[name] ?? "normalized");
    reset((old) => old + 1);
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
  const acquisition = source === "exchange" || source === "local";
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
                activate(
                  ["exchange", "local"].includes(e.target.value)
                    ? "inputs"
                    : "publication",
                );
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
          >
            <button
              className="we-jump"
              aria-controls="integrity"
              onClick={() => openArea(acquisition ? "inputs" : "publication")}
            >
              {source === "exchange"
                ? "Archive integrity"
                : source === "local"
                  ? "Source identity"
                  : "Input evidence"}{" "}
              <span aria-hidden="true">↘</span>
            </button>
          </Inputs>
          {([...stages, "research"] as const).map((id, i) => {
            const research = id === "research";
            const active = research ? output !== "raw" : enabled.includes(id);
            const issue = research ? undefined : plan.errors[id];
            const [icon, description, result, first, second, action] =
              nodes[id];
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
                data-selected={area === id}
                data-state={issue ? "blocked" : active ? "active" : "off"}
              >
                <button
                  className="we-inspect"
                  aria-label={operations[id] + " details · " + status}
                  aria-expanded={focus === id}
                  aria-controls="integrity"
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
                  <span className="we-cues">
                    <span>
                      <Shield />
                      {first}
                    </span>
                    <span>
                      <Shield />
                      {second}
                    </span>
                  </span>
                </button>
                <div className="we-status">
                  {id === "converted" && active
                    ? "Target"
                    : research
                      ? active
                        ? editor
                        : "Raw inputs only"
                      : issue
                        ? "Blocked"
                        : status === "Skipped"
                          ? "No output"
                          : result}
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
                </div>
                <button
                  className="we-jump"
                  onClick={() => openArea(id)}
                  aria-controls="integrity"
                >
                  {action} <span aria-hidden="true">↘</span>
                </button>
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
          <button
            className="we-jump"
            aria-controls="integrity"
            onClick={() => openArea("publication")}
          >
            Check publication ↘
          </button>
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
      </section>
      <Integrity key={revision} area={area} choose={openArea}>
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
      </Integrity>
      <section className="we-box" aria-label="Retained data and configuration">
        <Retained
          workflow={workflow}
          plan={plan}
          output={output}
          choose={select}
          editor={editor}
          setEditor={setEditor}
        />
        <Configuration key={revision} workflow={workflow} plan={plan} />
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
