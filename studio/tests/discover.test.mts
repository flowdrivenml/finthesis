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
  within,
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

test("a section narrows chosen categories and never broadens them", () => {
  const fixed = { specializations: ["s"], categories: ["a", "b"] };
  const chosen = (categories: string[], category_mode: "any" | "all" = "any") =>
    within({ ...emptyFilters(), categories, category_mode }, fixed).categories;
  assert.deepEqual(chosen([]), ["a", "b"]);
  assert.deepEqual(chosen(["b", "z"]), ["b"]);
  assert.deepEqual(chosen(["z"]), ["none-of-these"]);
  assert.deepEqual(chosen(["b", "z"], "all"), ["none-of-these"]);
  assert.deepEqual(within(emptyFilters(), fixed).specializations, ["s"]);
  assert.equal(within(emptyFilters(), undefined).categories.length, 0);
});

test("the specialization filter survives the address bar", () => {
  const filters = { ...emptyFilters(), specializations: ["hft", "fpga"] };
  assert.equal(toParams(filters), "?for=hft&for=fpga");
  assert.deepEqual(fromParams(toParams(filters)).filters, filters);
});
