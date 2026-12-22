import { test } from "node:test";
import assert from "node:assert/strict";
import {
  presetRange,
  activePreset,
  describeDuration,
  parsePeriodInput,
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
