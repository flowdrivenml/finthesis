import { useState } from "react";
import type { Diagram, Role } from "./definitions";

const paths: Record<Role, string> = {
  source: "M3 4h18v5H3z M5 10v10h14V10 M10 13h4",
  acquisition: "M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5",
  normalization: "M3 7h17l-4-4 M21 17H4l4 4",
  merge: "M4 3v3q0 6 8 6h8l-4-4m4 4-4 4 M4 21v-3q0-6 8-6",
  configuration: "M4 5h16 M4 12h16 M4 19h16 M8 3v4 M16 10v4 M10 17v4",
  verification: "M3 12l6 6L21 5",
  publication: "M5 3h10l4 4v14H5z M14 3v6h5 M9 13h6 M9 17h6",
  registry:
    "M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0",
  decision: "M12 2l10 10-10 10L2 12z M10 10a2 2 0 1 1 2 2v1m0 3h.1",
  optional: "M3 12h18 M12 3v18",
  failure: "M12 3l10 18H2z M12 9v5m0 3h.1",
  recovery: "M3 10a9 9 0 1 1 2 8 M3 4v6h6",
  research: "M4 3v17h17 M8 15l4-5 4 2 4-7",
  evidence: "M4 4h16v16H4z M8 9h8 M8 15h5",
  processing: "M4 5l7 7-7 7 M13 5l7 7-7 7",
  conversion: "M3 8h17l-4-4 M21 16H4l4 4",
};

export function Mark({ role }: { role: Role }) {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[role]} />
    </svg>
  );
}

const stages = [
  {
    id: "A",
    result: "B",
    name: "Acquire",
    url: "acquisition/historical-data",
    purpose: "Find and copy the requested provider archives.",
    inputs: "Venue, instrument, feed and UTC interval",
    identity: "Pinned archive revisions",
    check:
      "Check the managed bytes against recorded size and fingerprint. Missing required objects can block the handoff.",
  },
  {
    id: "C",
    result: "D",
    name: "Normalize",
    url: "normalization",
    purpose: "Decode trades and depth into canonical Parquet files.",
    inputs: "Verified copies, profile and applicable instrument specifications",
    identity: "Registered primary-file IDs",
    check:
      "Inspect the committed inventory and registration receipt. Incomplete specification evidence can block preparation.",
  },
  {
    id: "E",
    result: "F",
    name: "Merge",
    url: "merge",
    purpose: "Combine selected events into one ordered publication.",
    inputs: "Registered normalized file IDs and the requested interval",
    identity: "Engine publication ID and registry publication ID",
    check:
      "Verify the committed manifest and files, then check registration. Incompatible streams can stop preparation.",
  },
  {
    id: "G",
    result: "H",
    name: "Convert",
    url: "conversion",
    purpose:
      "Append valuations in the target quote while retaining native observations.",
    inputs:
      "One registered merge, a [convert] policy and any required reference trades",
    identity: "Indexed output reference",
    check:
      "Check verification and indexing separately. A verified output can contain unavailable valuations when rates are stale.",
  },
];
function Pipeline({ nodes }: { nodes: Diagram["nodes"] }) {
  const [optional, setOptional] = useState(false);
  const [stage, setStage] = useState(stages[0]);
  return (
    <>
      <div className="stage-strip">
        {stages.slice(0, optional ? 4 : 3).map((s, i) => (
          <button
            key={s.id}
            data-role={nodes[s.id][0]}
            aria-pressed={stage === s}
            onClick={() => setStage(s)}
          >
            <span>
              <Mark role={nodes[s.id][0]} />
              {i === 3 ? "Optional" : "0" + (i + 1)}
            </span>
            <strong>{s.name}</strong>
            {nodes[s.result][1]}
          </button>
        ))}
      </div>
      <label className="conversion-preview">
        <input
          type="checkbox"
          checked={optional}
          onChange={(e) => {
            setOptional(e.target.checked);
            if (stage.id === "G") setStage(stages[2]);
          }}
        />
        Show optional conversion
      </label>
      <div className="stage-info" aria-live="polite">
        <strong>{stage.purpose}</strong>
        <dl>
          <dt>Inputs</dt>
          <dd>{stage.inputs}</dd>
          <dt>Identity</dt>
          <dd>{stage.identity}</dd>
          <dt>Checks</dt>
          <dd>{stage.check}</dd>
        </dl>
        <a href={"/finthesis/workflows/" + stage.url + "/"}>
          {nodes[stage.id][1]} guide →
        </a>
      </div>
    </>
  );
}

