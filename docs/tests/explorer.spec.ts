import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import {
  scenarios,
  stages,
  evaluate,
  connections,
} from "../components/explorer/model";
import { recipes } from "../components/explorer/recipes";

const route = "workflows/explorer/";
const url = "https://flowdrivenml.github.io/finthesis/" + route;

async function openExplorer(page: Page) {
  await page.goto(route);
  // Wires attach after React mounts the controls on the exported page.
  await expect(page.locator(".we-wires g")).toHaveCount(5);
}

test("stage combinations retain only reachable outputs and generate real recipe types", () => {
  const cases = [
    ["raw", "Acquisition"],
    ["normalized", "Acquisition,Normalization"],
    ["raw", ""],
    ["merged", "Pipeline"],
    ["raw", ""],
    ["normalized", ""],
    ["raw", ""],
    ["converted", "Pipeline"],
  ];
  for (const [mask, [last, names]] of cases.entries()) {
    const workflow = {
      ...scenarios["Single market"],
      enabled: stages.filter((_, i) => mask & (1 << i)),
    };
    const plan = evaluate(workflow);
    expect(plan.last).toBe(last);
    expect(
      connections(plan, "raw").some((edge) => edge.to === "research"),
    ).toBe(false);
    const files = recipes(workflow, plan);
    expect(files.map((f) => f.name).join(",")).toBe(names);
    if (mask === 3)
      expect(files[0].text).toBe(
        readFileSync(
          "../data/.config/workflows/data_engineering/pipeline/bybit_quickstart.toml",
          "utf8",
        ),
      );
    if (mask === 7)
      expect(files[0].text).toContain('[convert]\ntarget_quote = "USDT"');
  }
});

test("README, homepage, sidebar and handbook link directly to the exported explorer", async ({
  page,
}) => {
  const readme = readFileSync("../README.md", "utf8");
  expect(readme.split("](" + url + ")")).toHaveLength(3);
  const asset = "assets/screens/workflow-explorer.webp";
  expect(readme).toContain("(docs/content/" + asset + ")](" + url + ")");
  expect((await page.request.get(asset)).ok()).toBe(true);
  await page.goto("overview/");
  await page
    .getByRole("link", { name: /Explore interactive workflows/ })
    .click();
  await expect(page).toHaveURL(/\/finthesis\/workflows\/explorer\/$/);
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
    "href",
    url,
  );
  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  const link = 'a[href="/finthesis/workflows/explorer/"]';
  await expect(page.locator("article " + link).first()).toBeVisible();
  await expect(page.locator("aside " + link).first()).toBeVisible();
  for (const path of ["getting-started/", "concepts/", "workflows/pipeline/"]) {
    await page.goto(path);
    await expect(page.locator("article " + link).first()).toBeVisible();
  }
});

test("all scenarios update the graph, membership and retained outputs", async ({
  page,
}) => {
  await openExplorer(page);
  const cases = [
    ["Multi-instrument", 3, 5, "Raw archives|Normalized|Merged"],
    ["Acquire only", 2, 0, "Raw archives"],
    ["Single market", 1, 2, "Raw archives|Normalized"],
    ["Cross-exchange", 2, 4, "Raw archives|Normalized|Merged"],
    ["Quote conversion", 2, 5, "Raw archives|Normalized|Merged|Converted"],
    ["Your recordings", 1, 2, "Registered recordings|Normalized"],
    ["Reuse files", 3, 4, "Normalized|Merged"],
    ["Open a dataset", 1, 1, "Merged"],
  ] as const;
  expect(Object.keys(scenarios)).toEqual(cases.map(([name]) => name));
  const controls = page.getByRole("group", { name: "Retained outputs" });
  for (const [name, count, wires, outputs] of cases) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.locator(".we-source")).toHaveCount(count);
    await expect(page.locator(".we-wires g")).toHaveCount(wires);
    await expect(controls.locator("button")).toHaveText(outputs.split("|"));
    await expect(page.locator(".we-errors")).toHaveCount(0);
    await expect(page.getByLabel("Research environment")).toBeEnabled({
      enabled: name !== "Acquire only",
    });
  }
  await expect(page.getByRole("switch", { name: "Merge" })).toBeDisabled();
  await page.getByLabel("Start with").selectOption("converted");
  await expect(controls.locator("button")).toHaveText(["Converted"]);
  await expect(
    page.locator('.we-wires [data-from="inputs"][data-stage="research"]'),
  ).toHaveCount(1);
  await page.getByLabel("Research environment").selectOption("Python API");
  await expect(page.locator(".we-result a").last()).toHaveAttribute(
    "href",
    "/finthesis/research/python-api/",
  );
  await page.getByRole("button", { name: /Reset/ }).click();
  await expect(page.getByLabel("Research environment")).toHaveValue("marimo");
  await expect(page.locator(".we-summary")).toContainText(
    "3 instruments · 5 streams",
  );
});

