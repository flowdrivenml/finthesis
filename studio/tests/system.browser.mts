import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { startHarness } from "./browser-harness.mts";

const UUID = "87e995c1-ce90-4c9b-9c31-0687316373a0";

function setting(field: string, overrides: Record<string, unknown> = {}) {
  return {
    field,
    value: "Unset",
    source: "Default",
    version: "a".repeat(64),
    purpose: "Human-readable purpose.",
    kind: "string",
    choices: [],
    editable: true,
    reset: false,
    risk: "ordinary",
    constraint: {},
    default: null,
    ...overrides,
  };
}

const APPLICATION = [
  setting("version", { value: "1", kind: "integer", editable: false }),
  setting("storage.data_root", {
    value: "Workspace data",
    kind: "path",
    choices: ["Workspace data", "Custom location"],
  }),
  setting("presentation.mode", {
    value: "progress",
    kind: "enum",
    choices: ["progress", "quiet"],
  }),
  setting("presentation.color", {
    value: "auto",
    kind: "enum",
    choices: ["auto", "always", "never"],
  }),
  setting("presentation.editor", { value: "Automatic", kind: "string" }),
  setting("http.requests_per_second", { value: "10.0", kind: "rate" }),
  setting("http.max_concurrent", { value: "8", kind: "integer" }),
  setting("http.timeout_seconds", {
    value: "30.0",
    kind: "integer",
    constraint: { minimum: 1, maximum: 300 },
    default: "30",
  }),
  setting("http.max_attempts", { value: "3", kind: "integer" }),
  setting("cache.max_bytes", {
    value: "8589934592",
    kind: "bytes",
    constraint: { minimum: 1024 },
    default: "8589934592",
  }),
  setting("feature.enabled", {
    value: "true",
    kind: "boolean",
    default: "true",
  }),
  setting("future_setting", { value: "x", kind: "string" }),
];

const ENGINE = [
  setting("normalize.schema_version", {
    value: "2",
    kind: "integer",
    editable: false,
  }),
  setting("normalize.max_workers", { value: "4", kind: "integer" }),
];

async function setup(t: TestContext) {
  const { browser, url, cleanup } = await startHarness(
    "tests/system-harness.config.ts",
    "system-harness",
  );
  t.after(cleanup);
  const page = await (await browser.newContext()).newPage();
  await page.route("**/api/v1/**", async (route) => {
    const reqUrl = new URL(route.request().url());
    if (reqUrl.pathname === "/api/v1/configuration") {
      const section = reqUrl.searchParams.get("section");
      await route.fulfill({
        json: section === "application" ? APPLICATION : ENGINE,
      });
    } else if (reqUrl.pathname === "/api/v1/configuration/preview") {
      const body = route.request().postDataJSON() as {
        field: string;
        value: string | null;
      };
      await route.fulfill({
        json: {
          id: "review-1",
          acknowledgement: false,
          updates: [
            {
              field: body.field,
              before: "30.0",
              after: body.value ?? "Unset",
              source: "Application TOML",
            },
          ],
        },
      });
    } else if (reqUrl.pathname === "/api/v1/configuration/confirm") {
      await route.fulfill({ json: { message: "Settings saved." } });
    } else {
      await route.fulfill({ status: 404, json: {} });
    }
  });
  await page.goto(url + "/configuration");
  await page.getByText("Configuration version").waitFor();
  return { page };
}

test("headers omit the registry UUID and show friendly labels and values", async (t) => {
  const { page } = await setup(t);
  assert.equal(
    await page
      .locator("body")
      .innerText()
      .then((s) => s.includes(UUID)),
    false,
  );
  for (const label of [
    "Configuration version",
    "Data directory",
    "Progress display",
    "Terminal colors",
    "Default editor",
    "Requests per second",
    "Maximum concurrent requests",
    "Request timeout",
    "Maximum attempts",
    "Future setting",
  ]) {
    assert.ok(await page.getByText(label).count(), label);
  }
  assert.equal(
    await page.locator("td", { hasText: "http.timeout_seconds" }).count(),
    0,
  );
  assert.ok((await page.getByText("30 seconds", { exact: true }).count()) >= 1);
  assert.ok((await page.getByText("8 GiB", { exact: true }).count()) >= 1);
  assert.ok((await page.getByText("Enabled", { exact: true }).count()) >= 1);
  assert.equal(
    await page.getByText("10 requests per second", { exact: true }).count(),
    1,
  );
  await page.screenshot({ path: "/tmp/configuration-application.png" });
});

test("search finds settings by label and by internal key", async (t) => {
  const { page } = await setup(t);
  const filter = page.getByLabel("Filter settings");
  await filter.fill("Request timeout");
  await page.getByText("Request timeout").waitFor();
  assert.equal(await page.getByText("Data directory").count(), 0);
  await filter.fill("http.timeout_seconds");
  await page.getByText("Request timeout").waitFor();
  assert.equal(await page.getByText("Data directory").count(), 0);
});

