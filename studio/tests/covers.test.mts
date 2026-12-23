import assert from "node:assert/strict";
import test from "node:test";
import { drawCover, surface } from "../src/covers/draw.ts";
import { matchTopic, topicFor, topicNames } from "../src/covers/topic.ts";
import {
  bundleTitle,
  displayName,
  editedOn,
  projectNamePattern,
  projectTitle,
  storedName,
} from "../src/names.ts";
import { notebookList } from "../src/notebooks.ts";

test("topics match whole words in table order", () => {
  for (const [name, topic] of [
    ["coverage_check.ipynb", "gaps"],
    ["stream-gaps", "gaps"],
    ["funding cycles", "funding"],
    ["perp_vs_spot.py", "basis"],
    ["slippage_study", "impact"],
    ["spread_by_hours", "spread"],
    ["order_book_imbalance", "depth"],
    ["trade_flow", "tape"],
    ["book_depth_coverage", "gaps"],
    ["funding_basis", "funding"],
  ] as const)
    assert.equal(matchTopic(name), topic, name);
  assert.equal(matchTopic("notebook"), undefined);
  assert.equal(matchTopic("handbooks_overflow"), undefined);
});

test("a choice wins over the name, and tape is the default", () => {
  assert.equal(topicFor("book_depth", "funding"), "funding");
  assert.equal(topicFor("book_depth", "nonsense"), "depth");
  assert.equal(topicFor("untitled"), "tape");
});

test("the same topic and seed always draw the same cover", () => {
  for (const topic of topicNames)
    for (const size of ["small", "large"] as const) {
      const first = JSON.stringify(drawCover(topic, "seed", size));
      for (let i = 0; i < 700; i++) drawCover("gaps", "fill" + i, "small");
      assert.equal(JSON.stringify(drawCover(topic, "seed", size)), first);
      assert.notEqual(JSON.stringify(drawCover(topic, "other", size)), first);
      assert.ok(!first.includes("NaN"), topic);
    }
  assert.deepEqual(surface("a", 0.5), surface("a", 0.5));
});

test("small covers stay cheap to paint", () => {
  for (const topic of topicNames) {
    const count = drawCover(topic, "seed", "small").length;
    assert.ok(count <= (topic === "depth" ? 165 : 40), `${topic}: ${count}`);
  }
});

test("display names keep the stored name distinct", () => {
  assert.equal(displayName("liquidity_research"), "Liquidity research");
  assert.equal(displayName("BTC-basis"), "BTC basis");
  const projects = [
    { id: "1", name: "a_b" },
    { id: "2", name: "a-b" },
  ];
  assert.equal(projectTitle(projects[0], projects), "A b (a_b)");
  assert.equal(
    projectTitle({ id: "3", name: "scratchpad", kind: "scratchpad" }),
    "Scratchpad",
  );
});

test("dates and notebook order come from modification times", () => {
  const now = new Date(2026, 11, 23, 12);
  const at = (d: Date) => d.getTime() / 1000;
  assert.equal(editedOn(at(new Date(2026, 11, 23, 1)), now), "today");
  assert.equal(editedOn(at(new Date(2026, 11, 22, 23)), now), "yesterday");
  assert.equal(editedOn(at(new Date(2026, 11, 2)), now), "2 December");
  const list = notebookList([
    {
      id: "p",
      name: "p",
      description: "",
      environment: "standard",
      overrides: {},
      notebooks: ["notebooks/old.py", "notebooks/new.ipynb"],
      modified: { "old.py": 1, "new.ipynb": 2 },
    },
  ] as never);
  assert.deepEqual(
    list.map((item) => item.name),
    ["new.ipynb", "old.py"],
  );
});

test("a typed title shows the name that will be created", () => {
  assert.equal(storedName("  Liquidity  research "), "liquidity_research");
  assert.equal(storedName("CopiedProject"), "CopiedProject");
  const accepted = new RegExp("^(?:" + projectNamePattern + ")$", "v");
  assert.ok(accepted.test("Liquidity research"));
  assert.ok(!accepted.test("../escape"));
  assert.ok(!accepted.test("-leading"));
});

test("saved project templates read by name and version", () => {
  assert.equal(
    bundleTitle("workspace:research/projects/starter@1.0.0"),
    "Starter (1.0.0)",
  );
  assert.equal(bundleTitle("unversioned"), "unversioned");
});
