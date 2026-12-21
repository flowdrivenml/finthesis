// Curated instrument-scoped requests, a subset of ft --json acquisition sources.
// Family and base-coin scopes do not identify a single instrument.
export const sources = {
  exchange: [
    "Exchange archives",
    "Acquire",
    "Retrieve historical files and verify managed copies.",
    "/workflows/acquisition/historical-data",
  ],
  local: [
    "Local recordings",
    "Register",
    "Bind local files to catalogue identities, historical specifications and format profiles.",
    "/workflows/acquisition/external-data",
  ],
  normalized: [
    "Normalized files",
    "Existing files",
    "Reuse registered primary files from compatible normalized publications.",
    "/workflows/normalization",
  ],
  merged: [
    "Merged publication",
    "Existing merge",
    "Use a registered merge with its complete stream membership.",
    "/workflows/merge",
  ],
  converted: [
    "Converted output",
    "Existing conversion",
    "Reopen the indexed output by its work reference and check the recorded target quote.",
    "/workflows/conversion",
  ],
} as const;
export type Source = keyof typeof sources;
export const venues = {
  bybit: "Bybit",
  binance: "Binance",
  okx: "OKX",
  bitget: "Bitget",
  gateio: "Gate.io",
  example_exchange: "Example Exchange",
};
export type Venue = keyof typeof venues;
export const markets = {
  spot: "Spot",
  linear: "Linear perpetual",
  equity: "Equity",
} as const;
export type Market = keyof typeof markets;
export const streams = { trades: "Trades", order_book_l2: "L2 depth" } as const;
export type Stream = keyof typeof streams;
export const stages = ["normalized", "merged", "converted"] as const;
export type Stage = (typeof stages)[number];
export type Output = "raw" | Stage;
export const operations = {
  normalized: "Normalize",
  merged: "Merge",
  converted: "Convert",
  research: "Research",
};
export const editors = {
  marimo: "/research/marimo",
  JupyterLab: "/research/notebooks",
  "Python API": "/research/python-api",
};
export type Editor = keyof typeof editors;

export interface Instrument {
  venue: Venue;
  market: Market;
  symbol: string;
  base: string;
  quote: string;
  feeds: Stream[];
}

export function instruments(source: Source): Instrument[] {
  const available: Instrument[] = [];
  for (const venue of Object.keys(venues) as Venue[]) {
    if (venue === "example_exchange") {
      if (source === "local")
        available.push({
          venue,
          market: "equity",
          symbol: "AAPL",
          base: "AAPL",
          quote: "USD",
          feeds: ["trades", "order_book_l2"],
        });
      continue;
    }
    const separator = venue === "okx" ? "-" : venue === "gateio" ? "_" : "";
    for (const market of ["spot", "linear"] as const) {
      // OKX derivative archives select a family, not a native instrument.
      if (venue === "okx" && market === "linear") continue;
      const pairs = ["BTC", "ETH", "SOL", "XRP"].map((base) => [base, "USDT"]);
      if (market === "spot" && (venue === "bybit" || venue === "binance"))
        pairs.push(["BTC", "USDC"], ["USDC", "USDT"]);
      for (const [base, quote] of pairs) {
        available.push({
          venue,
          market,
          base,
          quote,
          symbol: base + separator + quote,
          feeds:
            venue === "binance" && source === "exchange"
              ? ["trades"]
              : ["trades", "order_book_l2"],
        });
      }
    }
  }
  return available;
}

