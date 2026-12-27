import {
  BG,
  ONE,
  TWO,
  PAPER,
  SOFT,
  n,
  fill,
  line,
  circle,
  rect,
  poly,
  type Shape,
  type Random,
  type Point,
} from "./kit.ts";

export function landscape(r: Random): Shape[] {
  const out: Shape[] = [
      fill(circle(150 + r() * 300, 105 + r() * 50, 46 + r() * 30), ONE),
    ],
    inks = [SOFT, TWO, PAPER, SOFT, BG],
    ops = [0.55, 1, 1, 1, 1];
  for (let l = 0; l < 5; l++) {
    let v = 0,
      s = 0;
    const p: Point[] = [[-5, 400]],
      base = 170 + l * 46,
      amp = 30 - l * 3;
    for (let x = -5; x <= 612; x += 12) {
      s = s * 0.55 + (r() - 0.5) * amp;
      v = v * 0.93 + s;
      p.push([x, base + v * 1.5]);
    }
    p.push([612, 400]);
    if (!l) out.push(fill(poly(p) + "z", BG));
    out.push(fill(poly(p) + "z", inks[l], ops[l]));
  }
  return out;
}

export function tiles(r: Random): Shape[] {
  const D = ["", "", "", ""],
    back = ["", "", "", ""],
    s = 76.8;
  for (let j = 0; j < 5; j++)
    for (let i = 0; i < 8; i++) {
      const x = i * s - 7,
        y = j * s,
        k = Math.floor(r() * 6),
        a = Math.floor(r() * 4),
        b = (a + 1 + Math.floor(r() * 3)) % 4;
      if (r() > 0.45) back[b] += rect(x, y, s + 0.5, s + 0.5);
      const corners = [
          [x, y, 1, 1],
          [x + s, y, -1, 1],
          [x + s, y + s, -1, -1],
          [x, y + s, 1, -1],
        ][Math.floor(r() * 4)],
        [u, v, dx, dy] = corners,
        q = (m: number) =>
          `M${n(u)} ${n(v)}h${n(dx * s * m)}a${n(s * m)} ${n(s * m)} 0 0 ${dx * dy > 0 ? 1 : 0} ${n(-dx * s * m)} ${n(dy * s * m)}z`;
      if (k < 3) {
        D[a] += q(1);
      } else if (k === 3) D[a] += circle(x + s / 2, y + s / 2, s / 2);
      else if (k === 4) D[a] += `M${n(x)} ${n(y)}h${n(s)}l${n(-s)} ${n(s)}z`;
      else D[a] += rect(x, y, s / 2, s);
    }
  const ink = [ONE, TWO, PAPER, SOFT];
  return [
    ...back.map((d, i) => fill(d || "M0 0", ink[i])),
    ...D.map((d, i) => fill(d || "M0 0", ink[i])),
  ];
}

/** A small cover takes half the lines and points; it looks the same. */
export function rings(r: Random, fine = true): Shape[] {
  const x = 170 + r() * 260,
    y = 110 + r() * 160,
    h = [2, 3, 5].map((k) => [
      k,
      (r() * 0.2 + 0.05) / Math.sqrt(k / 2),
      r() * 6,
    ]),
    loop = (R: number) => {
      const p: Point[] = [];
      const points = fine ? 90 : 45;
      for (let i = 0; i < points; i++) {
        const t = (i / points) * Math.PI * 2,
          m = h.reduce(
            (a, [k, q, f]) => a + q * Math.sin(k * t + f + R * 0.006),
            1,
          );
        p.push([x + R * m * Math.cos(t) * 1.15, y + R * m * Math.sin(t)]);
      }
      return poly(p) + "z";
    },
    out: Shape[] = [];
  out.push(
    fill(loop(262), SOFT, 0.55),
    fill(loop(158), TWO),
    fill(loop(74), ONE),
  );
  let d = "";
  const step = fine ? 1 : 2;
  for (let i = 0; i < 38; i += step) d += loop(12 + i * 13.5);
  out.push(line(d, PAPER, 1.7));
  return out;
}
