// Stream: how messy data becomes clean, or where something goes.
import { Canvas, describe, Frame, Label, limit, type Item } from "./frame";
import { colors, random } from "./pictures";

const bands = [colors.time, colors.text, colors.up, colors.choice];
const key = (title: string) => title.replace(/\W+/g, "-").toLowerCase();
const smooth = (from: number, to: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - from) / (to - from)));
  return t * t * (3 - 2 * t);
};

/** 56 fine lines: mixed and grey on the left, four colored bands on the right. */
function lines() {
  const next = random(11);
  const count = 56;
  const order = Array.from({ length: count }, (_, i) => i)
    .map((i) => [next(), i])
    .sort((a, b) => a[0] - b[0])
    .map(([, i]) => i);
  return Array.from({ length: count }, (_, i) => {
    const band = Math.floor(i / 14);
    const waves = [0, 1, 2].map(() => [6 + next() * 20, next() * 6.3]);
    const points: string[] = [];
    for (let x = 0; x <= 1140; x += 12) {
      const sorted = smooth(120, 620, x);
      const mixed = (order[i] - count / 2 + 0.5) * 4.2;
      const clean = (i - count / 2 + 0.5) * 2.6 + (band - 1.5) * 20;
      const wobble =
        (1 - smooth(60, 640, x)) *
        waves.reduce(
          (sum, [size, phase], j) =>
            sum + size * Math.sin(x / (60 + 34 * j) + phase),
          0,
        );
      const y = 320 + mixed * (1 - sorted) + clean * sorted + wobble;
      points.push(`${x} ${Math.round(y * 10) / 10}`);
    }
    return { band, d: "M" + points.join("L") };
  });
}

export function StreamSorting({
  title,
  steps,
  feedback,
}: {
  title: string;
  steps: Item[];
  feedback?: { from: number; to: number; label: string };
}) {
  limit(steps);
  const last = steps.length - 1;
  const gate = (i: number) => 60 + (1070 * i) / Math.max(1, last);
  const read = describe(steps);
  if (feedback)
    read.push(
      `${feedback.label}: go from ${steps[feedback.from].name} back to ${steps[feedback.to].name}.`,
    );
  const area = { h: 520, top: 60 };
  const id = key(title);
  return (
    <Frame title={title} steps={read}>
      <Canvas
        {...area}
        drawing={
          <>
            {bands.map((color, i) => (
              <linearGradient
                key={color}
                id={`${id}-${i}`}
                gradientUnits="userSpaceOnUse"
                x1="0"
                x2="1200"
                y1="0"
                y2="0"
              >
                <stop offset="0" stopColor={colors.muted} stopOpacity=".45" />
                <stop offset=".4" stopColor={colors.muted} stopOpacity=".7" />
                <stop offset=".53" stopColor={color} />
                <stop offset="1" stopColor={color} />
              </linearGradient>
            ))}
            {lines().map(({ band, d }, i) => (
              <path
                key={i}
                d={d}
                fill="none"
                stroke={`url(#${id}-${band})`}
                strokeWidth="1.5"
              />
            ))}
            {steps.slice(1, -1).map((step, i) => (
              <path
                key={step.name}
                d={`M${gate(i + 1)} 206V386`}
                stroke={colors.text}
                strokeWidth="1.6"
              />
            ))}
            {feedback &&
              Array.from({ length: 7 }, (_, i) => (
                <path
                  key={i}
                  d={`M${gate(feedback.from)} ${386 + i * 2}C${gate(feedback.from)} ${470 + i * 5} ${gate(feedback.to)} ${470 + i * 5} ${gate(feedback.to)} ${386 + i * 2}`}
                  fill="none"
                  stroke={colors.down}
                  strokeWidth="1.5"
                  strokeOpacity={0.95 - i * 0.1}
                />
              ))}
            {feedback && (
              <path
                d={`M${gate(feedback.to) - 6} 398l6 -12 6 12`}
                fill="none"
                stroke={colors.down}
                strokeWidth="2.4"
              />
            )}
            {bands.map((color, band) => (
              <rect
                key={color}
                x="1136"
                y={320 + (band * 14 - 28) * 2.6 + (band - 1.5) * 20}
                width="24"
                height="36"
                rx="4"
                fill={color}
              />
            ))}
          </>
        }
      >
        {steps.map((step, i) => (
          <Label
            key={step.name}
            {...area}
            x={i === 0 ? 30 : i === last ? 1000 : gate(i) - 90}
            y={78}
            width={i === 0 || i === last ? 170 : 180}
            align={i === 0 ? "left" : i === last ? "right" : "center"}
            name={step.name}
            text={step.text}
          />
        ))}
        {feedback && (
          <Label
            {...area}
            className="bad"
            x={(gate(feedback.from) + gate(feedback.to)) / 2 - 130}
            y={480}
            width={260}
            name={feedback.label}
          />
        )}
      </Canvas>
    </Frame>
  );
}