export function Overview({
  diagram,
  focus,
  select,
}: {
  diagram: Diagram;
  focus: string;
  select: (id: string) => void;
}) {
  const { nodes, groups, view } = diagram;
  if (view === "pipeline") return <Pipeline nodes={nodes} />;
  if (view === "decisions") {
    const forks = Object.keys(nodes).filter(
      (id) => diagram.edges.filter(([from]) => from === id).length > 1,
    );
    return (
      <div className="figure-decisions">
        {forks.map((id) => (
          <div key={id}>
            <strong>
              <Mark role="decision" />
              {nodes[id][1]}
            </strong>
            <div>
              {diagram.edges
                .filter(([from]) => from === id)
                .map(([, to, label]) => (
                  <button
                    key={to}
                    data-role={nodes[to][0]}
                    onClick={() => select(focus === to ? "" : to)}
                    aria-pressed={focus === to}
                  >
                    <span>
                      <Mark role={nodes[to][0]} />
                      {label}
                    </span>
                    {nodes[to][1]}
                  </button>
                ))}
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (view === "branches")
    return (
      <div className="figure-branches">
        <strong>{nodes[diagram.edges[0][0]][1]}</strong>
        <div>
          {diagram.edges.map(([, id, label]) => (
            <span key={id} data-role={nodes[id][0]}>
              <Mark role={nodes[id][0]} />
              <b>{nodes[id][1]}</b> · {label}
            </span>
          ))}
        </div>
      </div>
    );
  if (view === "events")
    return (
      <div className="event-sample">
        <strong>Illustrative causal merge · event time in ns</strong>
        <div>
          <span>Depth</span>
          <b data-role="source">Initialize 220</b> →{" "}
          <b data-role="source">Update 210</b>
        </div>
        <div>
          <span>Trades</span>
          <b data-role="normalization">Trade 215</b>
        </div>
        <div>
          <span>Replay</span>
          <b data-role="normalization">215</b> → <b data-role="source">220</b> →{" "}
          <b data-role="source">210</b>
        </div>
        The update becomes available only after initialization.
      </div>
    );
  if (view === "valuation")
    return (
      <div className="event-sample">
        <strong>Illustrative route · two eligible references</strong>
        <div>
          <b data-role="source">625 USDC</b> ÷ 62,500 USDC/BTC →{" "}
          <b data-role="normalization">0.01 BTC</b>
        </div>
        <div>
          <b data-role="normalization">0.01 BTC</b> × 60,000 USDT/BTC →{" "}
          <b data-role="merge">600 USDT</b>
        </div>
        <a href="/finthesis/concepts/conversion/">
          Check reference eligibility →
        </a>
      </div>
    );
  return (
    <div className={view === "steps" ? "figure-steps" : "figure-lanes"}>
      {Object.entries(groups ?? { "": Object.keys(nodes) }).map(
        ([label, ids]) => (
          <div key={label}>
            {label && <strong>{label}</strong>}
            {ids.map((id) => (
              <button
                key={id}
                data-role={nodes[id][0]}
                onClick={() => select(id === focus ? "" : id)}
                aria-pressed={focus === id}
              >
                <Mark role={nodes[id][0]} />
                {nodes[id][1]}
              </button>
            ))}
          </div>
        ),
      )}
    </div>
  );
}
