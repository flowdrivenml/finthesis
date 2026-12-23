import assert from "node:assert/strict";
import type { Page } from "playwright";

// This test runs in the browser fixture's disposable registry. Provider
// requests are reviewed only, so the suite stays independent of exchanges.
export async function verifyMarkets(page: Page) {
  const click = async (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  const visit = async (name: string) =>
    page.getByRole("link", { name, exact: true }).click();
  const workspace = page.locator(".market-browser");
  await visit("Markets");
  await click("Sync markets");
  await click("Binance");
  await click("spot");
  await click("Review request");
  await workspace
    .getByText("binance.spot, binance.linear, bybit.spot, bybit.linear")
    .waitFor();
  await click("Back to draft");
  await page.getByLabel("Action", { exact: true }).selectOption("init");
  await click("Review request");
  await workspace.getByText("turnover, volume").waitFor();
  await click("Back to draft");
  await click("Sync markets");
  // Ranking rules are edited in Configuration and saved after review.
  await page.getByRole("tab", { name: "Rankings", exact: true }).click();
  await click("Ranking settings");
  await page
    .getByLabel("Ranking rule", { exact: true })
    .selectOption({ label: "New ranking rule" });
  await page.getByLabel("Ranking name").fill("fixture_policy");
  await click("Save ranking rules");
  await click("Create ranking rule");
  await page.getByText("Saved ranking rules · fixture_policy").waitFor();
  await click("Recalculate ranking");
  await page.getByText("Publish from stored observations").waitFor();
  await click("Back to draft");
  await visit("Markets");
  await click("Add declaration");
  for (const [kind, source] of [
    ["exchange", 'code = "researchfixture"\nname = "Research fixture"'],
    [
      "instrument",
      'exchange = "researchfixture"\ninstrument_type = "equity"\nmarket_category = "equity"\nsymbol = "EXAMPLE"\nbase_asset = "EXAMPLE"\nquote_asset = "USD"',
    ],
    [
      "specs",
      'instrument = "researchfixture.equity.equity.EXAMPLE"\nquantity_type = "base"\ntick_size = "0.01"\nvalid_from = 2026-01-01T00:00:00Z\nvalid_to = 2099-01-01T00:00:00Z\nprovenance = "Browser fixture"',
    ],
  ]) {
    if (kind !== "exchange") await click("Another declaration");
    await page.getByLabel("Declaration type").selectOption(kind);
    await page.getByLabel("Declaration TOML").fill(source);
    await click("Validate declaration");
    await page.getByText("Valid declaration").waitFor();
    await click("Review declaration");
    await click("Confirm registration");
    await page
      .getByText("Registration checked against the selected registry.")
      .waitFor();
  }
  await page.getByRole("tab", { name: "Exchanges", exact: true }).click();
  await page.getByLabel("Search inventory").fill("researchfixture");
  await click("Search");
  await workspace
    .getByRole("cell", { name: "researchfixture", exact: true })
    .waitFor();
  // Declared history is evidence; the Specifications tab lists only current
  // provider specifications, so read the record the registry kept.
  const evidence = await page.request.get(
    new URL("/api/v1/inventory/evidence?search=researchfixture", page.url())
      .href,
  );
  const [record] = (await evidence.json()).rows;
  assert.equal(record.identity_key, "researchfixture/equity/equity/EXAMPLE");
  assert.equal(record.evidence_kind, "historical_declaration");
  assert.match(record.definition, /Browser fixture/);
  const catalogue = await page.request.get(
    new URL(
      "/api/v1/inventory/catalogue?entity=instrument&search=EXAMPLE",
      page.url(),
    ).href,
  );
  assert.equal((await catalogue.json()).rows[0].symbol, "EXAMPLE");
  await visit("Home");
}
