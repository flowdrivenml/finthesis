"use client";
import { useMemo, useState, useId, useRef, useEffect } from "react";
import {
  ReactFlow,
  BaseEdge,
  Controls,
  Background,
  type EdgeProps,
  type ReactFlowInstance,
  type Node,
} from "@xyflow/react";
import { Mark } from "./mark";
import { Overview } from "./views";
import type { Diagram } from "./definitions";
import { arrange, type RoutedEdge } from "./layout";

function Route({ id, data, label, markerEnd }: EdgeProps<RoutedEdge>) {
  if (!data) return null;
  const path = data.points
    .map(({ x, y }, i) => (i ? "L" : "M") + x + " " + y)
    .join(" ");
  return (
    <BaseEdge
      id={id}
      path={path}
      label={label}
      labelX={data.x}
      labelY={data.y}
      markerEnd={markerEnd}
    />
  );
}
const edgeTypes = { route: Route };
const fit = { padding: 24, maxZoom: 1.12 };

// Include the start in both paths so cycles stop at the first repeated node.
function trace({ edges }: Diagram, start: string, reverse: boolean) {
  const seen = new Set<string>();
  if (start) seen.add(start);
  for (const id of seen) {
    for (const [a, b] of edges)
      if ((reverse ? b : a) === id) seen.add(reverse ? a : b);
  }
  return seen;
}

export function Graph({ diagram }: { diagram: Diagram }) {
  const { nodes, edges, bounds } = useMemo(() => arrange(diagram), [diagram]);
  const [expanded, setExpanded] = useState(false);
  const [api, setApi] = useState<ReactFlowInstance<Node, RoutedEdge>>();
  const [focus, setFocus] = useState("");
  const id = useId().replace(/\W/g, "");
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!expanded || !api || !box.current) return;
    const observer = new ResizeObserver(() => {
      const node = nodes.find((n) => n.id === focus);
      if (!node) {
        void api.fitBounds(bounds, fit);
        return;
      }
      void api.setCenter(
        node.position.x + Number(node.style?.width) / 2,
        node.position.y + Number(node.style?.height) / 2,
        { zoom: 1.15 },
      );
    });
    observer.observe(box.current);
    return () => observer.disconnect();
  }, [api, bounds, focus, nodes, expanded]);
  function reset() {
    setFocus("");
    void api?.fitBounds(bounds, fit);
  }
  // Preserve measured nodes across React Flow initialization and viewport changes.
  const { activeNodes, activeEdges } = useMemo(() => {
    const upstream = trace(diagram, focus, true);
    const downstream = trace(diagram, focus, false);
    return {
      activeNodes: nodes.map((node) => {
        const [role, label] = diagram.nodes[node.id];
        const state = !focus
          ? ""
          : focus === node.id
            ? "chosen"
            : upstream.has(node.id)
              ? "upstream"
              : downstream.has(node.id)
                ? "downstream"
                : "unrelated";
        return {
          ...node,
          className: role + " " + state,
          data: {
            label: (
              <span data-role={role}>
                <Mark role={role} />
                {label}
              </span>
            ),
          },
        };
      }),
      activeEdges: edges.map((edge) =>
        !focus ||
        (upstream.has(edge.source) && upstream.has(edge.target)) ||
        (downstream.has(edge.source) && downstream.has(edge.target))
          ? edge
          : { ...edge, className: edge.className + " unrelated" },
      ),
    };
  }, [diagram, nodes, edges, focus]);
  const selected = focus ? diagram.nodes[focus] : undefined;
  const neighbours = edges.filter(
    (e) => e.source === focus || e.target === focus,
  );
  return (
    <figure className="graph not-prose" ref={box} aria-label={diagram.title}>
      <figcaption>
        <strong>{diagram.title}</strong>
        <button
          aria-expanded={expanded}
          onClick={() => {
            setExpanded(!expanded);
            setFocus("");
            setApi(undefined);
          }}
        >
          {expanded ? "Overview" : "Explore graph"}
        </button>
        {expanded && (
          <>
            <button onClick={reset}>Reset</button>
            <button
              onClick={() =>
                document.fullscreenElement
                  ? document.exitFullscreen()
                  : box.current?.requestFullscreen?.()
              }
            >
              Full screen
            </button>
          </>
        )}
      </figcaption>
      <p className="takeaway">{diagram.caption}</p>
      {!expanded && (
        <Overview diagram={diagram} focus={focus} select={setFocus} />
      )}
      {expanded && (
        <>
          <label>
            Focus
            <select
              disabled={!api}
              value={focus}
              onChange={(event) => setFocus(event.target.value)}
            >
              <option value="">All nodes</option>
              {diagram.groups
                ? Object.entries(diagram.groups).map(([label, ids]) => (
                    <optgroup key={label} label={label}>
                      {ids.map((id) => (
                        <option key={id} value={id}>
                          {diagram.nodes[id][1]}
                        </option>
                      ))}
                    </optgroup>
                  ))
                : nodes.map((node) => (
                    <option key={node.id} value={node.id}>
                      {node.ariaLabel}
                    </option>
                  ))}
            </select>
          </label>
          <div
            className="canvas"
            style={{ height: Math.min(bounds.height * 1.2 + 60, 780) }}
          >
            <ReactFlow
              id={id}
              nodes={activeNodes}
              edges={activeEdges}
              edgeTypes={edgeTypes}
              onInit={setApi}
              fitView
              minZoom={0.1}
              maxZoom={2.5}
              onNodeClick={(_, node) => setFocus(node.id)}
              nodesDraggable={false}
              nodesFocusable={false}
              edgesFocusable={false}
              nodesConnectable={false}
              elementsSelectable={false}
              deleteKeyCode={null}
              zoomOnScroll={false}
              preventScrolling={false}
            >
              <Background id={id} gap={20} size={1} color="var(--line)" />
              <Controls showInteractive={false} onFitView={reset} />
            </ReactFlow>
          </div>
        </>
      )}
      {selected && (
        <div className="node-info" aria-live="polite">
          <strong>{selected[1]}</strong>
          {neighbours.map((edge) => (
            <p key={edge.id}>
              {edge.target === focus ? "Incoming" : "Outgoing"} ·{" "}
              {edge.ariaLabel}
            </p>
          ))}
        </div>
      )}
      <details>
        <summary>Read connections</summary>
        <ul>
          {edges.map((edge) => (
            <li key={edge.id}>{edge.ariaLabel}</li>
          ))}
        </ul>
      </details>
    </figure>
  );
}
