import { defineConfig } from "@playwright/test";

const target = process.env.DOCS_ORIGIN;
export default defineConfig({
  testDir: "tests",
  workers: 2,
  timeout: 60000,
  use: {
    baseURL: (target ?? "http://127.0.0.1:4173") + "/finthesis/",
    viewport: { width: 1366, height: 926 },
  },
  webServer: target
    ? undefined
    : {
        command: "python3 scripts/serve.py",
        url: "http://127.0.0.1:4173/finthesis/",
        reuseExistingServer: !process.env.CI,
      },
});
