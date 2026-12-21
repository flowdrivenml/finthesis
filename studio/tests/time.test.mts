import { test } from "node:test";
import assert from "node:assert/strict";
import { utc, interval, asNs } from "../src/time.ts";
test("adjacent timestamps remain distinct through UTC display, editing and transmission", () => {
  const start = "1793059200000000001",
    end = "1793059200000000002";
  assert.deepEqual(interval(utc(start), utc(end)), { start, end });
  assert.equal(asNs(utc("-1")), "-1");
  assert.equal(asNs(""), null);
  assert.throws(() => interval(start, start));
  assert.throws(() => asNs("2026-02-31 00:00:00"));
});
