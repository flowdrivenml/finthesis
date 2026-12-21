import { test, expect } from "@playwright/test";

test("workspace screenshots open and zoom from the keyboard", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("workflows/forge-tui/");
  const preview = page.getByRole("link", {
    name: /Enlarge screenshot of Forge Overview/,
  });
  await expect(preview).toHaveAttribute(
    "href",
    "/finthesis/assets/screens/overview.png",
  );
  await preview.focus();
  await preview.press("Enter");
  const dialog = page.getByRole("dialog", { name: /Forge Overview/ });
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Actual size" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(
    dialog.getByRole("button", { name: "Fit to screen" }),
  ).toBeVisible();
  await expect
    .poll(() =>
      dialog
        .getByRole("region")
        .evaluate((element) => element.scrollWidth > element.clientWidth),
    )
    .toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(preview).toBeFocused();
});
