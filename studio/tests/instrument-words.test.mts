import assert from "node:assert/strict";
import { test } from "node:test";
import {
  called,
  fromPercent,
  read,
  searcher,
  toPercent,
  type Word,
} from "../src/instruments.ts";

const word = (key: string, label: string, about: string, names: string[]) =>
  ({
    key,
    label,
    about,
    topic: "Order types",
    exchange: "",
    originals: [{ exchange: "binance", label: "Binance", names }],
  }) as unknown as Word;

const words = [
  word("size_step", "Size step", "Order sizes go up by this amount", [
    "filters.LOT_SIZE.stepSize",
  ]),
  word(
    "trailing_stop",
    "Trailing stop",
    "A stop order that follows the price",
    ["allowTrailingStop"],
  ),
  word("max_leverage", "Maximum leverage", "How large a position can be", [
    "maxLeverage",
  ]),
];
const keys = (query: string) => searcher(words)(query).map((w) => w.key);

test("a detail is found by what it means, its name or the exchange's", () => {
  assert.equal(keys("stop order")[0], "trailing_stop");
  assert.deepEqual(keys("levrage"), ["max_leverage"]);
  assert.deepEqual(keys("lot size"), ["size_step"]);
  assert.deepEqual(keys("allowTrailingStop"), ["trailing_stop"]);
  // "stop" is written somewhere, so "step" is not taken for it.
  assert.deepEqual(keys("stop"), ["trailing_stop"]);
  assert.deepEqual(keys("zzzz"), []);
});

test("a percent box and the address say the same number", () => {
  assert.equal(toPercent("0.0002"), "0.02");
  assert.equal(fromPercent("0.02"), "0.0002");
  assert.equal(fromPercent("-5"), "-0.05");
  assert.equal(toPercent("1"), "100");
  assert.equal(fromPercent(""), "");
  assert.equal(fromPercent("abc"), "abc");
});

test("old links and saved names still name the same detail", () => {
  const view = read("f=option~is~call&sort=option");
  assert.equal(view.filters[0].key, "option_side");
  assert.equal(view.sort, "option_side");
  assert.equal(
    called("binance:allowTrailingStop", words, { binance: "Binance" }),
    "Trailing stop (Binance)",
  );
  assert.equal(called("size_step@BTC", words, {}), "Size step, BTC");
});
