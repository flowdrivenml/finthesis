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
  setting("http.timeout_seconds", { value: "30.0", kind: "integer" }),
  setting("http.max_attempts", { value: "3", kind: "integer" }),
  setting("cache.max_bytes", { value: "8589934592", kind: "bytes" }),
  setting("feature.enabled", { value: "true", kind: "boolean" }),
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
    assert.ok(await page.getByText(label, { exact: true }).count(), label);
  }
  assert.equal(await page.getByText("http.timeout_seconds").count(), 0);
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
  await page.getByText("Request timeout", { exact: true }).waitFor();
  assert.equal(await page.getByText("Data directory").count(), 0);
  await filter.fill("http.timeout_seconds");
  await page.getByText("Request timeout", { exact: true }).waitFor();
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
  assert.equal(
    await page.getByText("Maximum workers", { exact: true }).count(),
    1,
  );
});

test("editing shows friendly labels and preserves the raw value", async (t) => {
  const { page } = await setup(t);
  await page.getByRole("button", { name: "Edit Request timeout" }).click();
  await page.getByRole("heading", { name: "Request timeout" }).waitFor();
  assert.equal(await page.getByText("http.timeout_seconds").count(), 0);
  const input = page.locator("section.system-review input.mono");
  assert.equal(await input.inputValue(), "30.0");
  await input.fill("45");
  await page.getByRole("button", { name: "Review change" }).click();
  await page.getByText("Request timeout").last().waitFor();
  await page.getByRole("button", { name: "Apply change" }).click();
  await page.getByText("Settings saved.").waitFor();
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
