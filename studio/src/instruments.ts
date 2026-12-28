/** The Instruments page's address, requests and plain words. */
import type { components } from "./schema";

type Schema = components["schemas"];
export type List = Schema["InstrumentList"];
export type Row = Schema["InstrumentRow"];
export type Field = Schema["InstrumentField"];
export type Details = Schema["InstrumentDetails"];
export type Expiry = Schema["InstrumentExpiry"];
export type Ref = Schema["InstrumentRef"];
export type Job = Schema["InstrumentJob"];
export type Ccxt = Schema["InstrumentCcxt"];
export type News = Schema["InstrumentNews"];
export type Entry = Schema["InstrumentNewsEntry"];

export type Filter = { key: string; op: string; value: string };
export type Choice =
  "search" | "exchange" | "type" | "coin" | "quote" | "settle" | "status";
export type View = Record<Choice, string> & {
  filters: Filter[];
  sort: string;
  descending: boolean;
  page: number;
  /** "new" shows What's new, over "last", "7" or "30" days. */
  tab: string;
  period: string;
  /** The instrument shown on the right: exchange, section and symbol. */
  selected: [string, string, string] | null;
};

const CHOICES: Choice[] = [
  "search",
  "exchange",
  "type",
  "coin",
  "quote",
  "settle",
  "status",
];

export function read(query: string): View {
  const params = new URLSearchParams(query);
  const selected = params.getAll("show");
  return {
    ...(Object.fromEntries(
      CHOICES.map((name) => [name, params.get(name) ?? ""]),
    ) as Record<Choice, string>),
    status: params.get("status") || "open",
    filters: params.getAll("f").map((item) => {
      const [key, op, ...value] = item.split("~");
      return { key, op, value: value.join("~") };
    }),
    sort: params.get("sort") || "name",
    descending: params.get("desc") === "1",
    page: Math.max(1, Number(params.get("page")) || 1),
    tab: params.get("tab") === "new" ? "new" : "",
    period: params.get("period") || "7",
    selected:
      selected.length === 3 ? (selected as [string, string, string]) : null,
  };
}

/** The parts of a view that choose instruments, as the server reads them. */
export function chosen(view: View) {
  const params = new URLSearchParams();
  for (const name of CHOICES)
    if (view[name] && !(name === "status" && view[name] === "open"))
      params.set(name, view[name]);
  for (const { key, op, value } of view.filters)
    params.append("f", [key, op, value].join("~"));
  return params;
}

export function address(view: View) {
  const params = chosen(view);
  if (view.sort !== "name") params.set("sort", view.sort);
  if (view.descending) params.set("desc", "1");
  if (view.page > 1) params.set("page", String(view.page));
  if (view.tab) params.set("tab", view.tab);
  if (view.tab && view.period !== "7") params.set("period", view.period);
  for (const part of view.selected ?? []) params.append("show", part);
  const query = params.toString();
  return "/instruments" + (query ? "?" + query : "");
}

export const TYPES = ["spot", "perpetual", "future", "option", "other"];
export const STATUSES = [
  "upcoming",
  "trading",
  "paused",
  "expired",
  "delisted",
];
export const title = (word: string) =>
  word ? word[0].toUpperCase() + word.slice(1) : "";

export const OPERATORS: Record<Field["kind"], [string, string][]> = {
  number: [
    ["ge", "at least"],
    ["le", "at most"],
    ["is", "is"],
  ],
  date: [
    ["before", "before"],
    ["after", "after"],
  ],
  text: [
    ["is", "is"],
    ["contains", "contains"],
  ],
};

const day = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
export const date = (iso: string) => day.format(new Date(iso));

/** One common detail in plain words. */
export function say(key: string, value: string | null | undefined) {
  if (value == null) return "—";
  if (["listed", "expires", "delisted"].includes(key)) return date(value);
  if (["type", "status", "option"].includes(key)) return title(value);
  // A fee of 0.0002 is 0.02%.
  if (key.endsWith("_fee")) return percent(value);
  return value;
}

/** Moves the decimal point two places, without rounding. */
function percent(value: string) {
  const sign = value.startsWith("-") ? "-" : "";
  const [whole, part = ""] = value.replace("-", "").split(".");
  const digits = whole + part.padEnd(2, "0");
  const point = whole.length + 2;
  const left = digits.slice(0, point).replace(/^0+(?=\d)/, "");
  const right = digits.slice(point).replace(/0+$/, "");
  return sign + left + (right ? "." + right : "") + "%";
}

export function ago(iso: string, now = Date.now()) {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000);
  if (minutes < 1) return "just now";
  const [count, unit] =
    minutes < 60
      ? [minutes, "minute"]
      : minutes < 1440
        ? [Math.floor(minutes / 60), "hour"]
        : [Math.floor(minutes / 1440), "day"];
  return `${count} ${unit}${count === 1 ? "" : "s"} ago`;
}
export const older = (iso: string, now = Date.now()) =>
  now - Date.parse(iso) > 86_400_000;
