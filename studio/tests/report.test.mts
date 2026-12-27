import assert from "node:assert/strict";
import test from "node:test";
import {
  clean,
  cleanError,
  environment,
  link,
  LINK_LIMIT,
  type Report,
} from "../src/report.ts";

const report: Report = {
  kind: "problem",
  title: "Chart is empty",
  happened: "Nothing was drawn",
  expected: "A chart",
  steps: "1. Open Datasets",
  details: "FinThesis 1.0 · Linux · Firefox 140 · Datasets page",
};

test("paths, file names, addresses and keys are removed", () => {
  for (const private_ of [
    "/home/someone/work/data/raw",
    "~/secrets/keys",
    "C:\\Users\\someone\\data",
    "./research/mine",
    "data/raw/bybit/file",
    "trades_2026.csv",
    "my_study.ipynb",
    "someone@example.com",
    "ghp_0123456789abcdefghij",
    "api_key=abc123",
    "Bearer abc.def",
    "3f2b8c1a9d4e4f6a8b7c6d5e4f3a2b1c",
    "<workspace>/research/alpha",
  ]) {
    const out = clean(`Failed at ${private_} today`);
    assert.ok(!out.includes(private_), `${private_} -> ${out}`);
    assert.ok(out.startsWith("Failed at") && out.endsWith("today"), out);
  }
  assert.equal(
    clean("Bid and/or ask are 1.5 apart"),
    "Bid and/or ask are 1.5 apart",
  );
});

test("error messages also lose quoted text and known names", () => {
  const out = cleanError(
    "Project liquidity research can't open 'BTC study' for alpha-desk.",
    ["liquidity research", "alpha-desk", "1"],
  );
  assert.equal(out, "Project <name> can't open '…' for <name>.");
});

test("the added details name the system, browser and page only", () => {
  const agent =
    "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0";
  assert.equal(
    environment("1.0", agent, "Datasets"),
    "FinThesis 1.0 · Linux · Firefox 140 · Datasets page",
  );
});

test("each kind fills the fields of its GitHub form", () => {
  const forms = {
    problem: ["bug.yml", "environment", "steps", "result"],
    idea: ["feature.yml", "problem", "outcome"],
    documentation: ["documentation.yml", "page", "problem"],
  } as const;
  for (const [kind, [template, ...ids]] of Object.entries(forms)) {
    const out = link({ ...report, kind: kind as Report["kind"] });
    const url = new URL(out.address);
    assert.equal(url.origin, "https://github.com");
    assert.equal(url.searchParams.get("template"), template);
    assert.equal(url.searchParams.get("title"), "Chart is empty");
    for (const id of ids) assert.ok(url.searchParams.get(id), kind + " " + id);
  }
  // Removed details are not added back.
  assert.ok(!link({ ...report, details: "" }).address.includes("environment="));
  assert.ok(
    !link({ ...report, steps: "see /home/x/y" }).text.includes("/home"),
  );
});

test("every field name is an id in its form", async () => {
  const { readFile } = await import("node:fs/promises");
  for (const kind of ["problem", "idea", "documentation"] as const) {
    const url = new URL(link({ ...report, kind }).address);
    const form = await readFile(
      new URL(
        "../../.github/ISSUE_TEMPLATE/" + url.searchParams.get("template"),
        import.meta.url,
      ),
      "utf8",
    );
    for (const key of url.searchParams.keys())
      if (key !== "template" && key !== "title")
        assert.ok(form.includes(`id: ${key}\n`), key);
  }
});

test("long text opens an empty form and keeps the text to copy", () => {
  const out = link({ ...report, happened: "word ".repeat(LINK_LIMIT) });
  assert.ok(out.long);
  assert.equal(
    out.address,
    "https://github.com/flowdrivenml/finthesis/issues/new?template=bug.yml",
  );
  assert.ok(out.text.length > LINK_LIMIT);
});
