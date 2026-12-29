/** What the Connect page works out on this computer. */

const LETTERS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789";

/** Twenty letters and digits in four groups, from the system's secure source. */
export function strongPassword(): string {
  // Numbers past the last whole round of the alphabet would favour its start.
  const fair = 256 - (256 % LETTERS.length);
  for (;;) {
    let found = "";
    for (const value of crypto.getRandomValues(new Uint8Array(64)))
      if (value < fair && found.length < 20)
        found += LETTERS[value % LETTERS.length];
    if (
      found.length === 20 &&
      /[a-z]/.test(found) &&
      /[A-Z]/.test(found) &&
      /\d/.test(found)
    )
      return found.replace(/(.{5})(?=.)/g, "$1-");
  }
}

/** Where to go back to: only a page of Studio itself. */
export const backTo = (value: string | null) =>
  value && /^\/[a-z]/.test(value) ? value : "";

const PAGES: Record<string, string> = {
  "get-data": "Get data",
  "my-data": "My data",
  instruments: "Instruments",
  "data-sources": "the source",
};
export const pageName = (path: string) =>
  PAGES[path.split(/[/?]/)[1] ?? ""] ?? "where you were";

/** The address that opens Connect for a source and remembers this place. */
export const connectPath = (source: string) =>
  "/connect?" +
  new URLSearchParams({
    source,
    back: location.pathname + location.search,
  }).toString();

/** A small first thing to get, through the page that already does it. */
export function firstStep(
  id: string,
  today = new Date(),
): { label: string; path: string } | undefined {
  const day = (back: number) =>
    new Date(today.getTime() - back * 86_400_000).toISOString().slice(0, 10);
  const range = { from: day(30), to: day(1) };
  const to = (page: string, values: Record<string, string>) =>
    page + "?" + new URLSearchParams(values).toString();
  return {
    databento: { label: "See a price", path: "/data-sources/databento" },
    alpaca: {
      label: "Get Apple",
      path: to("/get-data", {
        kind: "bars",
        i: "stock|AAPL",
        every: "1d",
        ...range,
      }),
    },
    massive: {
      label: "Try Apple",
      path: to("/data-sources/massive", {
        data: "bars-1d",
        find: "AAPL",
        ...range,
      }),
    },
    cryptohftdata: {
      label: "Get liquidations",
      path: to("/data-sources/cryptohftdata", { data: "liquidations" }),
    },
    fred: {
      label: "Get inflation",
      path: to("/get-data", { kind: "inflation" }),
    },
    bls: {
      label: "See inflation data",
      path: to("/get-data", { kind: "inflation" }),
    },
    cftc: { label: "Get positions", path: to("/get-data", { kind: "cot" }) },
    eia: {
      label: "Search OpenBB",
      path: to("/get-data", { kind: "all-openbb" }),
    },
    congress: {
      label: "Search OpenBB",
      path: to("/get-data", { kind: "all-openbb" }),
    },
    kalshi: { label: "Search Kalshi", path: "/data-sources/kalshi" },
  }[id];
}
