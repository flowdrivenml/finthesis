import assert from "node:assert/strict";
import test from "node:test";
import {
  ago,
  chips,
  emptyFilters,
  fromParams,
  growth,
  toParams,
  toggle,
} from "../src/discover/model.ts";

test("filters survive the address bar", () => {
  const filters = {
    ...emptyFilters(),
    q: "order book",
    categories: ["market-microstructure", "low-latency"],
    category_mode: "all" as const,
    languages: ["C++", "Rust"],
    min_stars: 50,
    updated_within: 180,
    sort: "forks" as const,
  };
  assert.deepEqual(fromParams(toParams(filters, 3)), { filters, page: 3 });
  assert.equal(toParams(emptyFilters()), "");
});

test("unknown values from a link are ignored, never evaluated", () => {
  const { filters, page } = fromParams(
    "?type=virus&package=installed&sort=__proto__x&stars=-4&page=abc",
  );
  assert.deepEqual(filters.types, []);
  assert.deepEqual(filters.packages, ["installed"]);
  assert.equal(filters.sort, null);
  assert.equal(filters.min_stars, 0);
  assert.equal(page, 1);
});

test("each chip removes only its own condition", () => {
  const filters = {
    ...emptyFilters(),
    languages: ["Rust", "Python"],
    min_stars: 100,
  };
  const result = chips(filters, new Map());
  assert.deepEqual(
    result.map((c) => c.label),
    ["Rust", "Python", "100+ stars"],
  );
  assert.deepEqual(result[0].remove.languages, ["Python"]);
  assert.equal(result[0].remove.min_stars, 100);
});

test("unknown growth differs from no growth and from decline", () => {
  assert.equal(growth(null), "—");
  assert.equal(growth(0), "±0");
  assert.equal(growth(12), "+12");
  assert.equal(growth(-1500), "−1.5K");
  assert.equal(ago(null), "Unknown");
  assert.deepEqual(toggle(["a"], "a"), []);
});
