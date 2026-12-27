/** Which cover a notebook or project shows: the user's choice, or one from the
 * name. A cover is decoration, never a result. */
import {
  brights,
  printNames,
  toneFor,
  tones,
  type ColourSet,
  type Print,
} from "./art/index.ts";
import { isTopic, matchTopic, topics, words, type Topic } from "./topic.ts";

export const styles = {
  prints: "Prints",
  landscape: "Landscapes",
  tiles: "Tiles",
  rings: "Rings",
  charts: "Charts",
} as const;
export type Style = keyof typeof styles;

export const colourSets: readonly ColourSet[] = [...tones, ...brights];

/** A choice as the server saves it. Anything left out follows the name. */
export type Choice = {
  style: Style;
  art?: string | null;
  colours?: ColourSet | null;
  seed?: string | null;
  title?: boolean;
  /** The file name of the user's own picture. */
  picture?: string | null;
};
/** One word is a chart chosen before the drawn covers; it keeps that look. */
export type Saved = Choice | string | null | undefined;
export type ProjectStyle =
  { style: Style; colours?: ColourSet | null } | null | undefined;

export type Look = {
  style: Style;
  /** A drawing's name for Prints, a topic for Charts, else unused. */
  art: Print | Topic;
  colours: ColourSet;
  seed: string;
  title: boolean;
  picture?: string;
};

/** Words that pick a drawing. The chart topics are asked first, in their own
 * order, so names that matched before still match the same way. */
const drawings: [Print, string][] = [
  ["options", "option smile greeks strike volatility surface derivative"],
  ["candles", "candle candlestick ohlc ohlcv bar kline"],
  ["umbrella", "risk var drawdown stress exposure hedge"],
  ["pie", "portfolio allocation weight weighting"],
  ["rewind", "backtest backtesting replay simulation"],
  ["speed", "latency hft"],
  ["slices", "twap routing slicing"],
  ["network", "ml model neural feature prediction forecast"],
  ["clock", "timeseries arima seasonality"],
  ["wave", "signal momentum fourier"],
  ["dice", "monte carlo random bootstrap"],
  ["bells", "distribution return normal quant"],
  ["peaks", "indicator rsi macd factor alpha"],
  ["scales", "statarb pairs"],
  ["target", "optimize optimization optimisation"],
  ["lens", "anomaly outlier detection detect"],
  ["streams", "stream feed ingest ingestion websocket download"],
  ["drums", "database warehouse etl sql dataset"],
  ["honeycomb", "defi blockchain onchain dex"],
  ["lock", "contract security"],
  ["bridge", "exchange connector broker"],
  ["chip", "fpga gpu hardware"],
  ["windows", "dashboard chart plot terminal"],
  ["gears", "workflow pipeline schedule"],
  ["lighthouse", "monitor monitoring alert"],
  ["globe", "distributed cluster global"],
  ["planes", "message messaging kafka"],
  ["rocket", "performance benchmark parallel"],
  ["robot", "bot trading"],
  ["bolt", "realtime live"],
  ["slabs", "experiment research"],
  ["book", "note tutorial guide intro"],
  ["stars", "curated favorite favourite"],
];

export function matchPrint(name: string): Print | undefined {
  const chart = matchTopic(name);
  if (chart) return chart;
  const found = words(name);
  return drawings.find(([, keys]) =>
    keys
      .split(" ")
      .some((key) =>
        found.some(
          (word) => word === key || word === key + "s" || word === key + "es",
        ),
      ),
  )?.[0];
}

const isPrint = (value: unknown): value is Print =>
  (printNames as unknown[]).includes(value);

/** The words shown for a drawing. */
export const artTitle = (art: Print | Topic) =>
  isTopic(art) ? topics[art][0] : art[0].toUpperCase() + art.slice(1);

/** `project` is a style for the whole project; it shapes automatic covers only. */
export function lookFor(
  name: string,
  saved: Saved,
  project?: ProjectStyle,
): Look {
  if (typeof saved === "string" && isTopic(saved))
    return {
      style: "charts",
      art: saved,
      colours: toneFor(name),
      seed: name,
      title: false,
    };
  const choice = typeof saved === "object" && saved ? saved : undefined;
  const style = choice?.style ?? project?.style ?? "prints";
  const seed = choice?.seed ?? name;
  const art =
    style === "charts"
      ? isTopic(choice?.art)
        ? choice.art
        : (matchTopic(name) ?? "tape")
      : isPrint(choice?.art)
        ? choice.art
        : (matchPrint(name) ?? "tape");
  return {
    style,
    art,
    colours:
      choice?.colours ??
      (choice ? undefined : project?.colours) ??
      toneFor(seed),
    seed,
    title: choice?.title ?? false,
    ...(choice?.picture && { picture: choice.picture }),
  };
}

/** A project's wide cover: a landscape drawn from its name, unless changed. */
export const projectLook = (name: string, saved: Saved) =>
  lookFor(name, saved ?? { style: "landscape" });

/** The choice to save: what is shown now, fixed, so a rename keeps it. */
export function keep(name: string, saved: Saved): Saved {
  if (!saved || typeof saved === "string") return saved ?? null;
  const look = lookFor(name, saved);
  const drawn = look.style === "prints" || look.style === "charts";
  return {
    style: look.style,
    art: drawn ? look.art : null,
    colours: look.style === "charts" ? null : look.colours,
    seed: look.seed,
    title: look.title,
    ...(look.picture && { picture: look.picture }),
  };
}
