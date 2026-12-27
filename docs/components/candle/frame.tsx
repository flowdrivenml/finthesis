import type { CSSProperties, ReactNode } from "react";
import { colors } from "./pictures";

export type Item = { name: string; text?: string };

/** One idea each, seven items at most. */
export function limit(items: unknown[]) {
  if (items.length > 7)
    throw Error("A diagram holds seven items at most. Make two diagrams.");
}

/** The title states the point; the hidden list reads the steps aloud. */
export function Frame({
  title,
  steps,
  children,
}: {
  title: string;
  steps: string[];
  children: ReactNode;
}) {
  return (
    <figure className="candle not-prose">
      <figcaption>{title}</figcaption>
      <ol className="sr-only">
        {steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <div className="candle-area" tabIndex={0} role="group" aria-label={title}>
        {children}
      </div>
    </figure>
  );
}

export const describe = (items: Item[]) =>
  items.map((item) =>
    item.text ? `${item.name}: ${item.text}` : `${item.name}.`,
  );

/** A drawing that scales, with labels that stay real text at a readable size. */
export function Canvas({
  w = 1200,
  h,
  top = 90,
  drawing,
  children,
}: {
  w?: number;
  h: number;
  /** Space above the drawing that the design left for its title. */
  top?: number;
  drawing: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div
      className="candle-canvas"
      style={{ aspectRatio: `${w} / ${h - top}` }}
    >
      <svg aria-hidden="true" viewBox={`0 ${top} ${w} ${h - top}`}>
        {drawing}
      </svg>
      {children}
    </div>
  );
}

export function Label({
  x,
  y,
  width,
  h,
  top = 90,
  w = 1200,
  name,
  text,
  align = "center",
  className,
  style,
}: {
  x: number;
  y: number;
  width: number;
  h: number;
  top?: number;
  w?: number;
  name: ReactNode;
  text?: ReactNode;
  align?: "left" | "center" | "right";
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <div
      className={"candle-label" + (className ? " " + className : "")}
      aria-hidden="true"
      style={{
        left: `${(x / w) * 100}%`,
        top: `${((y - top) / (h - top)) * 100}%`,
        width: `${(width / w) * 100}%`,
        textAlign: align,
        ...style,
      }}
    >
      <b>{name}</b>
      {text && <span>{text}</span>}
    </div>
  );
}

/** A glowing line with a slow moving light and a dot where it arrives. */
export function Link({
  d,
  end,
  color = colors.up,
}: {
  d: string;
  end: [number, number];
  color?: string;
}) {
  return (
    <g fill="none" strokeLinecap="round">
      <path
        d={d}
        stroke={color}
        strokeWidth="7"
        strokeOpacity=".5"
        style={{ filter: "blur(5px)" }}
      />
      <path d={d} stroke={color} strokeWidth="2.6" />
      <path
        className="candle-run"
        d={d}
        stroke="#fff"
        strokeWidth="2.6"
        strokeDasharray="3 45"
      />
      <circle cx={end[0]} cy={end[1]} r="5" fill={color} />
    </g>
  );
}
