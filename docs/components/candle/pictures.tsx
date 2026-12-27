// Small real views, drawn once and shared by Real pieces and Layers.
import type { ReactNode } from "react";

export const colors = {
  bg: "#0a0f11",
  text: "#eff5f2",
  muted: "#9fb0ac",
  up: "#21e28f",
  down: "#ff4757",
  downText: "#ff6674",
  time: "#5cc8ff",
  word: "#c3a1ff",
  choice: "#ffb547",
};

export type PictureName =
  | "file"
  | "market"
  | "columns"
  | "check"
  | "candles"
  | "notebook"
  | "packages"
  | "runs"
  | "new-fields";

// A repeatable sequence, so the server and every build draw the same picture.
export function random(seed: number) {
  let state = seed * 9301 + 49297;
  return () => (state = (state * 9301 + 49297) % 233280) / 233280;
}

const n1 = (value: number) => Math.round(value * 10) / 10;

export function Book({
  w,
  h,
  seed = 9,
  count = 13,
  glow = true,
  candles = true,
}: {
  w: number;
  h: number;
  seed?: number;
  count?: number;
  glow?: boolean;
  candles?: boolean;
}) {
  const next = random(seed);
  let price = 0;
  const bars = Array.from({ length: count }, () => {
    const open = price;
    price += (next() - 0.38) * 1.8;
    return {
      open,
      close: price,
      high: Math.max(open, price) + next() * 0.6,
      low: Math.min(open, price) - next() * 0.6,
    };
  });
  const low = Math.min(...bars.map((b) => b.low));
  const high = Math.max(...bars.map((b) => b.high));
  const y = (value: number) =>
    n1(h * 0.8 - ((value - low) / (high - low || 1)) * h * 0.58);
  const step = w / count;
  return (
    <g>
      {glow && (
        <g style={{ filter: `blur(${n1(w / 46)}px)` }}>
          {Array.from({ length: 30 }, (_, i) => {
            const column = Math.floor(next() * count);
            const above = i % 2 === 1;
            const away = (0.12 + next() * 0.48) * h;
            return (
              <ellipse
                key={i}
                cx={n1((column + 0.5) * step)}
                cy={n1(y(bars[column].close) + (above ? -away : away))}
                rx={n1((0.12 + next() * 0.16) * w)}
                ry={n1((0.015 + next() * 0.035) * h)}
                fill={above ? colors.down : colors.up}
                fillOpacity={n1(0.3 + next() * 0.4)}
              />
            );
          })}
        </g>
      )}
      {candles &&
        bars.map((bar, i) => {
          const color = bar.close >= bar.open ? colors.up : colors.down;
          const x = n1((i + 0.5) * step);
          return (
            <g key={i}>
              <path
                d={`M${x} ${y(bar.high)}V${y(bar.low)}`}
                stroke={color}
                strokeWidth={Math.max(1.4, step / 8)}
              />
              <rect
                x={n1(x - step * 0.33)}
                y={y(Math.max(bar.open, bar.close))}
                width={n1(step * 0.66)}
                height={Math.max(2, Math.abs(y(bar.open) - y(bar.close)))}
                rx="1"
                fill={color}
              />
            </g>
          );
        })}
    </g>
  );
}

const mono = { fontFamily: "Red Hat Mono, monospace" };

