import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { pages } from "../lib/source";
import { site } from "../lib/metadata";

test("share one canonical URL per page and omit redirects from discovery", async ({
  request,
}) => {
  const sitemap = await request.get("sitemap.xml");
  expect(sitemap.ok()).toBe(true);
  const links = Array.from(
    (await sitemap.text()).matchAll(/<loc>(.*?)<\/loc>/g),
    (m) => m[1],
  );
  expect(links.sort()).toEqual(
    [site, ...pages.map((p) => site + p.slug + "/")].sort(),
  );
  const titles = new Set<string>();
  for (const link of links) {
    const html = readFileSync(
      "out/" + link.slice(site.length) + "index.html",
      "utf8",
    );
    const title = html.match(/<title>(.+?)<\/title>/)?.[1];
    expect(title, link).toBeTruthy();
    expect(titles.has(title!), link).toBe(false);
    titles.add(title!);
    expect(html).toContain('rel="canonical" href="' + link + '"');
    expect(html).toContain('property="og:url" content="' + link + '"');
    expect(html).toContain(
      'property="og:image" content="' + site + 'assets/branding/share.png"',
    );
    expect(html).not.toMatch(
      /(?:src|href)="https?:\/\/(?:localhost|127\.0\.0\.1)/,
    );
  }
});

test("Markdown alerts render as labeled notes and retain inline links", async ({
  page,
}) => {
  await page.goto("workflows/conversion/");
  const note = page.locator(".technical-note").first();
  await expect(note).toContainText("Important");
  await expect(note).not.toContainText("[!IMPORTANT]");
  await expect(note.getByRole("link")).toHaveAttribute(
    "href",
    "/finthesis/development/convert/",
  );
});

test("keyboard users can follow the project and publication examples", async ({
  page,
}) => {
  await page.goto("overview/");
  await page.getByRole("tab", { name: "Project" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tabpanel")).toContainText("await recipe.plan()");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tabpanel").locator("pre")).toContainText(
    "market.discover",
  );
  await page.keyboard.press("End");
  await expect(page.getByRole("tabpanel")).toContainText("rows.head(3)");
  await page
    .getByRole("link", { name: "Notebook templates", exact: true })
    .first()
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "Notebook templates",
  );
});

for (const theme of ["dark", "light"]) {
  test("responsive handbook and homepage in " + theme, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const path of [
      "./",
      "overview/",
      "workflows/inspection/runs/",
      "workflows/pipeline/",
      "reference/configuration/normalization-runtime/",
      "concepts/data-model/",
      "reference/configuration/explorer/",
      "workflows/studio/",
      "research/marimo/",
      "research/notebooks/",
      "development/studio/",
    ]) {
      await page.goto(path);
      await expect(page.locator("html")).toHaveClass(new RegExp(theme));
      await page.evaluate(() => document.fonts.ready);
      for (const width of [320, 390, 768, 1024, 1366, 1440, 1920]) {
        await page.setViewportSize({ width, height: 900 });
        if (path === "./") {
          await expect(
            page.getByRole("link", { name: "Set up Studio" }),
          ).toBeVisible();
          await expect(
            page.getByRole("link", { name: "All documentation" }),
          ).toBeVisible();
        }
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth),
          path + " at " + width,
        ).toBeLessThanOrEqual(width);
      }
    }
  });
}

test("code tabs keep shell source separate from the JSON example", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("development/architecture/");
  const preview = page.getByRole("tab", { name: "Preview", exact: true });
  await preview.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  const output = page.getByRole("tabpanel", { name: "JSON excerpt" });
  await expect(output).toBeVisible();
  await output.getByRole("button", { name: "Copy", exact: true }).click();
  await expect(output.getByText("Copied", { exact: true })).toBeVisible();
  const data = await page.evaluate(() => navigator.clipboard.readText());
  expect(JSON.parse(data)).toEqual({
    schema_version: 1,
    kind: "historical_pipeline_validation",
    state: "valid",
  });
});