export function key(i: Instrument) {
  return [i.venue, i.market, i.symbol].join("/");
}
function sample(venue: Venue, market: Market, symbol: string): Instrument {
  const item = instruments(
    venue === "example_exchange" ? "local" : "exchange",
  ).find(
    (i) => i.venue === venue && i.symbol === symbol && i.market === market,
  );
  if (!item) throw Error("Unknown example instrument: " + symbol);
  return item;
}
export interface Workflow {
  source: Source;
  inputs: Instrument[];
  enabled: Stage[];
  target: string;
}
const btc = sample("bybit", "linear", "BTCUSDT");
const eth = sample("binance", "spot", "ETHUSDT");
const basket = [btc, eth, sample("okx", "spot", "SOL-USDT")];
export const scenarios: Record<string, Workflow> = {
  "Multi-instrument": {
    source: "exchange",
    inputs: basket,
    enabled: ["normalized", "merged"],
    target: "USDT",
  },
  "Acquire only": {
    source: "exchange",
    inputs: [btc, eth],
    enabled: [],
    target: "USDT",
  },
  "Single market": {
    source: "exchange",
    inputs: [btc],
    enabled: ["normalized"],
    target: "USDT",
  },
  "Cross-exchange": {
    source: "exchange",
    inputs: [btc, sample("binance", "spot", "BTCUSDT")],
    enabled: ["normalized", "merged"],
    target: "USDT",
  },
  "Quote conversion": {
    source: "exchange",
    inputs: [btc, sample("binance", "spot", "USDCUSDT")],
    enabled: [...stages],
    target: "USDC",
  },
  "Your recordings": {
    source: "local",
    inputs: [sample("example_exchange", "equity", "AAPL")],
    enabled: ["normalized"],
    target: "USD",
  },
  "Reuse files": {
    source: "normalized",
    inputs: basket,
    enabled: ["merged"],
    target: "USDT",
  },
  "Open a dataset": {
    source: "merged",
    inputs: [btc],
    enabled: [],
    target: "USDT",
  },
};

export function startWith(source: Source, current: Workflow): Workflow {
  if (source === "merged" || source === "converted")
    return { ...scenarios["Open a dataset"], source };
  const catalog = instruments(source);
  const inputs = current.inputs.flatMap((input) => {
    const allowed = catalog.find((i) => key(i) === key(input));
    if (!allowed) return [];
    const feeds = input.feeds.filter((feed) => allowed.feeds.includes(feed));
    return [{ ...allowed, feeds: feeds.length ? feeds : allowed.feeds }];
  });
  return {
    source,
    inputs: inputs.length ? inputs : [btc],
    enabled: [],
    target: inputs[0]?.quote ?? "USDT",
  };
}

// Model version 2 automatic selection with internal references and the
// default three-hop bound. Actual observations and ranking are checked locally.
function conversionIssue({ inputs, target }: Workflow) {
  const trades = inputs.filter((i) => i.feeds.includes("trades"));
  if (!trades.length)
    return "Depth alone needs a separate trade-only merge for a non-identity route. This example uses internal trades.";
  const reachable = new Set([target]);
  for (let hop = 0; hop < 3; hop++) {
    const previous = new Set(reachable);
    for (const { base, quote } of trades) {
      if (previous.has(base)) reachable.add(quote);
      if (previous.has(quote)) reachable.add(base);
    }
  }
  const missing = inputs.find((i) => !reachable.has(i.quote));
  if (missing)
    return (
      "No trade route from " +
      missing.quote +
      " to " +
      target +
      ". Add a reference pair or change the target."
    );
}

export const requires: Record<Stage, Output> = {
  normalized: "raw",
  merged: "normalized",
  converted: "merged",
};
const missingInput: Record<Stage, string> = {
  normalized: "Start with archives or recordings.",
  merged: "Merge needs registered normalized files.",
  converted: "Convert needs a committed merge.",
};
export function evaluate(workflow: Workflow) {
  const { source, enabled, inputs } = workflow;
  const initial: Output =
    source === "exchange" || source === "local" ? "raw" : source;
  const available: Output[] = [initial];
  const errors: Partial<Record<Stage, string>> = {};
  for (const stage of stages) {
    if (!enabled.includes(stage)) continue;
    if (!available.includes(requires[stage]))
      errors[stage] = missingInput[stage];
    else if (stage === "converted") {
      const issue = conversionIssue(workflow);
      if (issue) errors[stage] = issue;
    }
    if (!errors[stage]) available.push(stage);
  }
  const last = available[available.length - 1];
  const count = inputs.reduce((n, i) => n + i.feeds.length, 0);
  return { initial, available, errors, last, count };
}
export type Plan = ReturnType<typeof evaluate>;

export interface Edge {
  from: "inputs" | Stage;
  to: Stage | "research";
}
export function connections(plan: Plan, output: Output) {
  const edges: Edge[] = [];
  for (const stage of stages) {
    if (stage === plan.initial || !plan.available.includes(stage)) continue;
    const previous = requires[stage];
    edges.push({
      from:
        previous === "raw" || previous === plan.initial ? "inputs" : previous,
      to: stage,
    });
  }
  if (output !== "raw" && plan.available.includes(output))
    edges.push({
      from: output === plan.initial ? "inputs" : output,
      to: "research",
    });
  return edges;
}
