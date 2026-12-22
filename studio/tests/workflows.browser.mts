import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { startHarness } from "./browser-harness.mts";

const TEMPLATE = `version = 1
[interval]
start = 2026-12-01T00:00:00Z
end = 2026-12-21T00:00:00Z
[[requests]]
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"
data_type = "trades"
[requests.scope]
identifier = "BTCUSDT"
`;

type Behavior = {
  reviewStatus?: number;
  confirmStatus?: number;
  saveStatus?: number;
  operationStates?: Record<string, unknown>[];
  listed?: Record<string, unknown>[];
  engineFrame?: boolean;
};

async function setup(t: TestContext, behavior: Behavior = {}) {
  const { browser, url, cleanup } = await startHarness(
    "tests/inventory-harness.config.ts",
    "inventory-harness",
  );
  t.after(cleanup);
  const page = await (await browser.newContext()).newPage();
  const calls: string[] = [];
  const reviewedVersions: string[] = [];
  type MockReq = {
    exchange: string;
    scope: { identifier: string };
    market_category: string;
    instrument_type: string;
    data_type: string;
  };
  type MockPeriod = { start: string; end: string };
  type FormSnapshot = { requests: MockReq[]; period: MockPeriod };
  const mockState: {
    requests?: MockReq[];
    period?: MockPeriod;
    snapshots?: Map<string, FormSnapshot>;
    savedText?: string;
    savedVersion?: string;
  } = {};
  let opCalls = 0;
  page.on("dialog", (dialog) => void dialog.accept());
  await page.route("**/api/v1/**", async (route) => {
    const reqUrl = new URL(route.request().url());
    if (reqUrl.pathname === "/api/v1/workflows") {
      await route.fulfill({
        json: [
          {
            family: "acquisition",
            actions: ["validate", "plan", "map", "download"],
            recipes: ["saved_recipe"],
            template: TEMPLATE,
          },
          {
            family: "pipeline",
            actions: ["run"],
            recipes: [],
            template: TEMPLATE,
          },
        ],
      });
    } else if (
      /^\/api\/v1\/workflows\/acquisition\/[^/]+$/.test(reqUrl.pathname)
    ) {
      await route.fulfill({
        json: {
          text: mockState.savedText ?? TEMPLATE,
          version: mockState.savedVersion ?? "v1",
        },
      });
    } else if (
      /^\/api\/v1\/workflows\/[^/]+\/[^/]+\/save$/.test(reqUrl.pathname)
    ) {
      calls.push("save");
      if (behavior.saveStatus) {
        await route.fulfill({
          status: behavior.saveStatus,
          json: {
            detail:
              behavior.saveStatus === 409
                ? "Recipe changed. Reload and review it again."
                : "Temporary save failure. Retry after checking the workspace.",
          },
        });
      } else {
        const body = route.request().postDataJSON() as {
          text: string;
          version: string;
        };
        mockState.savedText = body.text;
        mockState.savedVersion = "v2";
        await route.fulfill({ json: { version: mockState.savedVersion } });
      }
    } else if (reqUrl.pathname === "/api/v1/workflows/form") {
      const body = route.request().postDataJSON() as {
        text: string;
        changes?: Record<string, string>;
        append?: Record<string, string> | Record<string, string>[];
        remove?: number[];
      };
      mockState.period ??= {
        start: "2026-12-01T00:00:00Z",
        end: "2026-12-21T00:00:00Z",
      };
      mockState.requests ??= [
        {
          exchange: "bybit",
          scope: { identifier: "BTCUSDT" },
          market_category: "linear",
          instrument_type: "perpetual",
          data_type: "trades",
        },
      ];
      if (
        !body.append &&
        !body.remove &&
        Object.keys(body.changes ?? {}).length === 0
      ) {
        const snap = mockState.snapshots?.get(body.text);
        if (snap) {
          mockState.requests = structuredClone(snap.requests);
          mockState.period = structuredClone(snap.period);
        }
      }
      for (const [key, value] of Object.entries(body.changes ?? {})) {
        if (key === "interval.start") mockState.period.start = value;
        if (key === "interval.end") mockState.period.end = value;
      }
      const reqs = mockState.requests!;
      if (body.append) {
        const items = Array.isArray(body.append) ? body.append : [body.append];
        for (const item of items) {
          if (
            reqs.some(
              (r) =>
                r.exchange === item.exchange &&
                r.scope.identifier === item.identifier &&
                r.data_type === item.data_type,
            )
          ) {
            await route.fulfill({
              status: 409,
              json: {
                detail: `${item.exchange} ${item.identifier} (${item.data_type}) is already configured.`,
              },
            });
            return;
          }
          reqs.push({
            exchange: item.exchange,
            scope: { identifier: item.identifier },
            market_category: item.market_category,
            instrument_type: item.instrument_type,
            data_type: item.data_type,
          });
        }
      }
      if (body.remove) {
        for (const n of [...body.remove].sort((a, b) => b - a))
          reqs.splice(n - 1, 1);
      }
      const fields: { key: string; value: string }[] = [];
      fields.push({ key: "interval.start", value: mockState.period.start });
      fields.push({ key: "interval.end", value: mockState.period.end });
      const returnedText =
        body.append || body.remove
          ? body.text +
            "\n# mock request edit " +
            reqs.length +
            (body.append ? "a" : "r")
          : Object.keys(body.changes ?? {}).length
            ? body.text +
              "\n# mock period " +
              mockState.period.start +
              " " +
              mockState.period.end
            : body.text;
      (mockState.snapshots ??= new Map()).set(returnedText, {
        requests: structuredClone(reqs),
        period: structuredClone(mockState.period),
      });
      await route.fulfill({
        json: {
          text: returnedText,
          fields,
          requests: reqs.map((r, i) => ({
            index: i + 1,
            exchange: r.exchange,
            market_category: r.market_category,
            instrument_type: r.instrument_type,
            data_type: r.data_type,
            scope_kind: "instrument",
            identifier: r.scope.identifier,
          })),
          omittedFields: 0,
          archives: [],
          files: [],
          conversion: false,
          sourcePublication: null,
          registeredGroups: [],
          pinned: false,
          derivedSource: null,
          approved: [],
          appended: null,
          skipped: [],
        },
      });
    } else if (reqUrl.pathname === "/api/v1/workflows/review") {
      calls.push("review");
      const reviewed = route.request().postDataJSON() as { version: string };
      reviewedVersions.push(reviewed.version);
      if (reviewed.version !== (mockState.savedVersion ?? "v1")) {
        await route.fulfill({
          status: 409,
          json: { detail: "Input changed. Review it again." },
        });
      } else if (behavior.reviewStatus) {
        await route.fulfill({
          status: behavior.reviewStatus,
          json: { detail: "Input changed. Review it again." },
        });
      } else {
        await route.fulfill({
          json: {
            review: "token-1",
            monitorable: true,
            action: "acquisition validate",
            registry: "test-registry",
            version: mockState.savedVersion ?? "v1",
            reference: "saved_recipe",
            effect: "read",
            environment: "production",
          },
        });
      }
    } else if (reqUrl.pathname === "/api/v1/workflows/confirm") {
      calls.push("confirm");
      const confirmBody = JSON.parse(
        route.request().postData() ?? "{}",
      ) as Record<string, unknown>;
      if (confirmBody.browser !== true) {
        await route.fulfill({
          status: 422,
          json: { detail: "browser flag missing" },
        });
        return;
      }
      if (behavior.confirmStatus) {
        await route.fulfill({
          status: behavior.confirmStatus,
          json: { detail: "Another operation is active." },
        });
      } else {
        await route.fulfill({
          json: {
            id: "op-1",
            action: "acquisition validate",
            reference: "saved_recipe",
            run_id: null,
            state: "running",
            active: true,
            monitored: !!behavior.engineFrame,
            started_at: new Date().toISOString(),
            finished_at: null,
            environment: "production",
          },
        });
      }
    } else if (reqUrl.pathname === "/api/v1/operations") {
      await route.fulfill({
        json: { operations: behavior.listed ?? [] },
      });
    } else if (reqUrl.pathname === "/api/v1/operations/op-1") {
      opCalls += 1;
      const states = behavior.operationStates ?? [
        {
          id: "op-1",
          action: "acquisition validate",
          reference: "saved_recipe",
          run_id: null,
          state: "completed",
          active: false,
          monitored: !!behavior.engineFrame,
          started_at: new Date().toISOString(),
          finished_at: new Date().toISOString(),
          environment: "production",
        },
      ];
      await route.fulfill({
        json: states[Math.min(opCalls - 1, states.length - 1)],
      });
    } else if (reqUrl.pathname === "/api/v1/operations/op-1/navigation") {
      calls.push(
        "navigation:" + JSON.parse(route.request().postData() ?? "{}").action,
      );
      await route.fulfill({ json: { accepted: true } });
    } else if (reqUrl.pathname === "/api/v1/operations/op-1/frame") {
      if (!behavior.engineFrame) {
        await route.fulfill({ status: 404, json: { detail: "No frame" } });
        return;
      }
      await route.fulfill({
        json: {
          stage: "normalize",
          state: "running",
          frame: {
            version: 1,
            engine: 42,
            width: 4,
            height: 1,
            palette: [
              {
                symbol: "N",
                fg: "Cyan",
                bg: "Reset",
                modifier: "BOLD",
                skip: false,
              },
              {
                symbol: "o",
                fg: "Reset",
                bg: "Reset",
                modifier: "",
                skip: false,
              },
              {
                symbol: "r",
                fg: "Reset",
                bg: "Reset",
                modifier: "",
                skip: false,
              },
              {
                symbol: "m",
                fg: "Reset",
                bg: "Reset",
                modifier: "",
                skip: false,
              },
            ],
            indices: [0, 1, 2, 3],
          },
        },
      });
    } else if (reqUrl.pathname === "/api/v1/operations/op-1/cancel") {
      calls.push("cancel");
      await route.fulfill({
        json: {
          id: "op-1",
          action: "acquisition validate",
          reference: "saved_recipe",
          run_id: null,
          state: "cancelled",
          active: false,
          monitored: !!behavior.engineFrame,
          started_at: new Date().toISOString(),
          finished_at: new Date().toISOString(),
          environment: "production",
        },
      });
    } else {
      await route.fulfill({ status: 404, json: {} });
    }
  });
  await page.goto(url + "/workflows?family=acquisition&recipe=saved_recipe");
  await page.getByText("Instruments · 1").waitFor();
  return { page, calls, reviewedVersions };
}

