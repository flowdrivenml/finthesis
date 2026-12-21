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
  await click("Update market");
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
  await click("Policies");
  await click("New policy");
  await page.getByLabel("Policy name").fill("fixture_policy");
  await click("Validate policy");
  await page.getByText("Policy validated").waitFor();
  await click("Review policy");
  await click("Save policy");
  await page.getByText("Saved policy · fixture_policy").waitFor();
  await click("Build snapshot");
  await workspace.getByText("Publish from stored observations").waitFor();
  await click("Back to draft");
  await click("Rankings");
  await workspace.getByText("Snapshot maintenance").click();
  await page.getByLabel("Policy or snapshot ID").fill("fixture_policy");
  await click("Preview deletion");
  await workspace
    .getByText("No eligible snapshots.", { exact: false })
    .waitFor();
  assert(
    await page
      .getByRole("button", { name: "Delete eligible snapshots" })
      .isDisabled(),
  );
  await click("Back to draft");
  await visit("Catalogue");
  await click("Add declaration");
  for (const [kind, source] of [
    ["exchange", 'code = "researchfixture"\nname = "Research fixture"'],
    [
      "instrument",
      'exchange = "researchfixture"\ninstrument_type = "equity"\nmarket_category = "equity"\nsymbol = "EXAMPLE"\nbase_asset = "EXAMPLE"\nquote_asset = "USD"',
    ],
    [
      "specs",
      'instrument = "researchfixture.equity.equity.EXAMPLE"\nquantity_type = "base"\ntick_size = "0.01"\nvalid_from = 2026-01-01T00:00:00Z\nvalid_to = 2026-02-01T00:00:00Z\nprovenance = "Browser fixture"',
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
  await click("Exchanges");
  await page.getByLabel("Search inventory").fill("researchfixture");
  await click("Search");
  await click("researchfixture");
  await workspace.getByText("Recorded fields").waitFor();
  await click("Evidence");
  await page.getByLabel("Search inventory").fill("researchfixture");
  await click("Search");
  await click("researchfixture/equity/equity/EXAMPLE");
  await workspace.getByText(/Browser fixture/).waitFor();
  await click("Instruments");
  await click("EXAMPLE");
  await workspace.getByText(/historical_declaration ·/).waitFor();
  await visit("Overview");
}
