import { devices, test, expect } from "@playwright/test";
import { rank, type Section } from "../lib/search";
import { readFileSync } from "node:fs";

test("search resolves every public section to an exported anchor", async ({
  request,
}) => {
  const response = await request.get("search.json");
  expect(response.ok()).toBe(true);
  const index: Section[] = await response.json();
  const files = new Map<string, Set<string>>();
  for (const { url } of index) {
    const [file, id] = url.split("#");
    if (!id) continue;
    if (!files.has(file)) {
      const html = readFileSync("out" + file + "index.html", "utf8");
      files.set(
        file,
        new Set(Array.from(html.matchAll(/\sid="([^"]+)"/g), (m) => m[1])),
      );
    }
    expect(files.get(file)?.has(id), url).toBe(true);
  }
  expect(files.size).toBeGreaterThan(50);
  const cases = [["Your data", /^\/workflows\/data\/$/]] as const;
  for (const [query, target] of cases) {
    expect(rank(index, query)[0]?.entry.url, query).toMatch(target);
  }
});

test.describe("Desktop search shortcut", () => {
  // Fumadocs renders ⌘ in the static export. Its client switches to Ctrl
  // on Windows and Linux when the keyboard provider mounts.
  test.use({ userAgent: devices["Desktop Chrome"].userAgent });

  test("keyboard search opens the matching guide section", async ({ page }) => {
    await page.goto("introduction/");
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(page.locator("[data-search-full] kbd").first()).toHaveText(
      "Ctrl",
    );
    await page.keyboard.press("Control+k");
    await page.getByRole("dialog").locator("input").fill("Instruments");
    await expect(page.getByRole("option").first()).toContainText("Instruments");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/finthesis\/workflows\/data\/#instruments$/);
    await expect(page.locator("#instruments")).toBeInViewport();
  });
});

test("field finder links to permanent settings and copies only the exact key", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("reference/configuration/normalization-runtime/");
  const filter = page.getByRole("searchbox", { name: "Find a field" });
  await filter.fill("workers integer settings explorer");
  const list = page.locator(".field-finder");
  await expect(
    list.getByRole("link", { name: "resources.workers", exact: true }),
  ).toHaveAttribute("href", "#setting-resources.workers");
  await expect(list).not.toContainText("Copy Anchor Link");
  await list
    .getByRole("button", { name: "Copy resources.workers", exact: true })
    .click();
  await expect(list.getByText("Copied", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "resources.workers",
  );
  await list
    .getByRole("link", { name: "resources.workers", exact: true })
    .click();
  await expect(page.locator("p:has(:target) + p strong")).toBeInViewport();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
