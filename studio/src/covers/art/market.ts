import {
  BG,
  ONE,
  TWO,
  PAPER,
  SOFT,
  UP,
  DOWN,
  W,
  H,
  n,
  fill,
  line,
  circle,
  rect,
  poly,
  type Drawing,
  type Point,
  type Shape,
} from "./kit.ts";

export const market = {
  depth(r) {
    const mid = 250 + r() * 100,
      out: Shape[] = [fill(circle(mid, 128 + r() * 30, 74), PAPER)];
    // Buy orders on the left are green, sell orders on the right are red.
    (
      [
        [-1, UP],
        [1, DOWN],
      ] as const
    ).forEach(([dir, ink]) => {
      const k = 8,
        gap = 14,
        w = (dir < 0 ? mid - gap : W - mid - gap) / k,
        hs: number[] = [];
      let h = 34;
      for (let i = 0; i < k; i++) {
        h += 14 + r() * 40;
        hs.push(Math.min(h, 350));
      }
      // Two darker bands lie over the side's colour, one above the other.
      [1, 0.68, 0.38].forEach((m, level) => {
        let d = "";
        hs.forEach((v, i) => {
          const x = dir < 0 ? mid - gap - (i + 1) * w : mid + gap + i * w;
          d += rect(x, H - v * m, w + 0.6, v * m);
        });
        out.push(level ? fill(d, BG, 0.3) : fill(d, ink));
      });
    });
    return out;
  },
  tape(r) {
    const a = r() * 6,
      D = ["", "", ""],
      inks = [UP, DOWN, PAPER];
    for (let j = 0; j < 7; j++)
      for (let i = 0; i < 11; i++) {
        const wave = Math.sin(i * 0.62 + a) * Math.cos(j * 0.7 + a * 0.6);
        const size =
          5 + 25 * Math.pow((wave + 1) / 2, 1.3) * (0.75 + r() * 0.35);
        D[wave > 0.35 ? 0 : wave > -0.25 ? 2 : 1] += circle(
          30 + i * 54,
          28 + j * 54.7,
          size,
        );
      }
    return D.map((d, i) => fill(d, inks[i]));
  },
  spread(r) {
    const top: Point[] = [],
      bot: Point[] = [],
      a = r() * 6;
    for (let i = 0; i <= 40; i++) {
      const x = i * 15,
        m = 192 + 34 * Math.sin(i * 0.15 + a),
        g = 16 + 62 * Math.pow(Math.sin(i * 0.105 + a * 0.4), 2);
      top.push([x, m - g]);
      bot.push([x, m + g]);
    }
    const up = (k: number) =>
        poly([[0, 0], ...top.map((p): Point => [p[0], p[1] * k]), [W, 0]]) +
        "z",
      dn = (k: number) =>
        poly([
          [0, H],
          ...bot.map((p): Point => [p[0], H - (H - p[1]) * k]),
          [W, H],
        ]) + "z";
    return [
      fill(up(1), ONE),
      fill(up(0.66), SOFT),
      fill(up(0.33), PAPER),
      fill(dn(1), TWO),
      fill(dn(0.66), SOFT),
      fill(dn(0.33), PAPER),
    ];
  },
  funding(r) {
    const out: Shape[] = [];
    let x = 0,
      up = r() > 0.5;
    while (x < W) {
      let s = 46 + r() * 58;
      if (W - x - 2 * s < 92) s = (W - x) / 2;
      const T = Math.min(1.62, 176 / s);
      [1, 0.74, 0.48, 0.22].forEach((m, i) =>
        out.push(
          fill(
            `M${n(x + s - s * m)} 192a${n(s * m)} ${n(s * m * T)} 0 0 ${up ? 1 : 0} ${n(2 * s * m)} 0z`,
            i % 2 ? (i === 1 ? PAPER : BG) : up ? ONE : TWO,
          ),
        ),
      );
      x += 2 * s;
      up = !up;
    }
    out.push(fill(rect(0, 189, W, 6), PAPER));
    return out;
  },
  basis(r) {
    const a = r() * 6,
      f = 0.0165 + r() * 0.004,
      wave = (p: number, x0: number, x1: number) => {
        const q: Point[] = [];
        for (let x = x0; x <= x1; x += 6)
          q.push([x, 192 + 88 * Math.sin(x * f + a + p)]);
        return poly(q);
      };
    const out: Shape[] = [
      line(wave(0, -20, 620), ONE, 62),
      line(wave(Math.PI, -20, 620), TWO, 62),
    ];
    for (let k = -4; k < 6; k++) {
      const x = (k * 2 * Math.PI - a) / f;
      if (x > -60 && x < 660) out.push(line(wave(0, x - 66, x + 66), ONE, 62));
    }
    out.push(
      line(wave(0, -20, 620), PAPER, 5),
      line(wave(Math.PI, -20, 620), BG, 5),
    );
    return out;
  },
  impact(r) {
    const x = 120 + r() * 100,
      y = 292 - r() * 60,
      out: Shape[] = [];
    for (let i = 9; i > 0; i--)
      out.push(
        fill(
          circle(x, y, 24 + Math.pow(i, 1.35) * 27),
          [ONE, BG, TWO, BG, SOFT][i % 5],
        ),
      );
    out.push(fill(circle(x, y, 26), PAPER));
    return out;
  },
  gaps(r) {
    const D = ["", "", "", ""];
    for (let j = 0; j < 8; j++) {
      let x = -r() * 60;
      while (x < W) {
        const w = 44 + r() * 120,
          k = r();
        if (k > 0.17)
          D[k > 0.62 ? 0 : k > 0.4 ? 1 : k > 0.27 ? 2 : 3] += rect(
            x,
            j * 48 + 3,
            w - 6,
            42,
          );
        x += w;
      }
    }
    return [
      fill(D[0], ONE),
      fill(D[1], SOFT),
      fill(D[2], TWO),
      fill(D[3], PAPER),
    ];
  },
  options(r) {
    const m = 300 + (r() - 0.5) * 90,
      out: Shape[] = [];
    for (let i = 0; i < 8; i++) {
      const b = 40 + i * 44,
        k = 0.0048 - i * 0.00022,
        p: Point[] = [];
      for (let x = -10; x <= 610; x += 10)
        p.push([
          x,
          b +
            230 -
            Math.min(
              900,
              k * (x - m) * (x - m) * (1 + 0.12 * Math.sign(x - m)),
            ),
        ]);
      out.push(
        fill(
          poly([...p, [610, 400], [-10, 400]]) + "z",
          [ONE, PAPER, TWO, SOFT, BG][i % 5],
        ),
      );
    }
    return out;
  },
} satisfies Record<string, Drawing>;
