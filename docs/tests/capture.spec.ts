import { test, expect } from "@playwright/test";

test("workspace screenshots open and zoom from the keyboard", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("workflows/studio/");
  const preview = page.getByRole("link", {
    name: /Enlarge screenshot of FinThesis Studio/,
  });
  await expect(preview).toHaveAttribute(
    "href",
    "/finthesis/assets/screens/studio-home.webp",
  );
  await preview.focus();
  await preview.press("Enter");
  const dialog = page.getByRole("dialog", { name: /FinThesis Studio/ });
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

test("Studio and managed editor captures load from the exported site", async ({
  page,
}) => {
  for (const [path, names] of [
    ["workflows/studio/", ["studio-home", "studio-creator", "studio-dataset"]],
    ["research/templates/", ["studio-templates"]],
    ["research/environments/", ["studio-environments"]],
    ["research/notebooks/", ["lab-stream"]],
  ] as const) {
    await page.goto(path);
    for (const name of names) {
      const file = "/finthesis/assets/screens/" + name + ".webp";
      const link = page.locator(`a[href="${file}"]`);
      await link.scrollIntoViewIfNeeded();
      const image = link.getByRole("img");
      await expect(image).toHaveAttribute("alt", /\S/);
      await expect
        .poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth))
        .toBeGreaterThan(0);
    }
  }
});
