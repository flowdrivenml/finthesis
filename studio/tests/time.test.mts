import { test } from "node:test";
import assert from "node:assert/strict";
import { utc, interval, asNs, coverageBounds } from "../src/time.ts";
test("adjacent timestamps remain distinct through UTC display, editing and transmission", () => {
  const start = "1793059200000000001",
    end = "1793059200000000002";
  assert.deepEqual(interval(utc(start), utc(end)), { start, end });
  assert.equal(asNs(utc("-1")), "-1");
  assert.equal(asNs(""), null);
  assert.throws(() => interval(start, start));
  assert.throws(() => asNs("2026-02-31 00:00:00"));
});

test("coverage keeps the requested exclusive end and includes the last observed nanosecond", () => {
  const request = {
    a: "1793059200000000000",
    b: "1793318400000000000",
    exclusiveEnd: true,
  };
  const observed = { a: "1793102400000000000", b: "1793275200002000000" };
  assert.equal(coverageBounds([request, observed]).max, BigInt(request.b));
  assert.equal(coverageBounds([observed]).max, BigInt(observed.b) + 1n);
  assert.deepEqual(coverageBounds([{ a: "-1", b: "-1" }]), {
    min: -1n,
    max: 0n,
    available: true,
  });
  assert.equal(coverageBounds([]).available, false);
});
