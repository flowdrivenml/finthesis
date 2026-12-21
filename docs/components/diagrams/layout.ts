import { Graph, layout, type Point } from "@dagrejs/dagre";
import { MarkerType, type Node, type Edge } from "@xyflow/react";
import { connections, type Diagram } from "./definitions";

export type RoutedEdge = Edge<{ points: Point[]; x: number; y: number }>;
const width = 204,
  height = 76;
export function arrange(diagram: Diagram) {
  const graph = new Graph().setGraph({
    rankdir: diagram.direction ?? "TB",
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
  const nodes: Node[] = Object.entries(diagram.nodes).map(
    ([id, [role, label]]) => {
      const { x, y } = graph.node(id);
      return {
        id,
        data: { label, role },
        ariaLabel: label,
        className: role,
        position: { x: x - width / 2, y: y - height / 2 },
        style: { width, height },
      };
    },
  );
  const edges: RoutedEdge[] = diagram.edges.map(
    ([source, target, label, kind = "processing"]) => ({
      id: source + "-" + target,
      source,
      target,
      label,
      type: "route",
      className: kind,
      data: graph.edge(source, target),
      ariaLabel: [
        diagram.nodes[source][1],
        label ?? kind,
        diagram.nodes[target][1],
      ]
        .filter(Boolean)
        .join(" → "),
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: `var(--${connections[kind]})`,
        width: 16,
        height: 16,
      },
    }),
  );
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
