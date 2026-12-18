import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, type Page } from "@playwright/test";

const e2eRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const defaultDatabaseUrl =
  process.env.STUDY_APP_E2E_DATABASE_URL ??
  "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app_e2e";
const defaultApiBaseUrl = process.env.STUDY_APP_E2E_API_BASE_URL ?? "http://127.0.0.1:8741";

export function demoEmail(username: string) {
  const localPart = username.toLowerCase().replace(/[^a-z0-9]+/g, ".").replace(/^\.+|\.+$/g, "");
  return `demo+${localPart}@example.org`;
}

export function resetE2EDatabase() {
  resetE2EDatabaseWithScenario("e2e");
}

export function resetE2EDatabaseWithScenario(scenario: "e2e" | "study_sim") {
  const env = {
    ...process.env,
    STUDY_APP_DATABASE_URL: defaultDatabaseUrl,
    STUDY_APP_IMMEDIATE_JOB_DISPATCH_ENABLED: "false",
    STUDY_APP_SUBSET_SELECTION_FRACTION: "1.0",
  };
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      execFileSync(
        process.execPath,
        [
          "--input-type=module",
          "-e",
          `
const response = await fetch(${JSON.stringify(`${defaultApiBaseUrl}/api/dev/reset-demo-data?scenario=`)} + ${JSON.stringify(scenario)}, {
  method: "POST",
  headers: { "X-Study-App-CSRF": "1" },
});
if (!response.ok) {
  throw new Error(await response.text());
}
const healthUrl = ${JSON.stringify(`${defaultApiBaseUrl}/healthz`)};
for (let healthAttempt = 0; healthAttempt < 20; healthAttempt += 1) {
  try {
    const health = await fetch(healthUrl, { cache: "no-store" });
    if (health.ok) {
      process.exit(0);
    }
  } catch {
    // Keep polling briefly so reset failures surface at the reset boundary.
  }
  await new Promise((resolve) => setTimeout(resolve, 250));
}
throw new Error("API did not become healthy after resetting E2E demo data.");
`,
        ],
        {
          cwd: e2eRoot,
          stdio: "inherit",
          env,
        },
      );
      return;
    } catch (error) {
      if (attempt === 2) {
        throw error;
      }
      const deadline = Date.now() + 750;
      while (Date.now() < deadline) {
        // Busy wait in the test harness to give the dev reset route time to settle.
      }
    }
  }
}

export async function login(page: Page, username: string, password: string) {
  await page.goto("/login", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("login-username")).toBeVisible({ timeout: 20_000 });
  await page.getByTestId("login-username").fill(username);
  await page.getByTestId("login-password").fill(password);
  await page.getByTestId("login-submit").click();
  await page.waitForURL((url) => !url.pathname.endsWith("/login"));
}

// Build the same CSV as the export job without scheduling a worker or writing any files.
export function readUtilityExport(taskId: string): Record<string, string> {
  return JSON.parse(execFileSync("uv", ["run", "python", "-c", `
import csv, io, json, os, sys
from sqlmodel import Session, create_engine
from study_app.services.exports import _utility_questionnaire_responses_csv_artifact
with Session(create_engine(os.environ["STUDY_APP_DATABASE_URL"])) as session:
    artifact = _utility_questionnaire_responses_csv_artifact(session)
    rows = csv.DictReader(io.StringIO(artifact.content.decode("utf-8-sig")))
    print(json.dumps(next(row for row in rows if row["task_id"] == sys.argv[1])))
`, taskId], {
    cwd: path.resolve(e2eRoot, ".."),
    env: { ...process.env, STUDY_APP_DATABASE_URL: defaultDatabaseUrl },
    encoding: "utf8",
  }));
}
