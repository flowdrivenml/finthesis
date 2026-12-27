// Real pieces: what happens step by step, which one to use, what belongs together.
import { describe, Frame, limit, type Item } from "./frame";
import { colors, Picture, type PictureName } from "./pictures";

type Piece = Item & { picture: PictureName };

function Tile({
  picture,
  result,
  wide,
}: {
  picture: PictureName;
  result?: boolean;
  wide?: boolean;
}) {
  const h = wide ? 170 : 214;
  const w = wide ? 248 : 184;
  return (
    <span className="candle-tile" data-result={result || undefined}>
      <svg aria-hidden="true" viewBox={`0 0 ${w} ${h}`}>
        <Picture name={picture} w={w} h={h} />
      </svg>
    </span>
  );
}

function Words({ item }: { item: Item }) {
  return (
    <span className="candle-words">
      <b>{item.name}</b>
      {item.text && <span>{item.text}</span>}
    </span>
  );
}

export function RealSteps({
  title,
  items,
  feedback,
}: {
  title: string;
  items: Piece[];
  /** A red line that leads back to where the problem is fixed. */
  feedback?: { from: number; to: number; label: string };
}) {
  limit(items);
  const centre = (index: number) => ((index + 0.5) / items.length) * 1000;
  const steps = describe(items);
  if (feedback)
    steps.push(
      `${feedback.label}: go from ${items[feedback.from].name} back to ${items[feedback.to].name}.`,
    );
  return (
    <Frame title={title} steps={steps}>
      <div className="candle-pieces" aria-hidden="true">
        {feedback && (
          <div className="candle-back">
            <span
              style={{
                left: `${(centre(feedback.from) + centre(feedback.to)) / 20}%`,
              }}
            >
              {feedback.label}
            </span>
            <svg viewBox="0 0 1000 40" preserveAspectRatio="none">
              <path
                d={`M${centre(feedback.from)} 40C${centre(feedback.from)} -6 ${centre(feedback.to)} -6 ${centre(feedback.to)} 40`}
                fill="none"
                stroke={colors.down}
                strokeWidth="2.6"
                vectorEffect="non-scaling-stroke"
              />
            </svg>
          </div>
        )}
        <div
          className="candle-row"
          style={{ gridTemplateColumns: `repeat(${items.length}, 1fr)` }}
        >
          {items.map((item, i) => (
            <div key={item.name} className="candle-step">
              <Tile picture={item.picture} result={i === items.length - 1} />
              <Words item={item} />
            </div>
          ))}
        </div>
      </div>
    </Frame>
  );
}

export function RealChoice({
  title,
  questions,
  otherwise,
}: {
  title: string;
  /** Asked in order; a yes ends at its answer. */
  questions: { ask: string; yes: Piece }[];
  otherwise: Piece;
}) {
  limit([...questions, otherwise]);
  const steps = questions.map((q) => `${q.ask} If yes: ${q.yes.name}.`);
  steps.push(`Otherwise: ${otherwise.name}.`);
  return (
    <Frame title={title} steps={steps}>
      <div className="candle-choice" aria-hidden="true">
        {questions.map((q) => (
          <div key={q.ask} className="candle-branch">
            <span className="candle-fork">
              <span className="candle-question">{q.ask}</span>
              <span className="candle-answer no">no</span>
            </span>
            <span className="candle-answer yes">yes</span>
            <Tile picture={q.yes.picture} result />
            <Words item={q.yes} />
          </div>
        ))}
        <div className="candle-branch last">
          <Tile picture={otherwise.picture} />
          <Words item={otherwise} />
        </div>
      </div>
    </Frame>
  );
}

export function RealInside({
  title,
  name,
  items,
  highlight,
  below,
}: {
  title: string;
  name: string;
  items: Piece[];
  highlight?: number;
  below?: Item & { chips?: string[]; into: number };
}) {
  limit(items);
  const kinds = [colors.time, colors.text, colors.up, colors.choice];
  const steps = describe(items).map((line) => `In ${name}: ${line}`);
  if (below)
    steps.push(
      `${below.name} (${below.text}) feeds ${items[below.into].name}.`,
    );
  return (
    <Frame title={title} steps={steps}>
      <div aria-hidden="true">
        <div className="candle-inside">
          <b className="candle-group">{name}</b>
          <div
            className="candle-row"
            style={{ gridTemplateColumns: `repeat(${items.length}, 1fr)` }}
          >
            {items.map((item, i) => (
              <div key={item.name} className="candle-step inside">
                <Tile picture={item.picture} result={i === highlight} wide />
                <Words item={item} />
              </div>
            ))}
          </div>
        </div>
        {below && (
          <>
            <div
              className="candle-up"
              style={{
                left: `${((below.into + 0.5) / items.length) * 100}%`,
              }}
            />
            <div className="candle-below">
              <Words item={below} />
              <span className="candle-chips">
                {below.chips?.map((chip, i) => (
                  <span key={chip} style={{ background: kinds[i % 4] }}>
                    {chip}
                  </span>
                ))}
              </span>
            </div>
          </>
        )}
      </div>
    </Frame>
  );
}
