/** Data that finthesis-adapters gets: choose, review, then confirm. */
import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { size } from "./time";

type Schema = components["schemas"];

type Choice = {
  title: string;
  about: string;
  markets: [string, string][];
  /** The adapter's data names, with a label when there is a choice. */
  data: [string, string][];
  /** Bar sizes or steps; empty when there is nothing to choose. */
  steps: string[];
  step?: string;
  symbol?: string;
  symbolLabel?: string;
  /** How many days the form starts with. */
  days?: number;
};

const words = (list: string) => list.split(" ");
const BYBIT = "Bybit’s public market API, no key needed.";
const perpetuals: [string, string][] = [
  ["linear", "Linear (USDT, USDC)"],
  ["inverse", "Inverse (coin)"],
];
const bybitBars = words("1m 3m 5m 15m 30m 1h 2h 4h 6h 12h 1d");
const bybitSteps = words("5m 15m 30m 1h 4h 1d");

const OKX = "OKX’s historical data files.";
const okxMarkets: [string, string][] = [
  ["swap", "Perpetual swaps"],
  ["spot", "Spot"],
];

const CHOICES: Record<string, Choice> = {
  "okx/bars": {
    title: "OKX bars",
    about:
      OKX +
      " One-minute bars. A day starts at 16:00 UTC the day before. Swap volume is in contracts.",
    markets: okxMarkets,
    data: [["bars", "Bars"]],
    steps: [],
    symbol: "BTC-USDT",
    symbolLabel: "Pair",
  },
  "okx/funding": {
    title: "OKX funding",
    about: OKX + " Funding comes as whole months, without an interval.",
    markets: [["swap", "Perpetual swaps"]],
    data: [["funding", "Funding"]],
    steps: [],
    symbol: "BTC-USDT",
    symbolLabel: "Pair",
    days: 90,
  },
  "okx/order_book_400": {
    title: "OKX order book, 400 levels",
    about:
      OKX +
      " For dates before the 5,000-level book, which starts on 1 November 2025. A day of a busy market is hundreds of MB.",
    markets: okxMarkets,
    data: [["depth-400", "Order book"]],
    steps: [],
    symbol: "BTC-USDT",
    symbolLabel: "Pair",
    days: 1,
  },
  "binance/bars": {
    title: "Binance bars",
    about:
      "Daily files from data.binance.vision, checked against Binance’s checksums.",
    markets: [
      ["spot", "Spot"],
      ["um", "USD-M futures"],
    ],
    data: [["bars", "Bars"]],
    steps: words("1s 1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d"),
    step: "1m",
  },
  "bybit/bars": {
    title: "Bybit bars",
    about:
      BYBIT +
      " Bybit opens each bar at the previous close, so these differ a little from bars made from trades.",
    markets: [...perpetuals, ["spot", "Spot"]],
    data: [["bars", "Bars"]],
    steps: bybitBars,
    step: "1m",
  },
  "bybit/mark_index": {
    title: "Bybit mark and index prices",
    about: BYBIT + " Both arrive as bars.",
    markets: perpetuals,
    data: [
      ["mark-price-bars", "Mark price"],
      ["index-price-bars", "Index price"],
    ],
    steps: bybitBars,
    step: "1m",
  },
  "bybit/funding": {
    title: "Bybit funding",
    about: BYBIT + " Bybit gives no funding interval for past rates.",
    markets: perpetuals,
    data: [["funding", "Funding"]],
    steps: [],
  },
  "bybit/open_interest": {
    title: "Bybit open interest",
    about: BYBIT + " Inverse contracts are counted in US dollars.",
    markets: perpetuals,
    data: [["open-interest", "Open interest"]],
    steps: bybitSteps,
    step: "5m",
  },
  "bybit/long_short_ratio": {
    title: "Bybit long/short ratio",
    about: BYBIT + " It starts on 20 July 2020.",
    markets: perpetuals,
    data: [["long-short-ratio", "Long/short ratio"]],
    steps: bybitSteps,
    step: "5m",
  },
  "bybit/option_volatility": {
    title: "Bybit option volatility",
    about: BYBIT + " Hourly, about two years back.",
    markets: [["option", "Options"]],
    data: [["option-volatility", "Volatility"]],
    steps: words("7d 14d 21d 30d 60d 90d 180d 270d"),
    step: "7d",
    symbol: "BTC",
    symbolLabel: "Coin",
  },
};

