/** Data and pure helpers behind the Add data page. */

export type Answers = {
  data: "trades" | "depth";
  delimiter?: string;
  header?: boolean;
  records_path?: string;
  message_field?: string;
  message_value?: string;
  columns: {
    time: string[];
    receive_time?: string;
    price?: string;
    size?: string;
    side?: string;
    trade_id?: string;
    symbol?: string;
    bids?: string;
    asks?: string;
    bid_price?: string;
    bid_size?: string;
    ask_price?: string;
    ask_size?: string;
  };
  time_format: string;
  date_order: string;
  date?: string;
  time_zone?: string;
  decimal_comma: boolean;
  price_scale?: string;
  sides?: Record<string, string>;
  symbol_source: "single" | "column" | "member";
  symbols?: string[];
  depth_mode: "snapshots" | "changes" | "by_field";
  snapshot_field?: string;
  snapshot_value?: string;
  skip_bad_rows: boolean;
  session_zone?: string;
  lobster: boolean;
};

export type SymbolSummary = {
  symbol: string;
  rows: number;
  events: number;
  first_ns: string | null;
  last_ns: string | null;
  total_size: string;
  buys: number;
  sells: number;
  duplicate_trade_ids: number;
  time_goes_backwards: number;
  gap_count: number;
  gaps: { from_ns: string; to_ns: string }[];
  head: string[];
  tail: string[];
  best_bid?: [string, string];
  best_ask?: [string, string];
};

export type Problem = {
  code: string;
  message: string;
  line: number | null;
  value: string | null;
};

export type Inspection = {
  size: number;
  layers: string[];
  members: string[];
  format: string;
  delimiter: string | null;
  json: string | null;
  columns: { name: string; samples: string[] }[];
  rows: string[][];
  message_kinds: { field: string; counts: Record<string, number> } | null;
  record_paths: string[];
  message: unknown;
  answers: Answers;
  answers_toml: string;
  suggestions: {
    field: string;
    value: string;
    reason: string;
    confirm: boolean;
  }[];
  scope: "whole_file" | "sample";
  statistics_range: [string, string] | null;
  measured: {
    records: number;
    skipped: number;
    skip_reasons: {
      reason: string;
      count: number;
      examples: [number, string][];
    }[];
    symbols: SymbolSummary[];
  } | null;
  problem: Problem | null;
  signature: string;
  remembered: {
    source?: { provider: string; product: string; origin: string };
    exchange?: { code: string; name: string };
  } | null;
};

export type MarketKind =
  | "stock"
  | "spot"
  | "perpetual"
  | "perpetual-inverse"
  | "crypto-future"
  | "future"
  | "option";

export const marketKinds: Record<
  MarketKind,
  { label: string; group: string; instrument: string; market: string }
> = {
  stock: {
    label: "Stock or ETF",
    group: "Stock",
    instrument: "equity",
    market: "equity",
  },
  spot: { label: "Spot", group: "Crypto", instrument: "spot", market: "spot" },
  perpetual: {
    label: "Perpetual, settled in the quote currency",
    group: "Crypto",
    instrument: "perpetual",
    market: "linear",
  },
  "perpetual-inverse": {
    label: "Perpetual, settled in the coin",
    group: "Crypto",
    instrument: "perpetual",
    market: "inverse",
  },
  "crypto-future": {
    label: "Dated future",
    group: "Crypto",
    instrument: "future",
    market: "linear",
  },
  future: {
    label: "Future",
    group: "Future",
    instrument: "future",
    market: "linear",
  },
  option: {
    label: "Option",
    group: "Option",
    instrument: "option",
    market: "option",
  },
};

export const roles = {
  "": "Ignore",
  time: "Time",
  time2: "Time, second column",
  price: "Price",
  size: "Size",
  side: "Side",
  trade_id: "Trade ID",
  symbol: "Symbol",
  receive_time: "Receive time",
} as const;
export type Role = keyof typeof roles;

