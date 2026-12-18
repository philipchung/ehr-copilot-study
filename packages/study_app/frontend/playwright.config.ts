import path from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig, devices } from "@playwright/test";

// Playwright forces color output; remove inherited NO_COLOR to avoid Node warnings.
delete process.env.NO_COLOR;

const frontendRoot = path.dirname(fileURLToPath(import.meta.url));
const packageRoot = path.resolve(frontendRoot, "..");
const defaultDatabaseUrl =
  process.env.STUDY_APP_E2E_DATABASE_URL ??
  "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app_e2e";
const defaultApiPort = process.env.STUDY_APP_E2E_API_PORT ?? "8741";
const defaultApiBaseUrl =
  process.env.STUDY_APP_E2E_API_BASE_URL ?? `http://127.0.0.1:${defaultApiPort}`;
const testIgnore = [
  ...(process.env.PLAYWRIGHT_INCLUDE_MANUAL === "1"
    ? []
    : ["**/*.manual.spec.ts", "**/study-cohort.spec.ts"]),
  ...(process.env.PLAYWRIGHT_INCLUDE_DEEP_CHAOS === "1" ? [] : ["**/study-deep-chaos.spec.ts"]),
];
const browserProjects = [
  {
    name: "chromium",
    use: { ...devices["Desktop Chrome"] },
  },
  ...(process.env.PLAYWRIGHT_INCLUDE_WEBKIT === "1"
    ? [
        {
          name: "webkit",
          use: { ...devices["Desktop Safari"] },
        },
      ]
    : []),
];

export default defineConfig({
  testDir: "./e2e",
  testIgnore: testIgnore.length > 0 ? testIgnore : undefined,
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  use: {
    baseURL: "http://127.0.0.1:4174",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: browserProjects,
  webServer: [
    {
      command: [
        ...(process.env.STUDY_APP_E2E_DATABASE_URL ? [] : ["node ./scripts/ensure-e2e-postgres.mjs"]),
        `uv run --directory ${packageRoot} study-app reset-dev --yes --database-url ${defaultDatabaseUrl}`,
        `uv run --directory ${packageRoot} study-app seed-dev --scenario e2e --database-url ${defaultDatabaseUrl}`,
        `uv run --directory ${packageRoot} study-app run-api --api-only --host 127.0.0.1 --port ${defaultApiPort} --database-url ${defaultDatabaseUrl}`,
      ].join(" && "),
      url: `${defaultApiBaseUrl}/healthz`,
      reuseExistingServer: false,
      cwd: frontendRoot,
      env: {
        ...process.env,
        STUDY_APP_IMMEDIATE_JOB_DISPATCH_ENABLED: "false",
        STUDY_APP_DATABASE_URL: defaultDatabaseUrl,
        STUDY_APP_PUBLIC_APP_BASE_URL: "http://127.0.0.1:4174",
        STUDY_APP_SUBSET_SELECTION_FRACTION: "1.0",
      },
    },
    {
      command: "npm run dev:e2e",
      url: "http://127.0.0.1:4174",
      reuseExistingServer: false,
      cwd: frontendRoot,
      env: {
        ...process.env,
        VITE_API_PROXY_TARGET: defaultApiBaseUrl,
        VITE_PORT: "4174",
        VITE_HOST: "127.0.0.1",
      },
    },
  ],
});
