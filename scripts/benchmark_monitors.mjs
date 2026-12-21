// Drive the built Studio bundle and count snapshots received by its own monitor.
import { readFileSync } from "node:fs";
import { chromium } from "../studio/node_modules/playwright/index.mjs";

const { url, native } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto(url);
  await page.getByRole("link", { name: "Workflows", exact: true }).click();
  await click("Pipeline");
  await page.getByLabel("Managed recipe").selectOption("benchmark");
  await click("Run");
  await click("Review run");
  if (native) await page.getByLabel("Open native execution monitor").check();
  let snapshots = 0;
  const done = page.waitForResponse(
    async (response) => {
      if (!/\/api\/v1\/operations\/[^/]+$/.test(response.url())) return false;
      const snapshot = await response.json();
      if (snapshot.progress) snapshots++;
      return snapshot.active === false;
    },
    { timeout: 300000 },
  );
  const start = performance.now();
  await click("Confirm run");
  const result = await (await done).json();
  if (result.state !== "complete" || !snapshots)
    throw Error(
      "No successful monitored execution. " + result.state + " " + result.error,
    );
  process.stdout.write(
    JSON.stringify({
      snapshots,
      elapsed_s: (performance.now() - start) / 1000,
    }),
  );
} finally {
  await browser.close();
}