test("documentation link follows the active section", async (t) => {
  const { page } = await setup(t);
  const link = page.locator("a[href*='reference/configuration/']");
  assert.equal(
    await link.getAttribute("href"),
    "https://flowdrivenml.github.io/finthesis/reference/configuration/application",
  );
  assert.equal(await link.getAttribute("target"), "_blank");
  await page.getByRole("button", { name: "Normalize" }).click();
  await page.getByText("Configuration version").waitFor();
  assert.equal(
    await link.getAttribute("href"),
    "https://flowdrivenml.github.io/finthesis/reference/configuration/normalization",
  );
  assert.ok(await page.getByText("Maximum workers").count());
});

test("inline editing stages a change without leaving the table", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Edit Request timeout" }).click();
  const input = page.getByRole("spinbutton", { name: "Request timeout" });
  await input.waitFor();
  assert.equal(await input.inputValue(), "30.0");
  await input.fill("45");
  await input.press("Enter");
  await page.getByText("1 unsaved change").waitFor();
  assert.match(
    await page.locator(".staged-bar").innerText(),
    /Request timeout/,
  );
  await page.getByRole("button", { name: "Review & save" }).click();
  await page.getByRole("button", { name: "Apply change" }).click();
  await page.getByText("Settings saved.").waitFor();
});

test("Escape cancels an inline edit and invalid input is flagged", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Edit Request timeout" }).click();
  const input = page.getByRole("spinbutton", { name: "Request timeout" });
  await input.fill("9999");
  await input.press("Enter");
  await page.getByText("Must be at most 300.").waitFor();
  await input.press("Escape");
  assert.equal(
    await page.getByRole("spinbutton", { name: "Request timeout" }).count(),
    0,
  );
  assert.equal(await page.getByText("30 seconds", { exact: true }).count(), 1);
});

test("bytes editing converts units and preserves exact bytes", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Edit Maximum cache size" }).click();
  const input = page.getByRole("spinbutton", { name: "Maximum cache size" });
  await input.waitFor();
  assert.equal(await input.inputValue(), "8");
  await input.fill("16");
  await input.press("Enter");
  await page.getByText("1 unsaved change").waitFor();
  await page.getByRole("button", { name: "Review & save" }).click();
  await page.getByText("16 GiB", { exact: true }).waitFor();
});

test("boolean editing uses a toggle", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Edit Enabled" }).click();
  const toggle = page.getByRole("switch", { name: "Enabled" });
  await toggle.waitFor();
  assert.equal(await toggle.getAttribute("aria-checked"), "true");
  await toggle.click();
  assert.equal(await toggle.getAttribute("aria-checked"), "false");
  await toggle.press("Enter");
  await page.getByText("1 unsaved change").waitFor();
});

test("descriptions expand and collapse without editing", async (t) => {
  const { page } = await setup(t);
  const row = page.locator("tr", { hasText: "Request timeout" }).first();
  await row.locator("button[aria-expanded]").click();

  await page.getByText(/How long to wait for a provider response/).waitFor();
  await page.screenshot({ path: "/tmp/configuration-expanded.png" });
  await row.locator("button").first().click();
  assert.equal(
    await page.getByText(/How long to wait for a provider response/).count(),
    0,
  );
});

test("settings are grouped and ordered by importance", async (t) => {
  const { page } = await setup(t);
  const text = await page.locator("tbody").innerText();
  assert.ok(
    text.indexOf("Network and acquisition") <
      text.indexOf("Requests per second"),
  );
  assert.ok(
    text.indexOf("Requests per second") <
      text.indexOf("Maximum concurrent requests"),
  );
  assert.ok(
    text.indexOf("Maximum concurrent requests") <
      text.indexOf("Request timeout"),
  );
  assert.ok(text.indexOf("Request timeout") < text.indexOf("Data directory"));
  await page.screenshot({ path: "/tmp/configuration-inline.png" });
});

test("read-only settings cannot be edited", async (t) => {
  const { page } = await setup(t);
  assert.equal(
    await page
      .getByRole("button", { name: "Edit Configuration version" })
      .count(),
    0,
  );
  assert.ok(await page.getByText("Read-only").count());
});

test("light theme renders the configuration table", async (t) => {
  const { page } = await setup(t);
  await page.emulateMedia({ colorScheme: "light" });
  await page.reload();
  await page.getByText("Configuration version").waitFor();
  await page.screenshot({ path: "/tmp/configuration-light.png" });
});

test("section and filter persist across reload", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Normalize" }).click();
  await page.getByText("Maximum workers").waitFor();
  await page.getByLabel("Filter settings").fill("workers");
  await page.waitForTimeout(200);
  await page.reload();
  await page.getByText("Maximum workers").waitFor();
  assert.equal(
    await page.getByLabel("Filter settings").inputValue(),
    "workers",
  );
});