function acquisitionSnapshot() {
  return {
    files: {
      resolved: 35,
      total: 40,
      remaining: 5,
      downloaded: 0,
      reused: 35,
      failed: 0,
      cancelled: 0,
    },
    requests: {
      finished: 2,
      total: 2,
      failed: 0,
      unsupported: 0,
      archives: 40,
    },
    provisional: false,
    finished: false,
    active: [
      { activity: "Downloading", identity: "bybit 2026-12-16_ob200.zip" },
      { activity: "Verifying local archive", identity: "bybit 2026-12-17.zip" },
    ],
    discovering: [],
    recent: ["reused: bybit 2026-12-10_ob200.zip"],
    failures: [],
  };
}

async function setStartToOneDay(
  page: Awaited<ReturnType<typeof setup>>["page"],
) {
  const start = page.getByLabel("Period start");
  await start.fill("2026-12-20T00:00:00");
  await page.waitForFunction(() =>
    [...document.querySelectorAll("button")].some(
      (button) => button.textContent?.trim() === "Validate" && button.disabled,
    ),
  );
  await start.evaluate((input) => (input as HTMLInputElement).blur());
  await page.waitForFunction(() => {
    const button = document.querySelector<HTMLButtonElement>(
      ".save-bar button.primary",
    );
    const status = document.querySelector(".save-bar [role=status]");
    return (
      button && !button.disabled && status?.textContent === "Unsaved changes"
    );
  });
}

