import assert from "node:assert/strict";
import { test } from "node:test";
import {
  askedWith,
  days,
  getLabel,
  next,
  ranges,
  size,
  standardOf,
  totals,
  type Check,
  type Line,
  type Plan,
} from "../src/order.ts";

const at = (day: string) => Date.parse(day + "T12:00:00Z");
const named = (now: string) =>
  Object.fromEntries(
    ranges(at(now)).map((r) => [r.name, r.first + " " + r.last]),
  );

test("the quick dates end yesterday and know their months", () => {
  assert.deepEqual(named("2026-07-28"), {
    "One day": "2026-07-27 2026-07-27",
    "Last 7 days": "2026-07-21 2026-07-27",
    "Last 30 days": "2026-06-28 2026-07-27",
    "Last month": "2026-06-01 2026-06-30",
    "This year": "2026-01-01 2026-07-27",
  });
  // A leap year, a common year, and the first day of a month.
  assert.equal(named("2024-03-01")["Last month"], "2024-02-01 2024-02-29");
  assert.equal(named("2024-03-01")["One day"], "2024-02-29 2024-02-29");
  assert.equal(named("2025-03-31")["Last month"], "2025-02-01 2025-02-28");
  // On 1 January nothing of this year is over.
  assert.equal(named("2026-01-01")["This year"], undefined);
  assert.equal(named("2026-01-01")["Last month"], "2025-12-01 2025-12-31");
  assert.equal(named("2026-01-02")["This year"], "2026-01-01 2026-01-01");
});

const line = (more: Partial<Line> = {}): Line => ({
  item: 0,
  label: "BTC/USDT, Binance",
  kind: "trades",
  name: "Trades",
  source: "binance",
  source_name: "Binance",
  state: "get",
  wanted: 30,
  here: 0,
  why: "",
  note: "",
  size: "",
  bytes: null,
  exact: true,
  days: null,
  newest: null,
  said: "",
  standard: "",
  unmade: 0,
  only: "",
  standard_bytes: 0,
  ...more,
});

test("a line says what is here and never makes up a size", () => {
  assert.equal(days(line({ here: 14 })), "16 days. You already have 14");
  assert.equal(days(line({ wanted: 1 })), "1 day");
  assert.equal(
    days(line({ state: "here", here: 30 })),
    "You already have it all",
  );
  assert.equal(size(line({ state: "here" })), "✓");
  assert.equal(size(line()), "");
  assert.equal(size(line({ size: "unknown" })), "Size unknown");
  assert.equal(size(line({ size: "known", bytes: 2.1e9 })), "2.1 GB");
  assert.equal(
    size(line({ size: "known", bytes: 2.1e9, exact: false })),
    "about 2.1 GB",
  );
  assert.equal(
    size(line({ size: "known", bytes: 900, exact: false })),
    "under 1 MB",
  );
  assert.equal(size(line({ size: "nothing", bytes: 0 })), "Nothing");
  assert.equal(
    days(line({ size: "known", days: 28 })),
    "30 days. The source has 28 of these 30",
  );
});

test("many lines become one total for each kind", () => {
  const found = totals([
    line({ size: "known", bytes: 1e9 }),
    line({ item: 1, size: "known", bytes: 2e9, exact: false }),
    line({ item: 2, size: "unknown" }),
    line({ kind: "funding", name: "Funding", state: "none" }),
  ]);
  assert.deepEqual(
    found.map((f) => [f.name, f.text, f.size]),
    [
      ["Trades", "3 to get", "about 3.0 GB, 1 of unknown size"],
      ["Funding", "1 without it", ""],
    ],
  );
});

const plan = (...lines: Line[]) => ({ problem: "", lines }) as unknown as Plan;
const check = (more: Partial<Check>): Check => ({
  id: "a",
  state: "done",
  lines: [line({ size: "known", bytes: 1e9 })],
  inside: [],
  bytes: 1e9,
  standard_bytes: 0,
  exact: true,
  unknown: 0,
  fits: true,
  free: 1e11,
  ...more,
});

test("the big button never gets before the size was asked", () => {
  assert.equal(next(undefined), "nothing");
  assert.equal(next(plan()), "nothing");
  assert.equal(next(plan(line({ state: "none" }))), "nothing");
  assert.equal(next(plan(line())), "check");
  assert.equal(next(plan(line({ state: "here" }))), "use");
  assert.equal(next(plan(line()), check({ state: "running" })), "wait");
  assert.equal(next(plan(line()), check({ state: "stopped" })), "check");
  assert.equal(next(plan(line()), check({})), "get");
  assert.equal(next(plan(line()), check({ fits: false })), "nothing");
  const none = check({ lines: [line({ size: "nothing" })], bytes: 0 });
  assert.equal(next(plan(line()), none), "nothing");
  assert.equal(getLabel(check({ bytes: 2.1e9 })), "Get 2.1 GB");
  assert.equal(getLabel(check({ bytes: 900 })), "Get it, under 1 MB");
  assert.equal(
    getLabel(check({ exact: false, unknown: 1 })),
    "Get about 1.0 GB, and 1 of unknown size",
  );
  assert.equal(
    getLabel(check({ bytes: 0, unknown: 1 })),
    "Get it, size unknown",
  );
});

test("a dataset is asked for as before", () => {
  assert.deepEqual(askedWith("/get-data?kind=bars&every=1h"), {
    kind: "bars",
    interval: "1h",
  });
});

test("the Standard format of what is here is made without a download", () => {
  const here = line({ state: "here", here: 30, standard: "ready", unmade: 4 });
  assert.equal(next(plan(here)), "use");
  assert.equal(next(plan(here), undefined, true), "check");
  const asked = check({ lines: [here], bytes: 0, standard_bytes: 2e7 });
  assert.equal(next(plan(here), asked, true), "get");
  assert.equal(getLabel(asked), "Make the Standard format");
  assert.equal(next(plan({ ...here, unmade: 0 }), undefined, true), "use");

  assert.equal(
    standardOf(here, false),
    "4 days here without the Standard format",
  );
  const more = { ...here, standard_bytes: 2e7 };
  assert.equal(
    standardOf(more, true),
    "The Standard format needs about 20 MB more",
  );
  assert.equal(standardOf(line(), true), "");
});
