import { defineConfig, devices } from "@playwright/test";

// End-to-end tests run against a RUNNING stack (see e2e/README.md): by default the compose stack on http://localhost:8080,
// where nginx serves the app and proxies /api. They never start servers and never touch data they did not create.
export default defineConfig({
  testDir: "./tests",
  timeout: 30_000,
  expect: { timeout: 7_000 },
  fullyParallel: false,
  workers: 1,                                   // the flows share one database
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "../playwright-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
