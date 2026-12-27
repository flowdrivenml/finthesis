import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  brights,
  drawArt,
  patternNames,
  printNames,
  tones,
  toneFor,
} from "../src/covers/art/index.ts";
import { DOWN, UP } from "../src/covers/art/kit.ts";

const all = [...printNames, ...patternNames];
const css = readFileSync(new URL("../src/covers/art.css", import.meta.url), {
  encoding: "utf8",
});

test("forty prints and three patterns", () => {
  assert.equal(printNames.length, 40);
  assert.equal(new Set(printNames).size, 40);
  assert.deepEqual(patternNames, ["landscape", "tiles", "rings"]);
});

test("every drawing draws, and the same name gives the same picture", () => {
  for (const art of all)
    for (const small of [false, true]) {
      const first = JSON.stringify(drawArt(art, "seed", small));
      // Push it out of the cache, so it is drawn again.
      for (let i = 0; i < 700; i++) drawArt("gaps", "fill" + i, true);
      assert.equal(JSON.stringify(drawArt(art, "seed", small)), first, art);
      assert.ok(!/NaN|undefined|Infinity/.test(first), art);
      const names = ["a", "b", "c", "d"].map((seed) =>
        JSON.stringify(drawArt(art, seed, small)),
      );
      // A few drawings have no chance in them; most differ with the name.
      if (!["slabs", "peaks", "bridge"].includes(art))
        assert.ok(new Set(names).size > 1, art);
    }
});

test("every colour a drawing names exists in every set, in both themes", () => {
  for (const art of all)
    for (const shape of drawArt(art, "seed")) {
      for (const slot of [shape.fill, shape.stroke])
        if (slot !== null) assert.ok(slot >= 0 && slot <= 6, art);
      assert.ok(shape.fill !== null || shape.stroke !== null, art);
    }
  const light = ':root:is([data-theme="light"], .light) .art.set-';
  for (const set of [...tones, ...brights])
    for (const selector of [".art.set-" + set, light + set]) {
      const at = css.indexOf(selector);
      assert.ok(at >= 0, selector);
      const rule = css.slice(at, css.indexOf("}", at));
      for (let i = 0; i <= 6; i++)
        assert.ok(rule.includes(`--c${i}:`), selector);
    }
});

test("buy orders and rising candles are green, the others red", () => {
  for (const art of ["depth", "tape", "candles"] as const) {
    const slots = drawArt(art, "seed").map((shape) => shape.fill);
    assert.ok(slots.includes(UP) && slots.includes(DOWN), art);
  }
  // In the order book every bid is on the left of every ask.
  const starts = (slot: number) =>
    drawArt("depth", "seed")
      .filter((s) => s.fill === slot)
      .flatMap((s) => [...s.d.matchAll(/M(-?[\d.]+) /g)])
      .map((m) => Number(m[1]));
  assert.ok(Math.max(...starts(UP)) < Math.min(...starts(DOWN)));
});

test("a name keeps its colour set, and small covers stay light", () => {
  assert.equal(toneFor("study"), toneFor("study"));
  assert.ok(new Set("abcdefghijklmnop".split("").map(toneFor)).size > 3);
  for (const art of all) {
    const shapes = drawArt(art, "seed", true);
    assert.ok(shapes.length <= 40, `${art}: ${shapes.length} shapes`);
    const length = shapes.reduce((n, s) => n + s.d.length, 0);
    assert.ok(length < 24_000, `${art}: ${length} characters`);
  }
});
