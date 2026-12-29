import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import {
  groups,
  movedAddress,
  myDataPath,
  resolvePage,
  subpages,
  tools,
} from "../src/tools.ts";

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

test("the old My data addresses open the same dataset", () => {
  assert.equal(movedAddress("/data-sources/mine"), "/my-data");
  assert.equal(movedAddress("/data-sources/mine/"), "/my-data");
  assert.equal(
    movedAddress("/data-sources/mine/raw/alpaca/stock/brk.b/bars-1d"),
    "/my-data?open=raw/alpaca/stock/brk.b/bars-1d",
  );
  assert.equal(
    movedAddress("/data-sources/mine/canonical/binance/btcusdt-perp/trades"),
    myDataPath({ open: "canonical/binance/btcusdt-perp/trades" }),
  );
  assert.equal(movedAddress("/data-sources/mine/other/x"), "/my-data");
  assert.equal(movedAddress("/data-sources/minerals"), undefined);
  assert.equal(movedAddress("/data-sources/binance"), undefined);
  assert.equal(resolvePage("/my-data")?.page, "my-data");
});

test("nothing links to the removed page", () => {
  for (const file of readdirSync("src", { recursive: true, encoding: "utf8" }))
    if (/\.tsx?$/.test(file) && file !== "tools.ts")
      assert.ok(
        !readFileSync("src/" + file, "utf8").includes("data-sources/mine"),
        file,
      );
});

test("existing and older URLs still resolve", () => {
  assert.equal(resolvePage("/")?.page, "home");
  assert.equal(resolvePage("/overview")?.page, "home");
  assert.equal(resolvePage("/catalogue/x")?.page, "instruments");
  assert.equal(resolvePage("/markets")?.page, "instruments");
  assert.equal(resolvePage("/studies")?.active, "projects");
  assert.equal(resolvePage("/tracking")?.active, "mlflow");
  for (const path of [
    "/schemas",
    "/datasets/Merged/x",
    "/add-data",
    "/storage",
  ])
    assert.equal(resolvePage(path)?.page, "my-data", path);
  assert.equal(resolvePage("/workflows")?.page, "data-sources");
  assert.equal(resolvePage("/runs")?.view, "RunHistory");
  assert.equal(resolvePage("/nothing"), undefined);
});
