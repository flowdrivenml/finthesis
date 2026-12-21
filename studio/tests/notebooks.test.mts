import { test } from "node:test";
import assert from "node:assert/strict";
import { editorFor, parameters, type Template } from "../src/notebooks.ts";
test("registered notebook filenames determine the editor on reopen", () => {
  assert.equal(editorFor("notebooks/explore.py"), "marimo");
  assert.equal(editorFor("notebooks/legacy.ipynb"), "jupyter");
});
test("template controls preserve scalar types and reject unsafe integers", () => {
  const field = {
    type: "integer" as const,
    bind_literal: false,
    required: true,
    default: null,
    allowed: [],
    minimum: null,
    maximum: null,
    description: "",
  };
  const template: Template = {
    reference: "test",
    dependencies: [],
    parameters: { rows: field, flag: { ...field, type: "boolean" } },
  };
  assert.deepEqual(parameters(template, { rows: "25", flag: "false" }), {
    rows: 25,
    flag: false,
  });
  assert.throws(() => parameters(template, { rows: "1793059200000000001" }));
});
