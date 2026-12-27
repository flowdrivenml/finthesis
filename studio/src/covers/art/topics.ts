import {
  BG,
  ONE,
  TWO,
  PAPER,
  SOFT,
  TAU,
  n,
  fill,
  line,
  solid,
  circle,
  rect,
  poly,
  seg,
  pill,
  rot,
  box,
  gear,
  star,
  type Drawing,
  type Point,
  type Shape,
  type Slot,
} from "./kit.ts";

export const topics = {
  bolt(r) {
    let a = "",
      b = "";
    for (let i = 0; i < 9; i++) {
      const s = pill(-40 + r() * 330, 16 + i * 41, 120 + r() * 210, 20);
      if (i % 2) a += s;
      else b += s;
    }
    const p: Point[] = [
      [352, -20],
      [178, 214],
      [288, 214],
      [222, 404],
      [446, 150],
      [328, 150],
      [428, -20],
    ];
    return [
      fill(a, SOFT),
      fill(b, PAPER),
      fill(poly(p.map(([x, y]): Point => [x + 22, y + 8])) + "z", ONE),
      fill(poly(p) + "z", TWO),
    ];
  },
  dice(r) {
    const out: Shape[] = [],
      die = (
        x: number,
        y: number,
        s: number,
        a: number,
        ink: Slot,
        dot: Slot,
        k: number,
      ) => {
        out.push(solid(box(x, y, s, s, a), ink, 26));
        const g = s * 0.31,
          faces: Record<number, Point[]> = {
            1: [[0, 0]],
            2: [
              [-g, -g],
              [g, g],
            ],
            3: [
              [-g, -g],
              [0, 0],
              [g, g],
            ],
            4: [
              [-g, -g],
              [g, g],
              [-g, g],
              [g, -g],
            ],
            5: [
              [-g, -g],
              [g, g],
              [-g, g],
              [g, -g],
              [0, 0],
            ],
            6: [
              [-g, -g],
              [g, g],
              [-g, g],
              [g, -g],
              [-g, 0],
              [g, 0],
            ],
          };
        out.push(
          fill(
            rot(faces[k], x, y, a)
              .map(([u, v]) => circle(u, v, s * 0.105))
              .join(""),
            dot,
          ),
        );
      };
    const k = () => 1 + Math.floor(r() * 6);
    die(138, 226, 128, -0.28 + r() * 0.2, ONE, PAPER, k());
    die(322, 122, 108, 0.35 + r() * 0.3, PAPER, TWO, k());
    die(462, 252, 138, -0.1 - r() * 0.2, TWO, PAPER, k());
    return out;
  },
  scales(r) {
    const t = (r() - 0.5) * 0.34 + 0.12,
      L = 196,
      y = 108,
      a = [300 - L * Math.cos(t), y - L * Math.sin(t)],
      b = [300 + L * Math.cos(t), y + L * Math.sin(t)],
      pan = (p: number[], ink: Slot) => [
        line(
          `M${n(p[0])} ${n(p[1])}L${n(p[0] - 72)} ${n(p[1] + 122)}M${n(p[0])} ${n(p[1])}L${n(p[0] + 72)} ${n(p[1] + 122)}`,
          SOFT,
          6,
        ),
        fill(`M${n(p[0] - 90)} ${n(p[1] + 120)}h180a90 62 0 0 1 -180 0z`, ink),
      ];
    return [
      fill(rect(288, 84, 24, 262), SOFT),
      fill(`M206 362a94 44 0 0 1 188 0z`, SOFT),
      ...pan(a, ONE),
      ...pan(b, TWO),
      fill(
        [
          [-34, 98],
          [12, 92],
          [-10, 64],
        ]
          .map(([u, v]) => circle(a[0] + u, a[1] + v, 22))
          .join(""),
        PAPER,
      ),
      fill(circle(b[0], b[1] + 84, 36), PAPER),
      line(`M${n(a[0])} ${n(a[1])}L${n(b[0])} ${n(b[1])}`, PAPER, 17),
      fill(circle(300, y, 25), TWO),
    ];
  },
  clock(r) {
    const out: Shape[] = [
      fill(circle(300, 192, 172), ONE),
      fill(circle(300, 192, 142), PAPER),
    ];
    let d = "";
    for (let i = 0; i < 12; i++) {
      const t = (i * TAU) / 12;
      d += box(
        300 + 119 * Math.cos(t),
        192 + 119 * Math.sin(t),
        i % 3 ? 18 : 32,
        i % 3 ? 8 : 13,
        t,
      );
    }
    const a = r() * TAU,
      b = a + 1.4 + r() * 2.4;
    out.push(
      fill(seg(300, 192, 92, 0.1, a, b), SOFT, 0.55),
      fill(d, ONE),
      line(
        `M300 192L${n(300 + 74 * Math.cos(a))} ${n(192 + 74 * Math.sin(a))}`,
        ONE,
        17,
      ),
      line(
        `M300 192L${n(300 + 110 * Math.cos(b))} ${n(192 + 110 * Math.sin(b))}`,
        TWO,
        11,
      ),
      fill(circle(300, 192, 16), TWO),
    );
    let w = "";
    for (let i = 0; i < 4; i++)
      w +=
        rect(20 + i * 24, 150 - i * 26, 13, 84 + i * 52) +
        rect(567 - i * 24, 150 - i * 26, 13, 84 + i * 52);
    out.unshift(fill(w, SOFT));
    return out;
  },
  wave(r) {
    const D = ["", "", ""];
    const a = r() * 6,
      f = 0.34 + r() * 0.16;
    for (let i = 0; i < 25; i++) {
      const e =
          0.25 + 0.75 * Math.pow(Math.sin(((i + 0.5) / 25) * Math.PI), 1.5),
        h =
          16 +
          330 *
            e *
            Math.abs(
              Math.sin(i * f + a) * 0.62 + Math.sin(i * f * 2.3 + a) * 0.38,
            );
      D[h > 190 ? 1 : h > 90 ? 0 : 2] += pill(
        9 + i * 23.4,
        192 - Math.max(16, h) / 2,
        15.0,
        15,
      ).replace(
        /^.*$/,
        `M${n(9 + i * 23.4)} ${n(192 - h / 2)}a7.500 7.500 0 0 1 15 0v${n(h)}a7.500 7.500 0 0 1 -15 0z`,
      );
    }
    return [fill(D[0], ONE), fill(D[1], TWO), fill(D[2], SOFT)];
  },
  gears(r) {
    const a = r();
    return [
      fill(gear(214, 214, 158, 12, a), ONE),
      fill(circle(214, 214, 88), BG),
      fill(circle(214, 214, 58), PAPER),
      fill(circle(214, 214, 22), ONE),
      fill(gear(436, 126, 104, 9, a + 0.2), TWO),
      fill(circle(436, 126, 52), BG),
      fill(circle(436, 126, 26), PAPER),
      fill(gear(468, 312, 72, 7, a), SOFT),
      fill(circle(468, 312, 30), BG),
    ];
  },
  lens(r) {
    const gx = 7 + Math.floor(r() * 2),
      gy = 2 + Math.floor(r() * 2),
      x = 24 + gx * 50,
      y = 28 + gy * 54;
    let d = "";
    for (let j = 0; j < 7; j++)
      for (let i = 0; i < 12; i++)
        if (Math.hypot(24 + i * 50 - x, 28 + j * 54 - y) > 100)
          d += circle(24 + i * 50, 28 + j * 54, 11);
    return [
      fill(d, SOFT),
      line(`M${n(x - 84)} ${n(y + 84)}L${n(x - 178)} ${n(y + 178)}`, ONE, 40),
      fill(circle(x, y, 122), ONE),
      fill(circle(x, y, 96), PAPER),
      fill(
        [
          [-46, 0],
          [46, 0],
          [0, -46],
          [0, 46],
        ]
          .map(([u, v]) => circle(x + u, y + v, 14))
          .join(""),
        SOFT,
      ),
      fill(circle(x, y, 27), TWO),
    ];
  },
  book(r) {
    const out: Shape[] = [],
      page = (dir: number, k: number) =>
        `M300 ${n(116 - k * 4)}C${n(300 + dir * 70)} ${n(66 - k * 6)} ${n(300 + dir * 168)} ${n(70 - k * 2)} ${n(300 + dir * (236 + k * 11))} ${n(104 + k * 7)}V${n(306 + k * 11)}C${n(300 + dir * 168)} ${n(272 + k * 11)} ${n(300 + dir * 70)} ${n(270 + k * 11)} 300 ${n(322 + k * 11)}z`;
    (
      [
        [2, ONE],
        [1, SOFT],
        [0, PAPER],
      ] as const
    ).forEach(([k, ink]) =>
      out.push(fill(page(-1, k), ink), fill(page(1, k), k === 2 ? TWO : ink)),
    );
    let d = "";
    for (let i = 0; i < 5; i++) {
      const w = 90 + r() * 62;
      d += `M${n(260 - w)} ${n(134 + i * 32)}Q${n(260 - w / 2)} ${n(118 + i * 32)} 262 ${n(142 + i * 32)}`;
    }
    out.push(line(d, SOFT, 9));
    const p: Point[] = [];
    for (let i = 0; i < 6; i++) p.push([338 + i * 34, 232 - i * 13 - r() * 34]);
    out.push(
      line(poly(p), TWO, 11),
      fill(circle(p[5][0], p[5][1], 13), ONE),
      line("M300 116V322", SOFT, 5),
    );
    return out;
  },
  robot(r) {
    const e = 14 + r() * 12;
    return [
      fill(rect(0, 322, 600, 62), SOFT),
      line("M300 96V44", SOFT, 12),
      fill(circle(300, 38, 21), TWO),
      fill(
        pill(106, 158, 60, 84).replace(/^.*$/, rect(112, 156, 56, 86)) +
          rect(432, 156, 56, 86),
        TWO,
      ),
      fill(
        `M150 126a34 34 0 0 1 34 -34h232a34 34 0 0 1 34 34v144a34 34 0 0 1 -34 34h-232a34 34 0 0 1 -34 -34z`,
        ONE,
      ),
      fill(rect(184, 132, 232, 92), PAPER),
      fill(circle(242, 178, 31) + circle(358, 178, 31), ONE),
      fill(circle(242 + e - 18, 178, 14) + circle(358 + e - 18, 178, 14), TWO),
      fill(
        Array.from({ length: 6 }, (_, i) => {
          const h = 10 + r() * 30;
          return rect(214 + i * 30, 286 - h, 19, h);
        }).join(""),
        PAPER,
      ),
      fill(rect(236, 304, 128, 90), ONE),
    ];
  },
  lock(r) {
    const out: Shape[] = [];
    let d = "";
    for (let j = 0; j < 8; j++)
      for (let i = 0; i < 13; i++)
        if (r() > 0.42)
          d +=
            (i + j) % 2
              ? circle(24 + i * 46, 24 + j * 48, 9)
              : rect(15 + i * 46, 15 + j * 48, 18, 18);
    out.push(
      fill(d, SOFT),
      line("M224 190V128a76 76 0 0 1 152 0v62", BG, 66),
      line("M224 190V128a76 76 0 0 1 152 0v62", PAPER, 34),
      fill(
        "M168 196a22 22 0 0 1 22 -22h220a22 22 0 0 1 22 22v138a22 22 0 0 1 -22 22h-220a22 22 0 0 1 -22 -22z",
        ONE,
      ),
      fill(
        circle(300, 246, 31) +
          poly([
            [286, 250],
            [314, 250],
            [324, 316],
            [276, 316],
          ]) +
          "z",
        TWO,
      ),
    );
    return out;
  },
  lighthouse(r) {
    const x = 214 + r() * 50,
      out: Shape[] = [
        fill(
          poly([
            [x, 98],
            [640, -30],
            [640, 190],
          ]) + "z",
          PAPER,
          0.85,
        ),
        fill(
          poly([
            [x, 98],
            [-40, 30],
            [-40, 150],
          ]) + "z",
          PAPER,
          0.45,
        ),
      ];
    const w = (t: number) => 30 + t * 34;
    for (let i = 0; i < 5; i++) {
      const t0 = i / 5,
        t1 = (i + 1) / 5,
        y0 = 132 + i * 44,
        s =
          poly([
            [x - w(t0), y0],
            [x + w(t0), y0],
            [x + w(t1), y0 + 44.5],
            [x - w(t1), y0 + 44.5],
          ]) + "z";
      out.push(fill(s, i % 2 ? PAPER : TWO));
    }
    out.push(
      fill(rect(x - 26, 76, 52, 48), ONE),
      fill(circle(x, 100, 15), PAPER),
      fill(rect(x - 42, 120, 84, 14), ONE),
      fill(
        poly([
          [x - 34, 78],
          [x, 40],
          [x + 34, 78],
        ]) + "z",
        TWO,
      ),
    );
    for (let j = 0; j < 3; j++) {
      let q = `M-20 ${322 + j * 26}`;
      for (let i = 0; i < 8; i++) q += "q20 -20 40 0t40 0";
      out.push(fill(q + "V400H-20z", [SOFT, ONE, SOFT][j]));
    }
    return out;
  },
  target(r) {
    const x = 262,
      y = 200,
      out: Shape[] = [158, 124, 90, 56, 24].map((R, i) =>
        fill(circle(x, y, R), [ONE, PAPER, ONE, PAPER, TWO][i]),
      ),
      t = -0.72 + r() * 0.24,
      X = (k: number, s = 0): Point => [
        x + k * Math.cos(t) - s * Math.sin(t),
        y + k * Math.sin(t) + s * Math.cos(t),
      ],
      a = X(0),
      b = X(286);
    out.push(line(`M${n(a[0])} ${n(a[1])}L${n(b[0])} ${n(b[1])}`, SOFT, 13));
    [214, 244, 274].forEach((k) =>
      out.push(
        fill(
          poly([
            X(k),
            X(k + 34, 34),
            X(k + 62, 34),
            X(k + 28),
            X(k + 62, -34),
            X(k + 34, -34),
          ]) + "z",
          TWO,
        ),
      ),
    );
    return out;
  },
  planes(r) {
    const out: Shape[] = [],
      one = (
        x: number,
        y: number,
        s: number,
        a: number,
        i1: Slot,
        i2: Slot,
      ) => {
        const p = (q: Point[]) =>
          poly(
            rot(
              q.map(([u, v]): Point => [u * s, v * s]),
              x,
              y,
              a,
            ),
          ) + "z";
        out.push(
          fill(
            p([
              [1, 0],
              [-1, -0.62],
              [-0.58, 0],
            ]),
            i1,
          ),
          fill(
            p([
              [1, 0],
              [-1, 0.62],
              [-0.58, 0],
            ]),
            i2,
          ),
          fill(
            p([
              [1, 0],
              [-0.58, 0],
              [-0.62, 0.36],
              [-0.3, 0.22],
            ]),
            SOFT,
          ),
        );
      };
    let d = "";
    [
      [-20, 330, 172, 246],
      [120, 420, 330, 290],
      [250, 40, 424, 104],
    ].forEach(([a, b, x, y]) => {
      d += `M${a} ${b}Q${(a + x) / 2 + 30} ${b} ${x} ${y}`;
    });
    out.push(line(d, SOFT, 6));
    one(196, 212, 104, -0.42 + r() * 0.1, ONE, PAPER);
    one(404, 262, 122, -0.28 + r() * 0.1, TWO, PAPER);
    one(478, 98, 78, 0.1 - r() * 0.2, ONE, PAPER);
    return out;
  },
  globe(r) {
    const x = 300,
      y = 192,
      R = 164,
      out: Shape[] = [fill(circle(x, y, R), ONE)];
    let d = "";
    [0.38, 0.76].forEach((k) => {
      d += `M${x} ${y - R}A${n(R * k)} ${R} 0 0 0 ${x} ${y + R}A${n(R * k)} ${R} 0 0 0 ${x} ${y - R}`;
    });
    d += `M${x - R} ${y}H${x + R}M${x} ${y - R}V${y + R}`;
    [0.5].forEach((k) => {
      const w = R * Math.sqrt(1 - k * k);
      d += `M${n(x - w)} ${y - R * k}H${n(x + w)}M${n(x - w)} ${y + R * k}H${n(x + w)}`;
    });
    out.push(line(d, SOFT, 5));
    const P = Array.from({ length: 7 }, (_, i) => {
      const t = (i / 7) * TAU + r() * 0.6,
        q = R * (0.36 + r() * 0.5);
      return [x + q * Math.cos(t), y + q * Math.sin(t)];
    });
    let l = "";
    P.forEach((p, i) => {
      const q = P[(i + 2) % 7];
      l += `M${n(p[0])} ${n(p[1])}L${n(q[0])} ${n(q[1])}`;
    });
    out.push(
      line(l, PAPER, 7),
      fill(P.map((p) => circle(p[0], p[1], 17)).join(""), TWO),
      line(`M88 262A230 74 -14 1 0 512 122`, TWO, 11),
    );
    return out;
  },
  rocket(r) {
    const out: Shape[] = [fill(circle(462, 92, 54), PAPER)];
    let s = "";
    for (let i = 0; i < 16; i++)
      s += circle(18 + r() * 564, 14 + r() * 356, 3 + r() * 4);
    out.push(fill(s, SOFT));
    const T = (q: Point[]) => poly(rot(q, 286, 200, 0.62));
    const C = (p: Point) => rot([p], 286, 200, 0.62)[0].map(n).join(" ");
    out.push(
      fill(
        T([
          [-34, 92],
          [0, 236 + r() * 40],
          [34, 92],
        ]) + "z",
        TWO,
      ),
      fill(
        T([
          [-17, 92],
          [0, 172],
          [17, 92],
        ]) + "z",
        PAPER,
      ),
      fill(
        T([
          [-46, 18],
          [-104, 118],
          [-40, 92],
        ]) +
          "z" +
          T([
            [46, 18],
            [104, 118],
            [40, 92],
          ]) +
          "z",
        TWO,
      ),
      fill(
        `M${C([0, -178])}C${C([62, -112])} ${C([66, 10])} ${C([42, 98])}L${C([-42, 98])}C${C([-66, 10])} ${C([-62, -112])} ${C([0, -178])}z`,
        ONE,
      ),
      fill(circle(...rot([[0, -44]], 286, 200, 0.62)[0], 30), PAPER),
      fill(circle(...rot([[0, -44]], 286, 200, 0.62)[0], 17), SOFT),
    );
    return out;
  },
  stars(r) {
    const out: Shape[] = [],
      D = ["", "", ""];
    for (let j = 0; j < 3; j++)
      for (let i = 0; i < 5; i++) {
        if ((i > 0 && i < 4 && j === 1) || i === 2) continue;
        D[Math.floor(r() * 3)] += star(
          60 + i * 120,
          64 + j * 128,
          36,
          -Math.PI / 2 + (r() - 0.5) * 0.5,
        );
      }
    out.push(
      fill(D[0], SOFT),
      fill(D[1], ONE),
      fill(D[2], PAPER),
      solid(star(300, 206, 158), BG, 30),
      solid(star(300, 206, 142), TWO, 14),
      solid(star(300, 206, 66), PAPER, 8),
    );
    return out;
  },
} satisfies Record<string, Drawing>;
