import assert from "node:assert/strict";
import test from "node:test";
import { printNames } from "../src/covers/art/index.ts";
import { keep, lookFor, matchPrint, projectLook } from "../src/covers/look.ts";

test("words in a name pick a drawing, chart topics first", () => {
  for (const [name, art] of [
    ["order_book_imbalance", "depth"],
    ["funding_basis", "funding"],
    ["btc_option_smile", "options"],
    ["portfolio_weights", "pie"],
    ["risk_report", "umbrella"],
    ["realised_volatility", "options"],
    ["candle_patterns.py", "candles"],
    ["backtest_momentum", "rewind"],
  ] as const)
    assert.equal(matchPrint(name), art, name);
  assert.equal(matchPrint("untitled"), undefined);
  assert.equal(lookFor("untitled", null).art, "tape");
  assert.ok((printNames as string[]).includes(lookFor("x", null).art));
});

test("a cover chosen before the drawings keeps its chart", () => {
  const look = lookFor("book_depth.py", "funding", { style: "rings" });
  assert.deepEqual(
    [look.style, look.art, look.seed, look.title],
    ["charts", "funding", "book_depth.py", false],
  );
  // Saving without changing it keeps the one word.
  assert.equal(keep("book_depth.py", "funding"), "funding");
  // An automatic cover gets the new style, and stays unsaved.
  assert.equal(lookFor("book_depth.py", null).style, "prints");
  assert.equal(keep("book_depth.py", null), null);
});

test("a project style shapes automatic covers only", () => {
  const style = { style: "tiles", colours: "rose" } as const;
  assert.deepEqual(
    [lookFor("a", null, style).style, lookFor("a", null, style).colours],
    ["tiles", "rose"],
  );
  assert.equal(lookFor("a", { style: "rings" }, style).style, "rings");
  assert.notEqual(lookFor("a", { style: "rings" }, style).colours, undefined);
  assert.equal(lookFor("a", "gaps", style).style, "charts");
});

test("a saved choice gives the same picture under another name", () => {
  const saved = keep("options_study.py", { style: "prints", title: true });
  assert.deepEqual(
    lookFor("renamed.py", saved),
    lookFor("options_study.py", saved),
  );
  assert.equal(lookFor("renamed.py", saved).art, "options");
});

test("a project gets a landscape from its name", () => {
  assert.equal(projectLook("Liquidity", null).style, "landscape");
  assert.deepEqual(projectLook("a", null), projectLook("a", null));
  assert.equal(projectLook("a", { style: "rings" }).style, "rings");
});
