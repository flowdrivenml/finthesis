/** Deterministic illustration shapes in a 600 by 384 box. No axes, no values. */
import type { Topic } from "./topic.ts";

export type Shape = {
  d: string;
  fill: string;
  stroke: string;
  width: number;
  opacity: number;
};
export type Size = "small" | "large";
type Point = [number, number];

export const VIEW = "0 0 600 384";
const LEFT = 16;
const RIGHT = 584;
const TOP = 16;
const BOTTOM = 368;
const GOLD = "#ffce70";
const CYAN = "#5ce1f6";
const GREEN = "#64e3af";
const ORANGE = "#ff8a5c";
const VIOLET = "#c19bff";
const GRID = "#252a31";
const PLOT = "#0b0d10";

export function random(seed: string): () => number {
  let h = 2166136261;
  for (const c of seed) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    h ^= h >>> 16;
    return (h >>> 0) / 4294967296;
  };
}

const n = (v: number) => v.toFixed(1);
const x = (t: number) => LEFT + t * (RIGHT - LEFT);
const y = (t: number) => BOTTOM - t * (BOTTOM - TOP);
const clamp = (v: number, low = 0.05, high = 0.95) =>
  Math.max(low, Math.min(high, v));
const area = (d: string, fill: string, opacity = 1): Shape => ({
  d,
  fill,
  stroke: "none",
  width: 0,
  opacity,
});
const line = (d: string, stroke: string, width: number): Shape => ({
  d,
  fill: "none",
  stroke,
  width,
  opacity: 1,
});
const path = (points: Point[]) =>
  "M" + points.map((p) => n(p[0]) + " " + n(p[1])).join("L");
const band = (upper: Point[], lower: Point[]) =>
  path(upper) + path([...lower].reverse()).replace("M", "L") + "z";
const rect = (left: number, top: number, w: number, h: number) =>
  `M${n(left)} ${n(top)}h${n(w)}v${n(h)}h${n(-w)}z`;
const dot = (cx: number, cy: number, r: number) =>
  `M${n(cx - r)} ${n(cy)}a${n(r)} ${n(r)} 0 1 0 ${n(2 * r)} 0a${n(r)} ${n(r)} 0 1 0 ${n(-2 * r)} 0z`;

const STOPS = [
  [62, 38, 110],
  [58, 88, 168],
  [38, 154, 172],
  [100, 214, 150],
  [255, 206, 112],
];
/** Quantized so neighbouring cells share a color and small covers can merge. */
function heat(t: number): string {
  const v = clamp(Math.round(t * 20) / 20, 0, 0.999) * 4;
  const i = Math.floor(v);
  const f = v - i;
  return (
    "rgb(" +
    STOPS[i]
      .map((c, k) => Math.round(c + (STOPS[i + 1][k] - c) * f))
      .join(",") +
    ")"
  );
}

function walk(r: () => number, count: number, step: number, pull: number) {
  const out: number[] = [];
  let v = 0.5;
  for (let i = 0; i < count; i++) {
    v += (r() - 0.5) * step + (0.5 - v) * pull;
    out.push(clamp(v));
  }
  return out;
}

/** A painter-ordered mesh. `turn` runs from 0 to 1. */
export function surface(
  seed: string,
  turn = 0.78,
  across = 30,
  along = 20,
): Shape[] {
  const phase = random(seed)() * 6;
  const angle = -0.55 + turn * 1.1;
  const cos = Math.cos(angle);
  const sin = Math.sin(angle);
  const height = (a: number, b: number) =>
    0.42 * Math.pow(Math.abs(a), 0.75) +
    0.55 *
      Math.exp(
        -Math.pow((a - 0.52 - 0.13 * Math.sin(b * 3 + phase)) / 0.1, 2),
      ) *
      (0.65 + 0.35 * Math.sin(b * 2.2 + 1)) +
    0.42 *
      Math.exp(
        -Math.pow((a + 0.6 + 0.1 * Math.cos(b * 2.4 + phase)) / 0.13, 2),
      ) +
    0.035 * Math.sin(a * 21 + b * 13);
  const at = (i: number, j: number) => {
    const a = -1 + (2 * i) / across;
    const b = -1 + (2 * j) / along;
    const h = height(a, b);
    const u = a * cos - b * 0.8 * sin;
    const v = a * sin + b * 0.8 * cos;
    return { point: [308 + u * 224, 236 + v * 92 - h * 165] as Point, v, h };
  };
  const quads: { depth: number; shape: Shape }[] = [];
  for (let i = 0; i < across; i++)
    for (let j = 0; j < along; j++) {
      const q = [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)];
      quads.push({
        depth: q[0].v + q[1].v + q[2].v + q[3].v,
        shape: {
          d: path(q.map((c) => c.point)) + "z",
          fill: heat((q[0].h + q[2].h) / 2 / 0.92),
          stroke: PLOT,
          width: 0.7,
          opacity: 1,
        },
      });
    }
  return quads.sort((a, b) => a.depth - b.depth).map((q) => q.shape);
}

const drawings: Record<
  Exclude<Topic, "depth">,
  (r: () => number) => Shape[]
