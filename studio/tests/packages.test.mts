import { test } from "node:test";
import assert from "node:assert/strict";
import {
  compareVersions,
  parseRequirements,
  requirementName,
  savedRequirement,
  packageStatus,
  explainFailure,
  recentNames,
} from "../src/packages.ts";

test("requirement ranges survive splitting", () => {
  assert.deepEqual(parseRequirements("requests>=2.30,<3"), [
    "requests>=2.30,<3",
  ]);
  assert.deepEqual(
    parseRequirements("pandas numpy >= 2.0, polars<2\nscipy==1.15.0"),
    ["pandas", "numpy >= 2.0", "polars<2", "scipy==1.15.0"],
  );
  assert.deepEqual(parseRequirements("  "), []);
  assert.equal(requirementName("Py_YAML>=6"), "py-yaml");
});

test("versions order by PEP 440", () => {
  const ordered = [
    "1.0.dev1",
    "1.0a1",
    "1.0b2",
    "1.0rc1",
    "1.0",
    "1.0.post1",
    "1.2",
    "1.10",
    "2024.1",
    "1!0.1",
  ];
  assert.deepEqual([...ordered].reverse().sort(compareVersions), ordered);
  assert.equal(compareVersions("1.0", "1.0.0"), 0);
});

test("saved requirements match the exact distribution", () => {
  const requested = [
    "requests-toolbelt<2",
    "requests<3,>=2.30",
    "pandas==2.2.3",
  ];
  assert.deepEqual(savedRequirement(requested, "requests"), {
    exact: false,
    requirement: "requests<3,>=2.30",
  });
  assert.equal(savedRequirement(requested, "Pandas")?.exact, true);
  assert.equal(savedRequirement(["polars~=1.20"], "polars")?.exact, false);
  assert.equal(savedRequirement(requested, "request"), null);
});

test("suggestions say what is already installed or managed", () => {
  const installed = new Map([
    ["ruff", "0.17.3"],
    ["requests", "2.31.0"],
  ]);
  const managed = new Set(["ruff"]);
  assert.equal(
    packageStatus("Ruff", installed, managed),
    "Managed by FinThesis · 0.17.3",
  );
  assert.equal(
    packageStatus("requests", installed, managed),
    "Already installed · 2.31.0",
  );
  assert.equal(packageStatus("requests-toolbelt", installed, managed), null);
});

test("resolver output is summarised and kept as details", () => {
  for (const [output, summary] of [
    ["uv failed. No solution found when resolving dependencies", /conflict/],
    ["uv failed. zzz was not found in the package registry", /not found/],
    ["uv failed. torch has no usable wheels", /ready-built/],
    ["uv failed. error sending request for url", /could not be reached/],
    ["uv failed. network connectivity is disabled", /offline cache/],
    ["uv failed. No space left on device", /disk space/],
    ["uv failed. something new", /unexpectedly/],
  ] as const) {
    const explained = explainFailure(output);
    assert.match(explained.summary, summary);
    assert.equal(explained.detail, output);
  }
  const own = "Package preview expired. Review the changes again.";
  assert.deepEqual(explainFailure(own), { summary: own, detail: null });
});

test("recent selections are bounded names only", () => {
  assert.deepEqual(recentNames(null, ["NumPy", "numpy"]), ["numpy"]);
  assert.deepEqual(recentNames('["b","a"]', ["a"]), ["a", "b"]);
  assert.deepEqual(recentNames("not json", ["x"]), ["x"]);
  assert.deepEqual(recentNames('[1,"https://user:secret@host",{}]'), []);
  const many = Array.from({ length: 20 }, (_, i) => "p" + i);
  assert.equal(recentNames(null, many).length, 8);
});
