import { defineConfig, devices } from "@playwright/test";

// Precondition: the Compose stack runs on :3000 with the fake LLM (`docker compose up -d --wait`),
// and `scripts/smoke_compose.sh` has run once (it seeds and records the showcase).
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  outputDir: "test-results",
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.WEB_URL ?? "http://localhost:3000",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    actionTimeout: 15_000,
  },
});
