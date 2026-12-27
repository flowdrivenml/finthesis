import { memo, useState, type PointerEvent } from "react";
import { drawCover, surface, VIEW, type Shape, type Size } from "./draw";
import type { Topic } from "./topic";
import "./covers.css";

function Plot({ shapes }: { shapes: Shape[] }) {
  return (
    <svg viewBox={VIEW} aria-hidden="true" focusable="false">
      {shapes.map((s, i) => (
        <path
          key={i}
          d={s.d}
          fill={s.fill}
          stroke={s.stroke}
          strokeWidth={s.width}
          fillOpacity={s.opacity}
          strokeLinejoin="round"
        />
      ))}
    </svg>
  );
}

/** The title drawn over a cover, when the user asked for it. It repeats real
 * text beside the cover, so screen readers skip it. */
export const CoverTitle = ({ text }: { text: string }) => (
  <span className="cover-title" aria-hidden="true">
    {text}
  </span>
);

/** Decorative for assistive technology. The large form says it is an illustration. */
export const NotebookCover = memo(function NotebookCover({
  topic,
  seed,
  size = "small",
  title,
}: {
  topic: Topic;
  seed: string;
  size?: Size;
  title?: string;
}) {
  const [turn, setTurn] = useState<number>();
  const turns = size === "large" && topic === "depth";
  function track(event: PointerEvent<HTMLSpanElement>) {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const box = event.currentTarget.getBoundingClientRect();
    setTurn(Math.round(((event.clientX - box.left) / box.width) * 50) / 50);
  }
  return (
    <span
      className={"cover " + size}
      data-topic={topic}
      data-style="charts"
      onPointerMove={turns ? track : undefined}
      onPointerLeave={turns ? () => setTurn(undefined) : undefined}
    >
      <Plot
        shapes={
          turns && turn !== undefined
            ? surface(seed, turn)
            : drawCover(topic, seed, size)
        }
      />
      {size === "large" && <span className="cover-label">Illustration</span>}
      {title && <CoverTitle text={title} />}
    </span>
  );
});