test("instrument changes preserve stream eligibility and prevent duplicates", async ({
  page,
}) => {
  await openExplorer(page);
  const add = page.locator(".we-add");
  await add.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Market").selectOption("linear");
  await expect(dialog.getByRole("alert")).toContainText("already selected");
  await expect(
    dialog.getByRole("button", { name: "Add instrument" }),
  ).toBeDisabled();
  await dialog.getByLabel("Exchange").selectOption("gateio");
  await dialog.getByLabel("Market").selectOption("linear");
  await dialog.getByLabel("Instrument").selectOption("XRP_USDT");
  await dialog.getByRole("button", { name: "Add instrument" }).click();
  await expect(page.locator(".we-summary")).toContainText(
    "4 instruments · 7 streams",
  );
  const last = page.locator(".we-source").last();
  await last.getByRole("button", { name: "Trades" }).click();
  await expect(last.getByRole("button", { name: "L2 depth" })).toBeDisabled();
  await last.getByRole("button", { name: /Edit/ }).click();
  await dialog.getByLabel("Exchange").selectOption("binance");
  await dialog.getByLabel("Instrument").selectOption("SOLUSDT");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(
    last.getByRole("button", { name: /L2 depth unavailable/ }),
  ).toBeDisabled();
  await expect(last.getByRole("button", { name: "Trades" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await last.getByRole("button", { name: /Remove/ }).click();
  await expect(page.locator(".we-source")).toHaveCount(3);
  await add.click();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(add).toBeFocused();
});

test("missing dependencies suppress invalid paths, with a bypass to earlier data", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await openExplorer(page);
  const normalize = page.getByRole("switch", { name: "Normalize" });
  await normalize.focus();
  await page.keyboard.press("Space");
  await expect(page.locator(".we-errors")).toContainText(
    "Merge needs registered normalized files",
  );
  await expect(page.locator(".we-wires g")).toHaveCount(0);
  await expect(page.locator(".we-config")).toHaveCount(0);
  await page.getByRole("button", { name: "Quote conversion" }).click();
  await page.locator(".we-config summary").click();
  await page.getByRole("button", { name: "Copy recipe" }).click();
  const text = await page.evaluate(() => navigator.clipboard.readText());
  expect(text).toContain('target_quote = "USDC"');
  expect(text).toContain('identifier = "USDCUSDT"');
  expect(text).toBe(await page.locator(".we-recipe code").textContent());
  await page.getByLabel("Target currency").selectOption("USD");
  await expect(page.locator(".we-errors")).toContainText("No trade route");
  await page.getByRole("button", { name: "Normalized", exact: true }).click();
  await expect(
    page.locator('.we-wires [data-from="normalized"][data-stage="research"]'),
  ).toHaveCount(1);
  await page.getByLabel("Research environment").selectOption("JupyterLab");
  await expect(page.locator(".we-result")).toContainText(
    "Normalized data in JupyterLab",
  );
  await page.getByRole("button", { name: "Raw archives" }).click();
  await expect(page.locator('.we-wires [data-stage="research"]')).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Single market" }).click();
  await page.getByRole("button", { name: "Trades", exact: true }).click();
  await page.getByRole("switch", { name: "Merge" }).click();
  await page.getByRole("switch", { name: "Convert" }).click();
  await expect(page.locator(".we-errors")).toContainText("Depth alone");
  const inspect = page.getByRole("button", { name: /Convert details/ });
  await inspect.click();
  await expect(
    page.getByRole("button", { name: /Close details/ }),
  ).toBeFocused();
  await expect(page.locator(".we-context")).toContainText("Linux");
  await page.keyboard.press("Escape");
  await expect(inspect).toBeFocused();
});

test("responsive wiring stays attached through theme and orientation changes", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openExplorer(page);
  await page.evaluate(() => document.fonts.ready);
  for (const theme of ["dark", "light"]) {
    await expect(page.locator("html")).toHaveClass(new RegExp(theme));
    for (const width of [320, 390, 768, 940, 950, 1024, 1366, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() =>
          page.evaluate(() => {
            const svg = document
              .querySelector(".we-wires")!
              .getBoundingClientRect();
            const lines = document.querySelectorAll<SVGPathElement>(
              ".we-wires g path:first-child",
            );
            return (
              lines.length === 5 &&
              Array.from(lines).every((line) => {
                const to = line.parentElement!.dataset.stage;
                const rect = document
                  .querySelector('[data-port="' + to + '"]')!
                  .getBoundingClientRect();
                const point = line.getPointAtLength(line.getTotalLength());
                const x = point.x + svg.left,
                  y = point.y + svg.top;
                return (
                  (Math.abs(rect.left - x) < 1 &&
                    Math.abs(rect.top + rect.height / 2 - y) < 1) ||
                  (Math.abs(rect.top - y) < 1 &&
                    Math.abs(rect.left + rect.width / 2 - x) < 1)
                );
              })
            );
          }),
        )
        .toBe(true);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBe(width);
      expect(
        await page
          .locator(".we-box,.we-node,.we-source,.we-bar,.we-retained")
          .evaluateAll((nodes) =>
            nodes
              .filter((n) => n.scrollWidth > n.clientWidth + 1)
              .map((n) => n.className),
          ),
      ).toEqual([]);
    }
    await page.getByLabel("Switch theme").click();
  }
});
