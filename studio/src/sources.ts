/** Data sources, from the one list in `forge/studio/data_sources.json`. */
import list from "../../forge/studio/data_sources.json" with { type: "json" };
import switchedOff from "../../forge/shared/switched_off.json" with { type: "json" };

const off = (name: string) => name.toLowerCase() in switchedOff;

export type DataType = keyof typeof list.types;
export type Source = {
  id: string;
  name: string;
  about: string;
  website: string;
  terms: string;
  access: "free" | "key" | "paid";
  tag: "" | "Later" | "Paid";
  data: {
    type: DataType;
    status: "works" | "later";
    /** Downloaded by finthesis-adapters, on its own review page. */
    via?: string;
  }[];
  ccxt?: { id: string; symbol: string };
};

export const types: Record<DataType, { name: string; about: string }> =
  list.types;
export const sources = (list.sources as Source[]).filter((s) => !off(s.id));
export const openbb = list.openbb.map((group) => ({
  ...group,
  sources: group.sources.filter((s) => !off(s.name)),
}));
export const ccxt = {
  ...list.ccxt,
  exchanges: list.ccxt.exchanges.filter((e) => !off(e.id)),
};
export const openbbCount = openbb.reduce((n, g) => n + g.sources.length, 0);
/** Libraries with many sources of their own. Each has one shared page. */
export const libraries = [
  { id: "openbb", name: "OpenBB", tag: openbbCount + " sources" },
  { id: "ccxt", name: "CCXT", tag: "100+ exchanges" },
] as const;

/** How each working type is chosen in the existing acquisition flow. */
export const acquire: Partial<Record<DataType, string>> = {
  trades: "data=trades",
  order_book: "data=order_book_l2",
  option_trades: "data=trades&category=option",
};

/** The data types a registry row holds. */
export function held(row: {
  data_type?: string | null;
  instrument_type?: string | null;
}): DataType[] {
  const kind = row.data_type?.toLowerCase() ?? "";
  const option = row.instrument_type?.toLowerCase() === "option";
  const found: DataType[] = [];
  // A source's own names, such as bybit.mark_price_bars.
  if (/^bybit\.(mark|index)_price_bars$/.test(kind)) found.push("mark_index");
  if (kind === "bybit.long_short_ratio") found.push("long_short_ratio");
  if (kind === "bybit.option_volatility") found.push("option_volatility");
  if (kind.includes("trade")) found.push(option ? "option_trades" : "trades");
  for (const type of Object.keys(types) as DataType[])
    if (
      kind === type &&
      !found.includes(type) &&
      !(option && type === "trades")
    )
      found.push(type);
  if (kind.includes("depth") || kind.includes("book")) found.push("order_book");
  return found;
}
