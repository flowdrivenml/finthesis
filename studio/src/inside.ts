/** What is inside files, in words. Unsure numbers are "about", never exact. */
import type { components } from "./schema";

type Schema = components["schemas"];
export type Told = Pick<Schema["Told"], "about" | "amounts">;
type Between = Schema["Between"];

export const LATER = "known after the download";

const count = (value: number) => value.toLocaleString("en-GB");

/** 4,380,000 is said as "4.4 million": the digits would claim too much. */
function round(value: number) {
  if (value >= 995_000_000) return `${(value / 1e9).toPrecision(2)} billion`;
  if (value >= 995_000) {
    const millions = value / 1e6;
    return `${millions >= 100 ? Math.round(millions / 10) * 10 : Number(millions.toPrecision(2))} million`;
  }
  const step = 10 ** Math.max(0, Math.floor(Math.log10(value || 1)) - 1);
  return count(Math.round(value / step) * step);
}

export function size(bytes: number) {
  if (bytes >= 1e9) return `${Number((bytes / 1e9).toPrecision(2))} GB`;
  if (bytes >= 1e6) return `${Number((bytes / 1e6).toPrecision(2))} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

export function between(value: Between | null | undefined, say = round) {
  if (!value) return LATER;
  if (value.low === value.high && say === round) return count(value.low);
  const [low, high] = [say(value.low), say(value.high)];
  if (low === high) return `about ${low}`;
  // "about 9 to 16 MB", with the unit once when both have the same.
  const [number, ...unit] = low.split(" ");
  return high.endsWith(" " + unit.join(" ")) && unit.length
    ? `about ${number} to ${high}`
    : `about ${low} to ${high}`;
}

/** How large it is opened: in bytes after the size is known, before that how many times. */
export function opened({ amounts }: Told) {
  if (amounts.opened || !amounts.grows) return between(amounts.opened, size);
  const [low, high] = amounts.grows;
  return `about ${low === high ? low : `${low} to ${high}`} times larger`;
}

export const rows = ({ about, amounts }: Told) =>
  !amounts.rows && about.rows
    ? `${count(about.rows)} in each file`
    : between(amounts.rows);

const steps: Record<string, string> = {
  "1m": "one for each minute",
  "5m": "one for every 5 minutes",
  "15m": "one for every 15 minutes",
  "1h": "one for each hour",
  "4h": "one for every 4 hours",
  "1d": "one for the whole day",
};
const each: Record<string, string> = {
  day: "one for each day",
  month: "one for each month",
  hour: "one for each hour",
  answer: "saved as they came",
  part: "in parts of the source",
};

/** Files, what is in each, and the rows in that. */
export function tiles({ about, amounts }: Told, step?: string) {
  const files = amounts.files;
  const what = about.each === "answer" ? "answer" : "file";
  return [
    [
      files
        ? `${count(files)} ${about.package} ${files === 1 ? what : what + "s"}`
        : `${about.package} ${what}s`,
      each[about.each],
    ],
    [`${about.holds} in each`, about.plain],
    about.rows
      ? [
          `${count(about.rows)} ${about.rows === 1 ? "row" : "rows"}`,
          (about.row.includes("bar") && step && steps[step]) || about.row,
        ]
      : ["Each row", about.row],
  ];
}

/** A time as a source counts it, in seconds or smaller, as a date a person can read. */
export function readable(value: string) {
  const number = Number(value);
  if (!/^\d{10}(\.\d+)?$|^\d{13}$|^\d{16}$|^\d{19}$/.test(value)) return value;
  const digits = value.split(".")[0].length;
  return new Date(number / 10 ** (digits - 13))
    .toISOString()
    .slice(0, 19)
    .replace("T", " ");
}

/** "First price, in USDT". A unit that is the time zone is only named. */
export const meaning = (means: string, unit?: string) =>
  !unit ? means : unit === "UTC" ? `${means}, UTC` : `${means}, in ${unit}`;

export const nothing = (known?: boolean) =>
  known
    ? "The source does not explain this column"
    : "We don’t know what this column means";