> = {
  tape(r) {
    const prices = walk(r, 150, 0.1, 0.015);
    const average: Point[] = [];
    let sum = 0;
    let weight = 0;
    const marks = prices.map((price, i) => {
      const size = 1.6 + Math.pow(r(), 7) * 17;
      sum += price * size * size;
      weight += size * size;
      average.push([x(i / 149), y(sum / weight)]);
      return area(
        dot(x(i / 149), y(price), size),
        r() > 0.48 ? GREEN : ORANGE,
        0.72,
      );
    });
    return [
      line(path(prices.map((p, i) => [x(i / 149), y(p)])), "#8b93a0", 1.2),
      ...marks,
      line(path(average), GOLD, 3),
    ];
  },
  spread(r) {
    const out: Shape[] = [];
    const w = (RIGHT - LEFT) / 24;
    const h = (BOTTOM - TOP) / 14;
    for (let i = 0; i < 24; i++)
      for (let j = 0; j < 14; j++) {
        const value =
          0.42 +
          0.36 * Math.cos(((i - 3) / 24) * 6.28) +
          (j % 7 > 4 ? 0.17 : 0) +
          (r() - 0.5) * 0.26;
        out.push(
          area(rect(LEFT + i * w, TOP + j * h, w - 1.5, h - 1.5), heat(value)),
        );
      }
    return out;
  },
  basis(r) {
    const series = walk(r, 130, 0.17, 0.07);
    const upper: Point[] = [];
    const lower: Point[] = [];
    const middle: Point[] = [];
    series.forEach((_, i) => {
      const window = series.slice(Math.max(0, i - 24), i + 1);
      const mean = window.reduce((a, b) => a + b, 0) / window.length;
      const spread =
        0.05 +
        2 *
          Math.sqrt(
            window.reduce((a, b) => a + (b - mean) ** 2, 0) / window.length,
          );
      middle.push([x(i / 129), y(mean)]);
      upper.push([x(i / 129), y(Math.min(1, mean + spread))]);
      lower.push([x(i / 129), y(Math.max(0, mean - spread))]);
    });
    return [
      area(band(upper, lower), VIOLET, 0.26),
      line(path(upper), VIOLET, 1.4),
      line(path(lower), VIOLET, 1.4),
      line(path(middle), GOLD, 1.8),
      line(path(series.map((v, i) => [x(i / 129), y(v)])), "#fff4df", 2.2),
    ];
  },
  gaps(r) {
    const out: Shape[] = [];
    const h = (BOTTOM - TOP) / 9;
    for (let k = 0; k < 9; k++) {
      let left = LEFT;
      while (left < RIGHT - 1) {
        const w = Math.min(RIGHT - left, 60 + r() * 260);
        out.push(area(rect(left, TOP + k * h + 5, w, h - 10), CYAN, 0.8));
        left += w;
        if (left < RIGHT - 30 && r() > 0.35) {
          const gap = 5 + r() * 20;
          out.push(area(rect(left, TOP + k * h + 5, gap, h - 10), ORANGE));
          left += gap;
        }
      }
    }
    return out;
  },
  impact(r) {
    const curve: Point[] = [];
    const upper: Point[] = [];
    const lower: Point[] = [];
    for (let i = 0; i <= 50; i++) {
      const t = i / 50;
      const v = 0.8 * Math.sqrt(t);
      curve.push([x(t), y(v)]);
      upper.push([x(t), y(Math.min(1, v * 1.2 + 0.02))]);
      lower.push([x(t), y(v * 0.8)]);
    }
    const out = [area(band(upper, lower), GREEN, 0.2)];
    for (let i = 0; i < 150; i++) {
      const t = Math.pow(r(), 1.6);
      const v = 0.8 * Math.sqrt(t) + (r() + r() - 1) * 0.24;
      if (v > 0 && v < 1) out.push(area(dot(x(t), y(v), 3.1), GREEN, 0.75));
    }
    out.push(line(path(curve), GOLD, 3.4));
    return out;
  },
  funding(r) {
    const out: Shape[] = [];
    const total: Point[] = [];
    const phase = r() * 6;
    let sum = 0;
    for (let i = 0; i < 60; i++) {
      const v = Math.sin(i * 0.17 + phase) * 0.27 + (r() - 0.45) * 0.24;
      sum += v;
      total.push([x((i + 0.5) / 60), y(clamp(0.5 + sum * 0.075, 0.03, 0.97))]);
      out.push(
        area(
          rect(
            x(i / 60) + 1,
            v > 0 ? y(0.5 + v) : y(0.5),
            (RIGHT - LEFT) / 60 - 2,
            Math.abs(v) * (BOTTOM - TOP),
          ),
          v > 0 ? GREEN : ORANGE,
          0.9,
        ),
      );
    }
    out.push(line(path(total), GOLD, 3));
    return out;
  },
};

function grid(): Shape[] {
  return [0, 1, 2, 3, 4].flatMap((i) => [
    line(`M${n(x(i / 4))} ${TOP}V${BOTTOM}`, GRID, 1),
    line(`M${LEFT} ${n(y(i / 4))}H${RIGHT}`, GRID, 1),
  ]);
}

/** One path per style keeps a grid of small covers cheap to paint. */
function combine(shapes: Shape[]): Shape[] {
  const found = new Map<string, Shape>();
  for (const shape of shapes) {
    const key = [shape.fill, shape.stroke, shape.width, shape.opacity].join();
    const seen = found.get(key);
    if (seen) seen.d += shape.d;
    else found.set(key, { ...shape });
  }
  return [...found.values()];
}

const cache = new Map<string, Shape[]>();
const LIMIT = 600;

export function drawCover(topic: Topic, seed: string, size: Size): Shape[] {
  const key = topic + "|" + size + "|" + seed;
  const known = cache.get(key);
  if (known) return known;
  let shapes: Shape[];
  if (topic === "depth")
    // Painter order matters for a mesh, so small ones use fewer cells instead.
    shapes = size === "small" ? surface(seed, 0.78, 15, 11) : surface(seed);
  else {
    shapes = [...grid(), ...drawings[topic](random(seed))];
    if (size === "small") shapes = combine(shapes);
  }
  if (cache.size >= LIMIT) cache.delete(cache.keys().next().value!);
  cache.set(key, shapes);
  return shapes;
}