async function runAction(
  page: Awaited<ReturnType<typeof setup>>["page"],
  action: string,
) {
  await page
    .getByRole("button", {
      name: action === "Download" ? "Run" : action,
      exact: true,
    })
    .click();
}

test("custom historical period saves, reloads, and previews the reviewed recipe", async (t) => {
  const { page, calls, reviewedVersions } = await setup(t);
  await setStartToOneDay(page);
  assert.equal(
    await page.getByLabel("Period start").inputValue(),
    "2026-12-20T00:00",
  );
  await page.locator(".save-bar button.primary").click();
  await page.waitForFunction(
    () =>
      document.querySelector(".save-bar [role=status]")?.textContent ===
      "Saved",
  );

  const preview = page.getByLabel("Execution preview");
  await preview
    .getByText(/20 Dec 2026 00:00 → 21 Dec 2026 00:00 · 1 day/)
    .waitFor();
  await preview.getByText(/1 instrument · Trades · 1 request/).waitFor();
  await preview.getByText(/About 1 archive expected/).waitFor();
  await page.reload();
  await page
    .getByLabel("Execution preview")
    .getByText(/20 Dec 2026 00:00 → 21 Dec 2026 00:00 · 1 day/)
    .waitFor();
  await runAction(page, "Validate");
  await page
    .locator(".op-console")
    .getByText(/Completed/)
    .waitFor();
  assert.equal(reviewedVersions.at(-1), "v2");
  assert.deepEqual(calls.slice(-2), ["review", "confirm"]);
});

