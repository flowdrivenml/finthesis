import { expect, test } from "@playwright/test";

test("follow the Bybit publication across separate inspection registries", async ({
  page,
}) => {
  await page.goto("getting-started/quickstart/");
  const commands = page.locator("pre");
  await expect(
    commands.filter({ hasText: "ft pipeline run bybit_quickstart" }),
  ).toHaveCount(1);
  await expect(commands.filter({ hasText: "--testing" })).toHaveCount(0);
  await page
    .getByRole("link", { name: "inspect the run", exact: true })
    .click();
  await expect(page.locator("h1 a")).toHaveText("Inspect a run");
  await expect(commands.first()).toHaveText(
    "ft runs list --operation pipeline --recipe bybit_quickstart --limit 5",
  );
  await expect(
    page.locator("#find-the-run-and-read-its-lifecycle"),
  ).toHaveCount(1);
  await expect(page.locator("#investigate-a-blocked-merge")).toContainText(
    "Investigate a blocked merge",
  );
  const testing = page.getByRole("radio", { name: "Testing" }).first();
  await testing.check();
  await expect(
    commands.filter({ hasText: "ft --json runs report RUN_ID --testing" }),
  ).toHaveCount(1);
  await expect(
    commands.filter({ hasText: "ft datasets schema FILE_ID --testing" }),
  ).toHaveCount(1);
  await page
    .getByRole("link", { name: "current catalogue and file fingerprints" })
    .click();
  await expect(page).toHaveURL(/datasets\/#verifying-datasets$/);
  await expect(commands.filter({ hasText: "--testing" })).toHaveCount(0);
  await expect(commands.first()).toHaveText(
    "ft datasets show --publication-id PUBLICATION_ID\nft datasets streams --publication-id PUBLICATION_ID",
  );
  await testing.check();
  await expect(commands.last()).toHaveText(
    "ft datasets verify FILE_ID --testing",
  );
});

test("inspect four illustrative outcomes from the keyboard", async ({
  page,
}) => {
  await page.goto("workflows/inspection/runs/");
  const outcomes = page.getByRole("group", { name: "Choose an outcome" });
  const states = page.locator(".run-outcomes dd");
  await expect(states).toHaveText([
    "Ready",
    "Completed",
    "Verified",
    "Registered",
  ]);
  await outcomes
    .getByRole("button", { name: "Registered", exact: true })
    .focus();
  for (const [name, expected] of [
    ["Registration failed", ["Ready", "Completed", "Verified", "Failed"]],
    [
      "Preparation blocked",
      ["Blocked", "Not reached", "Not reached", "Not reached"],
    ],
    ["Missing report", ["Unknown", "Unknown", "Unknown", "Unknown"]],
  ] as const) {
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(outcomes.getByRole("button", { name })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(states).toHaveText([...expected]);
  }
});

test("follow Studio to both research editors without changing registries", async ({
  page,
}) => {
  await page.goto("overview/");
  await page.getByRole("link", { name: "FinThesis Studio" }).click();
  await expect(page.locator("pre").first()).toHaveText("ft studio");
  await expect(page.locator("table").first()).toContainText(
    "1793232000000000000",
  );
  await page.getByRole("link", { name: "marimo", exact: true }).click();
  await expect(page.locator("pre").first()).toContainText("--editor marimo");
  await page.goBack();
  await page.getByRole("link", { name: "JupyterLab tools" }).click();
  await expect(page.locator("#work-in-finthesis-research")).toBeInViewport();
});
