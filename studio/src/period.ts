export type PeriodPreset =
  "1D" | "7D" | "30D" | "90D" | "1Y" | "YTD" | "Custom";

const DAY_MS = 86_400_000;

export function startOfUtcDay(now: Date): Date {
  return new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()),
  );
}

function lastDayOfMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
}

function subtractMonths(date: Date, months: number): Date {
  const total = date.getUTCFullYear() * 12 + date.getUTCMonth() - months;
  const year = Math.floor(total / 12);
  const month = ((total % 12) + 12) % 12;
  const day = Math.min(date.getUTCDate(), lastDayOfMonth(year, month));
  return new Date(Date.UTC(year, month, day));
}

export function presetRange(
  preset: Exclude<PeriodPreset, "Custom">,
  now: Date,
): { start: string; end: string } {
  const end = startOfUtcDay(now);
  let start: Date;
  switch (preset) {
    case "1D":
      start = new Date(end.getTime() - DAY_MS);
      break;
    case "7D":
      start = new Date(end.getTime() - 7 * DAY_MS);
      break;
    case "30D":
      start = new Date(end.getTime() - 30 * DAY_MS);
      break;
    case "90D":
      start = new Date(end.getTime() - 90 * DAY_MS);
      break;
    case "1Y":
      start = subtractMonths(end, 12);
      break;
    case "YTD":
      start = new Date(Date.UTC(end.getUTCFullYear(), 0, 1));
      break;
  }
  return {
    start: start.toISOString().replace(/\.\d{3}Z$/, "Z"),
    end: end.toISOString().replace(/\.\d{3}Z$/, "Z"),
  };
}

export function activePreset(
  start: string,
  end: string,
  now: Date,
): PeriodPreset {
  for (const preset of ["1D", "7D", "30D", "90D", "1Y", "YTD"] as const) {
    const range = presetRange(preset, now);
    // Compare instants: the recipe may spell the same UTC time differently.
    if (
      Date.parse(range.start) === Date.parse(start) &&
      Date.parse(range.end) === Date.parse(end)
    )
      return preset;
  }
  return "Custom";
}

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

export function formatPeriodDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  const fraction =
    value.match(/T\d{2}:\d{2}:\d{2}(\.\d+)?/)?.[1]?.replace(/0+$/, "") ?? "";
  const seconds = date.getUTCSeconds();
  const clock = `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}${seconds || fraction ? `:${pad(seconds)}${fraction}` : ""}`;
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()} ${clock}`;
}

export function toDatetimeLocal(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}T${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())}`;
}

export function fromDatetimeLocal(value: string): string {
  if (!value) return "";
  const timeParts = value.split("T")[1]?.split(":") ?? [];
  return timeParts.length === 2 ? value + ":00Z" : value + "Z";
}

export function parsePeriodInput(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return trimmed + "T00:00:00Z";
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(trimmed)) return trimmed + ":00Z";
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(trimmed))
    return trimmed + "Z";
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/.test(trimmed))
    return trimmed;
  return null;
}

/**
 * Read the two visible inputs as one interval. An input still showing the saved
 * value keeps the saved text, so its precision is not lost.
 */
export function readInterval(
  startInput: string,
  endInput: string,
  savedStart: string,
  savedEnd: string,
): { start: string; end: string; error: string | null } {
  const read = (input: string, saved: string) =>
    input && input === toDatetimeLocal(saved) ? saved : parsePeriodInput(input);
  const start = read(startInput, savedStart);
  const end = read(endInput, savedEnd);
  const invalid = !start ? "start" : !end ? "end" : null;
  const error = invalid
    ? `Enter a valid UTC date for ${invalid}, for example 2026-10-27T00:00.`
    : Date.parse(end!) <= Date.parse(start!)
      ? "End must be after start. End is exclusive."
      : null;
  return { start: start ?? "", end: end ?? "", error };
}

export function describeDuration(start: string, end: string): string | null {
  const a = new Date(start);
  const b = new Date(end);
  if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime()) || b <= a)
    return null;
  const ms = b.getTime() - a.getTime();
  if (ms < DAY_MS) {
    const minutes = Math.floor(ms / 60_000);
    if (minutes < 1) return `${ms / 1000} seconds`;
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours
      ? `${hours} hour${hours === 1 ? "" : "s"}${rest ? ` and ${rest} minute${rest === 1 ? "" : "s"}` : ""}`
      : `${minutes} minute${minutes === 1 ? "" : "s"}`;
  }
  let years = b.getUTCFullYear() - a.getUTCFullYear();
  let months = b.getUTCMonth() - a.getUTCMonth();
  let days = b.getUTCDate() - a.getUTCDate();
  if (days < 0) {
    months -= 1;
    days += lastDayOfMonth(b.getUTCFullYear(), b.getUTCMonth() - 1);
  }
  if (months < 0) {
    years -= 1;
    months += 12;
  }
  const parts: string[] = [];
  if (years) parts.push(`${years} year${years === 1 ? "" : "s"}`);
  if (months) parts.push(`${months} month${months === 1 ? "" : "s"}`);
  if (days) parts.push(`${days} day${days === 1 ? "" : "s"}`);
  return parts.join(" and ") || "0 days";
}

export type ArchiveScope = { exchange: string; dataType: string };

/**
 * Expected files per provider layout, before remote discovery. Returns null when
 * the layout does not allow an honest estimate (for example UTC+8 day files).
 */
export function estimateArchives(
  requests: ArchiveScope[],
  start: string,
  end: string,
): number | null {
  const from = Date.parse(start);
  const to = Date.parse(end);
  if (!requests.length || !(to > from)) return null;
  const spanned = (size: number) =>
    Math.ceil(to / size) - Math.floor(from / size);
  const first = new Date(from);
  const last = new Date(to - 1);
  const months =
    (last.getUTCFullYear() - first.getUTCFullYear()) * 12 +
    last.getUTCMonth() -
    first.getUTCMonth() +
    1;
  let total = 0;
  for (const request of requests) {
    if (request.exchange === "bybit" || request.exchange === "binance")
      total += spanned(DAY_MS);
    else if (request.exchange === "gateio")
      total +=
        request.dataType === "order_book_l2" ? spanned(3_600_000) : months;
    else return null;
  }
  return total;
}