test("unsaved and failed historical period edits cannot execute and remain recoverable", async (t) => {
  const { page, calls } = await setup(t, { saveStatus: 503 });
  await setStartToOneDay(page);
  assert.equal(
    await page
      .getByRole("button", { name: "Validate", exact: true })
      .isDisabled(),
    true,
  );
  await page
    .getByText(/Save the current recipe before running an action/)
    .waitFor();
  await page.locator(".save-bar button.primary").click();
  await page.waitForFunction(
    () =>
      document.querySelector(".save-bar [role=status]")?.textContent ===
      "Save failed",
  );
  assert.equal(
    await page.getByLabel("Period start").inputValue(),
    "2026-12-20T00:00",
  );
  assert.equal(
    await page
      .getByRole("button", { name: "Validate", exact: true })
      .isDisabled(),
    true,
  );
  assert.match(
    await page.getByRole("alert").first().innerText(),
    /Temporary save failure/,
  );
  assert.deepEqual(calls, ["save"]);
});

test("one-click validation runs review and confirm without leaving the page", async (t) => {
  const { page, calls } = await setup(t);
  await runAction(page, "Validate");
  await page
    .locator(".op-console")
    .getByText(/Completed/)
    .waitFor();
  assert.deepEqual(calls, ["review", "confirm"]);
  assert.match(
    page.url(),
    /\/workflows\?family=acquisition&recipe=saved_recipe/,
  );
  assert.equal(await page.getByLabel("Recipe TOML").count(), 0);
  await page.screenshot({ path: "/tmp/workflow-validation-complete.png" });
});

test("double-clicking the action submits only once", async (t) => {
  const { page, calls } = await setup(t);
  const button = page.getByRole("button", { name: "Validate", exact: true });
  await button.click();
  await button.click({ force: true }).catch(() => {});
  await page
    .locator(".op-console")
    .getByText(/Completed/)
    .waitFor();
  assert.deepEqual(calls, ["review", "confirm"]);
});

test("review failure is shown inline without confirming", async (t) => {
  const { page, calls } = await setup(t, { reviewStatus: 409 });
  await runAction(page, "Validate");
  await page.getByRole("alert").waitFor();
  assert.match(await page.getByRole("alert").innerText(), /Input changed/);
  assert.deepEqual(calls, ["review"]);
  assert.match(page.url(), /\/workflows/);
});

test("running operation shows live progress inline", async (t) => {
  const { page } = await setup(t, {
    operationStates: [
      {
        id: "op-1",
        action: "acquisition download",
        reference: "saved_recipe",
        run_id: null,
        state: "running",
        active: true,
        monitored: false,
        started_at: new Date().toISOString(),
        finished_at: null,
        environment: "production",
        progress: {
          acquisition: acquisitionSnapshot(),
        },
      },
      {
        id: "op-1",
        action: "acquisition download",
        reference: "saved_recipe",
        run_id: null,
        state: "completed",
        active: false,
        monitored: false,
        started_at: new Date().toISOString(),
        finished_at: new Date().toISOString(),
        environment: "production",
      },
    ],
  });
  await runAction(page, "Download");
  await page
    .locator(".op-console")
    .getByText(/Files resolved 35\/40 · total final/)
    .waitFor();
  await page.screenshot({ path: "/tmp/workflow-download-progress.png" });
  await page
    .locator(".op-console")
    .getByText(/Completed/)
    .waitFor();
});

