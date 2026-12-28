import assert from "node:assert/strict";
import { test } from "node:test";
import {
  amount,
  choices,
  covers,
  dates,
  described,
  ends,
  grouped,
  joined,
  manyDates,
  matches,
  parts,
  readFilters,
  total,
  upTo,
  UNUSED,
  type Row,
} from "../src/myData.ts";

const run = (first: string, last: string) => ({ first, last });
const row = (id: string, more: Partial<Row> = {}): Row => ({
  id: "raw/" + id,
  name: id,
  market: "BTC/USDT perpetual",
  kind: "Trades",
  step: "",
  source: "binance",
  source_name: "Binance",
  instrument: "perpetual",
  first: "2026-01-01",
  last: "2026-01-10",
  original: [run("2026-01-01", "2026-01-10")],
  standard: [],
  known: true,
  days: 10,
  of: null,
  missing: [],
  nothing: [],
  deleted: [],
  bytes: 5e6,
  format: "original",
  state: "ready",
  projects: [],
  ...more,
});

const hole = row("hole", {
  original: [run("2026-01-01", "2026-01-03"), run("2026-01-06", "2026-01-10")],
  missing: [run("2026-01-04", "2026-01-05")],
  days: 8,
  of: 10,
  projects: [
    { id: "1", name: "Funding study" },
    { id: "2", name: "Night momentum" },
  ],
});
const stock = row("stock", {
  market: "AAPL",
  kind: "Bars",
  step: "1 day",
  source: "alpaca",
  source_name: "Alpaca",
  instrument: "stock",
  format: "converted",
  standard: [run("2025-06-01", "2026-02-01")],
  first: "2025-06-01",
  last: "2026-02-01",
  bytes: 9e9,
  state: "missing",
});
const mine = row("mine", {
  market: "My recording",
  kind: "Order book",
  source: "my-files",
  source_name: "My files",
  instrument: "",
  original: [],
  first: null,
  last: null,
  known: false,
  days: null,
  format: "partly",
  state: "changed",
});
const rows = [hole, stock, mine];
const names = (list: Row[]) => list.map((r) => r.name);
const only = (query: string) =>
  names(rows.filter((r) => matches(r, readFilters(query))));

test("every filter alone and together", () => {
  assert.deepEqual(only(""), ["hole", "stock", "mine"]);
  assert.deepEqual(only("?q=btc trades"), ["hole"]);
  assert.deepEqual(only("?kind=Bars"), ["stock"]);
  assert.deepEqual(only("?source=my-files"), ["mine"]);
  assert.deepEqual(only("?project=Funding+study"), ["hole"]);
  assert.deepEqual(only("?project=Not+used+yet"), ["stock", "mine"]);
  assert.deepEqual(only("?format=original"), ["hole"]);
  assert.deepEqual(only("?format=partly"), ["mine"]);
  assert.deepEqual(only("?format=converted"), ["stock"]);
  assert.deepEqual(only("?state=gaps"), ["hole"]);
  assert.deepEqual(only("?state=missing"), ["stock"]);
  assert.deepEqual(only("?state=changed"), ["mine"]);
  assert.deepEqual(only("?state=complete"), []);
  assert.deepEqual(only("?type=stock"), ["stock"]);
  assert.deepEqual(only("?day=2026-01-04"), ["stock"]);
  assert.deepEqual(only("?day=2026-01-03"), ["hole", "stock"]);
  assert.deepEqual(only("?day=2026-01-03&source=binance&state=gaps"), ["hole"]);
  assert.deepEqual(only("?day=2026-01-03&type=stock&q=trades"), []);
});

test("only values that exist are offered", () => {
  const found = choices(rows);
  const values = (list: [string, string][]) => list.map(([value]) => value);
  assert.deepEqual(values(found.state), ["gaps", "missing", "changed"]);
  assert.deepEqual(values(found.type), ["perpetual", "stock"]);
  assert.deepEqual(values(found.project), [
    "Funding study",
    "Night momentum",
    UNUSED,
  ]);
  assert.deepEqual(choices([hole]).format, [["original", "Original only"]]);
  assert.ok(!values(choices([hole]).project).includes(UNUSED));
});

test("groups, and a set used in two projects is under both", () => {
  const by = (
    ...args: Parameters<typeof grouped> extends [unknown, ...infer R]
      ? R
      : never
  ) => grouped(rows, ...args).map((g) => [g.name, names(g.rows)]);
  assert.deepEqual(by("project", "name"), [
    ["Funding study", ["hole"]],
    ["Night momentum", ["hole"]],
    [UNUSED, ["stock", "mine"]],
  ]);
  assert.deepEqual(
    by("market", "name").map(([name]) => name),
    ["AAPL", "BTC/USDT perpetual", "My recording"],
  );
  assert.equal(by("source", "biggest")[0][0], "Alpaca");
  assert.equal(by("kind", "newest")[0][0], "Bars");
  assert.equal(by("kind", "newest")[2][0], "Order book");
  const cut = upTo(grouped(rows, "project", "name"), 3);
  assert.deepEqual(names(cut[2].rows), ["stock"]);
});

test("lines are relative to the days the user has", () => {
  assert.deepEqual(parts(hole.missing, "2026-01-01", "2026-01-10"), [
    { left: 30, width: 20 },
  ]);
  const many = Array.from({ length: 1000 }, (_, i) => {
    const day = new Date(Date.UTC(2020, 0, 1 + 2 * i))
      .toISOString()
      .slice(0, 10);
    return run(day, day);
  });
  assert.ok(joined(many).length <= 200);
  assert.equal(joined(many).at(-1)!.last, many.at(-1)!.last);
  assert.equal(total(many), 1000);
});

test("words", () => {
  assert.equal(covers(hole), "8 of 10 days");
  assert.equal(covers(row("x")), "10 days");
  assert.equal(covers(mine), "Dates unknown");
  assert.equal(
    covers({ ...row("x"), days: null }),
    "1 Jan 2026 to 10 Jan 2026",
  );
  assert.deepEqual(ends(hole, new Date("2026-05-01")), ["1 Jan", "10 Jan"]);
  assert.deepEqual(ends(hole, new Date("2027-05-01")), [
    "1 Jan 2026",
    "10 Jan 2026",
  ]);
  assert.deepEqual(ends(stock, new Date("2026-05-01"))![0], "1 Jun 2025");
  assert.equal(dates(run("2026-03-14", "2026-03-15")), "14 and 15 March 2026");
  assert.equal(dates(run("2026-02-01", "2026-02-28")), "February 2026");
  assert.equal(dates(run("2026-03-01", "2026-03-31")), "March 2026");
  assert.equal(dates(run("2026-02-28", "2026-02-28")), "28 February 2026");
  assert.equal(
    dates(run("2026-01-01", "2026-06-30")),
    "1 January to 30 June 2026",
  );
  assert.equal(
    dates(run("2025-12-31", "2026-01-01")),
    "31 December 2025 to 1 January 2026",
  );
  assert.match(
    manyDates(Array(6).fill(run("2026-02-01", "2026-02-01"))),
    /2 more/,
  );
  assert.deepEqual([1, 38e6, 21.4e9, 2e12].map(amount), [
    "under 2 MB",
    "38 MB",
    "21.4 GB",
    "2.0 TB",
  ]);
  // What the colours say is also said in words.
  assert.equal(
    described(hole),
    "BTC/USDT perpetual, Trades, Binance, 8 of 10 days, 1 to 10 January 2026, 2 days missing, Original only, 5 MB",
  );
});
