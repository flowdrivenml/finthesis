/** Candles from the reader's own trades, with optional news markers. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";

type Chart = components["schemas"]["NewsChart"];

const WIDTH = 600;
const HEIGHT = 220;
const BASE = 185;

const when = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
const price = (value: number) =>
  value.toLocaleString("en", { maximumSignificantDigits: 7 });
const span = (seconds: number) =>
  seconds >= 3600 ? `${seconds / 3600} hour` : `${seconds / 60} minute`;

export default function PriceChart({
  market,
  around,
  source,
}: {
  market: string;
  around: string;
  source: string;
}) {
  // Off until asked for, so the price is read on its own first.
  const [news, setNews] = useState(false);
  const [at, setAt] = useState<number>();
  const chart = useQuery({
    queryKey: ["news", "chart", market, around, source],
    queryFn: ({ signal }) =>
      api<Chart>(
        "/news/chart?" + new URLSearchParams({ market, around, source }),
        signal,
      ),
  });
  if (chart.error) return <p role="alert">{chart.error.message}</p>;
  if (!chart.data) return <p role="status">Reading your trades…</p>;
  const { candles, markers, exchange, interval_seconds: step } = chart.data;
  if (!candles.length)
    return (
      <p>
        No trade data for {market} around this time. Add trades in Datasets to
        see the price.
      </p>
    );
  const first = candles[0].time;
  const last = candles[candles.length - 1].time + step;
  const low = Math.min(...candles.map((c) => c.low));
  const high = Math.max(...candles.map((c) => c.high));
  const x = (time: number) =>
    6 + ((time - first) / (last - first)) * (WIDTH - 12);
  const y = (value: number) =>
    8 + ((high - value) / (high - low || 1)) * (BASE - 16);
  const width = Math.max(1, (step / (last - first)) * (WIDTH - 12) - 1);
  const shown = markers.filter((m) => m.time >= first && m.time < last);
  const open = news ? shown.find((m) => m.time === at) : undefined;

  return (
    <figure className="news-chart">
      <figcaption>
        {market} from your {exchange} trades, {span(step)} candles
      </figcaption>
      <label>
        <input
          type="checkbox"
          checked={news}
          onChange={(e) => setNews(e.target.checked)}
        />
        News
      </label>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="group"
        aria-label={`${market} price from ${when(first)} to ${when(last)}, low ${price(low)}, high ${price(high)}`}
      >
        {candles.map((c) => {
          const up = c.close >= c.open;
          const middle = x(c.time) + width / 2;
          return (
            <g key={c.time} className={up ? "up" : "down"}>
              <line x1={middle} x2={middle} y1={y(c.high)} y2={y(c.low)} />
              {/* Up is hollow and down is filled, so colour is not the only sign. */}
              <rect
                x={x(c.time)}
                width={width}
                y={y(Math.max(c.open, c.close))}
                height={Math.max(1, Math.abs(y(c.open) - y(c.close)))}
              />
            </g>
          );
        })}
        {news &&
          shown.map((m) => (
            <g
              key={m.time}
              className="news-marker"
              tabIndex={0}
              role="button"
              aria-label={`${m.titles.length} news at ${when(m.time)}`}
              onMouseEnter={() => setAt(m.time)}
              onFocus={() => setAt(m.time)}
              onClick={() => setAt(m.time)}
            >
              <circle cx={x(m.time) + width / 2} cy={BASE + 14} r={9} />
              <text x={x(m.time) + width / 2} y={BASE + 18}>
                {m.titles.length}
              </text>
            </g>
          ))}
      </svg>
      <p className="news-chart-scale">
        <span>{when(first)}</span>
        <span>
          {price(low)} to {price(high)}
        </span>
        <span>{when(last)}</span>
      </p>
      {open && (
        <ul aria-label="News at this time">
          {open.titles.map((title, i) => (
            <li key={i}>{title}</li>
          ))}
        </ul>
      )}
      {news && !shown.length && <p>No news for {market} in this window.</p>}
    </figure>
  );
}
