import {
  ReactFlow,
  Controls,
  Background,
  MarkerType,
  Position,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useState } from "react";
import type { Detail } from "./model";
export default function Lineage({ detail }: { detail: Detail }) {
  const [active, select] = useState("");
  const source = detail.lineage.filter((item) =>
    ["Input engine dataset", "Source task"].includes(item.label),
  );
  const target = detail.lineage.find((i) => i.label === "Engine publication");
  const nodes = source.map((item, index) => ({
    id: String(index),
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    position: { x: 0, y: index * 86 },
    data: { label: item.label + " " + item.value },
  }));
  if (target)
    nodes.push({
      id: "target",
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: { x: 320, y: Math.max(0, source.length - 1) * 43 },
      data: { label: target.label + " " + target.value },
    });
  const edges = source.map((_, index) => ({
    id: String(index),
    source: String(index),
    target: "target",
    markerEnd: { type: MarkerType.ArrowClosed },
    style: { stroke: "var(--cyan)" },
  }));
  return (
    <div className="stack">
      {target && source.length > 0 && (
        <div className="lineage">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            onNodeClick={(_, node) => select(node.id)}
          >
            <Controls showInteractive={false} />
            <Background />
          </ReactFlow>
        </div>
      )}
      {active && (
        <strong>{nodes.find((n) => n.id === active)?.data.label}</strong>
      )}
      <dl className="facts">
        {detail.lineage.map(({ label, value }, index) => (
          <div key={index}>
            <dt>{label}</dt>
            <dd className="mono">{value}</dd>
          </div>
        ))}
      </dl>
      {!detail.lineage.length && <p>No lineage evidence was recorded.</p>}
    </div>
  );
}