// OKX lists a very small file as zero bytes.
const amount = (bytes: number) =>
  bytes > 0 ? size(String(bytes)) : "under 10 KiB";

// The archive is published after a day ends, so the default stops before it.
const ago = (days: number) =>
  new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);

export default function AdapterDownload({
  choice,
  navigate,
}: Workspace & { choice: string }) {
  const page = CHOICES[choice];
  const source = choice.split("/")[0];
  const client = useQueryClient();
  const [wanted, setWanted] = useState({
    source,
    market: page.markets[0][0],
    symbol: page.symbol ?? "BTCUSDT",
    data: page.data[0][0],
    interval: page.step ?? null,
    start: ago((page.days ?? 30) + 1),
    end: ago(2),
  });
  const program = useQuery({
    queryKey: ["adapters", "program"],
    queryFn: ({ signal }) =>
      api<Schema["AdapterProgram"]>("/adapters/program", signal),
  });
  const job = useQuery({
    queryKey: ["adapters", "job"],
    queryFn: ({ signal }) => api<Schema["AdapterJob"]>("/adapters/job", signal),
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1000 : false,
  });
  const plan = useMutation({
    mutationFn: () => post<Schema["AdapterPlan"]>("/adapters/plan", wanted),
  });
  const download = useMutation({
    mutationFn: () =>
      post<Schema["AdapterJob"]>("/adapters/download", {
        ...wanted,
        reviewed_bytes: plan.data!.bytes,
      }),
    onSuccess: (started) => {
      client.setQueryData(["adapters", "job"], started);
      plan.reset();
    },
  });
  const stop = useMutation({
    mutationFn: () => post<Schema["AdapterJob"]>("/adapters/stop"),
  });
  // A review is only of what was on the form when it was made.
  const change = (part: Partial<typeof wanted>) => {
    setWanted({ ...wanted, ...part });
    plan.reset();
    download.reset();
  };
  const running = job.data?.state === "running";
  const review = (event: FormEvent) => {
    event.preventDefault();
    plan.mutate();
  };
  const found = plan.data;
  const error = plan.error ?? download.error ?? program.error ?? job.error;
  return (
    <div className="stack ds-page">
      <div>
        <h1>{page.title}</h1>
        <p className="muted">
          {page.about} All data belongs to{" "}
          {{ binance: "Binance", bybit: "Bybit", okx: "OKX" }[source]}.
        </p>
      </div>
      {program.data && !program.data.ready && (
        <div className="panel pad stack" role="status">
          <p>
            <strong>
              This download is not available on this computer yet.
            </strong>{" "}
            It needs <code>finthesis-adapters</code>, a separate program.
          </p>
          {program.data.source ? (
            <>
              <p>
                Its source is beside FinThesis. Build it once, with{" "}
                <a href="https://rustup.rs" target="_blank" rel="noreferrer">
                  Rust
                </a>{" "}
                installed, then reload this page. Run this in the FinThesis
                folder:
              </p>
              <code>{program.data.build}</code>
            </>
          ) : (
            <p>
              It has not been published, so there is nothing to download. If you
              have its source, put the folder beside the FinThesis folder and
              reload this page. If you have the built program, start Studio with{" "}
              <code>FINTHESIS_ADAPTERS</code> set to its path.
            </p>
          )}
        </div>
      )}
      <form
        className="panel pad stack ds-bars"
        onSubmit={review}
        hidden={!program.data?.ready}
      >
        <label>
          Market
          <select
            value={wanted.market}
            onChange={(e) => change({ market: e.target.value })}
          >
            {page.markets.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          {page.symbolLabel ?? "Symbol"}
          <input
            required
            pattern="[A-Z0-9][A-Z0-9_\-]{1,29}"
            value={wanted.symbol}
            onChange={(e) => change({ symbol: e.target.value.toUpperCase() })}
          />
        </label>
        {page.data.length > 1 && (
          <label>
            Price
            <select
              value={wanted.data}
              onChange={(e) => change({ data: e.target.value })}
            >
              {page.data.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        )}
        {page.steps.length > 0 && (
          <label>
            {page.symbolLabel ? "Period" : "Bar size"}
            <select
              value={wanted.interval!}
              onChange={(e) => change({ interval: e.target.value })}
            >
              {page.steps.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          First day (UTC)
          <input
            type="date"
            required
            value={wanted.start}
            max={wanted.end}
            onChange={(e) => change({ start: e.target.value })}
          />
        </label>
        <label>
          Last day (UTC)
          <input
            type="date"
            required
            value={wanted.end}
            min={wanted.start}
            onChange={(e) => change({ end: e.target.value })}
          />
        </label>
        <button
          type="submit"
          disabled={!program.data?.ready || running || plan.isPending}
        >
          {plan.isPending ? "Asking…" : "Review download"}
        </button>
      </form>
      {error && <p role="alert">{error.message}</p>}
      {found && (
        <section className="panel pad stack" aria-label="Review">
          <h2>Review</h2>
          {found.files ? (
            <p>
              <strong>{found.name}</strong>:{" "}
              {source !== "bybit" ? (
                <>
                  {found.files} {choice === "okx/funding" ? "monthly" : "daily"}{" "}
                  {found.files === 1 ? "file" : "files"}, {found.first} to{" "}
                  {found.last}, {amount(found.bytes)} to download. The converted
                  copy takes more space.
                </>
              ) : (
                <>
                  {found.files} {found.files === 1 ? "day" : "days"},{" "}
                  {found.first} to {found.last}, {found.requests}{" "}
                  {found.requests === 1 ? "request" : "requests"}, about{" "}
                  {found.seconds} s.
                </>
              )}
            </p>
          ) : (
            <p>There are no files for these dates.</p>
          )}
          {found.missing.length > 0 && (
            <p className="muted">
              No file for {found.missing.length}{" "}
              {found.missing.length === 1 ? "day" : "days"}:{" "}
              {found.missing.slice(0, 5).join(", ")}
              {found.missing.length > 5 && "…"}
            </p>
          )}
          {found.files > 0 && (
            <button
              type="button"
              disabled={download.isPending}
              onClick={() => download.mutate()}
            >
              {source === "bybit"
                ? "Download"
                : "Download " + amount(found.bytes)}
            </button>
          )}
        </section>
      )}
      {job.data && job.data.state !== "idle" && (
        <section className="panel pad stack" aria-label="Download">
          <h2>{job.data.name}</h2>
          {running && (
            <>
              <p role="status">
                {job.data.step}
                {job.data.done > 0 && ` ${job.data.done} of ${job.data.total}`}…
              </p>
              <button type="button" onClick={() => stop.mutate()}>
                Stop
              </button>
            </>
          )}
          {job.data.state === "done" && (
            <>
              <p role="status">Done. It is in My data.</p>
              {job.data.message && (
                <p className="muted">Gaps: {job.data.message}</p>
              )}
              <button
                type="button"
                onClick={() => navigate("/data-sources/mine")}
              >
                Open My data
              </button>
            </>
          )}
          {job.data.state === "stopped" && (
            <p role="status">
              Stopped. Asking again continues where it left off.
            </p>
          )}
          {job.data.state === "failed" && (
            <p role="alert">{job.data.message}</p>
          )}
        </section>
      )}
    </div>
  );
}
