import assert from "node:assert/strict";
import test from "node:test";
import { tokenize } from "../src/templates/tokenize.ts";

const kinds = (code: string, language: "python" | "json" = "python") =>
  tokenize(code, language).filter(([kind]) => kind);

test("highlighting never changes the source", () => {
  for (const code of [
    'x = """open\n\n  indented',
    "def f(a: int = 0x1F) -> None:  # why\n\treturn 'it\\'s'",
    '{"a": [1.5e-3, true, null, "b"]}',
    "",
  ])
    for (const language of ["python", "json", "text"] as const)
      assert.equal(
        tokenize(code, language)
          .map(([, text]) => text)
          .join(""),
        code,
      );
});

test("Python and JSON tokens get their own kinds", () => {
  assert.deepEqual(kinds('@app.cell\ndef load(path="a#b"):  # note'), [
    ["decorator", "@app.cell"],
    ["keyword", "def"],
    ["function", "load"],
    ["string", '"a#b"'],
    ["comment", "# note"],
  ]);
  assert.deepEqual(kinds('{"n": 2, "s": "x"}', "json"), [
    ["function", '"n"'],
    ["number", "2"],
    ["function", '"s"'],
    ["string", '"x"'],
  ]);
});
