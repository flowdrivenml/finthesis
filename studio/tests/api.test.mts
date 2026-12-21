import { test } from "node:test";
import assert from "node:assert/strict";
import { post, api } from "../src/api.ts";
test("mutations are same-origin JSON with explicit Studio intent and exact times", async (t) => {
  const ns = "1793059200000000001";
  t.mock.method(
    globalThis,
    "fetch",
    async (path: string, options: RequestInit) => {
      assert.equal(path, "/api/v1/previews/rows");
      assert.equal(options.method, "POST");
      assert.equal(new Headers(options.headers).get("X-FinThesis"), "studio");
      assert.equal(options.body, JSON.stringify({ start: ns }));
      return Response.json({ time: ns });
    },
  );
  assert.deepEqual(await post("/previews/rows", { start: ns }), { time: ns });
});
test("API failure surfaces a useful message without rendering error documents", async (t) => {
  t.mock.method(globalThis, "fetch", async () =>
    Response.json({ detail: "Review required" }, { status: 409 }),
  );
  await assert.rejects(api("/datasets"), /Review required/);
});
