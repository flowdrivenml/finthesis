/** What the panel for ordering data says and counts. No page in here. */
import type { components } from "./schema";
import { dates, type Days } from "./myData.ts";

type Schema = components["schemas"];
export type Item = Partial<Schema["OrderItem"]>;
export type Ask = Omit<Schema["OrderAsk"], "items"> & { items: Item[] };
export type Plan = Schema["OrderPlan"];
export type Line = Schema["OrderLine"];
export type Check = Schema["OrderCheck"];
export type Kind = Line["kind"];

/** At most this many instruments in one order, as the server has it. */
export const MOST = 20;
/** More lines than this are drawn as one total for each kind. */
export const FEW = 6;

const DAY = 86_400_000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);
export const isDay = (day: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(Date.parse(day));

export type Range = { name: string; first: string; last: string };
export const ONE_DAY = "One day";
export const usual = "Last 30 days";

/** The quick choices. The last day is the one before today, in UTC. */
export function ranges(now = Date.now()): Range[] {
  const last = iso(now - DAY);
  const today = iso(now);
  const monthEnd = iso(Date.parse(today.slice(0, 8) + "01") - DAY);
  const back = (days: number) => iso(now - days * DAY);
  const found = [
    { name: ONE_DAY, first: last, last },
    { name: "Last 7 days", first: back(7), last },
    { name: usual, first: back(30), last },
    { name: "Last month", first: monthEnd.slice(0, 8) + "01", last: monthEnd },
  ];
  // On 1 January no day of this year is over.
  const january = today.slice(0, 5) + "01-01";
  if (january <= last) found.push({ name: "This year", first: january, last });
  return found;
}

export function bytes(size: number): string {
  if (size >= 1e12) return (size / 1e12).toFixed(1) + " TB";
  if (size >= 1e9) return (size / 1e9).toFixed(1) + " GB";
  if (size >= 1e7) return Math.round(size / 1e6) + " MB";
  if (size >= 1e6) return (size / 1e6).toFixed(1) + " MB";
  return "under 1 MB";
}

/** With "about" for a size that was judged from a few files. */
const roughly = (size: number, exact?: boolean) =>
  (exact || size < 1e6 ? "" : "about ") + bytes(size);

const count = (n: number) =>
  `${n.toLocaleString("en-GB")} ${n === 1 ? "day" : "days"}`;

/** The second line under an instrument and kind. */
/** What the Standard format of a line means, when it was asked for. */
export function standardOf(line: Line, checked: boolean): string {
  if (line.standard !== "ready" || line.state === "none") return "";
  const more = line.standard_bytes ?? 0;
  if (checked && line.size !== "nothing" && line.size !== "unknown")
    return more
      ? `The Standard format needs ${roughly(more)} more`
      : "The Standard format is here";
  if (line.unmade)
    return `${count(line.unmade)} here without the Standard format`;
  return line.here ? "What is here has the Standard format" : "";
}

/** Whether nothing has to be fetched or made. */
const whole = (line: Line, standard: boolean) =>
  line.state === "here" && !(standard && line.unmade);

export function days(line: Line): string {
  if (line.state === "none") return line.why ?? "";
  if (line.state === "here") return "You already have it all";
  const wanted = line.wanted ?? 0;
  const here = line.here ?? 0;
  const said = [
    here ? `${count(wanted - here)}. You already have ${here}` : count(wanted),
  ];
  if (line.newest && wanted === 1 && line.size !== "nothing")
    said[0] = `The newest day there is, ${dates({ first: line.newest, last: line.newest })}`;
  else if (line.size && line.days != null && line.days < wanted)
    said.push(`The source has ${line.days} of these ${wanted}`);
  if (line.why) said.push(line.why);
  if (line.said) said.push(line.said);
  return said.join(". ");
}

export function size(line: Line): string {
  if (line.state === "none") return "—";
  if (line.state === "here") return "✓";
  if (line.size === "asking") return "Asking…";
  if (line.size === "nothing") return "Nothing";
  if (line.size === "unknown") return "Size unknown";
  if (line.size !== "known") return "";
  if (!line.bytes) return "✓";
  return roughly(line.bytes, line.exact);
}

/** One total for each kind, when there are too many lines to read. */
export function totals(lines: Line[]) {
  return [...new Set(lines.map((line) => line.kind))].map((kind) => {
    const mine = lines.filter((line) => line.kind === kind);
    const known = mine.filter((line) => line.size === "known");
    const sum = known.reduce((n, line) => n + (line.bytes ?? 0), 0);
    const several = (n: number, word: string) => (n ? [`${n} ${word}`] : []);
    const unknown = mine.filter((line) => line.size === "unknown").length;
    return {
      kind,
      name: mine[0].name,
      lines: mine,
      text: [
        ...several(mine.filter((l) => l.state === "get").length, "to get"),
        ...several(mine.filter((l) => l.state === "here").length, "here"),
        ...several(mine.filter((l) => l.state === "none").length, "without it"),
        ...several(
          mine.filter((l) => l.state === "key").length,
          "waiting for your key",
        ),
      ].join(", "),
      size: [
        sum
          ? roughly(
              sum,
              known.every((l) => l.exact),
            )
          : "",
        unknown ? `${unknown} of unknown size` : "",
      ]
        .filter(Boolean)
        .join(", "),
    };
  });
}

/** What the big button does next. */
export type Next = "nothing" | "check" | "wait" | "get" | "use";
export function next(
  plan: Plan | undefined,
  check?: Check,
  standard = false,
): Next {
  if (!plan || plan.problem) return "nothing";
  const usable = plan.lines.filter(
    (line) => line.state === "get" || line.state === "here",
  );
  if (!usable.length) return "nothing";
  if (usable.every((line) => whole(line, standard))) return "use";
  if (!check || check.state === "stopped") return "check";
  if (check.state === "running") return "wait";
  const got = check.lines.some(
    (line) =>
      (line.state === "get" && line.size !== "nothing") ||
      (standard && !!line.unmade),
  );
  return check.fits && got ? "get" : "nothing";
}

export function getLabel(check: Check): string {
  if (
    check.lines.every((line) => line.state !== "get" || line.size === "nothing")
  )
    return "Make the Standard format";
  if (!check.bytes)
    return check.unknown ? "Get it, size unknown" : "Get the rest";
  const rest = check.unknown ? `, and ${check.unknown} of unknown size` : "";
  if (check.bytes < 1e6) return `Get it, under 1 MB${rest}`;
  return `Get ${roughly(check.bytes, check.exact)}${rest}`;
}

/** Whether to offer one day first: a lot, or a lot perhaps. */
export const isMuch = (plan: Plan, check: Check) =>
  (check.bytes ?? 0) > plan.big;

/** What a dataset of My data was asked for with, from its Get data address. */
export function askedWith(path: string): { kind: Kind; interval: string } {
  const params = new URLSearchParams(path.split("?")[1]);
  return {
    kind: (params.get("kind") ?? "trades") as Kind,
    interval: params.get("every") ?? "1m",
  };
}

export const between = (runs: Days[]): Range => ({
  name: "",
  first: runs[0].first,
  last: runs[runs.length - 1].last,
});
