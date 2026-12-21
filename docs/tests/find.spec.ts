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
  const cases = [
    [
      "blocked merge",
      /^\/workflows\/inspection\/runs\/#investigate-a-blocked-merge$/,
    ],
    ["ft runs report", /^\/(reference\/cli|workflows\/inspection)\/runs\/#/],
    ["bybit_quickstart", /^\/getting-started\/quickstart\/#/],
    ["registration recovery", /#registration-and-recovery$/],
    [
      "reconciliation.depth.overlap_policy",
      /normalization-runtime\/#setting-reconciliation\.depth\.overlap_policy$/,
    ],
    ["Workflow Explorer", /^\/workflows\/explorer\/$/],
    ["DatasetCatalog", /research\/python-api\/#datasetcatalog$/],
  ] as const;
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
    await page.getByRole("dialog").locator("input").fill("blocked merge");
    await expect(page.getByRole("option").first()).toContainText(
      "Investigate a blocked merge",
    );
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(
      /\/finthesis\/workflows\/inspection\/runs\/#investigate-a-blocked-merge$/,
    );
    await expect(page.locator("#investigate-a-blocked-merge")).toBeInViewport();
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

test("filter named TOML paths and declaration-specific catalogue fields", async ({
  page,
}) => {
  const results = page.locator(".field-finder");
  for (const [route, query, key] of [
    ["markets", "conversion.max_hops integer", "conversion.max_hops"],
    ["catalogue", "exchange code lowercase", "code"],
    ["catalogue", "specifications tick_size", "tick_size"],
  ]) {
    await page.goto("reference/configuration/" + route + "/");
    await results.getByRole("searchbox").fill(query);
    const item = results.getByRole("link", { name: key, exact: true });
    await expect(item).toBeVisible();
    await item.click();
    await expect(
      page.locator("h2:target,h3:target,td:has(:target)"),
    ).toBeInViewport();
  }
});