export function roleOf(answers: Answers, column: string): Role {
  const c = answers.columns;
  if (c.time[0] === column) return "time";
  if (c.time[1] === column) return "time2";
  for (const role of [
    "price",
    "size",
    "side",
    "trade_id",
    "symbol",
    "receive_time",
  ] as const)
    if (c[role] === column) return role;
  return "";
}

/** Give a column one meaning; a meaning belongs to one column. */
export function assign(answers: Answers, column: string, role: Role): Answers {
  const columns = { ...answers.columns, time: [...answers.columns.time] };
  const sameAs = (value?: string) => value === column;
  columns.time = columns.time.filter((name) => name !== column);
  for (const key of [
    "price",
    "size",
    "side",
    "trade_id",
    "symbol",
    "receive_time",
  ] as const)
    if (sameAs(columns[key])) delete columns[key];
  let symbol_source = answers.symbol_source;
  if (role === "time")
    columns.time = [column, ...columns.time.slice(1)].filter(Boolean);
  else if (role === "time2")
    columns.time = [columns.time[0] ?? column, column].filter(
      (name, i, all) => all.indexOf(name) === i,
    );
  else if (role) columns[role] = column;
  if (role === "symbol") symbol_source = "column";
  else if (symbol_source === "column" && !columns.symbol)
    symbol_source = "single";
  return {
    ...answers,
    columns,
    symbol_source,
    sides: role === "side" ? {} : answers.sides,
  };
}

/** Exact UTC text for a nanosecond number written as a string. */
export function utcText(nanoseconds: string | null | undefined) {
  if (!nanoseconds) return "—";
  const value = BigInt(nanoseconds);
  const second = value / 1000000000n;
  const fraction = String(value % 1000000000n)
    .padStart(9, "0")
    .replace(/(\d{3,}?)0*$/, "$1");
  return (
    new Date(Number(second) * 1000)
      .toISOString()
      .slice(0, 19)
      .replace("T", " ") +
    "." +
    fraction +
    " UTC"
  );
}

export function utcDay(nanoseconds: string) {
  return new Date(Number(BigInt(nanoseconds) / 1000000n))
    .toISOString()
    .slice(0, 10);
}

/** A step that fits every shown value. It is only a suggestion to confirm. */
export function suggestedStep(values: string[]) {
  const places = Math.max(
    0,
    ...values.map((v) => v.split(".")[1]?.length ?? 0),
  );
  return places ? "0." + "0".repeat(places - 1) + "1" : "1";
}

export function previewRow(line: string, data: Answers["data"]) {
  if (data === "trades") {
    const [time, price, size, side] = line.split(",");
    return { time, price, size, side };
  }
  const event = JSON.parse(line.replace(/"t":(\d+)/, '"t":"$1"')) as {
    t: string;
    k: string;
    b: [string, string][];
    a: [string, string][];
  };
  return {
    time: event.t,
    price: event.b[0]?.join(" × ") ?? "—",
    size: event.a[0]?.join(" × ") ?? "—",
    side: event.k,
  };
}

/** The values a column holds, for "who started the trade?". */
export function codes(inspection: Inspection, column: string) {
  const index = inspection.columns.findIndex((c) => c.name === column);
  const seen = new Set(Object.keys(inspection.answers.sides ?? {}));
  for (const row of inspection.rows) if (row[index]) seen.add(row[index]);
  if (inspection.problem?.message.startsWith("This side code"))
    if (inspection.problem.value) seen.add(inspection.problem.value);
  return [...seen].sort().slice(0, 12);
}

export function needsRecords(inspection: Inspection) {
  const c = inspection.answers.columns;
  return inspection.format === "JSON" && !c.price && !c.bids && !c.bid_price;
}

export type FileRef = { upload: string } | { folder: string; name: string };
export type Folders = {
  folders: Record<string, string>;
  files: { name: string; size: string }[];
};

export function formatSize(bytes: number) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes,
    unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit++;
  }
  return value.toFixed(unit ? 1 : 0) + " " + units[unit];
}

export function refusal(problem: Problem) {
  return (
    (problem.line ? "Line " + problem.line + ": " : "") +
    problem.message +
    (problem.value ? " (value: " + problem.value + ")" : "")
  );
}
