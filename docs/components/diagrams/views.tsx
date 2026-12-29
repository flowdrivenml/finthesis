import type { Diagram } from "./definitions";

import { Mark } from "./mark";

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
