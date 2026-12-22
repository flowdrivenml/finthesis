import assert from "node:assert/strict";
import { test } from "node:test";
import { parseFrame, colorCss } from "../src/engineFrame.ts";

const valid = {
  version: 1,
  engine: 42,
  width: 3,
  height: 1,
  palette: [
    { symbol: "H", fg: "Cyan", bg: "Reset", modifier: "BOLD", skip: false },
    { symbol: "i", fg: "#FF0000", bg: "Reset", modifier: "", skip: false },
    { symbol: " ", fg: "Reset", bg: "Reset", modifier: "", skip: false },
  ],
  indices: [0, 1, 2],
};

test("decodes a valid native frame", () => {
  const frame = parseFrame(valid);
  assert.equal(frame?.width, 3);
  assert.equal(frame?.palette[0].symbol, "H");
});

test("rejects wrong version, oversized dimensions, and bad indices", () => {
  assert.equal(parseFrame({ ...valid, version: 2 }), null);
  assert.equal(parseFrame({ ...valid, width: 241 }), null);
  assert.equal(parseFrame({ ...valid, height: 81 }), null);
  assert.equal(parseFrame({ ...valid, indices: [0, 1, 9] }), null);
  assert.equal(parseFrame({ ...valid, indices: [0, 1] }), null);
  assert.equal(parseFrame(null), null);
  assert.equal(parseFrame("frame"), null);
});

test("rejects control and bidi characters in symbols", () => {
  assert.equal(
    parseFrame({
      ...valid,
      palette: [{ symbol: "\u202e", fg: "Reset", bg: "Reset", modifier: "" }],
    }),
    null,
  );
});

test("maps named, hex, and indexed colors", () => {
  assert.equal(colorCss("Cyan"), "#56b6c2");
  assert.equal(colorCss("#FF0000"), "#FF0000");
  assert.equal(colorCss("10"), "#abb2bf");
  assert.equal(colorCss("Reset"), "inherit");
});