function view(name: PictureName, w: number, h: number): ReactNode {
  const next = random(4);
  const digit = (size: number) => Math.floor(next() * size);
  switch (name) {
    case "file":
      return Array.from({ length: Math.floor(h / 17) }, (_, i) => (
        <text
          key={i}
          x="12"
          y={20 + i * 17}
          fill={colors.muted}
          fontSize="11"
          opacity={n1(1 - ((i * 17) / h) * 0.4)}
          style={mono}
        >
          {`1766${10000 + digit(89999)},${42480 + digit(9)}.${digit(9)},0.${10 + digit(89)},${"bs"[digit(2)]}`}
        </text>
      ));
    case "market":
      return (
        <>
          <Book w={w} h={h} candles={false} />
          <text
            x={w / 2}
            y={h / 2}
            fill={colors.text}
            fontSize={w / 8.2}
            fontWeight="600"
            textAnchor="middle"
          >
            BTCUSDT
          </text>
          <text
            x={w / 2}
            y={h / 2 + 22}
            fill={colors.text}
            fontSize="14"
            textAnchor="middle"
          >
            Binance
          </text>
        </>
      );
    case "columns": {
      const width = (w - 20) / 4;
      const fields: [string, string, () => string][] = [
        ["Time", colors.time, () => `:${10 + digit(49)}.${digit(9)}`],
        ["Price", colors.text, () => `${480 + digit(9)}.${digit(9)}`],
        ["Size", colors.up, () => `0.${10 + digit(89)}`],
        ["Side", colors.choice, () => ["buy", "sell"][digit(2)]],
      ];
      return fields.map(([label, color, value], k) => {
        const x = 10 + k * width;
        return (
          <g key={label}>
            <rect
              x={x + 2}
              y="10"
              width={width - 4}
              height={h - 20}
              rx="5"
              fill={color}
              fillOpacity=".13"
            />
            <rect
              x={x + 2}
              y="10"
              width={width - 4}
              height="24"
              rx="5"
              fill={color}
            />
            <text
              x={x + width / 2}
              y="26.5"
              fill={colors.bg}
              fontSize="11.5"
              fontWeight="600"
              textAnchor="middle"
            >
              {label}
            </text>
            {Array.from({ length: Math.floor((h - 52) / 17) }, (_, i) => (
              <text
                key={i}
                x={x + width / 2}
                y={53 + i * 17}
                fill={color}
                fontSize="10.5"
                textAnchor="middle"
                style={mono}
              >
                {value()}
              </text>
            ))}
          </g>
        );
      });
    }
    case "check":
      return Array.from({ length: Math.floor((h - 14) / 27) }, (_, i) => {
        const y = 12 + i * 27;
        const bad = i === 3;
        const color = bad ? colors.down : colors.up;
        return (
          <g key={i}>
            <rect
              x="10"
              y={y}
              width={w - 20}
              height="21"
              rx="4"
              fill={color}
              fillOpacity={bad ? 0.22 : 0.1}
            />
            <path
              d={
                bad
                  ? `M18 ${y + 6}l9 9M27 ${y + 6}l-9 9`
                  : `M17 ${y + 11}l4 4l7 -8`
              }
              fill="none"
              stroke={bad ? colors.downText : colors.up}
              strokeWidth="2.2"
              strokeLinecap="round"
            />
            {[
              [38, 0.26],
              [38 + w * 0.3, 0.2],
              [38 + w * 0.54, 0.14],
            ].map(([x, share]) => (
              <rect
                key={x}
                x={x}
                y={y + 8}
                width={w * share}
                height="5"
                rx="2.5"
                fill={bad ? colors.downText : colors.text}
                fillOpacity=".55"
              />
            ))}
          </g>
        );
      });
    case "candles":
      return <Book w={w} h={h} />;
    case "notebook": {
      const lines: [number, number, number, string][] = [
        [0, 0.3, 16, colors.word],
        [0.33, 0.4, 16, colors.text],
        [0, 0.55, 30, colors.text],
        [0.08, 0.35, 44, colors.up],
        [0.08, 0.5, 58, colors.muted],
      ];
      const points = Array.from({ length: 26 }, (_, i) => {
        const y = h - 30 - (i / 25) * (h - 120) - next() * 12;
        return `${n1(12 + (i * (w - 24)) / 25)},${n1(y)}`;
      }).join(" ");
      return (
        <>
          {lines.map(([x, width, y, color]) => (
            <rect
              key={`${x}-${y}`}
              x={12 + x * w}
              y={y}
              width={width * w}
              height="6"
              rx="3"
              fill={color}
              fillOpacity=".85"
            />
          ))}
          <polygon
            points={`12,${h - 14} ${points} ${w - 12},${h - 14}`}
            fill={colors.up}
            fillOpacity=".16"
          />
          <polyline
            points={points}
            fill="none"
            stroke={colors.up}
            strokeWidth="2.4"
            strokeLinejoin="round"
          />
        </>
      );
    }
    case "packages": {
      const size = (w - 56) / 5;
      const rows = Math.floor((h - 14) / (size + 8));
      return Array.from({ length: rows * 5 }, (_, i) => (
        <rect
          key={i}
          x={n1(12 + (i % 5) * (size + 8))}
          y={n1(12 + Math.floor(i / 5) * (size + 8))}
          width={n1(size)}
          height={n1(size)}
          rx="5"
          fill={
            [colors.time, colors.time, colors.word, colors.muted, colors.text][
              digit(5)
            ]
          }
          fillOpacity={[0.16, 0.3, 0.55, 0.9][digit(4)]}
        />
      ));
    }
    case "runs":
      return Array.from({ length: 7 }, (_, k) => {
        const best = k === 6;
        const top = best ? 0.86 : 0.25 + next() * 0.45;
        const speed = 3 + next() * 4;
        const points = Array.from({ length: 31 }, (_, i) => {
          const y =
            h -
            14 -
            (h - 30) * top * (1 - Math.exp((-speed * i) / 30)) +
            (i ? (next() - 0.5) * 3 : 0);
          return `${n1(12 + (i * (w - 24)) / 30)},${n1(y)}`;
        });
        const [x, y] = points[30].split(",");
        return (
          <g key={k}>
            <polyline
              points={points.join(" ")}
              fill="none"
              stroke={best ? colors.up : colors.muted}
              strokeOpacity={best ? 1 : 0.45}
              strokeWidth={best ? 3 : 1.6}
            />
            {best && <circle cx={x} cy={y} r="5" fill={colors.up} />}
          </g>
        );
      });
    case "new-fields": {
      const width = (w - 20) / 4;
      return [colors.time, colors.text, colors.word, null].map((color, k) => {
        const x = 12 + k * width;
        return (
          <g key={k}>
            <rect
              x={x}
              y="12"
              width={width - 5}
              height={h - 24}
              rx="6"
              fill={color ?? colors.up}
              fillOpacity={color ? 0.14 : 0.06}
              stroke={color ? undefined : colors.up}
              strokeWidth={color ? undefined : 2}
              strokeDasharray={color ? undefined : "5 5"}
            />
            {color ? (
              <rect
                x={x}
                y="12"
                width={width - 5}
                height="26"
                rx="6"
                fill={color}
              />
            ) : (
              <path
                d={`M${x + width / 2 - 2.5} ${h / 2 - 9}v18m-9 -9h18`}
                stroke={colors.up}
                strokeWidth="3"
                strokeLinecap="round"
              />
            )}
          </g>
        );
      });
    }
  }
}

/** A picture drawn for a w by h box. */
export function Picture({
  name,
  w = 184,
  h = 214,
}: {
  name: PictureName;
  w?: number;
  h?: number;
}) {
  return <g>{view(name, w, h)}</g>;
}
