import { Graph, layout, type Point } from "@dagrejs/dagre";
import { MarkerType, type Node, type Edge } from "@xyflow/react";
import type { Diagram } from "./definitions";

export type RoutedEdge = Edge<{ points: Point[]; x: number; y: number }>;
const width = 184,
  height = 64;
export function arrange(diagram: Diagram) {
  const graph = new Graph().setGraph({
    rankdir: "TB",
    nodesep: 30,
    ranksep: 38,
    edgesep: 18,
  });
  for (const id in diagram.nodes) graph.setNode(id, { width, height });
  for (const [from, to, label] of diagram.edges) {
    if (!graph.hasNode(from) || !graph.hasNode(to))
      throw Error("Undefined endpoint in " + diagram.title);
    graph.setEdge(from, to, {
      width: label ? label.length * 7 + 14 : 0,
      height: label ? 26 : 0,
      labelpos: "c",
    });
  }
  layout(graph);
  const nodes: Node[] = Object.entries(diagram.nodes).map(([id, label]) => {
    const { x, y } = graph.node(id);
    const kind = label.endsWith("?")
      ? "decision"
      : !graph.inEdges(id)?.length
        ? "input"
        : !graph.outEdges(id)?.length
          ? "output"
          : "process";
    return {
      id,
      data: { label },
      ariaLabel: label,
      className: kind,
      position: { x: x - width / 2, y: y - height / 2 },
      style: { width, height },
    };
  });
  const edges: RoutedEdge[] = diagram.edges.map(([source, target, label]) => ({
    id: source + "-" + target,
    source,
    target,
    label,
    type: "route",
    data: graph.edge(source, target),
    ariaLabel: [diagram.nodes[source], label, diagram.nodes[target]]
      .filter(Boolean)
      .join(" → "),
    markerEnd: {
      type: MarkerType.ArrowClosed,
      color: "var(--gold)",
      width: 16,
      height: 16,
    },
  }));
  return {
    nodes,
    edges,
    bounds: {
      x: 0,
      y: 0,
      width: graph.graph().width as number,
      height: graph.graph().height as number,
    },
  };
}
