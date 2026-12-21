import assert from "node:assert/strict";
import type { Page } from "playwright";

export async function workflows(page: Page) {
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  await button("Pipeline").click();
  await page.getByLabel("Managed recipe").selectOption("");
  await page.getByLabel("New recipe name").fill("mixed");
  await button("Market requests · 1").click();
  await page.getByText("Choose an archive scope directly").click();
  const provider = page.getByLabel("Archive source");
  await provider.selectOption({
    label: "binance · linear · perpetual · trades · instrument",
  });
  await page.getByPlaceholder("BTCUSDT").fill("ETHUSDT");
  await button("Add request").click();
  await button("Append to draft").click();
  await button("Market requests · 2").waitFor();
  const toml = page.getByLabel("Recipe TOML");
  const mixed = await toml.inputValue();
  assert.match(mixed, /BTCUSDT/);
  assert.match(mixed, /ETHUSDT/);
  await page.getByRole("button", { name: /Remove configured binance/ }).click();
  await button("Market requests · 1").waitFor();
  assert.doesNotMatch(await toml.inputValue(), /ETHUSDT/);
  await button("Append to draft").click();
  await button("Market requests · 2").waitFor();
  await button("Conversion settings").click();
  await button("Add conversion").click();
  await button("Remove conversion").waitFor();
  assert.match(await toml.inputValue(), /target_quote = "USD"/);
  await button("Remove conversion").click();
  await button("Add conversion").waitFor();
  await button("Save recipe").click();
  await button("Duplicate").click();
  await page.getByLabel("Copy name").fill("mixed_copy");
  await button("Save copy").click();
  await page.waitForURL(/recipe=mixed_copy/);
  await button("Archive").click();
  await button("Confirm archive").click();
  await page.waitForURL(/recipe=$/);
  await button("Archived recipes").click();
  page.once("dialog", (d) => d.accept());
  await button("Restore").click();
  await page.waitForURL(/recipe=mixed_copy/);
  await button("View Python").click();
  await page
    .getByText("from forge.workflows import Workflows", { exact: false })
    .first()
    .waitFor();
  assert.match(await page.locator("pre").first().innerText(), /ETHUSDT/);
  assert.doesNotMatch(
    await page.locator("pre").first().innerText(),
    /recipe.run/,
  );
  const old = page.viewportSize();
  await page.setViewportSize({ width: 320, height: 800 });
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth),
    320,
  );
  if (old) await page.setViewportSize(old);
  const project = page
    .getByRole("combobox", { name: "Research project", exact: true })
    .last();
  await project.selectOption({ label: "Liquidity" });
  for (const [editor, ext] of [
    ["marimo", "py"],
    ["jupyter", "ipynb"],
  ]) {
    await page.getByLabel("Notebook environment").selectOption(editor);
    await button("Create workflow notebook").click();
    await page
      .getByText("notebooks/mixed_copy." + ext, { exact: true })
      .waitFor();
    const label = ext === "py" ? "marimo" : "JupyterLab";
    const [notebook] = await Promise.all([
      page.context().waitForEvent("page"),
      button("Open in " + label).click(),
    ]);
    try {
      await notebook
        .locator(ext === "py" ? ".cm-editor" : ".jp-Notebook")
        .first()
        .waitFor({ timeout: 30000 });
      assert.ok(notebook.url().startsWith("http://127.0.0.1:"));
      assert.ok(!notebook.url().includes("token="));
      if (ext === "py") assert.equal(await notebook.title(), "mixed_copy.py");
      else
        assert.ok(
          new URL(notebook.url()).pathname.endsWith("/mixed_copy.ipynb"),
        );
    } finally {
      await notebook.close();
    }
    page.once("dialog", (dialog) => dialog.accept());
    const stop = button("Stop " + label);
    const [shutdown] = await Promise.all([
      // Managed editors can spend 15 seconds shutting down their kernels.
      page.waitForResponse((response) => response.url().endsWith("/stop"), {
        timeout: 30000,
      }),
      stop.click(),
    ]);
    assert.ok(shutdown.ok());
    assert.equal((await shutdown.json()).state, "stopped");
    await stop.waitFor({ state: "detached" });
    await button("Create another").click();
  }
  await button("Run").click();
  await page.getByLabel("Stop after normalization preparation").check();
  await button("View Python").click();
  await page
    .getByText('recipe.run(stop_after="normalize.prepare")', { exact: false })
    .first()
    .waitFor();
  await button("Validate").click();
  await button("Review validate").click();
  await button("Confirm validate").click();
  await page.getByText("Valid", { exact: true }).first().waitFor();

  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  await button("Import").click();
  await button("Bind local recordings").click();
  const declaration = page.locator(".local-import form");
  await declaration.getByRole("checkbox", { name: /early.csv/ }).check();
  await declaration.getByLabel("Recipe and source key").fill("ticks");
  await declaration.getByLabel("Origin").selectOption("recording");
  await declaration
    .getByPlaceholder("venue.type.market.symbol")
    .fill("example_exchange.equity.equity.SYN");
  await declaration.getByLabel("Events").selectOption("trades");
  await declaration.getByLabel(/Supply specifications/).check();
  await declaration
    .getByLabel("Retrieval time (UTC)")
    .fill("2024-10-28T00:00:00Z");
  await declaration.getByLabel("Base asset").fill("SYN");
  await declaration.getByLabel("Quote asset").fill("USD");
  await button("Check and review").click();
  await button("Save reviewed recipe").click();
  await page.waitForURL(/recipe=ticks/);
  const binding = page
    .locator("details")
    .filter({ hasText: "Edit recording selection" });
  await binding.getByText("Edit recording selection").click();
  await binding.getByRole("checkbox", { name: /late.csv/ }).check();
  await button("Preview additions").click();
  await button("Save reviewed selection").waitFor();
  assert.doesNotMatch(await toml.inputValue(), /late.csv/);
  assert.match(await binding.locator("pre").innerText(), /late.csv/);
  await button("Save reviewed selection").click();
  await binding.locator("pre").waitFor({ state: "detached" });
  await page.reload();
  const saved = await toml.inputValue();
  assert.match(saved, /early.csv/);
  assert.match(saved, /late.csv/);

  await button("Normalize").click();
  await page.getByLabel("Managed recipe").selectOption("");
  await page.getByLabel("New recipe name").fill("single");
  await button("Save recipe").click();
  await page.waitForURL(/recipe=single/);
  await button("Merge").click();
  await page.getByLabel("Managed recipe").selectOption("");
  await page.getByLabel("New recipe name").fill("derived");
  await button("From recipe").click();
  await page.getByLabel("Normalization recipe").selectOption("single");
  await button("Replace draft from recipe").click();
  await button("Normalized inputs").click();
  await page.getByText("From single.toml", { exact: true }).waitFor();
  assert.match(await toml.inputValue(), /source = "single"/);
  await button("Save recipe").click();
  await page.waitForURL(/recipe=derived/);
}
