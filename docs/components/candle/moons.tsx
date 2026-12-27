// Moon phases: how far along something is, or what changed.
import {
  Canvas,
  describe,
  Frame,
  Label,
  limit,
  Link,
  type Item,
} from "./frame";
import { Book, colors, random } from "./pictures";

/** The lit share is the progress: 0 new, 0.5 half, 1 full. */
function Moon({
  id,
  cx,
  cy,
  r,
  lit,
}: {
  id: string;
  cx: number;
  cy: number;
  r: number;
  lit: number;
}) {
  const full = lit >= 1;
  const rx = r * Math.abs(1 - 2 * lit);
  const shape = full
    ? `M${cx - r} ${cy}a${r} ${r} 0 1 1 ${2 * r} 0a${r} ${r} 0 1 1 ${-2 * r} 0z`
    : `M${cx} ${cy - r}A${r} ${r} 0 0 1 ${cx} ${cy + r}A${rx} ${r} 0 0 ${lit > 0.5 ? 1 : 0} ${cx} ${cy - r}z`;
  const next = random(Math.round(lit * 100) + 3);
  return (
    <g>
      <radialGradient id={id} cx=".68" cy=".35" r=".8">
        <stop offset="0" stopColor="#ffffff" />
        <stop offset="1" stopColor="#b9c9c4" />
      </radialGradient>
      <clipPath id={id + "-lit"}>
        <path d={shape} />
      </clipPath>
      <path
        d={shape}
        fill={full ? colors.up : colors.text}
        fillOpacity={full ? 0.75 : 0.38}
        style={{ filter: `blur(${r / 3.2}px)` }}
      />
      <circle cx={cx} cy={cy} r={r} fill="#121a1d" stroke="#33443f" />
      <path d={shape} fill={`url(#${id})`} />
      {full ? (
        <g transform={`translate(${cx - r * 0.72} ${cy - r * 0.72})`}>
          <Book w={r * 1.44} h={r * 1.44} count={8} glow={false} />
        </g>
      ) : (
        <g clipPath={`url(#${id}-lit)`} fill="#7f938d" fillOpacity=".28">
          {Array.from({ length: 9 }, (_, i) => {
            const angle = next() * 6.3;
            const distance = (0.1 + next() * 0.75) * r;
            return (
              <circle
                key={i}
                cx={cx + Math.cos(angle) * distance}
                cy={cy + Math.sin(angle) * distance}
                r={(0.06 + next() * 0.14) * r}
              />
            );
          })}
        </g>
      )}
    </g>
  );
}

const key = (title: string) => title.replace(/\W+/g, "-").toLowerCase();

function Arc({ d }: { d: string }) {
  return (
    <g fill="none">
      <path d={d} stroke={colors.muted} strokeOpacity=".45" strokeWidth="1.5" />
      <path
        className="candle-run"
        d={d}
        stroke={colors.up}
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray="3 45"
      />
    </g>
  );
}

export function MoonSteps({
  title,
  items,
  feedback,
}: {
  title: string;
  items: Item[];
  feedback?: { from: number; to: number; label: string };
}) {
  limit(items);
  const last = items.length - 1;
  const x = (i: number) => 140 + (920 * i) / Math.max(1, last);
  // Along the arc: highest in the middle.
  const y = (i: number) => 306 + 60 * Math.pow((x(i) - 600) / 460, 2);
  const lit = (i: number) =>
    i === last ? 1 : 0.1 + (0.7 * i) / Math.max(1, last - 1);
  const steps = describe(items);
  if (feedback)
    steps.push(
      `${feedback.label}: go from ${items[feedback.from].name} back to ${items[feedback.to].name}.`,
    );
  const area = { h: 575, top: 150 };
  return (
    <Frame title={title} steps={steps}>
      <Canvas
        {...area}
        drawing={
          <>
            <Arc d="M20 408Q600 202 1180 408" />
            {feedback && (
              <Link
                color={colors.down}
                d={`M${x(feedback.from) - 20} 258C${x(feedback.from) - 50} 196 ${x(feedback.to) + 50} 186 ${x(feedback.to) + 20} 238`}
                end={[x(feedback.to) + 20, 238]}
              />
            )}
            {items.map((item, i) => (
              <Moon
                key={item.name}
                id={`${key(title)}-${i}`}
                cx={x(i)}
                cy={y(i)}
                r={i === last ? 72 : 56}
                lit={lit(i)}
              />
            ))}
          </>
        }
      >
        {items.map((item, i) => (
          <Label
            key={item.name}
            {...area}
            x={x(i) - 110}
            y={476}
            width={220}
            name={item.name}
            text={item.text}
          />
        ))}
        {feedback && (
          <Label
            {...area}
            className="bad"
            x={(x(feedback.from) + x(feedback.to)) / 2 - 120}
            y={170}
            width={240}
            name={feedback.label}
          />
        )}
      </Canvas>
    </Frame>
  );
}

