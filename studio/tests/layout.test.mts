import assert from "node:assert/strict";
import test from "node:test";
import {
  addSection,
  defaultSections,
  moveTool,
  pinTool,
  pinnedTools,
  presets,
  stepTool,
  unpinTool,
} from "../src/layout.ts";
import { tools } from "../src/tools.ts";

const layout = () => [
  { id: "a", name: "A", tools: ["home", "notebooks"] },
  { id: "b", name: "B", tools: ["datasets"] },
];
const ids = (s: ReturnType<typeof layout>) => s.map((x) => x.tools);

test("the default sidebar matches the agreed tools", () => {
  assert.deepEqual(
    defaultSections().map((s) => [s.name, s.tools]),
    [
      [
        "Research",
        [
          "home",
          "notebooks",
          "templates",
          "projects",
          "environments",
          "discover",
          "papers",
          "study",
          "practice",
          "news",
        ],
      ],
      [
        "Data",
        [
          "data-sources",
          "my-data",
          "instruments",
          "datasets",
          "markets",
          "workflows",
          "add-data",
        ],
      ],
      ["System", ["configuration"]],
    ],
  );
});

test("every ready layout names only real tools", () => {
  for (const preset of presets)
    for (const id of pinnedTools(preset.sections()))
      assert.ok(
        tools.some((t) => t.id === id),
        preset.id + " " + id,
      );
});

test("moving and stepping cross sections without losing tools", () => {
  assert.deepEqual(ids(stepTool(layout(), "notebooks", -1)), [
    ["notebooks", "home"],
    ["datasets"],
  ]);
  assert.deepEqual(ids(stepTool(layout(), "notebooks", 1)), [
    ["home"],
    ["notebooks", "datasets"],
  ]);
  assert.deepEqual(ids(stepTool(layout(), "datasets", -1)), [
    ["home", "notebooks", "datasets"],
    [],
  ]);
  assert.deepEqual(stepTool(layout(), "home", -1), layout());
  assert.deepEqual(ids(moveTool(layout(), "datasets", "a", "home")), [
    ["datasets", "home", "notebooks"],
    [],
  ]);
  assert.deepEqual(moveTool(layout(), "home", "a", "home"), layout());
});

test("pinning uses the tool's section and unpinning only hides", () => {
  const pinned = pinTool(layout(), "mlflow");
  assert.equal(pinned.at(-1)!.id, "experiments");
  assert.deepEqual(pinTool(pinned, "mlflow"), pinned);
  assert.deepEqual(pinTool(layout(), "unknown"), layout());
  assert.ok(!pinnedTools(unpinTool(pinned, "mlflow")).has("mlflow"));
  const two = addSection(addSection(layout()));
  assert.equal(new Set(two.map((s) => s.id)).size, 4);
});
