import { test as base, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { pages } from "../lib/source";
import { diagrams } from "../components/diagrams/definitions";

const test = base.extend<{ diagnostics: void }>({
  diagnostics: [
    async ({ page }, use) => {
      const issues: string[] = [];
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") issues.push(m.text());
      });
      page.on("response", (r) => {
        if (r.status() >= 400) issues.push(r.status() + " " + r.url());
      });
      await use();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      expect(issues).toEqual([]);
    },
    { auto: true },
  ],
});

for (const width of [390, 1366]) {
  test.describe("viewport " + width, () => {
    test.use({ viewport: { width, height: 900 } });
    test("navigate and search the exported index with the keyboard", async ({
      page,
    }) => {
      await page.goto("overview/");
      await expect(page.locator("html")).toHaveClass(/dark/);
      await expect(page.locator(".portrait img")).toHaveJSProperty(
        "complete",
        true,
      );
      await page.getByRole("button", { name: "Switch theme" }).click();
      await expect(page.locator("html")).toHaveClass(/light/);
      await page.getByRole("link", { name: "Get started" }).click();
      await expect(page.locator("h1 a")).toHaveText("Getting Started");
      await page.reload();
      await expect(page.locator("html")).toHaveClass(/light/);
      if (width < 600) {
        await page
          .getByRole("button", { name: "Open Sidebar" })
          .first()
          .click();
        await expect(
          page.getByRole("link", { name: "Quick Start", exact: true }).first(),
        ).toBeVisible();
        await page.keyboard.press("Escape");
      }
      await page.keyboard.press("Control+k");
      await page.getByRole("dialog").locator("input").fill("normalization");
      await expect(
        page.getByRole("option", { name: "Normalization profile field index" }),
      ).toBeVisible();
      await page.keyboard.press("ArrowDown");
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/finthesis\/.+normalization/);
      await expect(page.locator("h1")).toContainText(/normalization/i);
    });
    test("read mathematics, footnotes, tables, code and historical links", async ({
      page,
    }) => {
      await page.goto("concepts/time/");
      await expect(page.locator(".katex-display .katex-html")).toBeVisible();
      await expect(
        page.locator(".katex-display .katex-mathml math"),
      ).toBeAttached();
      const legacy = await page.request.get("workflows/forge-tui/");
      expect(await legacy.text()).toContain('name="robots" content="noindex"');
      await page.goto("workflows/forge-tui/");
      await expect(page).toHaveURL(/workflows\/studio\/$/);
      const search = await page.request.get("search.json");
      expect(await search.text()).not.toContain("workflows/forge-tui");
      await page.goto("development/normalize/");
      await expect(page.locator("a[data-footnote-ref]").first()).toBeVisible();
      await expect(page.locator("[data-footnotes]")).toBeAttached();
      await page.goto(
        "configuration/application/?from=studio#setting-presentation.color",
      );
      await expect(page).toHaveURL(
        /reference\/configuration\/application\/\?from=studio#setting-presentation.color$/,
      );
      await expect(page.locator("td:has(:target)")).toBeInViewport();
      await expect(page.locator("pre").first()).toContainText("ft config show");
      await page.goto("research/notebooks/");
      const fixture = await page.request.get(
        "examples/notebooks/dataset_fixtures.py",
      );
      expect(await fixture.body()).toEqual(
        readFileSync("content/examples/notebooks/dataset_fixtures.py"),
      );
      const download = page.waitForEvent("download");
      await page
        .getByRole("link", { name: "dataset inspection notebook" })
        .click();
      expect((await download).suggestedFilename()).toBe(
        "dataset_inspection.ipynb",
      );
    });
    test("render all graphs, state diagrams and sequences", async ({
      page,
    }) => {
      test.setTimeout(150000);
      if (width < 600)
        await page.addInitScript(() => localStorage.setItem("theme", "light"));
      const seen = new Set<string>();
      for (const doc of pages) {
        const source = readFileSync("content/" + doc.file, "utf8");
        const names = Array.from(
          source.matchAll(/(?:```flow\n|<Diagram name=")([\w-]+)/g),
          (m) => m[1],
        );
        const specialized = source.match(/```mermaid/g)?.length ?? 0;
        if (!names.length && !specialized) continue;
        await page.goto(doc.url.slice(1) + "/");
        await expect(page.locator(".specialized svg")).toHaveCount(specialized);
        for (const svg of await page.locator(".specialized svg").all())
          await expect(svg).toHaveAttribute("aria-label", /.+/);
        for (const name of names) {
          if (name === "run-outcomes") {
            await expect(
              page.getByRole("group", { name: "Choose an outcome" }),
            ).toBeVisible();
            continue;
          }
          seen.add(name);
          const data = diagrams[name as keyof typeof diagrams];
          const graph = page.getByRole("figure", {
            name: data.title,
            exact: true,
          });
          await graph.getByRole("button", { name: "Explore graph" }).click();
          await expect(graph.locator(".react-flow__edge")).toHaveCount(
            data.edges.length,
          );
          await expect(graph.locator(".react-flow__node")).toHaveCount(
            Object.keys(data.nodes).length,
          );
          if ("groups" in data)
            expect(Object.values(data.groups).flat().sort()).toEqual(
              Object.keys(data.nodes).sort(),
            );
          if (name === "architecture") {
            await graph.getByRole("button", { name: "Full screen" }).click();
            await expect(page.locator("figure:fullscreen")).toBeVisible();
            await graph.getByRole("button", { name: "Full screen" }).click();
            await expect(page.locator("figure:fullscreen")).toHaveCount(0);
            const viewport = graph.locator(".react-flow__viewport");
            const initial = await viewport.evaluate(
              (element) => getComputedStyle(element).transform,
            );
            await graph.getByRole("button", { name: "Zoom In" }).click();
            await expect(viewport).not.toHaveCSS("transform", initial);
            await graph.getByRole("button", { name: "Fit View" }).click();
          }
          await graph.locator("select").selectOption({ index: 1 });
          await expect(graph.locator(".react-flow__viewport")).toHaveCSS(
            "transform",
            /matrix\(1\.15/,
          );
          await graph.getByText("Reset", { exact: true }).click();
          await expect(graph.locator("select")).toHaveValue("");
        }
      }
      expect([...seen].sort()).toEqual(Object.keys(diagrams).sort());
    });
  });
}

test("Python workflows lead to all ten executable notebook sources", async ({
  page,
  request,
}) => {
  await page.goto("./python/");
  await expect(page.getByRole("heading", { level: 1 }).locator("a")).toHaveText(
    "Python workflows",
  );
  await page
    .getByRole("link", { name: "example notebooks", exact: true })
    .click();
  const links = page.locator('a[href*="/notebooks/workflows/"][href$=".py"]');
  await expect(links).toHaveCount(10);
  for (const url of await links.evaluateAll((items: HTMLAnchorElement[]) =>
    items.map((item) => item.href),
  )) {
    expect(new URL(url).pathname).toContain(
      "/finthesis/examples/notebooks/workflows/",
    );
    const response = await request.get(url);
    expect(response.ok()).toBe(true);
    expect(await response.text()).toContain("import marimo");
  }
});
