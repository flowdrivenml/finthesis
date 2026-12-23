import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { groups, resolvePage, subpages, tools } from "../src/tools.ts";

test("every tool is complete and unique", () => {
  for (const key of ["id", "path", "name"] as const)
    assert.equal(new Set(tools.map((t) => t[key])).size, tools.length, key);
  for (const item of tools) {
    assert.ok(item.description && groups[item.group], item.id);
    // Apps share the Toolbox page.
    if (item.kind !== "app")
      assert.equal(resolvePage(item.path)?.page, item.id);
    assert.ok(existsSync(`src/${item.view}.tsx`), item.view);
  }
  for (const item of Object.values(subpages)) {
    assert.ok(
      item.parent === "tools" || tools.some((t) => t.id === item.parent),
    );
    assert.ok(existsSync(`src/${item.view}.tsx`), item.view);
  }
});

test("existing and older URLs still resolve", () => {
  assert.equal(resolvePage("/")?.page, "home");
  assert.equal(resolvePage("/overview")?.page, "home");
  assert.equal(resolvePage("/catalogue/x")?.page, "markets");
  assert.equal(resolvePage("/studies")?.active, "projects");
  assert.equal(resolvePage("/tracking")?.active, "mlflow");
  assert.equal(resolvePage("/schemas")?.title, "Canonical schemas");
  assert.equal(resolvePage("/nothing"), undefined);
});
