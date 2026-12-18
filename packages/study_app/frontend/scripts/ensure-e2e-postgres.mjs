import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(scriptDir, "..");
const packageRoot = resolve(frontendRoot, "..");
const composeFile = resolve(packageRoot, "docker-compose.yml");
const postgresContainerName = "study_app_postgres";

function runCommand(command, args, options = {}) {
  execFileSync(command, args, {
    cwd: frontendRoot,
    stdio: "inherit",
    env: {
      ...process.env,
      ...options.env,
    },
  });
}

function waitForPostgres() {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    try {
      execFileSync(
        "docker",
        [
          "exec",
          postgresContainerName,
          "pg_isready",
          "-U",
          "study_app",
          "-d",
          "study_app_e2e",
        ],
        {
          cwd: frontendRoot,
          stdio: "ignore",
          env: {
            ...process.env,
          },
        },
      );
      return;
    } catch {
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1000);
    }
  }
  throw new Error("study_app_postgres did not become ready in time");
}

runCommand(
  "docker",
  ["compose", "-f", composeFile, "up", "-d", postgresContainerName],
  {
    env: {
      COMPOSE_IGNORE_ORPHANS: "true",
    },
  },
);
waitForPostgres();
