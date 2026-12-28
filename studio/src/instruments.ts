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
export type Catalogue = Schema["InstrumentCatalogue"];
export type Word = Schema["InstrumentWord"];
export type NeedsUnit = Schema["InstrumentUnits"];
export type MarketTab = Schema["MarketTab"];
export type MarketList = Schema["MarketList"];
export type MarketDetails = Schema["MarketDetails"];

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
  /** "saved" or "mine": only the person's own part of the list. */
  only: "" | "saved" | "mine";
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

/** The id of a detail for any name it was saved under. */
export const canonical = (key: string) =>
  key === "option" ? "option_side" : key;
/** A detail without the unit its values are compared in. */
export const base = (key: string) =>
  key.includes(":") ? key : key.split("@")[0];
export const unitOf = (key: string) =>
  key.includes(":") ? "" : (key.split("@")[1] ?? "");

export const ownPart = (value: string | null): View["only"] =>
  value === "saved" || value === "mine" ? value : "";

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
      return { key: canonical(key), op, value: value.join("~") };
    }),
    sort: canonical(params.get("sort") || "name"),
    descending: params.get("desc") === "1",
    page: Math.max(1, Number(params.get("page")) || 1),
    tab: params.get("tab") === "new" ? "new" : "",
    only: ownPart(params.get("view")),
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
  if (view.only) params.set("view", view.only);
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

/** Moves the decimal point two places, without rounding. */
function shift(value: string, places: number) {
  const sign = value.startsWith("-") ? "-" : "";
  const found = /^-?(\d*)(?:\.(\d*))?$/.exec(value);
  if (!found || !(found[1] + (found[2] ?? ""))) return value;
  const [whole, part] = [found[1] || "0", found[2] ?? ""];
  const digits =
    "0".repeat(Math.max(0, -places)) +
    whole +
    part.padEnd(Math.max(0, places), "0");
  const point = Math.max(0, -places) + whole.length + places;
  const left = digits.slice(0, point).replace(/^0+(?=\d)/, "") || "0";
  const right = digits.slice(point).replace(/0+$/, "");
  return sign + left + (right ? "." + right : "");
}
/** 0.0002 is written 0.02 in a percent box, and kept as 0.0002 in the address. */
export const toPercent = (fraction: string) => shift(fraction, 2);
export const fromPercent = (percent: string) => shift(percent, -2);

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

/** The words of a text, with the exchange's joined-up names taken apart. */
const tokens = (text: string) =>
  text
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .split(/[^\p{L}\p{N}%]+/u)
    .filter(Boolean);

/** One letter wrong, missing, added, or two swapped. */
function near(a: string, b: string) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && a[i] === b[i]) i++;
  const rest = (x: number, y: number) => a.slice(i + x) === b.slice(i + y);
  return (
    rest(1, 1) ||
    rest(1, 0) ||
    rest(0, 1) ||
    (a[i] === b[i + 1] && a[i + 1] === b[i] && rest(2, 2))
  );
}

/**
 * The details that have every word searched for, those with it in their name first.
 * Name, explanation, topic and the exchanges' own names are looked through.
 */
export function searcher(words: Word[]) {
  const index = words.map((word) => {
    const originals = word.originals.flatMap((o) => o.names).join(" ");
    const all = [word.label, word.about, word.topic, originals].join(" ");
    const name = word.label.toLowerCase();
    return {
      word,
      name,
      nameTokens: tokens(word.label),
      text: (all + " " + tokens(all).join(" ")).toLowerCase(),
      tokens: tokens(all),
    };
  });
  return (query: string): Word[] => {
    const asked = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (!asked.length) return words;
    // A word is taken as mistyped only when nothing has it as written.
    const tests = asked.map((word) => {
      const exact = index.some((item) => item.text.includes(word));
      return (text: string, found: string[]) =>
        text.includes(word) ||
        (!exact && word.length >= 4 && found.some((t) => near(word, t)));
    });
    const phrase = asked.join(" ");
    const rank = (item: (typeof index)[number]) =>
      tests.every((test) => test(item.name, item.nameTokens))
        ? 0
        : item.text.includes(phrase)
          ? 1
          : 2;
    return index
      .filter((item) => tests.every((test) => test(item.text, item.tokens)))
      .sort((a, b) => rank(a) - rank(b))
      .map((item) => item.word);
  };
}

/** What to call a saved column, filter or sorting. */
export function called(
  key: string,
  words: Word[],
  exchanges: Record<string, string>,
) {
  const found = words.find((word) => word.key === base(key));
  const unit = unitOf(key) ? `, ${unitOf(key)}` : "";
  if (found && !found.exchange) return found.label + unit;
  // An exchange's own name, as saved before it had plain words.
  const at = key.indexOf(":");
  if (at < 0) return key;
  const [exchange, name] = [key.slice(0, at), key.slice(at + 1)];
  const plain = words.find((word) =>
    word.originals.some(
      (o) => o.exchange === exchange && o.names.includes(name),
    ),
  );
  return `${plain?.label ?? name} (${exchanges[exchange] ?? exchange})`;
}
