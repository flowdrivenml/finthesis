import { test } from "node:test";
import assert from "node:assert/strict";
import {
  compareVersions,
  parseRequirements,
  requirementName,
  savedRequirement,
  packageStatus,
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
