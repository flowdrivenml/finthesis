import { test } from "node:test";
import assert from "node:assert/strict";
import {
  presetRange,
  activePreset,
  readInterval,
  describeDuration,
  parsePeriodInput,
  estimateArchives,
  formatPeriodDate,
  toDatetimeLocal,
  fromDatetimeLocal,
} from "../src/period.ts";

const now = new Date("2026-10-27T15:30:00Z");

test("day presets end at the start of the current UTC day", () => {
  assert.deepEqual(presetRange("7D", now), {
    start: "2026-10-20T00:00:00Z",
    end: "2026-10-27T00:00:00Z",
  });
  assert.deepEqual(presetRange("30D", now), {
    start: "2026-09-27T00:00:00Z",
    end: "2026-10-27T00:00:00Z",
  });
  assert.deepEqual(presetRange("90D", now), {
    start: "2026-07-29T00:00:00Z",
    end: "2026-10-27T00:00:00Z",
  });
});

test("1Y subtracts twelve calendar months across a leap day", () => {
  assert.deepEqual(presetRange("1Y", new Date("2024-02-29T10:00:00Z")), {
    start: "2023-02-28T00:00:00Z",
    end: "2024-02-29T00:00:00Z",
  });
  assert.deepEqual(presetRange("1Y", now), {
    start: "2025-10-27T00:00:00Z",
    end: "2026-10-27T00:00:00Z",
  });
});

test("YTD starts at the beginning of the current UTC year", () => {
  assert.deepEqual(presetRange("YTD", now), {
    start: "2026-01-01T00:00:00Z",
    end: "2026-10-27T00:00:00Z",
  });
});

test("activePreset detects presets and falls back to Custom", () => {
  const range = presetRange("30D", now);
  assert.equal(activePreset(range.start, range.end, now), "30D");
  assert.equal(
    activePreset("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", now),
    "Custom",
  );
});

test("describeDuration handles hours, days, months and years", () => {
  assert.equal(
    describeDuration("2026-10-27T00:00:00Z", "2026-10-27T06:00:00Z"),
    "6 hours",
  );
  assert.equal(
    describeDuration("2026-10-20T00:00:00Z", "2026-10-27T00:00:00Z"),
    "7 days",
  );
  assert.equal(
    describeDuration("2025-10-27T00:00:00Z", "2026-10-27T00:00:00Z"),
    "1 year",
  );
  assert.equal(
    describeDuration("2025-07-27T00:00:00Z", "2026-10-27T00:00:00Z"),
    "1 year and 3 months",
  );
  assert.equal(
    describeDuration("2026-10-27T00:00:00Z", "2026-10-27T00:00:00Z"),
    null,
  );
  assert.equal(
    describeDuration("2026-10-28T00:00:00Z", "2026-10-27T00:00:00Z"),
    null,
  );
});

test("parsePeriodInput preserves precision and rejects invalid input", () => {
  assert.equal(parsePeriodInput("2026-10-27"), "2026-10-27T00:00:00Z");
  assert.equal(parsePeriodInput("2026-10-27T05:30"), "2026-10-27T05:30:00Z");
  assert.equal(
    parsePeriodInput("2026-10-27T05:30:15.123456Z"),
    "2026-10-27T05:30:15.123456Z",
  );
  assert.equal(parsePeriodInput("27 Oct 2026"), null);
  assert.equal(parsePeriodInput(""), null);
});

test("datetime-local round trip preserves UTC wall time", () => {
  const iso = "2026-10-27T05:30:15Z";
  assert.equal(toDatetimeLocal(iso), "2026-10-27T05:30:15");
  assert.equal(fromDatetimeLocal(toDatetimeLocal(iso)), iso);
  assert.equal(formatPeriodDate(iso), "27 Oct 2026 05:30:15");
  assert.equal(
    formatPeriodDate("2026-10-27T05:30:15.123456Z"),
    "27 Oct 2026 05:30:15.123456",
  );
});

test("1D selects the last complete UTC day across boundaries and zones", () => {
  const zone = process.env.TZ;
  try {
    for (const tz of ["UTC", "Pacific/Auckland", "America/New_York"]) {
      process.env.TZ = tz;
      for (const [now, start, end] of [
        ["2026-12-22T00:00:00Z", "2026-12-21", "2026-12-22"],
        ["2026-03-01T10:00:00Z", "2026-02-28", "2026-03-01"],
        ["2028-03-01T00:00:00Z", "2028-02-29", "2028-03-01"],
        ["2027-01-01T23:59:59Z", "2026-12-31", "2027-01-01"],
        ["2026-03-09T12:00:00Z", "2026-03-08", "2026-03-09"],
      ]) {
        const range = presetRange("1D", new Date(now));
        assert.deepEqual(range, {
          start: start + "T00:00:00Z",
          end: end + "T00:00:00Z",
        });
        assert.equal(activePreset(range.start, range.end, new Date(now)), "1D");
      }
    }
  } finally {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  }
});

test("archive estimates follow provider file layouts", () => {
  const start = "2026-12-20T00:00:00Z";
  const end = "2026-12-21T00:00:00Z";
  const both = (exchange: string) =>
    ["trades", "order_book_l2"].map((dataType) => ({ exchange, dataType }));
  assert.equal(estimateArchives(both("bybit"), start, end), 2);
  assert.equal(estimateArchives(both("gateio"), start, end), 25);
  assert.equal(estimateArchives(both("okx"), start, end), null);
  assert.equal(
    estimateArchives(both("bybit"), "2026-12-01T00:00:00Z", end),
    40,
  );
});

test("equivalent UTC spellings are one instant in every browser time zone", () => {
  const before = process.env.TZ;
  try {
    for (const zone of ["UTC", "Pacific/Kiritimati", "America/St_Johns"]) {
      process.env.TZ = zone;
      const saved = "2026-10-27T02:00:00+02:00";
      const end = "2026-10-28T00:00:00.000Z";
      // Untouched inputs keep the saved text; times are read as UTC.
      assert.equal(toDatetimeLocal(saved), "2026-10-27T00:00:00", zone);
      const kept = readInterval(
        toDatetimeLocal(saved),
        toDatetimeLocal(end),
        saved,
        end,
      );
      assert.deepEqual(kept, { start: saved, end, error: null }, zone);
      // The same instant in two spellings is an empty interval, not a range.
      const same = readInterval(
        toDatetimeLocal(saved),
        "2026-10-27T00:00",
        saved,
        end,
      );
      assert.match(same.error ?? "", /after start/, zone);
    }
  } finally {
    if (before === undefined) delete process.env.TZ;
    else process.env.TZ = before;
  }
});
