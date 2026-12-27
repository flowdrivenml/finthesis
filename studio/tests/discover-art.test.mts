import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { printNames } from "../src/covers/art/index.ts";
import {
  artOfProfile,
  categoryArt,
  coloursFor,
  drawingsFor,
  profileArt,
} from "../src/discover/art.ts";

const read = (name: string) =>
  readFileSync(
    new URL("../../forge/lab/discovery/" + name, import.meta.url),
    "utf8",
  );
const categories = [
  ...read("categories.toml").matchAll(/^\[\[categories\]\]\nid = "([^"]+)"/gm),
].map((m) => m[1]);
const profiles = read("specializations.toml")
  .split("[[specializations]]")
  .slice(1)
  .map((block) => ({
    id: /^id = "([^"]+)"/m.exec(block)![1],
    group: /^group = "([^"]+)"/m.exec(block)![1],
    categories: [
      ...new Set(
        [...block.matchAll(/^categories = \[([^\]]*)\]/gm)].flatMap((m) =>
          [...m[1].matchAll(/"([^"]+)"/g)].map((c) => c[1]),
        ),
      ),
    ],
  }));

test("every category and profile has a drawing of its own list", () => {
  assert.ok(categories.length > 100 && profiles.length >= 23);
  for (const id of categories) assert.ok(categoryArt[id], id);
  for (const id of Object.keys(categoryArt))
    assert.ok(categories.includes(id), "no such category: " + id);
  for (const { id, group } of profiles) {
    assert.ok(profileArt[id], id);
    assert.ok(coloursFor(group), group);
  }
  assert.equal(new Set(Object.values(profileArt)).size, profiles.length);
});

test("no profile repeats a drawing", () => {
  for (const profile of profiles) {
    const listed = profile.categories.map((id) => categoryArt[id]);
    const repeated = profile.categories.filter(
      (_, i) => listed.indexOf(listed[i]) !== i,
    );
    assert.deepEqual(repeated, [], profile.id);
  }
});

test("the new drawings go to the categories the design names", () => {
  assert.equal(categoryArt["low-latency"], "bolt");
  assert.equal(categoryArt["curated-lists"], "stars");
  const drawn = new Set(Object.values(categoryArt));
  for (const name of printNames) assert.ok(drawn.has(name), name);
});

test("a reader's own categories get stable, different drawings", () => {
  const own = ["mine", "yours", "monte-carlo", "paper-trading"];
  const drawn = drawingsFor(own);
  assert.deepEqual(drawn, drawingsFor(own));
  assert.equal(new Set(drawn.map(([, art]) => art)).size, own.length);
  assert.equal(artOfProfile("custom"), artOfProfile("custom"));
});
