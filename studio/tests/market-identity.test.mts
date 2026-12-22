import assert from "node:assert/strict";
import { test } from "node:test";
import {
  compareNs,
  exactUtc,
  formatDataType,
  formatEventCount,
  formatExchange,
  formatMarketLabel,
  formatStreamTimestamp,
  groupCanonicalInstruments,
  sharedUtcDate,
  summarizeDataTypes,
  summarizeExchanges,
  summarizeMarkets,
} from "../src/marketIdentity.ts";

test("formatMarketLabel formats canonical combinations and missing metadata gracefully", () => {
  assert.equal(formatMarketLabel("spot", "spot"), "Spot");
  assert.equal(formatMarketLabel("linear", "perpetual"), "Linear perpetual");
  assert.equal(formatMarketLabel("inverse", "perpetual"), "Inverse perpetual");
  assert.equal(formatMarketLabel("linear", "future"), "Linear future");
  assert.equal(formatMarketLabel("inverse", "future"), "Inverse future");
  assert.equal(formatMarketLabel("option", "call"), "Option call");
  assert.equal(formatMarketLabel("equity", "equity"), "Equity");
  assert.equal(formatMarketLabel(null, null), "—");
  assert.equal(formatMarketLabel("", ""), "—");
  assert.equal(formatMarketLabel("linear", null), "Linear");
  assert.equal(formatMarketLabel(null, "perpetual"), "Perpetual");
  // Never infers margin eligibility
  assert.ok(
    !formatMarketLabel("spot", "spot").toLowerCase().includes("margin"),
  );
  assert.ok(
    !formatMarketLabel("linear", "perpetual").toLowerCase().includes("margin"),
  );
});

test("groupCanonicalInstruments separates markets, exchanges, linear/inverse, and expirations", () => {
  const grouped = groupCanonicalInstruments([
    // Same exchange & symbol, Spot vs Linear perpetual + Trades & Depth on Linear perpetual
    {
      instrument_id: "binance:spot:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "spot",
      instrument_type: "spot",
      kind: "trades",
    },
    {
      instrument_id: "binance:linear:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "linear",
      instrument_type: "perpetual",
      kind: "trades",
    },
    {
      instrument_id: "binance:linear:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "binance",
      market_category: "linear",
      instrument_type: "perpetual",
      kind: "depth",
    },
    // Same symbol on another exchange
    {
      instrument_id: "bybit:linear:BTCUSDT",
      symbol: "BTCUSDT",
      exchange: "bybit",
      market_category: "linear",
      instrument_type: "perpetual",
      kind: "trades",
    },
    // Inverse perpetual
    {
      instrument_id: "binance:inverse:BTCUSD_PERP",
      symbol: "BTCUSD_PERP",
      exchange: "binance",
      market_category: "inverse",
      instrument_type: "perpetual",
      kind: "depth",
    },
    // Two distinct expirations with identical display symbol fallback
    {
      instrument_id: "bybit:linear:BTCUSDT:2026-03-27",
      symbol: "BTCUSDT",
      exchange: "bybit",
      market_category: "linear",
      instrument_type: "future",
      kind: "trades",
    },
    {
      instrument_id: "bybit:linear:BTCUSDT:2026-06-26",
      symbol: "BTCUSDT",
      exchange: "bybit",
      market_category: "linear",
      instrument_type: "future",
      kind: "trades",
    },
  ]);

  // 6 distinct canonical instruments (Trades + Depth merged only on binance linear perpetual)
  assert.equal(grouped.length, 6);

  const binanceSpot = grouped.find(
    (g) => g.instrument_id === "binance:spot:BTCUSDT",
  )!;
  assert.equal(binanceSpot.market_label, "Spot");
  assert.deepEqual(binanceSpot.data_types, ["Trades"]);

  const binanceLinear = grouped.find(
    (g) => g.instrument_id === "binance:linear:BTCUSDT",
  )!;
  assert.equal(binanceLinear.market_label, "Linear perpetual");
  assert.deepEqual(binanceLinear.data_types, ["Depth", "Trades"]);

  const bybitLinear = grouped.find(
    (g) => g.instrument_id === "bybit:linear:BTCUSDT",
  )!;
  assert.equal(formatExchange(bybitLinear.exchange), "Bybit");
  assert.equal(bybitLinear.market_label, "Linear perpetual");

  const inverse = grouped.find(
    (g) => g.instrument_id === "binance:inverse:BTCUSD_PERP",
  )!;
  assert.equal(inverse.market_label, "Inverse perpetual");
  assert.deepEqual(inverse.data_types, ["Depth"]);

  const futures = grouped.filter((g) => g.instrument_type === "future");
  assert.equal(futures.length, 2);

  assert.equal(summarizeMarkets(grouped), "Spot, Linear, Inverse");
  assert.equal(summarizeExchanges(grouped), "Binance, Bybit");
  assert.equal(summarizeDataTypes(grouped), "Depth, Trades");
});

test("single-day vs multi-day and exact nanosecond precision preserve BigInt fidelity", () => {
  const t1 = "1767225600000000001"; // 2026-01-01 00:00:00.000000001Z
  const t2 = "1767225600000000002"; // 2026-01-01 00:00:00.000000002Z
  const nextDay = "1767312000000000000"; // 2026-01-02 00:00:00.000000000Z

  assert.equal(compareNs(t1, t2), -1);
  assert.equal(exactUtc(t1), "2026-01-01 00:00:00.000000001Z");
  assert.equal(exactUtc(t2), "2026-01-01 00:00:00.000000002Z");
  assert.notEqual(exactUtc(t1), exactUtc(t2));

  const singleDay = sharedUtcDate([t1, t2]);
  assert.equal(singleDay, "2026-01-01");
  assert.equal(formatStreamTimestamp(t1, singleDay), "00:00:00.000");

  const multiDay = sharedUtcDate([t1, nextDay]);
  assert.equal(multiDay, null);
  assert.equal(formatStreamTimestamp(t1, multiDay), "2026-01-01 00:00:00.000");
  assert.equal(
    formatStreamTimestamp(nextDay, multiDay),
    "2026-01-02 00:00:00.000",
  );
});

test("event counts keep missing distinct from zero and formatDataType normalizes aliases", () => {
  assert.equal(formatEventCount(null), "—");
  assert.equal(formatEventCount(undefined), "—");
  assert.equal(formatEventCount(""), "—");
  assert.equal(formatEventCount("0"), "0");
  assert.equal(formatEventCount(0), "0");
  assert.equal(formatEventCount("1234567"), "1,234,567");
  assert.equal(formatDataType("trade"), "Trades");
  assert.equal(formatDataType("trades"), "Trades");
  assert.equal(formatDataType("order_book_l2"), "Depth");
  assert.equal(formatDataType("depth"), "Depth");
  assert.equal(formatDataType(null), "—");
});
