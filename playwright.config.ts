import { defineConfig, devices } from "@playwright/test";

// Precondition: the isolated e2e stack runs with the fake LLM and `scripts/smoke_compose.sh` has run
// against it once (it seeds and records the showcase). See docker/compose.e2e.yml. The suite refuses
// to run without E2E_COMPOSE_PROJECT and WEB_URL that point at that stack (tests/e2e/isolation.ts).
export default defineConfig({
  testDir: "tests/e2e",
  testMatch: "**/*.spec.ts",
  globalSetup: "./tests/e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  outputDir: "test-results",
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.WEB_URL,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    actionTimeout: 15_000,
  },
});
