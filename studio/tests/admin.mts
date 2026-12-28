import assert from "node:assert/strict";
import type { Page } from "playwright";

export async function adminChecks(page: Page) {
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto(new URL("/configuration", page.url()).href);
  // Settings are edited in their own rows, then reviewed and saved together.
  const table = page.locator(".settings-table");
  await button("Edit Maximum concurrent requests").click();
  await table.locator("input").fill("5");
  await button("Confirm Maximum concurrent requests").click();
  await button("Edit Maximum attempts").click();
  await table.locator("input").fill("7");
  await button("Confirm Maximum attempts").click();
  await button("Review & save").click();
  await page.getByRole("heading", { name: "Review changes" }).waitFor();
  await button("Apply change").click();
  await page
    .getByText("Application settings saved.", { exact: false })
    .waitFor();
  await page.goto(new URL("/storage", page.url()).href);
  await page.getByText("Inspect Parquet partitions").click();
  await page.getByLabel("ID or output reference").fill("1");
  await button("Read selection").click();
  await page.getByText("file:1", { exact: true }).waitFor();
  await page.getByRole("combobox", { name: "Inspection" }).selectOption("head");
  await page
    .getByLabel("Columns", { exact: true })
    .fill("event_timestamp_ns,stream_id");
  await button("Read selection").click();
  await page
    .getByText("1793059200000000001", { exact: true })
    .first()
    .waitFor();
  await page.getByText("Inspect Parquet partitions").click();
  await button("Review backup").click();
  const destination = await page.locator(".system-review strong").innerText();
  assert.match(destination, /^data\/backups\/[0-9a-f]{32}$/);
  await button("Confirm backup").click();
  await page.getByText("Backup written", { exact: false }).waitFor();
  await page.goto(new URL("/diagnostics", page.url()).href);
  await page.getByText("Restore a Testing backup").click();
  await page.getByLabel("Backup ID").fill(destination.split("/")[2]);
  await button("Review restore").click();
  const target = await page.locator(".system-review label code").innerText();
  assert.match(target, /^finthesis_restore_[0-9a-f]+$/);
  assert.ok(await button("Confirm review").isDisabled());
  await page.locator(".system-review input").fill(target);
  await button("Confirm review").click();
  await page
    .getByText("Restored a separate registry", { exact: false })
    .waitFor();
  await page.goto(new URL("/runs", page.url()).href);
  await page.getByText("Retained evidence and run maintenance").click();
  await button("Inspect 50 candidates").click();
  await page
    .getByText("Register verified retained evidence.", { exact: false })
    .waitFor();
  await button("Close review").click();
}
