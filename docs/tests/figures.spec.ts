import { test, expect } from "@playwright/test";

test("pipeline preview follows the Quick Start until Conversion is enabled", async ({
  page,
}) => {
  await page.goto("workflows/pipeline/");
  const figure = page.getByRole("figure", {
    name: "Historical pipeline",
    exact: true,
  });
  await expect(figure.getByRole("button", { name: /Convert/ })).toHaveCount(0);
  await figure.getByRole("button", { name: /Normalize/ }).click();
  await expect(figure.locator(".stage-info")).toContainText(
    "Registered primary-file IDs",
  );
  const toggle = figure.getByLabel("Show optional conversion");
  await toggle.focus();
  await page.keyboard.press("Space");
  await figure.getByRole("button", { name: /Convert/ }).click();
  await expect(figure.locator(".stage-info")).toContainText(
    "Indexed output reference",
  );
  await expect(figure.getByRole("link")).toHaveAttribute(
    "href",
    "/finthesis/workflows/conversion/",
  );
  await toggle.uncheck();
  await expect(figure.getByRole("button", { name: /Merge/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("data model distinguishes physical files from registry references", async ({
  page,
}) => {
  await page.goto("concepts/data-model/");
  const figure = page.locator("figure.graph");
  const file = figure.getByRole("button", { name: "Primary Parquet files" });
  await file.focus();
  await page.keyboard.press("Enter");
  await expect(figure.locator(".node-info")).toContainText(
    "Registered primary-file records",
  );
  await expect(figure.locator(".node-info")).toContainText(
    "Parquet row groups",
  );
  await figure.getByRole("button", { name: "Explore graph" }).click();
  await figure.locator("select").selectOption("Primary");
  await expect(figure.locator(".react-flow__node.upstream")).toHaveCount(4);
  await expect(figure.locator(".react-flow__node.downstream")).toHaveCount(2);
  await expect(figure.locator(".react-flow__node.unrelated")).toHaveCount(3);
});

test("the archive illustration distinguishes missing input from observed times", async ({
  page,
}) => {
  await page.goto("concepts/time/");
  await expect(page.locator(".coverage time")).toHaveText([
    "2026-10-27T00:00:00Z",
    "2026-10-30T00:00:00Z",
  ]);
  await expect(page.locator(".tracks .missing")).toHaveText("Missing");
});

test("failed verification points to diagnostics and keeps recovery separate", async ({
  page,
}) => {
  await page.goto("concepts/execution/");
  const figure = page.locator("figure.graph");
  const no = figure.getByRole("button", { name: /No Inspect publication/ });
  await no.click();
  await expect(no).toHaveAttribute("data-role", "failure");
  await expect(figure.locator(".node-info")).toContainText(
    "Physical verification passes?",
  );
  await expect(
    figure.getByRole("button", { name: /Pending or failed/ }),
  ).toHaveAttribute("data-role", "recovery");
});
