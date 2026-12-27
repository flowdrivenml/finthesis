import {
  BG,
  ONE,
  TWO,
  PAPER,
  SOFT,
  UP,
  DOWN,
  TAU,
  n,
  fill,
  line,
  circle,
  rect,
  poly,
  seg,
  pill,
  hex,
  type Drawing,
  type Point,
  type Shape,
} from "./kit.ts";

export const profiles = {
  bells(r) {
    const m = 285 + r() * 40,
      bell = (s: number, h: number) => {
        const p: Point[] = [];
        for (let x = -10; x <= 610; x += 8)
          p.push([x, 400 - h * Math.exp(-((x - m) ** 2) / (2 * s * s))]);
        return poly([...p, [610, 400], [-10, 400]]) + "z";
      };
    return [
      fill(bell(205, 352), SOFT),
      fill(bell(148, 300), ONE),
      fill(bell(98, 238), TWO),
      fill(bell(56, 166), PAPER),
      fill(bell(26, 86), BG),
    ];
  },
  network(r) {
    const L = [3, 4, 4, 2],
      X = [82, 228, 374, 520],
      at = L.map((k, i) =>
        Array.from({ length: k }, (_, j) => [
          X[i],
          192 + (j - (k - 1) / 2) * 88,
        ]),
      ),
      out: Shape[] = [];
    let d = "",
      hot = "";
    at.slice(0, -1).forEach((col, i) =>
      col.forEach((a) =>
        at[i + 1].forEach((b) => {
          const s =
            "M" + n(a[0]) + " " + n(a[1]) + "L" + n(b[0]) + " " + n(b[1]);
          if (r() > 0.76) hot += s;
          else d += s;
        }),
      ),
    );
    out.push(line(d, SOFT, 4), line(hot || "M0 0", ONE, 9));
    at.forEach((col, i) =>
      out.push(
        fill(
          col.map((a) => circle(a[0], a[1], 31)).join(""),
          [PAPER, ONE, TWO, PAPER][i],
        ),
        fill(col.map((a) => circle(a[0], a[1], 12)).join(""), BG),
      ),
    );
    return out;
  },
  slabs() {
    const out: Shape[] = [],
      w = 196,
      h = 92,
      t = 28;
    for (let i = 0; i < 4; i++) {
      const y = 276 - i * 58,
        x = 300,
        ink = [SOFT, TWO, ONE, PAPER][i];
      out.push(
        fill(
          poly([
            [x - w, y],
            [x, y + h],
            [x, y + h + t],
            [x - w, y + t],
          ]) + "z",
          ink,
        ),
        fill(
          poly([
            [x + w, y],
            [x, y + h],
            [x, y + h + t],
            [x + w, y + t],
          ]) + "z",
          ink,
        ),
        fill(
          poly([
            [x - w, y],
            [x, y + h],
            [x, y + h + t],
            [x - w, y + t],
          ]) + "z",
          BG,
          0.28,
        ),
        fill(
          poly([
            [x + w, y],
            [x, y + h],
            [x, y + h + t],
            [x + w, y + t],
          ]) + "z",
          BG,
          0.5,
        ),
        fill(
          poly([
            [x, y - h],
            [x + w, y],
            [x, y + h],
            [x - w, y],
          ]) + "z",
          ink,
        ),
      );
    }
    return out;
  },
  speed(r) {
    const D = ["", "", "", ""];
    let heads = "";
    for (let j = 0; j < 8; j++) {
      const y = 14 + j * 46,
        end = 190 + r() * 370,
        k = Math.floor(r() * 3),
        len = 170 + r() * 260;
      D[k] += pill(end - len, y, len, 34);
      if (r() > 0.3)
        D[(k + 1) % 3] += pill(end - len - 140 - r() * 60, y, 110, 34);
      heads += circle(end - 17, y + 17, 10);
      D[3] += pill(end + 14, y + 13, 26 + r() * 60, 8);
    }
    return [
      fill(D[0], ONE),
      fill(D[1], TWO),
      fill(D[2], SOFT),
      fill(D[3], PAPER),
      fill(heads, PAPER),
    ];
  },
  slices(r) {
    const out: Shape[] = [fill(rect(34, 46, 210, 292), TWO)];
    let x = 262;
    const cols = [
      [98, 3],
      [68, 4],
      [48, 6],
      [36, 8],
    ];
    cols.forEach(([w, k], i) => {
      const g = 10 - i,
        h = (292 - g * (k - 1)) / k;
      let a = "",
        b = "";
      for (let j = 0; j < k; j++) {
        const s = rect(x, 46 + j * (h + g), w, h);
        if (r() > 0.7) b += s;
        else a += s;
      }
      out.push(fill(a, [ONE, SOFT, ONE, SOFT][i]), fill(b || "M0 0", PAPER));
      x += w + 18;
    });
    out.push(fill(circle(139, 192, 62), ONE), fill(circle(139, 192, 30), TWO));
    return out;
  },
  streams(r) {
    const out: Shape[] = [],
      ty = 192,
      tx = 452;
    for (let i = 0; i < 7; i++) {
      const y = 10 + i * 61,
        q = ty + (i - 3) * 19;
      out.push(
        line(
          `M-30 ${n(y)}C${n(170 + r() * 40)} ${n(y)} ${n(240 + r() * 30)} ${n(q)} ${tx} ${n(q)}`,
          [ONE, SOFT, TWO, PAPER, ONE, SOFT, TWO][i],
          19,
        ),
      );
    }
    out.push(
      fill(circle(tx + 10, ty, 104), PAPER),
      fill(circle(tx + 10, ty, 74), TWO),
      fill(circle(tx + 10, ty, 42), ONE),
    );
    return out;
  },
  drums(r) {
    // Each shape is kept with its height, to paint from the bottom up.
    const stack: [number, Shape[]][] = [],
      can = (x: number, w: number, k: number, off: number) => {
        for (let i = k - 1; i >= 0; i--) {
          const h = 58,
            y = 344 - (i + 1) * h,
            ry = w * 0.17,
            ink = [ONE, TWO, SOFT, PAPER][(k - 1 - i + off) % 4];
          stack.push([
            i,
            [
              fill(
                `M${n(x)} ${n(y)}v${h}a${n(w / 2)} ${n(ry)} 0 0 0 ${n(w)} 0v${-h}z`,
                ink,
              ),
              fill(
                `M${n(x)} ${n(y)}a${n(w / 2)} ${n(ry)} 0 1 0 ${n(w)} 0a${n(w / 2)} ${n(ry)} 0 1 0 ${n(-w)} 0z`,
                ink,
              ),
              i === k - 1
                ? fill(
                    `M${n(x + w * 0.16)} ${n(y)}a${n(w * 0.34)} ${n(ry * 0.6)} 0 1 0 ${n(w * 0.68)} 0a${n(w * 0.34)} ${n(ry * 0.6)} 0 1 0 ${n(-w * 0.68)} 0z`,
                    BG,
                  )
                : line(
                    `M${n(x)} ${n(y)}a${n(w / 2)} ${n(ry)} 0 0 0 ${n(w)} 0`,
                    BG,
                    5,
                  ),
            ],
          ]);
        }
      };
    can(34, 158, 3, 0);
    can(221, 158, 5, 1);
    can(408, 158, 2 + Math.floor(r() * 3), 2);
    return stack.sort((a, b) => a[0] - b[0]).flatMap(([, shapes]) => shapes);
  },
  honeycomb(r) {
    const D = ["", "", "", ""],
      I = ["", ""];
    const s = 58,
      w = s * Math.sqrt(3);
    for (let j = -1; j < 6; j++)
      for (let i = -1; i < 7; i++) {
        const x = i * w + (j % 2 ? w / 2 : 0) + 22,
          y = j * s * 1.5 + 18,
          k = r();
        if (k < 0.16) continue;
        D[Math.floor((k - 0.16) / 0.2101)] += hex(x, y, s - 5);
        if (k > 0.7) I[0] += hex(x, y, s * 0.5);
      }
    return [
      fill(D[0], ONE),
      fill(D[1], SOFT),
      fill(D[2], TWO),
      fill(D[3], PAPER),
      fill(I[0], BG),
    ];
  },
  candles(r) {
    const S = ["", ""],
      B = ["", ""];
    let y = 318;
    for (let i = 0; i < 9; i++) {
      const x = 24 + i * 62.5,
        down = i === 2 || i === 5 || (i === 7 && r() > 0.5),
        h = down ? 40 + r() * 26 : 62 + r() * 42,
        a = down ? y : y - h,
        k = down ? 1 : 0;
      S[k] += rect(x + 20, a - 20 - r() * 22, 9, h + 44 + r() * 20);
      B[k] += rect(x, a, 49, h);
      y = down ? y + h * 0.7 : y - h * 0.62;
      y = Math.max(136, y);
    }
    return [
      fill(circle(118, 104, 60), PAPER),
      fill(S[0], SOFT),
      fill(S[1], SOFT),
      fill(B[0], UP),
      fill(B[1], DOWN),
    ];
  },
  rewind(r) {
    const x = 300,
      y = 192,
      out: Shape[] = [];
    [
      [176, 138],
      [130, 94],
      [86, 52],
    ].forEach(([R, q], i) => {
      const a = r() * TAU,
        L = TAU * (0.62 + r() * 0.2);
      out.push(fill(seg(x, y, R, q, a, a + L), [ONE, TWO, SOFT][i]));
      const m = (R + q) / 2,
        s = (R - q) * 0.98,
        t = a - 0.02;
      out.push(
        fill(
          poly([
            [x + (m - s) * Math.cos(t), y + (m - s) * Math.sin(t)],
            [x + (m + s) * Math.cos(t), y + (m + s) * Math.sin(t)],
            [
              x + m * Math.cos(t - (s / m) * 1.15),
              y + m * Math.sin(t - (s / m) * 1.15),
            ],
          ]) + "z",
          [ONE, TWO, SOFT][i],
        ),
      );
    });
    out.push(fill(circle(x, y, 30), PAPER));
    let d = "";
    for (let i = 0; i < 6; i++)
      d += rect(18 + i * 16, 0, 7, 384) + rect(502 + i * 16, 0, 7, 384);
    out.unshift(fill(d, PAPER, 0.75));
    return out;
  },
  peaks() {
    const out: Shape[] = [fill(circle(452, 104, 58), TWO)],
      P = [
        [10, 150],
        [120, 205],
        [250, 262],
        [392, 330],
      ];
    P.forEach(([x, h], i) => {
      const w = 150 + i * 22,
        x0 = x - 40,
        ink = [SOFT, ONE, SOFT, ONE][i];
      out.push(
        fill(
          poly([
            [x0, 390],
            [x0 + w / 2 + 20, 390 - h],
            [x0 + w + 40, 390],
          ]) + "z",
          ink,
        ),
        fill(
          poly([
            [x0 + w / 2 + 20, 390 - h],
            [x0 + w + 40, 390],
            [x0 + w / 2 + 20, 390],
          ]) + "z",
          PAPER,
          0.5,
        ),
      );
    });
    return out;
  },
  umbrella(r) {
    const x = 300,
      y = 222,
      R = 178,
      out: Shape[] = [];
    let d = "";
    for (let i = 0; i < 60; i++) {
      const px = 16 + (i % 12) * 51 + (Math.floor(i / 12) % 2) * 24 + r() * 8,
        py = 12 + Math.floor(i / 12) * 76 + r() * 14;
      if (
        Math.abs(px - x) < R + 16 &&
        py > y - Math.sqrt(Math.max(0, R * R - (px - x) ** 2)) - 52
      )
        continue;
      d += pill(px, py, 9, 9).replace(
        /^.*$/,
        `M${n(px)} ${n(py)}l-7 26a8.500 8.500 0 1 0 14 0z`,
      );
    }
    out.push(fill(d, PAPER));
    (
      [
        [1, ONE],
        [0.64, TWO],
        [0.26, ONE],
      ] as const
    ).forEach(([m, k]) =>
      out.push(
        fill(
          `M${n(x - R * m)} ${y}A${n(R * m)} ${R} 0 0 1 ${n(x + R * m)} ${y}z`,
          k,
        ),
      ),
    );
    let s = "";
    const e = [-1, -0.64, -0.26, 0.26, 0.64, 1];
    for (let i = 0; i < 5; i++) {
      const w = (e[i + 1] - e[i]) * R;
      s += `M${n(x + e[i] * R)} ${y + 1}a${n(w / 2)} 20 0 0 1 ${n(w)} 0z`;
    }
    out.push(
      fill(s, BG),
      line(`M${x} ${y - 16}V326a27 27 0 0 0 54 0`, PAPER, 13),
      line(`M${x} ${y - R - 20}v16`, PAPER, 13),
    );
    return out;
  },
  pie(r) {
    const out: Shape[] = [],
      cuts = [0.34, 0.24, 0.17, 0.14, 0.11],
      inks = [ONE, TWO, SOFT, PAPER, TWO];
    let a = -1.9 + r();
    cuts.forEach((k, i) => {
      const b = a + k * TAU,
        m = (a + b) / 2,
        o = i === 0 ? 22 : 5;
      out.push(
        fill(
          seg(
            300 + o * Math.cos(m),
            192 + o * Math.sin(m),
            152 - i * 7,
            54,
            a,
            b,
          ),
          inks[i],
        ),
      );
      a = b;
    });
    return out;
  },
  bridge() {
    const out: Shape[] = [fill(circle(300, 150, 66), PAPER)],
      y = 268,
      T = [158, 442];
    let h = "";
    for (let x = 6; x < 600; x += 24) {
      const top =
        x < T[0]
          ? 92 + 170 * Math.pow((T[0] - x) / 190, 1.5)
          : x > T[1]
            ? 92 + 170 * Math.pow((x - T[1]) / 190, 1.5)
            : 92 + 150 * (1 - Math.pow(Math.abs(x - 300) / 142, 2));
      if (top < y) h += `M${x} ${n(top)}V${y}`;
    }
    out.push(
      line(h, SOFT, 5),
      line(`M-30 268Q90 210 158 90Q300 394 442 90Q510 210 630 268`, TWO, 11),
    );
    T.forEach((x) =>
      out.push(
        fill(rect(x - 17, 62, 34, 330), ONE),
        fill(rect(x - 27, 52, 54, 18), ONE),
      ),
    );
    out.push(fill(rect(0, y - 6, 600, 22), TWO));
    let w = "";
    for (let j = 0; j < 3; j++) {
      w = `M-20 ${320 + j * 30}`;
      for (let i = 0; i < 8; i++) w += "q20 -22 40 0t40 0";
      out.push(line(w, j % 2 ? PAPER : SOFT, 11));
    }
    return out;
  },
  chip(r) {
    const out: Shape[] = [];
    let d = "",
      e = "";
    for (let i = 0; i < 6; i++) {
      const k = 92 + i * 40,
        p = 190 + i * 44,
        j = (r() - 0.5) * 44,
        len = 40 + r() * 60;
      const s = `M190 ${k}H${n(130 - len * 0.2)}l-26 ${n(j)}H-20`,
        t = `M410 ${k}H${n(470 + len * 0.2)}l26 ${n(j)}H620`;
      if (i % 3 === 1) {
        e += s + t;
      } else d += s + t;
      const u = `M${p} 82V-20M${p} 302V404`;
      if (i % 2) d += u;
      else e += u;
    }
    out.push(
      line(d, SOFT, 11),
      line(e, TWO, 11),
      fill(rect(176, 68, 248, 248), ONE),
      fill(rect(206, 98, 188, 188), PAPER),
    );
    const D = ["", "", ""];
    for (let j = 0; j < 4; j++)
      for (let i = 0; i < 4; i++)
        D[Math.floor(r() * 3)] += rect(219 + i * 42, 111 + j * 42, 36, 36);
    out.push(fill(D[0], ONE), fill(D[1], TWO), fill(D[2], SOFT));
    return out;
  },
  windows(r) {
    const out: Shape[] = [
      fill(rect(18, 18, 340, 222), ONE),
      fill(rect(376, 18, 206, 102), TWO),
      fill(rect(376, 138, 206, 102), PAPER),
      fill(rect(18, 258, 160, 108), PAPER),
      fill(rect(196, 258, 162, 108), SOFT),
      fill(rect(376, 258, 206, 108), ONE),
    ];
    const p: Point[] = [];
    let v = 170;
    for (let i = 0; i < 9; i++) {
      p.push([46 + i * 35.5, v]);
      v = Math.max(56, Math.min(206, v + (r() - 0.62) * 74));
    }
    out.push(line(poly(p), PAPER, 13), fill(circle(p[8][0], p[8][1], 15), TWO));
    let b = "";
    for (let i = 0; i < 6; i++) {
      const h = 24 + r() * 54;
      b += rect(394 + i * 29, 222 - h, 19, h);
    }
    out.push(
      fill(b, TWO),
      fill(circle(98, 312, 38), TWO),
      fill(seg(98, 312, 38, 1, -1.57, 0.4 + r()), ONE),
      fill(circle(479, 69, 34), PAPER),
      fill(circle(479, 69, 17), TWO),
    );
    let l = "";
    for (let i = 0; i < 3; i++) l += pill(216, 280 + i * 24, 60 + r() * 60, 13);
    out.push(fill(l, PAPER));
    let g = "";
    for (let j = 0; j < 3; j++)
      for (let i = 0; i < 6; i++)
        if (r() > 0.3) g += circle(401 + i * 31, 284 + j * 28, 9);
    out.push(fill(g, PAPER));
    return out;
  },
} satisfies Record<string, Drawing>;