test("failed operation shows the actual error inline", async (t) => {
  const { page } = await setup(t, {
    operationStates: [
      {
        id: "op-1",
        action: "acquisition download",
        reference: "saved_recipe",
        run_id: null,
        state: "failed",
        active: false,
        monitored: false,
        started_at: new Date().toISOString(),
        finished_at: new Date().toISOString(),
        environment: "production",
        error: "Provider returned 429 for bybit linear BTCUSDT.",
      },
    ],
  });
  await runAction(page, "Download");
  await page.getByRole("alert").waitFor();
  assert.match(
    await page.getByRole("alert").innerText(),
    /Provider returned 429/,
  );
  assert.match(page.url(), /\/workflows/);
});

test("cancel requests backend cancellation and shows cancelled state", async (t) => {
  const { page, calls } = await setup(t, {
    operationStates: [
      {
        id: "op-1",
        action: "acquisition download",
        reference: "saved_recipe",
        run_id: null,
        state: "running",
        active: true,
        monitored: false,
        started_at: new Date().toISOString(),
        finished_at: null,
        environment: "production",
      },
    ],
  });
  await runAction(page, "Download");
  await page.getByRole("button", { name: /Cancel/ }).waitFor();
  await page.getByRole("button", { name: /Cancel/ }).click();
  await page.getByRole("button", { name: "Confirm cancel" }).click();
  await page
    .locator(".op-console")
    .getByText(/Cancelled/)
    .waitFor();
  assert.ok(calls.includes("cancel"));
});

test("refresh restores the active operation monitor without resubmitting", async (t) => {
  const listed: Record<string, unknown>[] = [];
  const { page, calls } = await setup(t, {
    listed,
    operationStates: [
      {
        id: "op-1",
        action: "acquisition download",
        reference: "saved_recipe",
        run_id: null,
        state: "running",
        active: true,
        monitored: false,
        started_at: new Date().toISOString(),
        finished_at: null,
        environment: "production",
      },
    ],
  });
  await runAction(page, "Download");
  await page.getByRole("button", { name: /Cancel/ }).waitFor();
  listed.push({
    id: "op-1",
    family: "acquisition",
    reference: "saved_recipe",
    active: true,
  });
  await page.reload();
  await page.getByRole("button", { name: /Cancel/ }).waitFor();
  assert.deepEqual(calls, ["review", "confirm"]);
});

test("requests render as a structured table without raw field names", async (t) => {
  const { page } = await setup(t);
  await page.getByText("Instruments · 1").waitFor();
  await page.getByRole("button", { name: "BTCUSDT", exact: true }).waitFor();
  await page.getByRole("button", { name: "Bybit", exact: true }).waitFor();
  assert.equal(await page.getByText("requests.1.exchange").count(), 0);
  assert.equal(
    await page.locator(".instruments-table input[type=text]").count(),
    0,
  );
  assert.equal(await page.getByLabel("Trades for BTCUSDT").count(), 1);
  assert.equal(await page.getByLabel("Depth for BTCUSDT").count(), 1);
  assert.equal(
    await page.getByRole("button", { name: "Remove BTCUSDT" }).count(),
    1,
  );
  await page.getByRole("button", { name: "Add instruments" }).waitFor();
});

test("removing the only instrument empties the table and undo restores it", async (t) => {
  const { page } = await setup(t);
  await page.getByText("Instruments · 1").waitFor();
  await page.getByRole("button", { name: "Remove BTCUSDT" }).click();
  await page.getByText("No instruments selected.").waitFor();
  await page.getByRole("button", { name: "Undo removal" }).click();
  await page.getByText("Instruments · 1").waitFor();
});

