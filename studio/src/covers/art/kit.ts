/** Shapes and helpers for the drawings, in a 600 by 384 box.
 *
 * A shape names a colour slot, never a colour. CSS gives each slot its colour,
 * so a cover follows the light or dark theme without being drawn again. */

export type Slot = 0 | 1 | 2 | 3 | 4 | 5 | 6;

export const BG: Slot = 0;
export const ONE: Slot = 1;
export const TWO: Slot = 2;
export const PAPER: Slot = 3;
export const SOFT: Slot = 4;
/** Rising candles and buy orders. */
export const UP: Slot = 5;
/** Falling candles and sell orders. */
export const DOWN: Slot = 6;

export type Shape = {
  d: string;
  fill: Slot | null;
  stroke: Slot | null;
  width: number;
  opacity: number;
};
export type Random = () => number;
export type Drawing = (r: Random) => Shape[];
export type Point = [number, number];

export const W = 600;
export const H = 384;
export const TAU = Math.PI * 2;

export const n = (v: number) => v.toFixed(1);
export const fill = (d: string, slot: Slot, opacity = 1): Shape => ({
  d: d || "M0 0",
  fill: slot,
  stroke: null,
  width: 0,
  opacity,
});
export const line = (d: string, slot: Slot, width: number): Shape => ({
  d: d || "M0 0",
  fill: null,
  stroke: slot,
  width,
  opacity: 1,
});
/** Filled and outlined in one colour, which rounds the corners. */
export const solid = (d: string, slot: Slot, width: number): Shape => ({
  d,
  fill: slot,
  stroke: slot,
  width,
  opacity: 1,
});
export const circle = (x: number, y: number, r: number) =>
  `M${n(x - r)} ${n(y)}a${n(r)} ${n(r)} 0 1 0 ${n(2 * r)} 0a${n(r)} ${n(r)} 0 1 0 ${n(-2 * r)} 0z`;
export const rect = (x: number, y: number, w: number, h: number) =>
  `M${n(x)} ${n(y)}h${n(w)}v${n(h)}h${n(-w)}z`;
export const poly = (points: Point[]) =>
  "M" + points.map((q) => n(q[0]) + " " + n(q[1])).join("L");
/** A ring segment from angle `a` to `b`. */
export const seg = (
  cx: number,
  cy: number,
  outer: number,
  inner: number,
  a: number,
  b: number,
) => {
  const p = (radius: number, t: number) =>
    n(cx + radius * Math.cos(t)) + " " + n(cy + radius * Math.sin(t));
  const big = b - a > Math.PI ? 1 : 0;
  return `M${p(outer, a)}A${n(outer)} ${n(outer)} 0 ${big} 1 ${p(outer, b)}L${p(inner, b)}A${n(inner)} ${n(inner)} 0 ${big} 0 ${p(inner, a)}z`;
};
export const pill = (x: number, y: number, w: number, h: number) =>
  `M${n(x + h / 2)} ${n(y)}h${n(w - h)}a${n(h / 2)} ${n(h / 2)} 0 0 1 0 ${n(h)}h${n(h - w)}a${n(h / 2)} ${n(h / 2)} 0 0 1 0 ${n(-h)}z`;
export const hex = (x: number, y: number, s: number) =>
  poly(
    [0, 1, 2, 3, 4, 5].map((k): Point => [
      x + s * Math.cos((Math.PI / 3) * k + Math.PI / 6),
      y + s * Math.sin((Math.PI / 3) * k + Math.PI / 6),
    ]),
  ) + "z";
export const rot = (
  points: Point[],
  x: number,
  y: number,
  a: number,
): Point[] =>
  points.map(([u, v]) => [
    x + u * Math.cos(a) - v * Math.sin(a),
    y + u * Math.sin(a) + v * Math.cos(a),
  ]);
export const box = (x: number, y: number, w: number, h: number, a = 0) =>
  poly(
    rot(
      [
        [-w / 2, -h / 2],
        [w / 2, -h / 2],
        [w / 2, h / 2],
        [-w / 2, h / 2],
      ],
      x,
      y,
      a,
    ),
  ) + "z";
export const gear = (
  x: number,
  y: number,
  radius: number,
  teeth: number,
  a: number,
) => {
  const points: Point[] = [];
  for (let i = 0; i < teeth * 4; i++) {
    const t = a + (i / (teeth * 4)) * TAU;
    const q = i % 4 < 2 ? radius : radius * 0.8;
    points.push([x + q * Math.cos(t), y + q * Math.sin(t)]);
  }
  return poly(points) + "z";
};
export const star = (x: number, y: number, radius: number, a = -Math.PI / 2) =>
  poly(
    Array.from({ length: 10 }, (_, i): Point => {
      const t = a + (i * Math.PI) / 5;
      const q = i % 2 ? radius * 0.45 : radius;
      return [x + q * Math.cos(t), y + q * Math.sin(t)];
    }),
  ) + "z";
