/** What My data shows: grouping, filters, sorting and words. No page in here. */
import type { components } from "./schema";

export type Row = components["schemas"]["MyRow"];
export type Days = components["schemas"]["MyDays"];

export const groupings = {
  market: "Market",
  kind: "Kind of data",
  source: "Source",
  project: "Project",
} as const;
export type Grouping = keyof typeof groupings;

export const UNUSED = "Not used yet";

export const formats = {
  original: "Original only",
  partly: "Partly converted",
  converted: "Converted",
} as const;
export const states = {
  gaps: "Missing days",
  complete: "Complete",
  missing: "Files not found",
  changed: "Changed",
} as const;
export const instruments: Record<string, string> = {
  perpetual: "Perpetual",
  spot: "Spot",
  future: "Future",
  option: "Option",
  stock: "Stock",
  etf: "ETF",
  index: "Index",
  forex: "Forex",
};
export const sorts = {
  name: "By name",
  newest: "Newest first",
  biggest: "Biggest first",
} as const;

/** The filters by their names in the address. */
export const filterNames = [
  "q",
  "kind",
  "source",
  "project",
  "format",
  "state",
  "type",
  "day",
] as const;
export type Filters = Record<(typeof filterNames)[number], string>;

export function readFilters(search: string): Filters {
  const params = new URLSearchParams(search);
  return Object.fromEntries(
    filterNames.map((name) => [name, params.get(name) ?? ""]),
  ) as Filters;
}

const inside = (list: Days[] | null, day: string) =>
  !!list?.some((run) => run.first <= day && day <= run.last);

function fits(row: Row, state: string) {
  if (state === "gaps") return row.missing.length > 0;
  if (state === "complete")
    return row.known && !row.missing.length && row.state === "ready";
  return row.state === state;
}

const usedIn = (row: Row) =>
  row.projects.length ? row.projects.map((p) => p.name) : [UNUSED];

/** Whether a row stays. `skip` leaves one filter out, to see what it offers. */
export function matches(row: Row, f: Filters, skip?: keyof Filters) {
  const on = (name: keyof Filters) => name !== skip && !!f[name];
  const words = [row.market, row.kind, row.step, row.source_name, row.name]
    .join(" ")
    .toLowerCase();
  return (
    (!on("q") ||
      f.q
        .toLowerCase()
        .split(/\s+/)
        .every((word) => words.includes(word))) &&
    (!on("kind") || row.kind === f.kind) &&
    (!on("source") || row.source === f.source) &&
    (!on("project") || usedIn(row).includes(f.project)) &&
    (!on("format") || row.format === f.format) &&
    (!on("state") || fits(row, f.state)) &&
    (!on("type") || row.instrument === f.type) &&
    (!on("day") || inside(row.original, f.day) || inside(row.standard, f.day))
  );
}

/** Only values that exist, each with its label. */
export function choices(rows: Row[]) {
  const sorted = (pairs: [string, string][]) =>
    [...new Map(pairs)].sort((a, b) => a[1].localeCompare(b[1]));
  const some = (names: Record<string, string>, has: (id: string) => boolean) =>
    Object.entries(names).filter(([id]) => has(id));
  const projects = sorted(
    rows.flatMap((r) =>
      r.projects.map((p): [string, string] => [p.name, p.name]),
    ),
  );
  if (rows.some((r) => !r.projects.length)) projects.push([UNUSED, UNUSED]);
  return {
    kind: sorted(rows.map((r) => [r.kind, r.kind])),
    source: sorted(rows.map((r) => [r.source, r.source_name])),
    project: projects,
    format: some(formats, (id) => rows.some((r) => r.format === id)),
    state: some(states, (id) => rows.some((r) => fits(r, id))),
    type: some(instruments, (id) => rows.some((r) => r.instrument === id)),
  };
}

export type Group = { name: string; rows: Row[] };

/** The rows under their headings. A row used in two projects is under both. */
export function grouped(
  rows: Row[],
  by: Grouping,
  sort: keyof typeof sorts,
): Group[] {
  const order: Record<keyof typeof sorts, (a: Row, b: Row) => number> = {
    name: () => 0,
    newest: (a, b) => (b.last ?? "").localeCompare(a.last ?? ""),
    biggest: (a, b) => b.bytes - a.bytes,
  };
  const names = {
    market: (r: Row) => [r.market],
    kind: (r: Row) => [r.kind],
    source: (r: Row) => [r.source_name],
    project: usedIn,
  }[by];
  const inName = (a: Row, b: Row) =>
    a.market.localeCompare(b.market) ||
    a.kind.localeCompare(b.kind) ||
    a.name.localeCompare(b.name);
  const found = new Map<string, Row[]>();
  for (const row of [...rows].sort((a, b) => order[sort](a, b) || inName(a, b)))
    for (const name of new Set(names(row))) {
      const list = found.get(name);
      if (list) list.push(row);
      else found.set(name, [row]);
    }
  const groups = [...found].map(([name, list]) => ({ name, rows: list }));
  return groups.sort(
    (a, b) =>
      Number(a.name === UNUSED) - Number(b.name === UNUSED) ||
      order[sort](a.rows[0], b.rows[0]) ||
      a.name.localeCompare(b.name),
  );
}