export function StreamSplit({
  title,
  source,
  branches,
  extra,
}: {
  title: string;
  source: Item;
  branches: Item[];
  /** Something one branch depends on. */
  extra?: Item & { of: number };
}) {
  limit(branches);
  const colorsFor = [colors.text, colors.up, colors.time, colors.word];
  const y = (i: number) => 170 + i * 120;
  const each = 15;
  const centre = (y(0) + y(branches.length - 1)) / 2;
  const half = (branches.length * each) / 2;
  const area = { h: y(branches.length - 1) + 60, top: 130 };
  const id = key(title);
  const steps = branches.map(
    (b) => `${source.name} holds ${b.name}: ${b.text}`,
  );
  if (extra)
    steps.push(`${extra.name} belongs to ${branches[extra.of].name}.`);
  return (
    <Frame title={title} steps={steps}>
      <Canvas
        {...area}
        drawing={
          <>
            {branches.map((branch, b) => {
              const color = colorsFor[b % 4];
              return (
                <g key={branch.name}>
                  <linearGradient
                    id={`${id}-${b}`}
                    gradientUnits="userSpaceOnUse"
                    x1="250"
                    x2="560"
                    y1="0"
                    y2="0"
                  >
                    <stop offset="0" stopColor={colors.text} stopOpacity=".8" />
                    <stop offset="1" stopColor={color} />
                  </linearGradient>
                  {Array.from({ length: each }, (_, i) => {
                    const from = centre + (b * each + i - half + 0.5) * 2.2;
                    const to = y(b) + (i - each / 2 + 0.5) * 2.6;
                    const sway = 6 * Math.sin(i * 1.3);
                    return (
                      <path
                        key={i}
                        d={`M262 ${from}C${430 + sway} ${from} ${450 - sway * 2} ${to} 640 ${to}H700`}
                        fill="none"
                        stroke={`url(#${id}-${b})`}
                        strokeWidth="1.5"
                      />
                    );
                  })}
                  <rect
                    x="700"
                    y={y(b) - 20}
                    width="8"
                    height="40"
                    rx="3"
                    fill={color}
                  />
                </g>
              );
            })}
            <rect
              x="254"
              y={centre - half * 2.2 - 2}
              width="8"
              height={half * 4.4 + 4}
              rx="3"
              fill={colors.text}
            />
            {extra && (
              <g>
                {Array.from({ length: each }, (_, i) => (
                  <path
                    key={i}
                    d={`M885 ${y(extra.of) + (i - 7) * 2.6}H940`}
                    stroke={colorsFor[extra.of % 4]}
                    strokeWidth="1.5"
                  />
                ))}
                <rect
                  x="940"
                  y={y(extra.of) - 20}
                  width="8"
                  height="40"
                  rx="3"
                  fill={colorsFor[extra.of % 4]}
                />
              </g>
            )}
          </>
        }
      >
        <Label
          {...area}
          x={40}
          y={centre - 24}
          width={200}
          align="right"
          name={source.name}
          text={source.text}
        />
        {branches.map((branch, b) => (
          <Label
            key={branch.name}
            {...area}
            x={726}
            y={y(b) - 24}
            width={extra?.of === b ? 156 : 260}
            align="left"
            name={branch.name}
            text={branch.text}
          />
        ))}
        {extra && (
          <Label
            {...area}
            x={966}
            y={y(extra.of) - 24}
            width={230}
            align="left"
            name={extra.name}
            text={extra.text}
          />
        )}
      </Canvas>
    </Frame>
  );
}
