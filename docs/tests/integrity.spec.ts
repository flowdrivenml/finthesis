import { test, expect, type Page } from "@playwright/test";
import { acquisition, merge } from "../components/explorer/streams";
import { normalization, policy } from "../components/explorer/normalization";
import { conversion, valuation } from "../components/explorer/conversion";
import { publication, research } from "../components/explorer/publication";

const lessons = {
  acquire: acquisition,
  normalize: normalization,
  merge,
  convert: conversion,
  publication,
  research,
};

async function visit(page: Page, hash = "") {
  await page.goto("workflows/explorer/" + hash);
  await expect(page.locator(".we-wires g")).toHaveCount(5);
}

test("gap count equality, external trade eligibility and causal ordering", () => {
  for (let limit = 0; limit <= 10; limit++) {
    for (let count = 0; count <= 10; count++) {
      expect(policy(count, limit).tone).toBe(
        count === 0 ? "success" : count <= limit ? "warning" : "error",
      );
    }
  }
  expect([-1, 0, 1, 5, 6].map((age) => valuation(age).steps[2][0])).toEqual([
    "null",
    "null",
    "99.9 USDC",
    "99.9 USDC",
    "null",
  ]);
  expect(merge.trials[0].steps.map((step) => step[0])).toEqual([
    "210 ns",
    "215 ns",
    "220 ns",
  ]);
  expect(merge.trials[1].steps.map((step) => step[0])).toEqual([
    "215 ns",
    "220 ns",
    "210 ns",
  ]);
  expect(merge.trials[3].steps.map((step) => step[1])).toEqual([
    "Rank 3",
    "Rank 14",
  ]);
});

for (const width of [320, 1366]) {
  test(
    "every integrity example renders within " + width + "px",
    async ({ page }) => {
      await page.setViewportSize({ width, height: 820 });
      await visit(page);
      if (width === 320) await page.getByLabel("Switch theme").click();
      const story = page.locator(".we-story");
      for (const [area, lesson] of Object.entries(lessons)) {
        const button = page.locator("#inspect-" + area);
        await button.click();
        await expect(button).toHaveAttribute("aria-pressed", "true");
        for (const trial of lesson.trials) {
          const option = story.getByRole("button", {
            name: trial.label,
            exact: true,
          });
          await option.click();
          await expect(option).toHaveAttribute("aria-pressed", "true");
          await expect(story.locator(".we-outcome strong").first()).toHaveText(
            trial.title,
          );
          const steps = story.locator(".we-steps").first();
          await expect(steps.locator("strong")).toHaveText(
            trial.steps.map((s) => s[0]),
          );
          await expect(steps.locator("li span")).toHaveText(
            trial.steps.map((s) => s[1]),
          );
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
          ).toBe(width);
        }
      }
    },
  );
}

test("graph actions and deep links select the right lesson and guide links resolve", async ({
  page,
  request,
}) => {
  await visit(page, "#inspect-research");
  await expect(page.locator("#inspect-research")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  for (const [selector, area] of [
    [".we-inputs", "acquire"],
    [".we-node[data-stage=merged]", "merge"],
    [".we-summary", "publication"],
  ]) {
    await page.locator(selector + " .we-jump").press("Enter");
    await expect(page.locator("#inspect-" + area)).toBeFocused();
    await expect(page.locator("#inspect-" + area)).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  }
  await page.getByRole("button", { name: "Next example" }).click();
  await expect(page.locator("#inspect-research")).toBeFocused();
  const links = new Set<string>();
  for (const [area, lesson] of Object.entries(lessons)) {
    await page.locator("#inspect-" + area).click();
    const checks = page.locator(".we-checks details");
    await expect(checks).toHaveCount(lesson.checks.length);
    for (const check of await checks.all()) {
      if ((await check.getAttribute("open")) === null)
        await check.locator("summary").press("Enter");
      await expect(check.locator("a")).toBeVisible();
    }
    for (const link of await page
      .locator(".we-checks a")
      .evaluateAll((anchors) =>
        anchors.map((a) => (a as HTMLAnchorElement).href),
      ))
      links.add(link);
  }
  for (const link of links) {
    const url = new URL(link);
    expect(url.pathname).toMatch(/^\/finthesis\//);
    const response = await request.get(url.href);
    expect(response.ok(), link).toBe(true);
    if (url.hash)
      expect(await response.text(), link).toContain(
        'id="' + url.hash.slice(1) + '"',
      );
  }
});

test("keyboard experiments leave executable configuration unchanged", async ({
  page,
}) => {
  await visit(page);
  await page.locator(".we-config summary").press("Enter");
  const code = page.locator(".we-recipe code").first();
  const recipe = await code.textContent();
  await page.locator(".we-policy summary").press("Enter");
  const violations = page.getByRole("slider", { name: "Violations" });
  const status = page.locator(".we-policy .we-outcome");
  await expect(status).toContainText("Degraded");
  await violations.press("Home");
  await expect(status).toContainText("Clean");
  await violations.press("End");
  await expect(status).toContainText("Failed");
  await page.getByRole("slider", { name: "Permitted count" }).press("End");
  await expect(status).toContainText("Degraded");
  await page.locator("#inspect-convert").press("Enter");
  const age = page.getByRole("slider", { name: "Reference age at event" });
  const result = page.locator(".we-story .we-outcome");
  await age.press("ArrowLeft");
  await age.press("ArrowLeft");
  await expect(result).toContainText("strictly earlier");
  for (let i = 0; i < 5; i++) await age.press("ArrowRight");
  await expect(result).toContainText("exactly five seconds");
  await age.press("ArrowRight");
  await expect(result).toContainText("too old");
  expect(await code.textContent()).toBe(recipe);
});
