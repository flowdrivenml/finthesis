import { useLayoutEffect, useRef, useState } from "react";
import { operations, stages, type Edge } from "./model";

interface Wire extends Edge {
  path: string;
  end: string;
  x: number;
  y: number;
}

const order = ["inputs", ...stages, "research"];

// Use real port sizes so text zoom, wrapping and stream counts can change
// the layout without invalidating the connections.
function measure(svg: SVGSVGElement, edges: Edge[]): Wire[] {
  const box = svg.getBoundingClientRect();
  const ports = (name: string) =>
    Array.from(
      svg.parentElement!.querySelectorAll(`[data-port="${name}"]`),
      (element) => element.getBoundingClientRect(),
    );
  const first = ports("normalized")[0];
  const mobile = ports("merged")[0].top >= first.bottom;
  const gap = first.left - ports("inputs")[0].right;

  return edges.flatMap(({ from, to }) => {
    const target = ports(to)[0];
    const skip = order.indexOf(to) - order.indexOf(from) > 1;
    // Leave the upper lane free for a research branch from an earlier output.
    const lane = to === "merged" ? box.height - 16 : 16;
    return ports(from).map((origin) => {
      if (mobile && !skip && from !== "inputs") {
        const x = origin.left + origin.width / 2 - box.left;
        const y = origin.bottom - box.top;
        const ty = target.top - box.top;
        return {
          from,
          to,
          x,
          y,
          path: `M${x} ${y} V${ty}`,
          end: `M${x} ${ty}l-4 -7h8Z`,
        };
      }
      const x = (mobile ? origin.left : origin.right) - box.left;
      const y = origin.top + origin.height / 2 - box.top;
      const tx = target.left - box.left;
      const ty = target.top + target.height / 2 - box.top;
      const end = `M${tx} ${ty}l-7 -4v8Z`;
      const bend = gap * 0.48;
      let path = `M${x} ${y} `;
      if (mobile) {
        const rail = from === "inputs" && to === "research" ? 5 : 14;
        path += `Q${rail} ${y} ${rail} ${y + 12} V${ty - 12} Q${rail} ${ty} ${tx} ${ty}`;
      } else if (skip) {
        path += `C${x + bend} ${y} ${x + bend} ${lane} ${x + gap} ${lane} H${tx - gap} C${tx - bend} ${lane} ${tx - bend} ${ty} ${tx} ${ty}`;
      } else {
        path += `C${x + bend} ${y} ${tx - bend} ${ty} ${tx} ${ty}`;
      }
      return { from, to, x, y, path, end };
    });
  });
}

export function Wires({ edges }: { edges: Edge[] }) {
  const ref = useRef<SVGSVGElement>(null);
  const [wires, set] = useState<Wire[]>([]);
  useLayoutEffect(() => {
    const svg = ref.current!;
    const draw = () => set(measure(svg, edges));
    const observer = new ResizeObserver(draw);
    svg
      .parentElement!.querySelectorAll("[data-port]")
      .forEach((node) => observer.observe(node));
    observer.observe(svg);
    draw();
    return () => observer.disconnect();
  }, [edges]);
  return (
    <>
      <svg ref={ref} className="we-wires" aria-hidden="true">
        {wires.map(({ x, y, path, end, from, to }, i) => (
          <g key={i} data-from={from} data-stage={to}>
            <path
              d={path}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
            />
            <circle cx={x} cy={y} r={3} fill="currentColor" />
            <path d={end} fill="currentColor" />
          </g>
        ))}
      </svg>
      <ul aria-label="Connections" className="sr-only">
        {edges.map(({ from, to }) => (
          <li key={to}>
            {from === "inputs" ? "Starting data" : operations[from]} →{" "}
            {operations[to]}
          </li>
        ))}
      </ul>
    </>
  );
}