test("native Engine frame appears in the console Engine tab", async (t) => {
  const { page } = await setup(t, { engineFrame: true });
  await runAction(page, "Validate");
  await page.getByRole("tab", { name: "Engine" }).waitFor();
  await page.locator(".engine-tui").waitFor();
  const text = await page.locator(".engine-tui").innerText();
  for (const letter of ["N", "o", "r", "m"])
    assert.ok(text.includes(letter), letter);
});

test("focused Engine terminal forwards navigation keys", async (t) => {
  const { page, calls } = await setup(t, { engineFrame: true });
  await runAction(page, "Validate");
  await page.getByRole("tab", { name: "Engine" }).waitFor();
  const terminal = page.locator(".engine-tui");
  await terminal.click();
  await page.keyboard.press("ArrowDown");
  await page.waitForTimeout(60);
  await page.keyboard.press("d");
  await page.keyboard.press("Escape");
  await page.waitForFunction(
    () => document.activeElement?.className !== "engine-tui",
  );
  assert.ok(calls.includes("navigation:down"), calls.join(","));
  assert.ok(calls.includes("navigation:d"), calls.join(","));
});

test("execution toolbar has one row and no session buttons", async (t) => {
  const { page } = await setup(t);
  await runAction(page, "Validate");
  await page.getByRole("tab", { name: "Output" }).waitFor();
  await runAction(page, "Plan");
  await page.waitForTimeout(200);
  assert.equal(await page.locator(".op-console-sessions").count(), 0);
  assert.equal(await page.locator(".op-console").count(), 1);
  assert.equal(await page.locator(".execute-actions button").count(), 4);
  assert.ok(
    await page.getByRole("button", { name: "Run", exact: true }).isVisible(),
  );
  assert.equal(
    await page.getByRole("button", { name: "Run pipeline" }).count(),
    0,
  );
});

test("rapid Depth toggling stays consistent", async (t) => {
  const { page } = await setup(t);
  await page.getByText("Instruments · 1").waitFor();
  const depth = page.getByRole("checkbox", { name: "Depth for BTCUSDT" });
  // How many of these land depends on response timing, so assert consistency.
  for (let i = 0; i < 21; i++) await depth.click({ force: true });
  await page.waitForTimeout(500);
  assert.equal(await page.locator(".instruments-table tbody tr").count(), 1);
  assert.equal(
    await page.getByText("(2 requests)").count(),
    (await depth.isChecked()) ? 1 : 0,
  );
  assert.equal(await page.locator('[role="alert"]').count(), 0);
  if (!(await depth.isChecked())) {
    await depth.click({ force: true });
    await page.waitForTimeout(300);
  }
  // One more toggle off, then on again.
  await depth.click({ force: true });
  await page.waitForTimeout(300);
  assert.equal(await depth.isChecked(), false);
  await depth.click({ force: true });
  await page.waitForTimeout(300);
  assert.equal(await depth.isChecked(), true);
});

test("each execution option submits only its own behavior", async (t) => {
  const { page } = await setup(t);
  const bodies: Record<string, unknown>[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/workflows/review"))
      bodies.push(request.postDataJSON() as Record<string, unknown>);
  });
  await page.getByLabel("Refresh provider metadata").check();
  await runAction(page, "Plan");
  await page.waitForTimeout(500);
  await page.getByLabel("Verify local archives").check();
  await page.getByLabel("Refresh provider metadata").uncheck();
  await runAction(page, "Map");
  await page.waitForTimeout(500);
  assert.equal(bodies[0].verify_local, false);
  assert.equal(bodies[0].refresh, undefined);
  assert.equal(bodies[1].refresh, false);
  assert.equal(bodies[1].verify_local, undefined);
});

function operation(over: Record<string, unknown>) {
  return {
    id: "op-1",
    action: "acquisition download",
    reference: "saved_recipe",
    family: "acquisition",
    run_id: null,
    state: "running",
    active: true,
    monitored: false,
    started_at: new Date().toISOString(),
    finished_at: null,
    environment: "production",
    ...over,
  };
}

