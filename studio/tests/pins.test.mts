import assert from "node:assert/strict";
import test from "node:test";
import { addRecent, pinPath } from "../src/pins.ts";

test("pins open by stable identity", () => {
  const pin = (kind: "notebook" | "recipe" | "dataset", key: string) => ({
    kind,
    key,
    project: "p",
    label: "old name",
  });
  assert.equal(
    pinPath(pin("notebook", "notebooks/a b.py")),
    "/notebooks/p?show=notebooks%2Fa%20b.py",
  );
  assert.equal(
    pinPath(pin("recipe", "merge/nightly")),
    "/workflows?family=merge&recipe=nightly",
  );
  assert.equal(pinPath(pin("dataset", "Merged/abc")), "/datasets/Merged/abc");
});

test("recent work is short and newest first", () => {
  let list = Array.from({ length: 8 }, (_, i) => ({
    kind: "Project",
    label: "p" + i,
    path: "/projects/" + i,
  })).reduce(addRecent, [] as Parameters<typeof addRecent>[0]);
  assert.equal(list.length, 6);
  list = addRecent(list, list[3]);
  assert.equal(list.length, 6);
  assert.equal(list[0].label, "p4");
});
