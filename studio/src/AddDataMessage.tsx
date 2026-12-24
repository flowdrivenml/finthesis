/** Messy JSON: which messages, and where in them the records are. */
import type { ReactNode } from "react";
import type { Inspection } from "./addData";

/** What a kind of message holds, when its name says so. */
export function dataOf(kind: string) {
  const lower = kind.toLowerCase();
  if (lower.includes("trade")) return "trades" as const;
  return /book|depth|l2/.test(lower) ? ("depth" as const) : undefined;
}

function kindName(kind: string) {
  const lower = kind.toLowerCase();
  if (lower.includes("trade")) return "Trades";
  if (/book|depth|l2/.test(lower)) return "Order book";
  if (/heartbeat|ping|pong/.test(lower)) return "Heartbeats";
  return lower === "(other)" ? "Other messages" : kind;
}

export function MessageKinds(props: {
  inspection: Inspection;
  choose: (kind: string) => void;
}) {
  const kinds = props.inspection.message_kinds;
  if (!kinds || Object.keys(kinds.counts).length < 2) return null;
  return (
    <>
      <h3>
        This file has {Object.keys(kinds.counts).length} kinds of messages
      </h3>
      <div className="add-cards">
        {Object.entries(kinds.counts).map(([kind, count]) => (
          <button
            key={kind}
            type="button"
            className="add-card"
            aria-pressed={props.inspection.answers.message_value === kind}
            onClick={() => props.choose(kind)}
          >
            <strong>{kindName(kind)}</strong>
            <span className="muted">
              {count.toLocaleString()} sampled · {kind}
            </span>
          </button>
        ))}
      </div>
    </>
  );
}

const short = (value: unknown) => {
  const text = JSON.stringify(value) ?? "";
  return text.length > 60 ? text.slice(0, 57) + "…" : text;
};

/** Every object or list in the sample can be chosen, by mouse or keyboard. */
export function SampleMessage(props: {
  message: unknown;
  chosen: string;
  readable: boolean;
  choose: (path: string) => void;
}) {
  function block(path: string, label: string, body: ReactNode) {
    const selected = props.chosen === path;
    return (
      <div
        key={path}
        role="button"
        tabIndex={0}
        aria-pressed={selected}
        aria-label={"Records are in " + (path || "the message itself")}
        className="add-block"
        data-state={selected ? (props.readable ? "good" : "bad") : undefined}
        onClick={(e) => {
          e.stopPropagation();
          props.choose(path);
        }}
        onKeyDown={(e) => {
          if (e.key !== "Enter" && e.key !== " ") return;
          e.preventDefault();
          e.stopPropagation();
          props.choose(path);
        }}
      >
        {label}
        {body}
      </div>
    );
  }
  function node(value: unknown, path: string, name: string, depth: number) {
    const label = name ? '"' + name + '": ' : "";
    const nested = (v: unknown) => !!v && typeof v === "object" && depth < 3;
    if (Array.isArray(value) && value.some((v) => nested(v)))
      return block(
        path,
        label + "[",
        <>
          {value.slice(0, 3).map((item, i) => (
            <div key={i} className="add-line">
              {short(item)}
            </div>
          ))}
          ]
        </>,
      );
    if (nested(value) && !Array.isArray(value))
      return block(
        path,
        label + "{",
        <>
          {Object.entries(value as object).map(([key, inner]) => (
            <div key={key} className="add-line">
              {node(inner, path ? path + "." + key : key, key, depth + 1)}
            </div>
          ))}
          {"}"}
        </>,
      );
    return (
      <>
        {label}
        {short(value)}
      </>
    );
  }
  return <div className="add-code">{node(props.message, "", "", 0)}</div>;
}
