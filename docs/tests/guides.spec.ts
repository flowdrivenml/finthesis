import { expect, test } from "@playwright/test";

test("follow the Bybit publication across separate inspection registries", async ({
  page,
}) => {
  await page.goto("getting-started/quickstart/");
  const commands = page.locator("pre");
  await expect(
    commands.filter({ hasText: "mf pipeline run bybit_quickstart" }),
  ).toHaveCount(1);
  await expect(commands.filter({ hasText: "--testing" })).toHaveCount(0);
  await page
    .getByRole("link", { name: "inspect the run", exact: true })
    .click();
  await expect(page.locator("h1 a")).toHaveText("Inspect a run");
  await expect(commands.first()).toHaveText(
    "mf runs list --operation pipeline --recipe bybit_quickstart --limit 5",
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
    commands.filter({ hasText: "mf --json runs report RUN_ID --testing" }),
  ).toHaveCount(1);
  await expect(
    commands.filter({ hasText: "mf datasets schema FILE_ID --testing" }),
  ).toHaveCount(1);
  await page
    .getByRole("link", { name: "current catalogue and file fingerprints" })
    .click();
  await expect(page).toHaveURL(/datasets\/#verifying-datasets$/);
  await expect(commands.filter({ hasText: "--testing" })).toHaveCount(0);
  await expect(commands.first()).toHaveText(
    "mf datasets show --publication-id PUBLICATION_ID\nmf datasets streams --publication-id PUBLICATION_ID",
  );
  await testing.check();
  await expect(commands.last()).toHaveText(
    "mf datasets verify FILE_ID --testing",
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