test("a reload reattaches by backend identity without resubmitting", async (t) => {
  const running = operation({
    progress: { acquisition: acquisitionSnapshot() },
  });
  const { page, calls } = await setup(t, {
    listed: [running],
    operationStates: [running],
  });
  const monitor = page.getByLabel("Acquisition progress");
  await monitor.getByText(/Files resolved 35\/40/).waitFor();
  await monitor.getByText(/Verifying local archive/).waitFor();
  assert.deepEqual(calls, []);
});

test("another recipe's operation is linked, never attached", async (t) => {
  const other = operation({ reference: "bybit_start" });
  const { page } = await setup(t, {
    listed: [other],
    operationStates: [other],
  });
  await page
    .getByText(/Another operation is running — .*bybit_start/)
    .waitFor();
  assert.equal(await page.locator(".op-console").count(), 0);
  assert.equal(await page.getByRole("button", { name: /Cancel/ }).count(), 0);
});

test("clear hides past events and keeps showing new ones", async (t) => {
  const events = (count: number) =>
    Array.from({ length: count }, (_, i) => [
      new Date().toISOString(),
      "phase " + (i + 1),
    ]);
  const first = operation({ events: events(2), event_total: 2 });
  const later = operation({ events: events(3), event_total: 3 });
  const states = [first];
  const { page } = await setup(t, {
    listed: [first],
    operationStates: states,
  });
  const console_ = page.locator(".op-console");
  await console_.getByText("phase 2").waitFor();
  await page.getByRole("button", { name: "Clear" }).click();
  assert.equal(await console_.getByText("phase 2").count(), 0);
  states[0] = later;
  await console_.getByText("phase 3").waitFor();
  assert.equal(await console_.getByText("phase 1").count(), 0);
});

type Page = Awaited<ReturnType<typeof setup>>["page"];
const validate = (page: Page) =>
  page.getByRole("button", { name: "Validate", exact: true });
const periodError = (page: Page) =>
  page.getByRole("alert").filter({ hasText: /End must be after|valid UTC/ });

for (const [which, value] of [
  ["start", "2026-12-22T00:00"],
  ["end", "2026-11-01T00:00"],
  ["start", ""],
] as const) {
  test(`an invalid ${which} (${value || "cleared"}) survives leaving the other date`, async (t) => {
    const { page } = await setup(t);
    const start = page.getByLabel("Period start");
    const end = page.getByLabel("Period end");
    const [changed, other] = which === "start" ? [start, end] : [end, start];
    await changed.fill(value);
    await other.focus();
    await periodError(page).waitFor();
    await other.blur();
    await page.getByRole("button", { name: "Discard" }).focus();
    assert.equal(await periodError(page).count(), 1);
    assert.equal(await validate(page).isDisabled(), true);
    assert.equal(
      await page.locator(".save-bar button.primary").isDisabled(),
      true,
    );
    await page.getByRole("button", { name: "Discard" }).click();
    assert.equal(await start.inputValue(), "2026-12-01T00:00");
    assert.equal(await end.inputValue(), "2026-12-21T00:00");
    await periodError(page).waitFor({ state: "detached" });
    assert.equal(await validate(page).isEnabled(), true);
  });
}

test("execution stays disabled while an edit is in flight, and after it fails", async (t) => {
  const { page, calls } = await setup(t);
  let release = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/v1/workflows/form", async (route) => {
    const body = route.request().postDataJSON() as { append?: unknown };
    if (!body.append) return route.fallback();
    await gate;
    await route.fulfill({
      status: 422,
      json: { detail: "Unsupported depth." },
    });
  });
  const depth = page.getByRole("checkbox", { name: "Depth for BTCUSDT" });
  await depth.click();
  await page.waitForFunction(
    () =>
      document.querySelector(".save-bar [role=status]")?.textContent ===
      "Unsaved changes",
  );
  assert.equal(await validate(page).isDisabled(), true);
  release();
  await page.getByText("Unsupported depth.").first().waitFor();
  assert.equal(await validate(page).isDisabled(), true);
  assert.deepEqual(calls, []);
  await page.getByRole("button", { name: "Discard" }).click();
  await page.waitForFunction(
    () =>
      document.querySelector(".save-bar [role=status]")?.textContent ===
      "Saved",
  );
  assert.equal(await validate(page).isEnabled(), true);
});
