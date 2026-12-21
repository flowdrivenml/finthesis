import { test, expect, type Locator, type Page } from "@playwright/test";

async function preview(page: Page, scenario: string) {
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("workflows/explorer/");
  await expect(page.locator(".we-wires g").first()).toBeVisible();
  await page.getByRole("button", { name: scenario, exact: true }).click();
  const panel = page.locator(".we-config");
  await panel.locator("summary").click();
  return panel;
}

async function copied(page: Page, block: Locator) {
  await block.getByRole("button", { name: /^Copy / }).click();
  await expect(block.getByRole("button")).toHaveText("Copied");
  const source = await page.evaluate(() => navigator.clipboard.readText());
  expect(source).toBe(await block.locator("code").textContent());
  expect(source.endsWith("\n")).toBe(true);
  return source;
}

test("all previews follow the inputs, merge order and reference age without starting a job", async ({
  page,
}) => {
  const panel = await preview(page, "Quote conversion");
  await panel.getByRole("button", { name: "Advanced settings" }).click();
  const order = panel.getByLabel("Merge order");
  await expect(order.locator('[value="chronological"]')).toBeDisabled();
  await order.selectOption("causal");
  await panel.getByLabel("Maximum reference age").selectOption("5");
  const block = panel.locator(".we-recipe").first();
  const toml = await copied(page, block);
  expect(toml).toContain('[merge]\ntimeline_ordering = "causal"');
  expect(toml).toContain(
    '[convert]\ntarget_quote = "USDC"\nmax_staleness_ns = 5000000000',
  );
  expect(toml).not.toContain("integrity_policy");
  await panel.getByRole("tab", { name: "TOML" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(panel.getByRole("tab", { name: "Python" })).toBeFocused();
  await expect(block.locator(".we-keyword").first()).toHaveText("from");
  const python = await copied(page, block);
  expect(python).toContain('instruments=["USDCUSDT"]');
  expect(python).toContain('.merge(timeline_ordering="causal")');
  expect(python).toContain(
    '.convert(target="USDC", max_staleness_ns=5_000_000_000)',
  );
  expect(python).not.toContain(".run(");
  await panel.getByRole("button", { name: "Run locally after review" }).click();
  expect(await copied(page, panel.locator(".we-recipe").last())).toBe(
    "result = (await recipe.run()).require_success()\n",
  );
  await panel.getByRole("tab", { name: "CLI" }).click();
  const shell = await copied(page, block);
  expect(shell).toContain("binance spot USDCUSDT");
  expect(shell).toContain(
    "ft normalize config show --section integrity_policy",
  );
  expect(shell).toContain("ft pipeline plan explorer");
  expect(shell).not.toContain("ft pipeline run");
  await page.getByLabel("Target currency").selectOption("USDT");
  await expect(block.locator("code")).toContainText("Target USDT");
  await page.getByRole("button", { name: /Reset/ }).click();
  await panel.locator("summary").click();
  await expect(panel.getByRole("tab", { name: "TOML" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(block.locator("code")).not.toContainText("timeline_ordering");
});

test("short paths keep acquisition and normalization independent on mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  const panel = await preview(page, "Single market");
  await expect(panel.locator(".we-recipe")).toHaveCount(2);
  await panel.getByRole("tab", { name: "CLI" }).click();
  await expect(panel.locator("code").last()).toContainText(
    "ft acquisition plan explorer --cache-only",
  );
  await panel.getByRole("tab", { name: "Python" }).click();
  const code = panel.locator(".we-recipe code");
  await expect(code).toContainText('ft.parse("normalize", recipe.to_toml())');
  await page.getByRole("switch", { name: "Normalize" }).click();
  await expect(code).toContainText(".acquisition()");
  await expect(code).not.toContainText("normalize");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
});

test("adding depth to a trade-only preview clears a chronological override", async ({
  page,
}) => {
  const panel = await preview(page, "Single market");
  const depth = page
    .locator(".we-source")
    .getByRole("button", { name: "L2 depth" });
  await depth.click();
  await page.getByRole("switch", { name: "Merge" }).click();
  await panel.getByRole("button", { name: "Advanced settings" }).click();
  await panel.getByLabel("Merge order").selectOption("chronological");
  await expect(panel.locator(".we-recipe")).toContainText(
    'timeline_ordering = "chronological"',
  );
  await depth.click();
  await expect(panel.getByLabel("Merge order")).toHaveValue("auto");
  await expect(panel.locator(".we-recipe")).not.toContainText(
    "timeline_ordering",
  );
});