export function MoonOrbit({
  title,
  center,
  items,
  satellite,
}: {
  title: string;
  center: string;
  /** Up to four, placed around the middle. */
  items: Item[];
  satellite?: Item;
}) {
  if (items.length > 4) throw Error("An orbit holds four items.");
  const places: [number, number, "left" | "right"][] = [
    [260, 226, "right"],
    [947, 229, "left"],
    [260, 474, "right"],
    [947, 471, "left"],
  ];
  const steps = describe(items).map((line) => `Around ${center}: ${line}`);
  if (satellite)
    steps.push(`${satellite.name} circles ${items[1].name}: ${satellite.text}`);
  const area = { h: 560, top: 120 };
  return (
    <Frame title={title} steps={steps}>
      <Canvas
        {...area}
        drawing={
          <>
            {[
              [250, 112],
              [440, 196],
            ].map(([rx, ry]) => (
              <ellipse
                key={rx}
                cx="600"
                cy="350"
                rx={rx}
                ry={ry}
                fill="none"
                stroke={colors.muted}
                strokeOpacity=".4"
                strokeWidth="1.4"
              />
            ))}
            <circle
              cx="600"
              cy="350"
              r="88"
              fill="none"
              stroke={colors.up}
              strokeWidth="26"
              style={{ filter: "blur(16px)" }}
            />
            <circle
              cx="600"
              cy="350"
              r="86"
              fill={colors.bg}
              stroke="#eafff5"
              strokeWidth="2.5"
            />
            {items.map((item, i) => (
              <Moon
                key={item.name}
                id={`${key(title)}-${i}`}
                cx={places[i][0]}
                cy={places[i][1]}
                r={i === 1 ? 52 : 46}
                lit={i === 1 ? 1 : 0.62}
              />
            ))}
            {satellite && (
              <g>
                <ellipse
                  cx="947"
                  cy="229"
                  rx="92"
                  ry="40"
                  transform="rotate(-24 947 229)"
                  fill="none"
                  stroke={colors.up}
                  strokeWidth="1.5"
                  strokeDasharray="2 6"
                />
                <circle cx="1010" cy="172" r="12" fill={colors.up} />
              </g>
            )}
          </>
        }
      >
        <Label {...area} x={520} y={328} width={160} name={center} />
        {items.map((item, i) => {
          const [x, y, side] = places[i];
          // The second moon carries the satellite, so its label sits lower.
          const offset = i === 1 ? 72 : 62;
          return (
            <Label
              key={item.name}
              {...area}
              x={side === "right" ? x - offset - 190 : x + offset}
              y={i === 1 ? y + 16 : y - 24}
              width={i === 1 ? 180 : 190}
              align={side}
              name={item.name}
              text={item.text}
            />
          );
        })}
        {satellite && (
          <Label
            {...area}
            className="good"
            x={1032}
            y={126}
            width={168}
            align="left"
            name={satellite.name}
            text={satellite.text}
          />
        )}
      </Canvas>
    </Frame>
  );
}

export function MoonHistory({
  title,
  versions,
}: {
  title: string;
  versions: (Item & { date?: string; note?: string })[];
}) {
  limit(versions);
  const last = versions.length - 1;
  const x = (i: number) =>
    versions.length === 1 ? 600 : (1200 * (i + 0.6)) / (versions.length + 0.2);
  const y = (i: number) => 255 + 75 * Math.pow((x(i) - 600) / 580, 2);
  const area = { h: 520, top: 150 };
  return (
    <Frame
      title={title}
      steps={versions.map((v) =>
        [v.name, v.date, v.text, v.note].filter(Boolean).join(". "),
      )}
    >
      <Canvas
        {...area}
        drawing={
          <>
            <Arc d="M20 330Q600 180 1180 330" />
            {versions.map((version, i) => (
              <Moon
                key={version.name}
                id={`${key(title)}-${i}`}
                cx={x(i)}
                cy={y(i)}
                r={i === last ? 82 : 66}
                lit={i === last ? 1 : 0.2 + (0.5 * (i + 1)) / versions.length}
              />
            ))}
          </>
        }
      >
        {versions.map((version, i) => (
          <Label
            key={version.name}
            {...area}
            className={i === last ? "latest" : undefined}
            x={x(i) - Math.min(340, 1100 / versions.length) / 2}
            y={390}
            width={Math.min(340, 1100 / versions.length)}
            name={version.name}
            text={
              <>
                {version.date}
                <strong>{version.text}</strong>
                <em>{version.note}</em>
              </>
            }
          />
        ))}
      </Canvas>
    </Frame>
  );
}