/** The first rows of the groups, so that a very long list opens at once. */
export function upTo(groups: Group[], limit: number): Group[] {
  const shown: Group[] = [];
  for (const group of groups) {
    if (limit <= 0) break;
    shown.push({ ...group, rows: group.rows.slice(0, limit) });
    limit -= group.rows.length;
  }
  return shown;
}

const DAY = 86_400_000;
const at = (day: string) => Date.parse(day) / DAY;
export const length = (run: Days) => at(run.last) - at(run.first) + 1;
export const total = (runs: Days[]) => runs.reduce((n, r) => n + length(r), 0);

/** Where runs of days lie on a line from the first day to the last, in percent. */
export function parts(runs: Days[], first: string, last: string) {
  const whole = length({ first, last });
  return runs.map((run) => ({
    left: ((at(run.first) - at(first)) / whole) * 100,
    width: (length(run) / whole) * 100,
  }));
}

/** The nearest runs as one, so that a line never has thousands of pieces. */
export function joined(runs: Days[], most = 200): Days[] {
  if (runs.length <= most) return runs;
  const every = Math.ceil(runs.length / most);
  const found: Days[] = [];
  for (let i = 0; i < runs.length; i += every)
    found.push({
      first: runs[i].first,
      last: runs[Math.min(i + every, runs.length) - 1].last,
    });
  return found;
}

const months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const long =
  "January February March April May June July August September October November December".split(
    " ",
  );
const split = (day: string) => day.split("-").map(Number);

export function short(day: string, year = false) {
  const [y, m, d] = split(day);
  return `${d} ${months[m - 1]}${year ? " " + y : ""}`;
}

/** The ends of a line; the year only when it is needed to tell them apart. */
export function ends(row: Row, now = new Date()): [string, string] | null {
  if (!row.first || !row.last) return null;
  const year =
    row.first.slice(0, 4) !== row.last.slice(0, 4) ||
    row.last.slice(0, 4) !== String(now.getUTCFullYear());
  return [short(row.first, year), short(row.last, year)];
}

/** "1 January to 30 June 2026", "14 and 15 March 2026", "February 2026". */
export function dates(run: Days): string {
  const [y, m, d] = split(run.first);
  const [y2, m2, d2] = split(run.last);
  const end = `${d2} ${long[m2 - 1]} ${y2}`;
  if (run.first === run.last) return end;
  if (y === y2 && m === m2) {
    if (d === 1 && d2 === new Date(Date.UTC(y, m, 0)).getUTCDate())
      return `${long[m - 1]} ${y}`;
    return `${d} ${d2 === d + 1 ? "and" : "to"} ${end}`;
  }
  return `${d} ${long[m - 1]}${y === y2 ? "" : " " + y} to ${end}`;
}

export function manyDates(runs: Days[], most = 4): string {
  const shown = runs.slice(0, most).map(dates);
  const more = runs.length - shown.length;
  return shown.join(", ") + (more ? ` and ${more} more times` : "");
}

export const days = (n: number) =>
  `${n.toLocaleString("en-GB")} ${n === 1 ? "day" : "days"}`;

/** The main number of a row. */
export function covers(row: Row): string {
  if (row.of !== null) return `${row.days} of ${days(row.of)}`;
  if (row.days !== null) return days(row.days);
  if (!row.first || !row.last) return "Dates unknown";
  return `${short(row.first, true)} to ${short(row.last, true)}`;
}

export function amount(bytes: number): string {
  if (bytes < 2e6) return "under 2 MB";
  if (bytes < 1e9) return Math.round(bytes / 1e6) + " MB";
  if (bytes < 1e12) return (bytes / 1e9).toFixed(1) + " GB";
  return (bytes / 1e12).toFixed(1) + " TB";
}

/** Everything the colours of a row say, in words. */
export function described(row: Row): string {
  const said = [row.market, row.kind, row.step, row.source_name, covers(row)];
  if (row.first && row.last && row.days !== null)
    said.push(dates({ first: row.first, last: row.last }));
  if (row.missing.length) said.push(`${days(total(row.missing))} missing`);
  if (row.format !== "none") said.push(formats[row.format]);
  if (row.state !== "ready") said.push(states[row.state]);
  said.push(amount(row.bytes));
  return said.filter(Boolean).join(", ");
}
