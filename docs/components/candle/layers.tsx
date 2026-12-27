// Layers: what is inside something, or steps that build on each other.
import {
  Canvas,
  describe,
  Frame,
  Label,
  limit,
  Link,
  type Item,
} from "./frame";
import { colors, Picture, type PictureName } from "./pictures";

type Piece = Item & { picture: PictureName };

function Plate({
  id,
  cx,
  top,
  size,
  picture,
  result,
  thick = 12,
}: {
  id: string;
  cx: number;
  top: number;
  size: number;
  picture: PictureName;
  result?: boolean;
  thick?: number;
}) {
  const half = 0.866 * size;
  const drop = 0.5 * size;
  return (
    <g>
      <ellipse
        cx={cx}
        cy={top + size + thick + 10}
        rx={half * 0.8}
        ry={drop * 0.42}
        fill={result ? colors.up : "#000"}
        fillOpacity={result ? 0.16 : 0.35}
      />
      <path
        d={`M${cx - half} ${top + drop}L${cx} ${top + size}v${thick}L${cx - half} ${top + drop + thick}z`}
        fill={result ? "#0c6b45" : "#26343a"}
      />
      <path
        d={`M${cx + half} ${top + drop}L${cx} ${top + size}v${thick}L${cx + half} ${top + drop + thick}z`}
        fill={result ? "#0a4a31" : "#182226"}
      />
      <g transform={`matrix(.866 .5 -.866 .5 ${cx} ${top})`}>
        <clipPath id={id}>
          <rect width={size} height={size} />
        </clipPath>
        <rect width={size} height={size} fill="#121b1e" />
        <g clipPath={`url(#${id})`}>
          <g transform={`scale(${size / 184})`}>
            <Picture name={picture} w={184} h={184} />
          </g>
        </g>
        <rect
          width={size}
          height={size}
          fill="none"
          stroke={result ? colors.up : "#5d7470"}
          strokeWidth="1.6"
        />
      </g>
    </g>
  );
}

const key = (title: string) => title.replace(/\W+/g, "-").toLowerCase();

export function LayerSteps({
  title,
  items,
  feedback,
}: {
  title: string;
  items: Piece[];
  feedback?: { from: number; to: number; label: string };
}) {
  limit(items);
  const size = 116;
  const half = 0.866 * size;
  const gap = 908 / Math.max(1, items.length - 1);
  const cx = (i: number) => 146 + i * gap;
  const top = (i: number) => 322 - i * (184 / Math.max(1, items.length - 1));
  const base = 498;
  const steps = describe(items);
  if (feedback)
    steps.push(
      `${feedback.label}: go from ${items[feedback.from].name} back to ${items[feedback.to].name}.`,
    );
  const area = { h: 610, top: 110 };
  return (
    <Frame title={title} steps={steps}>
      <Canvas
        {...area}
        drawing={
          <>
            {items.map((item, i) => (
              <path
                key={item.name}
                d={`M${cx(i)} ${top(i) + size + 14}V${base - 8}`}
                stroke={i === items.length - 1 ? colors.up : colors.muted}
                strokeOpacity=".6"
                strokeWidth="1.6"
                strokeDasharray="2 6"
              />
            ))}
            {items.slice(1).map((item, i) => {
              const x1 = cx(i) + half + 4;
              const y1 = top(i) + size / 2;
              const x2 = cx(i + 1) - half - 6;
              const y2 = top(i + 1) + size / 2;
              return (
                <Link
                  key={item.name}
                  d={`M${x1} ${y1}C${x1 + 14} ${y1} ${x2 - 14} ${y2} ${x2} ${y2}`}
                  end={[x2, y2]}
                />
              );
            })}
            {items.map((item, i) => (
              <Plate
                key={item.name}
                id={`${key(title)}-${i}`}
                cx={cx(i)}
                top={top(i)}
                size={size}
                picture={item.picture}
                result={i === items.length - 1}
              />
            ))}
            {feedback && (
              <Link
                color={colors.down}
                d={`M${cx(feedback.from)} ${top(feedback.from) - 4}C${cx(feedback.from)} ${top(feedback.from) - 56} ${cx(feedback.to)} ${top(feedback.from) - 56} ${cx(feedback.to)} ${top(feedback.to) - 8}`}
                end={[cx(feedback.to), top(feedback.to) - 8]}
              />
            )}
          </>
        }
      >
        {items.map((item, i) => (
          <Label
            key={item.name}
            {...area}
            x={cx(i) - 110}
            y={base}
            width={220}
            name={item.name}
            text={item.text}
          />
        ))}
        {feedback && (
          <Label
            {...area}
            className="bad"
            x={cx(feedback.to) - 250}
            y={top(feedback.from) - 46}
            width={230}
            align="right"
            name={feedback.label}
          />
        )}
      </Canvas>
    </Frame>
  );
}

export function LayerStack({
  title,
  name,
  note,
  items,
  highlight = 0,
}: {
  title: string;
  name: string;
  note?: string;
  items: Piece[];
  highlight?: number;
}) {
  limit(items);
  const size = 200;
  const half = 0.866 * size;
  const cx = 560;
  const top = (i: number) => 104 + i * 88;
  const y0 = top(0) + size / 2;
  const y1 = top(items.length - 1) + size / 2 + 14;
  const area = { h: top(items.length - 1) + size + 50, top: 90 };
  return (
    <Frame
      title={title}
      steps={describe(items).map((line) => `Layer of ${name}: ${line}`)}
    >
      <Canvas
        {...area}
        drawing={
          <>
            {items
              .map((item, i) => (
                <Plate
                  key={item.name}
                  id={`${key(title)}-${i}`}
                  cx={cx}
                  top={top(i)}
                  size={size}
                  picture={item.picture}
                  result={i === highlight}
                  thick={14}
                />
              ))
              .reverse()}
            {items.map((item, i) => {
              const y = top(i) + size / 2 + 7;
              const color = i === highlight ? colors.up : colors.muted;
              return (
                <g key={item.name}>
                  <path
                    d={`M${cx + half + 6} ${y}H824`}
                    stroke={color}
                    strokeWidth="1.6"
                  />
                  <circle cx={cx + half + 6} cy={y} r="4" fill={color} />
                </g>
              );
            })}
            <path
              d={`M${cx - half - 14} ${y0}h-12V${y1}h12`}
              fill="none"
              stroke={colors.text}
              strokeWidth="1.6"
            />
          </>
        }
      >
        {items.map((item, i) => (
          <Label
            key={item.name}
            {...area}
            x={838}
            y={top(i) + size / 2 - 15}
            width={340}
            align="left"
            name={item.name}
            text={item.text}
          />
        ))}
        <Label
          {...area}
          x={20}
          y={(y0 + y1) / 2 - 24}
          width={cx - half - 66}
          align="right"
          name={name}
          text={note}
        />
      </Canvas>
    </Frame>
  );
}
