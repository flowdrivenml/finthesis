import assert from "node:assert/strict";
import { test } from "node:test";
import {
  between,
  meaning,
  nothing,
  opened,
  readable,
  rows,
  size,
  tiles,
  type Told,
} from "../src/inside.ts";

const told = (about: object, amounts: object) =>
  ({ about, amounts }) as unknown as Told;

test("unsure numbers are ranges in round words, certain ones exact", () => {
  assert.equal(between(null), "known after the download");
  assert.equal(between({ low: 43_200, high: 43_200 }), "43,200");
  assert.equal(between({ low: 1, high: 1 }), "1");
  assert.equal(
    between({ low: 4_381_231, high: 8_912_000 }),
    "about 4.4 to 8.9 million",
  );
  assert.equal(
    between({ low: 999_999, high: 1.52e9 }),
    "about 1 million to 1.5 billion",
  );
  assert.equal(
    between({ low: 12_345, high: 67_890 }),
    "about 12,000 to 68,000",
  );
  assert.equal(between({ low: 0, high: 0 }), "0");
  assert.equal(
    between({ low: 9.1e6, high: 1.62e7 }, size),
    "about 9.1 to 16 MB",
  );
  assert.equal(
    between({ low: 9e8, high: 1.6e9 }, size),
    "about 900 MB to 1.6 GB",
  );
  assert.equal(between({ low: 1.61e7, high: 1.62e7 }, size), "about 16 MB");
});

test("before the size is known, only what is certain is said", () => {
  const bars = told({ rows: 1440 }, { grows: [2.6, 4], opened: null });
  assert.equal(opened(bars), "about 2.6 to 4 times larger");
  assert.equal(rows(bars), "1,440 in each file");
  const unknown = told({ rows: null }, { grows: null });
  assert.equal(opened(unknown), "known after the download");
  assert.equal(rows(unknown), "known after the download");
});

test("files, what is in each, and one row", () => {
  const about = {
    package: "ZIP",
    each: "day",
    holds: "1 CSV",
    plain: "a table in plain text",
    row: "one bar",
    rows: 1440,
  };
  assert.deepEqual(tiles(told(about, { files: 30 }), "1m"), [
    ["30 ZIP files", "one for each day"],
    ["1 CSV in each", "a table in plain text"],
    ["1,440 rows", "one for each minute"],
  ]);
  assert.equal(tiles(told(about, { files: 1 }), "1m")[0][0], "1 ZIP file");
  const trades = { ...about, rows: null, row: "one trade" };
  assert.deepEqual(tiles(told(trades, { files: null }), "1m"), [
    ["ZIP files", "one for each day"],
    ["1 CSV in each", "a table in plain text"],
    ["Each row", "one trade"],
  ]);
});

test("a column in words", () => {
  assert.equal(meaning("First price", "USDT"), "First price, in USDT");
  assert.equal(meaning("When it happened", "UTC"), "When it happened, UTC");
  assert.equal(meaning("Number of trades", ""), "Number of trades");
  assert.notEqual(nothing(true), nothing(false));
});

test("times of every unit can be read", () => {
  for (const value of [
    "1797724800",
    "1797724800.924",
    "1797724800000",
    "1797724800000000",
    "1797724800000000000",
  ])
    assert.equal(readable(value), "2026-12-20 00:00:00", value);
  assert.equal(readable("2026-12-20 00:00:00"), "2026-12-20 00:00:00");
  assert.equal(readable("12"), "12");
});
