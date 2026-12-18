import {
  expect,
  type BrowserContext,
  type Locator,
  type Page,
  type Route,
} from "@playwright/test";

import { apiJson, getTaskContext } from "./studySimUtils";

type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };
type JsonObject = { [key: string]: JsonValue };

type ChaosRoutePattern = Parameters<Page["route"]>[0];
type HttpMethodMatcher = string | RegExp;
type RouteHitOptions = {
  maxHits?: number;
  method?: HttpMethodMatcher;
};
type DelayedRoute = {
  hitCount: () => number;
  stop: () => Promise<void>;
};
type StatusFaultOptions = RouteHitOptions & {
  contentType?: string;
  headers?: Record<string, string>;
};
type StatusFaultBody = JsonValue;
type StatusFault = {
  hitCount: () => number;
  stop: () => Promise<void>;
};

export type SpamActionOptions = {
  attempts?: number;
  clickTimeoutMs?: number;
  delayMs?: number;
  enterTimeoutMs?: number;
  requireSuccess?: boolean;
  stopWhen?: () => Promise<boolean>;
};

export type SpamActionResult = {
  attempts: number;
  clickAttempts: number;
  clickFailures: string[];
  enterAttempts: number;
  enterFailures: string[];
  stoppedEarly: boolean;
};

export type LargePayloadMetadataValue = string | number | boolean | null;

export type LargePayloadTextOptions = {
  label: string;
  metadata?: Record<string, LargePayloadMetadataValue>;
  sentinel?: string;
  targetBytes?: number;
};

export type LargePayloadText = {
  byteLength: number;
  charLength: number;
  metadata: Record<string, LargePayloadMetadataValue>;
  sentinel: string;
  targetBytes: number;
  text: string;
};

export type StudyAppStorageSelection = boolean | readonly string[];

export type ClearStudyAppStorageOptions = {
  cookies?: boolean | readonly string[];
  databasePrefixes?: readonly string[];
  indexedDB?: StudyAppStorageSelection;
  keyPrefixes?: readonly string[];
  localStorage?: StudyAppStorageSelection;
  sessionStorage?: StudyAppStorageSelection;
};

export type ClearStudyAppStorageResult = {
  cookies: string[];
  indexedDB: {
    blocked: string[];
    deleted: string[];
    errors: Array<{ error: string; name: string }>;
    requested: string[];
  };
  localStorage: string[];
  sessionStorage: string[];
};

export type ApiOutageRouteMode = "abort" | "status";

export type ApiOutageRoutePattern = {
  label?: string;
  maxHits?: number;
  method?: HttpMethodMatcher;
  pattern: ChaosRoutePattern;
};

export type ApiOutageFaultOptions = RouteHitOptions & {
  abortCode?: Parameters<Route["abort"]>[0];
  body?: StatusFaultBody;
  contentType?: string;
  headers?: Record<string, string>;
  mode?: ApiOutageRouteMode;
  status?: number;
};

export type ApiOutageFault = {
  hitCount: () => number;
  hitCounts: () => Record<string, number>;
  stop: () => Promise<void>;
};

type DraftSaveFaultOptions = {
  abortCode?: Parameters<Route["abort"]>[0];
  maxFailures?: number;
};

type DraftSaveFault = {
  failureCount: () => number;
  stop: () => Promise<void>;
};

type WorkflowCommandFaultOptions = {
  abortCode?: Parameters<Route["abort"]>[0];
  maxFailures?: number;
};

type WorkflowCommandFault = {
  failureCount: () => number;
  stop: () => Promise<void>;
};

type WorkflowCommandCommitThenAbortFault = WorkflowCommandFault & {
  committedResponses: () => Array<{
    body: unknown;
    commandId: string | null;
    status: number;
  }>;
  postCount: () => number;
};

type TaskActivityFaultOptions = {
  abortCode?: Parameters<Route["abort"]>[0];
  maxFailures?: number;
};

type TaskActivityFault = {
  failureCount: () => number;
  stop: () => Promise<void>;
};

type QueuedTaskTimerEventSnapshot = {
  id: string;
  payload: Record<string, unknown>;
  taskId: string;
};

type E2ELeaseIdentityBase = {
  client_device_id: string;
  client_session_id: string;
  tab_instance_id: string;
  task_work_artifact_id: string;
};

type E2ELeaseIdentityRequest = E2ELeaseIdentityBase & {
  lease_generation?: number | null;
};

export type E2ELeaseIdentity = E2ELeaseIdentityBase & {
  lease_generation: number;
};

type E2EEditLeaseResponse = {
  lease: {
    lease_generation?: unknown;
  } | null;
};

export type DurableWorkflowSyncBatchKind = "draft" | "timer";
export type DurableWorkflowSyncBatchStatus =
  | "pending"
  | "syncing"
  | "failed"
  | "blocked"
  | "cleanup_pending";

export type DurableWorkflowSyncBatchSnapshot = {
  activityIds: string[];
  attemptCount: number;
  authenticatedUserId: string | null;
  batchId: string;
  blockReason: string | null;
  clientDeviceId: string;
  clientSessionId: string;
  createdAt: number;
  draftCacheKey: string | null;
  draftSessionKey: string | null;
  eventCount: number | null;
  idempotencyKey: string;
  kind: DurableWorkflowSyncBatchKind;
  lastAttemptAt: number | null;
  lastError: string | null;
  raw: Record<string, unknown>;
  status: DurableWorkflowSyncBatchStatus;
  taskId: string;
  taskWorkArtifactId: string | null;
  updatedAt: number;
};

export type MalformedDurableWorkflowSyncRecordSnapshot = {
  batchId: string | null;
  index: number;
  kind: string | null;
  raw: unknown;
  reasons: string[];
  status: string | null;
  storageKey: string | null;
  taskId: string | null;
};

export type DurableWorkflowSyncBatchFilter = {
  authenticatedUserId?: string | null;
  clientDeviceId?: string;
  clientSessionId?: string;
  kind?: DurableWorkflowSyncBatchKind;
  status?: DurableWorkflowSyncBatchStatus;
  taskId?: string;
  taskWorkArtifactId?: string | null;
};

export type MalformedDurableWorkflowSyncRecordFilter = {
  batchId?: string;
  kind?: string;
  status?: string;
  storageKey?: string;
  taskId?: string;
};

export type MalformedDurableWorkflowSyncBatchInjection = {
  batchId?: string;
  overrides?: Record<string, unknown>;
  record?: unknown;
  storageKey?: string;
};

export type DurableWorkflowSyncRecordSummary = {
  malformedRecords: MalformedDurableWorkflowSyncRecordSnapshot[];
  malformedRecordCount: number;
  validBatches: DurableWorkflowSyncBatchSnapshot[];
  validBatchCount: number;
};

export type WorkflowEditSessionLockSnapshot = {
  acquiredAt: number;
  authenticatedUserId: string;
  clientDeviceId: string;
  clientSessionId: string;
  heartbeatAt: number;
  storageKey: string;
  tabInstanceId: string;
  tabRuntimeId: string;
  taskId: string;
  taskWorkArtifactId: string;
};

export type ClientIdentitySnapshot = {
  authenticatedUserId: string | null;
  clientDeviceId: string | null;
  clientSessionId: string | null;
  tabInstanceId: string | null;
  workflowEditLocks: WorkflowEditSessionLockSnapshot[];
};

export type StaleWorkflowEditSessionLockSnapshot = WorkflowEditSessionLockSnapshot & {
  previousHeartbeatAt: number;
  previousTabInstanceId: string;
};

function routeMethodMatches(route: Route, method: HttpMethodMatcher | undefined) {
  if (!method) {
    return true;
  }
  const requestMethod = route.request().method();
  if (method instanceof RegExp) {
    method.lastIndex = 0;
    return method.test(requestMethod);
  }
  return requestMethod === method.toUpperCase();
}

function shouldApplyRouteHit(
  route: Route,
  hitCount: number,
  options: RouteHitOptions,
  defaultMaxHits = Number.POSITIVE_INFINITY,
) {
  return (
    hitCount < (options.maxHits ?? defaultMaxHits) &&
    routeMethodMatches(route, options.method)
  );
}

function serializeStatusFaultBody(body: StatusFaultBody | undefined) {
  if (typeof body === "string") {
    return {
      body,
      contentType: "text/plain",
    };
  }
  return {
    body: JSON.stringify(body ?? { detail: "Injected status fault." }),
    contentType: "application/json",
  };
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export async function spamAction(
  target: Locator,
  options: SpamActionOptions = {},
): Promise<SpamActionResult> {
  const attempts = options.attempts ?? 6;
  const clickFailures: string[] = [];
  const enterFailures: string[] = [];
  let clickAttempts = 0;
  let enterAttempts = 0;
  let stoppedEarly = false;

  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (options.stopWhen && (await options.stopWhen())) {
      stoppedEarly = true;
      break;
    }

    try {
      await target.click({ timeout: options.clickTimeoutMs ?? 750 });
      clickAttempts += 1;
    } catch (error) {
      clickFailures.push(errorMessage(error));
    }

    if (options.stopWhen && (await options.stopWhen())) {
      stoppedEarly = true;
      break;
    }

    try {
      await target.press("Enter", { timeout: options.enterTimeoutMs ?? 750 });
      enterAttempts += 1;
    } catch (error) {
      enterFailures.push(errorMessage(error));
    }

    if (options.delayMs && attempt < attempts - 1) {
      await target.page().waitForTimeout(options.delayMs);
    }
  }

  if (options.requireSuccess !== false && clickAttempts + enterAttempts === 0) {
    throw new Error(
      `spamAction could not complete any click or Enter attempt. Last click failure: ${
        clickFailures.at(-1) ?? "none"
      }. Last Enter failure: ${enterFailures.at(-1) ?? "none"}.`,
    );
  }

  return {
    attempts,
    clickAttempts,
    clickFailures,
    enterAttempts,
    enterFailures,
    stoppedEarly,
  };
}

function textByteLength(value: string) {
  return new TextEncoder().encode(value).length;
}

export function buildLargePayloadText(
  options: LargePayloadTextOptions,
): LargePayloadText {
  const targetBytes = options.targetBytes ?? 128 * 1024;
  const sentinel = options.sentinel ?? `study-app-large-payload:${options.label}`;
  const metadata: Record<string, LargePayloadMetadataValue> = {
    label: options.label,
    sentinel,
    targetBytes,
    ...options.metadata,
  };
  const prefix = [
    `[[study-app-large-payload:start:${sentinel}]]`,
    `[[study-app-large-payload:metadata:${JSON.stringify(metadata)}]]`,
    "",
  ].join("\n");
  const suffix = `\n[[study-app-large-payload:end:${sentinel}]]\n`;
  const fillerLines: string[] = [];
  let byteLength = textByteLength(prefix) + textByteLength(suffix);
  for (let index = 0; byteLength < targetBytes; index += 1) {
    const line = [
      "payload-line",
      sentinel,
      String(index).padStart(6, "0"),
      "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    ].join(":");
    fillerLines.push(line);
    byteLength += textByteLength(line) + (index === 0 ? 0 : 1);
  }
  const text = `${prefix}${fillerLines.join("\n")}${suffix}`;

  return {
    byteLength,
    charLength: text.length,
    metadata,
    sentinel,
    targetBytes,
    text,
  };
}

function normalizeOutagePatterns(
  patterns: readonly (ChaosRoutePattern | ApiOutageRoutePattern)[],
): ApiOutageRoutePattern[] {
  return patterns.map((entry, index) => {
    if (typeof entry === "object" && entry !== null && "pattern" in entry) {
      return {
        ...entry,
        label: entry.label ?? `pattern-${index}`,
      };
    }
    return {
      label: `pattern-${index}`,
      pattern: entry,
    };
  });
}

export async function installDelayedRoute(
  page: Page,
  pattern: ChaosRoutePattern,
  delayMs: number,
  options: RouteHitOptions = {},
): Promise<DelayedRoute> {
  let hits = 0;
  const handler = async (route: Route) => {
    if (shouldApplyRouteHit(route, hits, options)) {
      hits += 1;
      await page.waitForTimeout(delayMs);
    }
    await route.continue();
  };

  await page.route(pattern, handler);
  return {
    hitCount: () => hits,
    stop: () => page.unroute(pattern, handler),
  };
}

export async function installApiOutageFault(
  page: Page,
  patterns: readonly (ChaosRoutePattern | ApiOutageRoutePattern)[],
  options: ApiOutageFaultOptions = {},
): Promise<ApiOutageFault> {
  const outagePatterns = normalizeOutagePatterns(patterns);
  const hitCounts = new Map<string, number>(
    outagePatterns.map((entry) => [entry.label!, 0]),
  );
  const handlers: Array<{
    handler: Parameters<Page["route"]>[1];
    pattern: ChaosRoutePattern;
  }> = [];
  const response = serializeStatusFaultBody(options.body);
  let totalHits = 0;

  for (const entry of outagePatterns) {
    const label = entry.label!;
    const handler = async (route: Route) => {
      const patternHits = hitCounts.get(label) ?? 0;
      const shouldFault =
        shouldApplyRouteHit(
          route,
          totalHits,
          { maxHits: options.maxHits, method: entry.method ?? options.method },
          Number.POSITIVE_INFINITY,
        ) && patternHits < (entry.maxHits ?? Number.POSITIVE_INFINITY);
      if (!shouldFault) {
        await route.continue();
        return;
      }

      hitCounts.set(label, patternHits + 1);
      totalHits += 1;
      if (options.mode === "status") {
        await route.fulfill({
          body: response.body,
          contentType: options.contentType ?? response.contentType,
          headers: options.headers,
          status: options.status ?? 503,
        });
        return;
      }
      await route.abort(options.abortCode ?? "failed");
    };
    handlers.push({ handler, pattern: entry.pattern });
    await page.route(entry.pattern, handler);
  }

  return {
    hitCount: () => totalHits,
    hitCounts: () => Object.fromEntries(hitCounts.entries()),
    stop: async () => {
      await Promise.all(
        handlers.map(({ handler, pattern }) => page.unroute(pattern, handler)),
      );
    },
  };
}

export async function installStatusFault(
  page: Page,
  pattern: ChaosRoutePattern,
  status: number,
  body?: StatusFaultBody,
  options: StatusFaultOptions = {},
): Promise<StatusFault> {
  let hits = 0;
  const response = serializeStatusFaultBody(body);
  const handler = async (route: Route) => {
    if (shouldApplyRouteHit(route, hits, options, 1)) {
      hits += 1;
      await route.fulfill({
        body: response.body,
        contentType: options.contentType ?? response.contentType,
        headers: options.headers,
        status,
      });
      return;
    }
    await route.continue();
  };

  await page.route(pattern, handler);
  return {
    hitCount: () => hits,
    stop: () => page.unroute(pattern, handler),
  };
}

export async function installTaskDraftSaveFault(
  page: Page,
  options: DraftSaveFaultOptions = {},
): Promise<DraftSaveFault> {
  const maxFailures = options.maxFailures ?? Number.POSITIVE_INFINITY;
  let failures = 0;
  const handler = async (route: Route) => {
    if (route.request().method() === "POST" && failures < maxFailures) {
      failures += 1;
      await route.abort(options.abortCode ?? "failed");
      return;
    }
    await route.continue();
  };

  await page.route("**/api/tasks/*/draft", handler);
  return {
    failureCount: () => failures,
    stop: () => page.unroute("**/api/tasks/*/draft", handler),
  };
}

export async function installWorkflowCommandFault(
  page: Page,
  options: WorkflowCommandFaultOptions = {},
): Promise<WorkflowCommandFault> {
  const maxFailures = options.maxFailures ?? Number.POSITIVE_INFINITY;
  let failures = 0;
  const handler = async (route: Route) => {
    if (route.request().method() === "POST" && failures < maxFailures) {
      failures += 1;
      await route.abort(options.abortCode ?? "failed");
      return;
    }
    await route.continue();
  };

  await page.route("**/api/tasks/*/workflow-command", handler);
  return {
    failureCount: () => failures,
    stop: () => page.unroute("**/api/tasks/*/workflow-command", handler),
  };
}

export async function installWorkflowCommandCommitThenAbortFault(
  page: Page,
  options: WorkflowCommandFaultOptions = {},
): Promise<WorkflowCommandCommitThenAbortFault> {
  const maxFailures = options.maxFailures ?? 1;
  let failures = 0;
  let posts = 0;
  const committedResponses: Array<{
    body: unknown;
    commandId: string | null;
    status: number;
  }> = [];
  const handler = async (route: Route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    posts += 1;
    if (failures >= maxFailures) {
      await route.continue();
      return;
    }

    failures += 1;
    const response = await route.fetch();
    const body = await response.json().catch(() => null);
    committedResponses.push({
      body,
      commandId:
        body && typeof body === "object" && "command_id" in body
          ? String((body as { command_id?: unknown }).command_id ?? "")
          : null,
      status: response.status(),
    });
    await route.abort(options.abortCode ?? "failed");
  };

  await page.route("**/api/tasks/*/workflow-command", handler);
  return {
    committedResponses: () => committedResponses.slice(),
    failureCount: () => failures,
    postCount: () => posts,
    stop: () => page.unroute("**/api/tasks/*/workflow-command", handler),
  };
}

export async function installTaskActivityFault(
  page: Page,
  options: TaskActivityFaultOptions = {},
): Promise<TaskActivityFault> {
  const maxFailures = options.maxFailures ?? Number.POSITIVE_INFINITY;
  let failures = 0;
  const handler = async (route: Route) => {
    if (route.request().method() === "POST" && failures < maxFailures) {
      failures += 1;
      await route.abort(options.abortCode ?? "failed");
      return;
    }
    await route.continue();
  };

  await page.route("**/api/tasks/*/activity", handler);
  return {
    failureCount: () => failures,
    stop: () => page.unroute("**/api/tasks/*/activity", handler),
  };
}

function parseDurationSeconds(value: string | null) {
  if (!value) {
    return 0;
  }
  const matches = [...value.matchAll(/(\d+)\s*([hms])/g)];
  return matches.reduce((total, match) => {
    const amount = Number(match[1]);
    if (!Number.isFinite(amount)) {
      return total;
    }
    if (match[2] === "h") {
      return total + amount * 3600;
    }
    if (match[2] === "m") {
      return total + amount * 60;
    }
    return total + amount;
  }, 0);
}

export async function waitForWorkflowTimerActiveSeconds(page: Page, minSeconds = 1) {
  await expect
    .poll(
      async () =>
        parseDurationSeconds(
          await page
            .locator(".timer-panel .timer-metric-with-control strong")
            .first()
            .textContent(),
        ),
      { timeout: 10_000 },
    )
    .toBeGreaterThanOrEqual(minSeconds);
}

function taskTimerToggle(page: Page) {
  return page.locator(".timer-panel .timer-icon-button:visible").first();
}

export async function triggerTaskTimerActivity(page: Page) {
  const toggle = taskTimerToggle(page);
  await expect(toggle).toBeVisible({ timeout: 10_000 });
  await expect
    .poll(async () => toggle.getAttribute("aria-label"), { timeout: 5_000 })
    .toMatch(/^(Pause|Resume) active timer$/);
  await toggle.click();
}

export async function triggerTaskTimerQueueFlush(page: Page) {
  await page.evaluate(() => {
    window.dispatchEvent(new Event("online"));
    window.dispatchEvent(new Event("focus"));
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

export async function getQueuedTaskTimerEvents(
  page: Page,
  options: { taskId?: string } = {},
): Promise<QueuedTaskTimerEventSnapshot[]> {
  return page.evaluate(async ({ taskId }) => {
    const databaseName = "study-app-task-timer-events";
    const storeName = "events";
    const databaseExists = await (async () => {
      if (!("databases" in indexedDB)) {
        return true;
      }
      const databases = await indexedDB.databases();
      return databases.some((database) => database.name === databaseName);
    })();
    if (!databaseExists) {
      return [];
    }
    return new Promise<QueuedTaskTimerEventSnapshot[]>((resolve, reject) => {
      const request = indexedDB.open(databaseName);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(storeName)) {
          database.close();
          resolve([]);
          return;
        }
        const transaction = database.transaction(storeName, "readonly");
        const store = transaction.objectStore(storeName);
        const getAllRequest = store.getAll();
        getAllRequest.onerror = () => reject(getAllRequest.error);
        getAllRequest.onsuccess = () => {
          database.close();
          const records = getAllRequest.result.flatMap((value) => {
            if (!value || typeof value !== "object") {
              return [];
            }
            const candidate = value as {
              id?: unknown;
              payload?: unknown;
              taskId?: unknown;
            };
            if (
              typeof candidate.id !== "string" ||
              typeof candidate.taskId !== "string" ||
              !candidate.payload ||
              typeof candidate.payload !== "object"
            ) {
              return [];
            }
            if (taskId && candidate.taskId !== taskId) {
              return [];
            }
            return [
              {
                id: candidate.id,
                payload: candidate.payload as Record<string, unknown>,
                taskId: candidate.taskId,
              },
            ];
          });
          resolve(records);
        };
      };
    });
  }, options);
}

export async function countQueuedTaskTimerEvents(
  page: Page,
  options: { taskId?: string } = {},
) {
  return (await getQueuedTaskTimerEvents(page, options)).length;
}

export async function injectMalformedDurableWorkflowSyncBatchRecords(
  page: Page,
  records: MalformedDurableWorkflowSyncBatchInjection[] = [{}],
): Promise<MalformedDurableWorkflowSyncRecordSnapshot[]> {
  const injectedKeys = await page.evaluate(async (records) => {
    const databaseName = "study-app-workflow-sync";
    const storeName = "sync-batches";
    const storageKeyPrefix = "workflow-sync-batch:";

    const openDatabase = () =>
      new Promise<IDBDatabase>((resolve, reject) => {
        const request = indexedDB.open(databaseName);
        request.onerror = () => reject(request.error);
        request.onupgradeneeded = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains(storeName)) {
            database.createObjectStore(storeName);
          }
        };
        request.onsuccess = () => {
          const database = request.result;
          if (database.objectStoreNames.contains(storeName)) {
            resolve(database);
            return;
          }
          const nextVersion = database.version + 1;
          database.close();
          const upgradeRequest = indexedDB.open(databaseName, nextVersion);
          upgradeRequest.onerror = () => reject(upgradeRequest.error);
          upgradeRequest.onupgradeneeded = () => {
            const upgradeDatabase = upgradeRequest.result;
            if (!upgradeDatabase.objectStoreNames.contains(storeName)) {
              upgradeDatabase.createObjectStore(storeName);
            }
          };
          upgradeRequest.onsuccess = () => resolve(upgradeRequest.result);
        };
      });

    const putRecord = (database: IDBDatabase, key: string, value: unknown) =>
      new Promise<void>((resolve, reject) => {
        const transaction = database.transaction(storeName, "readwrite");
        transaction.onerror = () => reject(transaction.error);
        transaction.oncomplete = () => resolve();
        transaction.objectStore(storeName).put(value, key);
      });

    const database = await openDatabase();
    const injected: string[] = [];
    try {
      for (const [index, entry] of records.entries()) {
        const batchId =
          entry.batchId ??
          (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
            ? `malformed-${crypto.randomUUID()}`
            : `malformed-${Date.now()}-${index}`);
        const record =
          entry.record ??
          ({
            schemaVersion: 1,
            batchId,
            idempotencyKey: batchId,
            kind: "draft",
            taskId: 404,
            taskWorkArtifactId: null,
            clientDeviceId: "malformed-chaos-device",
            clientSessionId: "malformed-chaos-session",
            authenticatedUserId: null,
            createdAt: Date.now(),
            updatedAt: Date.now(),
            lastAttemptAt: null,
            attemptCount: 0,
            status: "pending",
            blockReason: null,
            lastError: null,
            resolutionKind: null,
            resolutionMessage: null,
            draftCacheKey: `malformed-draft-cache:${batchId}`,
            draftSessionKey: `malformed-draft-session:${batchId}`,
            draftVersion: 1,
            baseFinalVersion: 0,
            ...entry.overrides,
          } satisfies Record<string, unknown>);
        const storageKey = entry.storageKey ?? `${storageKeyPrefix}${batchId}`;
        await putRecord(database, storageKey, record);
        injected.push(storageKey);
      }
    } finally {
      database.close();
    }
    return injected;
  }, records);

  const malformedRecords = await getMalformedDurableWorkflowSyncRecords(page);
  return malformedRecords.filter((record) =>
    record.storageKey ? injectedKeys.includes(record.storageKey) : false,
  );
}

export async function injectMalformedDurableWorkflowSyncBatchRecord(
  page: Page,
  record: MalformedDurableWorkflowSyncBatchInjection = {},
): Promise<MalformedDurableWorkflowSyncRecordSnapshot> {
  const records = await injectMalformedDurableWorkflowSyncBatchRecords(page, [record]);
  const injected = records[0];
  if (!injected) {
    throw new Error("Injected malformed durable workflow sync record was not observable.");
  }
  return injected;
}

export async function getDurableWorkflowSyncBatches(
  page: Page,
  filter: DurableWorkflowSyncBatchFilter = {},
): Promise<DurableWorkflowSyncBatchSnapshot[]> {
  return page.evaluate(async (filter) => {
    const databaseName = "study-app-workflow-sync";
    const storeName = "sync-batches";
    const databaseExists = await (async () => {
      if (!("databases" in indexedDB)) {
        return true;
      }
      const databases = await indexedDB.databases();
      return databases.some((database) => database.name === databaseName);
    })();
    if (!databaseExists) {
      return [];
    }

    const isStatus = (value: unknown): value is DurableWorkflowSyncBatchStatus =>
      value === "pending" ||
      value === "syncing" ||
      value === "failed" ||
      value === "blocked" ||
      value === "cleanup_pending";

    const isKind = (value: unknown): value is DurableWorkflowSyncBatchKind =>
      value === "draft" || value === "timer";

    const matchesFilter = (batch: DurableWorkflowSyncBatchSnapshot) => {
      if (filter.authenticatedUserId !== undefined) {
        if (batch.authenticatedUserId !== filter.authenticatedUserId) {
          return false;
        }
      }
      if (filter.clientDeviceId && batch.clientDeviceId !== filter.clientDeviceId) {
        return false;
      }
      if (filter.clientSessionId && batch.clientSessionId !== filter.clientSessionId) {
        return false;
      }
      if (filter.kind && batch.kind !== filter.kind) {
        return false;
      }
      if (filter.status && batch.status !== filter.status) {
        return false;
      }
      if (filter.taskId && batch.taskId !== filter.taskId) {
        return false;
      }
      if (filter.taskWorkArtifactId !== undefined) {
        return batch.taskWorkArtifactId === filter.taskWorkArtifactId;
      }
      return true;
    };

    return new Promise<DurableWorkflowSyncBatchSnapshot[]>((resolve, reject) => {
      const request = indexedDB.open(databaseName);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(storeName)) {
          database.close();
          resolve([]);
          return;
        }
        const transaction = database.transaction(storeName, "readonly");
        const store = transaction.objectStore(storeName);
        const getAllRequest = store.getAll();
        getAllRequest.onerror = () => {
          database.close();
          reject(getAllRequest.error);
        };
        getAllRequest.onsuccess = () => {
          database.close();
          const batches = getAllRequest.result.flatMap((value) => {
            if (!value || typeof value !== "object" || Array.isArray(value)) {
              return [];
            }
            const candidate = value as Record<string, unknown>;
            if (
              candidate.schemaVersion !== 1 ||
              typeof candidate.batchId !== "string" ||
              typeof candidate.idempotencyKey !== "string" ||
              !isKind(candidate.kind) ||
              typeof candidate.taskId !== "string" ||
              (typeof candidate.taskWorkArtifactId !== "string" &&
                candidate.taskWorkArtifactId !== null) ||
              typeof candidate.clientDeviceId !== "string" ||
              typeof candidate.clientSessionId !== "string" ||
              (typeof candidate.authenticatedUserId !== "string" &&
                candidate.authenticatedUserId !== null &&
                candidate.authenticatedUserId !== undefined) ||
              typeof candidate.createdAt !== "number" ||
              typeof candidate.updatedAt !== "number" ||
              (typeof candidate.lastAttemptAt !== "number" &&
                candidate.lastAttemptAt !== null) ||
              typeof candidate.attemptCount !== "number" ||
              !isStatus(candidate.status)
            ) {
              return [];
            }
            const batch: DurableWorkflowSyncBatchSnapshot = {
              activityIds: Array.isArray(candidate.activityIds)
                ? candidate.activityIds.filter(
                    (activityId): activityId is string => typeof activityId === "string",
                  )
                : [],
              attemptCount: candidate.attemptCount,
              authenticatedUserId: candidate.authenticatedUserId ?? null,
              batchId: candidate.batchId,
              blockReason:
                typeof candidate.blockReason === "string" ? candidate.blockReason : null,
              clientDeviceId: candidate.clientDeviceId,
              clientSessionId: candidate.clientSessionId,
              createdAt: candidate.createdAt,
              draftCacheKey:
                typeof candidate.draftCacheKey === "string" ? candidate.draftCacheKey : null,
              draftSessionKey:
                typeof candidate.draftSessionKey === "string"
                  ? candidate.draftSessionKey
                  : null,
              eventCount:
                typeof candidate.eventCount === "number" ? candidate.eventCount : null,
              idempotencyKey: candidate.idempotencyKey,
              kind: candidate.kind,
              lastAttemptAt: candidate.lastAttemptAt,
              lastError: typeof candidate.lastError === "string" ? candidate.lastError : null,
              raw: candidate,
              status: candidate.status,
              taskId: candidate.taskId,
              taskWorkArtifactId: candidate.taskWorkArtifactId,
              updatedAt: candidate.updatedAt,
            };
            return matchesFilter(batch) ? [batch] : [];
          });
          resolve(batches);
        };
      };
    });
  }, filter);
}

export async function getMalformedDurableWorkflowSyncRecords(
  page: Page,
  filter: MalformedDurableWorkflowSyncRecordFilter = {},
): Promise<MalformedDurableWorkflowSyncRecordSnapshot[]> {
  return page.evaluate(async (filter) => {
    const databaseName = "study-app-workflow-sync";
    const storeName = "sync-batches";
    const databaseExists = await (async () => {
      if (!("databases" in indexedDB)) {
        return true;
      }
      const databases = await indexedDB.databases();
      return databases.some((database) => database.name === databaseName);
    })();
    if (!databaseExists) {
      return [];
    }

    const isStatus = (value: unknown): value is DurableWorkflowSyncBatchStatus =>
      value === "pending" ||
      value === "syncing" ||
      value === "failed" ||
      value === "blocked" ||
      value === "cleanup_pending";

    const isKind = (value: unknown): value is DurableWorkflowSyncBatchKind =>
      value === "draft" || value === "timer";

    const validateRecord = (value: unknown) => {
      const reasons: string[] = [];
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        return ["record is not an object"];
      }
      const candidate = value as Record<string, unknown>;
      if (candidate.schemaVersion !== 1) {
        reasons.push("schemaVersion is not 1");
      }
      if (typeof candidate.batchId !== "string") {
        reasons.push("batchId is not a string");
      }
      if (typeof candidate.idempotencyKey !== "string") {
        reasons.push("idempotencyKey is not a string");
      }
      if (!isKind(candidate.kind)) {
        reasons.push("kind is not draft or timer");
      }
      if (typeof candidate.taskId !== "string") {
        reasons.push("taskId is not a string");
      }
      if (
        typeof candidate.taskWorkArtifactId !== "string" &&
        candidate.taskWorkArtifactId !== null
      ) {
        reasons.push("taskWorkArtifactId is not string or null");
      }
      if (typeof candidate.clientDeviceId !== "string") {
        reasons.push("clientDeviceId is not a string");
      }
      if (typeof candidate.clientSessionId !== "string") {
        reasons.push("clientSessionId is not a string");
      }
      if (
        typeof candidate.authenticatedUserId !== "string" &&
        candidate.authenticatedUserId !== null &&
        candidate.authenticatedUserId !== undefined
      ) {
        reasons.push("authenticatedUserId is not string, null, or undefined");
      }
      if (typeof candidate.createdAt !== "number") {
        reasons.push("createdAt is not a number");
      }
      if (typeof candidate.updatedAt !== "number") {
        reasons.push("updatedAt is not a number");
      }
      if (
        typeof candidate.lastAttemptAt !== "number" &&
        candidate.lastAttemptAt !== null
      ) {
        reasons.push("lastAttemptAt is not number or null");
      }
      if (typeof candidate.attemptCount !== "number") {
        reasons.push("attemptCount is not a number");
      }
      if (!isStatus(candidate.status)) {
        reasons.push("status is not a durable sync status");
      }
      if (
        candidate.blockReason !== undefined &&
        candidate.blockReason !== null &&
        typeof candidate.blockReason !== "string"
      ) {
        reasons.push("blockReason is not string, null, or undefined");
      }
      if (
        candidate.lastError !== undefined &&
        candidate.lastError !== null &&
        typeof candidate.lastError !== "string"
      ) {
        reasons.push("lastError is not string, null, or undefined");
      }
      return reasons;
    };

    const valueText = (value: unknown) => (typeof value === "string" ? value : null);
    const matchesFilter = (record: MalformedDurableWorkflowSyncRecordSnapshot) => {
      if (filter.batchId && record.batchId !== filter.batchId) {
        return false;
      }
      if (filter.kind && record.kind !== filter.kind) {
        return false;
      }
      if (filter.status && record.status !== filter.status) {
        return false;
      }
      if (filter.storageKey && record.storageKey !== filter.storageKey) {
        return false;
      }
      if (filter.taskId && record.taskId !== filter.taskId) {
        return false;
      }
      return true;
    };

    return new Promise<MalformedDurableWorkflowSyncRecordSnapshot[]>((resolve, reject) => {
      const request = indexedDB.open(databaseName);
      request.onerror = () => reject(request.error);
      request.onsuccess = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(storeName)) {
          database.close();
          resolve([]);
          return;
        }
        const transaction = database.transaction(storeName, "readonly");
        const store = transaction.objectStore(storeName);
        const getAllRequest = store.getAll();
        const getAllKeysRequest = store.getAllKeys();
        transaction.onerror = () => {
          database.close();
          reject(transaction.error);
        };
        transaction.oncomplete = () => {
          database.close();
          const keys = getAllKeysRequest.result;
          const malformed = getAllRequest.result.flatMap((value, index) => {
            const reasons = validateRecord(value);
            if (reasons.length === 0) {
              return [];
            }
            const candidate =
              value && typeof value === "object" && !Array.isArray(value)
                ? (value as Record<string, unknown>)
                : {};
            const key = keys[index];
            const record: MalformedDurableWorkflowSyncRecordSnapshot = {
              batchId: valueText(candidate.batchId),
              index,
              kind: valueText(candidate.kind),
              raw: value,
              reasons,
              status: valueText(candidate.status),
              storageKey: typeof key === "string" ? key : key === undefined ? null : String(key),
              taskId: valueText(candidate.taskId),
            };
            return matchesFilter(record) ? [record] : [];
          });
          resolve(malformed);
        };
      };
    });
  }, filter);
}

export async function countMalformedDurableWorkflowSyncRecords(
  page: Page,
  filter: MalformedDurableWorkflowSyncRecordFilter = {},
) {
  return (await getMalformedDurableWorkflowSyncRecords(page, filter)).length;
}

export async function countDurableWorkflowSyncBatches(
  page: Page,
  filter: DurableWorkflowSyncBatchFilter = {},
) {
  return (await getDurableWorkflowSyncBatches(page, filter)).length;
}

export async function getDurableWorkflowSyncRecordSummary(
  page: Page,
): Promise<DurableWorkflowSyncRecordSummary> {
  const [validBatches, malformedRecords] = await Promise.all([
    getDurableWorkflowSyncBatches(page),
    getMalformedDurableWorkflowSyncRecords(page),
  ]);
  return {
    malformedRecords,
    malformedRecordCount: malformedRecords.length,
    validBatches,
    validBatchCount: validBatches.length,
  };
}

export async function withOfflineContext<T>(
  page: Page,
  callback: () => Promise<T>,
): Promise<T> {
  await page.context().setOffline(true);
  try {
    return await callback();
  } finally {
    await page.context().setOffline(false);
  }
}

export function draftConflictDialog(page: Page) {
  return page.getByRole("dialog", { name: "Resolve draft conflict" });
}

export async function expectDraftConflict(page: Page, expectedTexts: string[] = []) {
  const dialog = draftConflictDialog(page);
  await expect(dialog).toBeVisible({ timeout: 10_000 });
  for (const text of expectedTexts) {
    await expect(dialog.getByText(text, { exact: true })).toBeVisible();
  }
  return dialog;
}

export async function useServerCopyForDraftConflict(page: Page) {
  const dialog = await expectDraftConflict(page);
  await dialog.getByRole("button", { name: "Use server version" }).click();
  await expect(dialog).toHaveCount(0);
}

export async function keepLocalCopyForDraftConflict(page: Page) {
  const dialog = await expectDraftConflict(page);
  await dialog.getByRole("button", { name: "Keep local copy" }).click();
  await expect(dialog).toHaveCount(0);
}

export async function keepLocalCopyForDraftConflictIfPresent(page: Page) {
  const dialog = draftConflictDialog(page);
  const visible = await dialog
    .waitFor({ state: "visible", timeout: 1_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  await dialog.getByRole("button", { name: "Keep local copy" }).click();
  await expect(dialog).toHaveCount(0);
  return true;
}

async function resolveRecoverableDraftConflictIfPresent(page: Page) {
  const dialog = draftConflictDialog(page);
  const visible = await dialog
    .waitFor({ state: "visible", timeout: 1_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  const noContentDifferences = await dialog
    .getByText("No content differences were found.")
    .isVisible()
    .catch(() => false);
  await dialog
    .getByRole("button", {
      name: noContentDifferences ? "Use server version" : "Keep local copy",
    })
    .click();
  await expect(dialog).toHaveCount(0);
  return true;
}

export function localSyncAttentionDialog(page: Page) {
  return page.getByRole("dialog", { name: "Local Sync Needs Attention" });
}

export async function expectLocalSyncAttention(page: Page) {
  const dialog = localSyncAttentionDialog(page);
  await expect(dialog).toBeVisible({ timeout: 10_000 });
  return dialog;
}

export async function expectWorkflowActionBlocked(page: Page, expectedTexts: string[] = []) {
  const dialog = page.getByRole("dialog", { name: "Workflow Action Blocked" });
  await expect(dialog).toBeVisible({ timeout: 20_000 });
  for (const text of expectedTexts) {
    await expect(dialog).toContainText(text);
  }
  return dialog;
}

const DEFAULT_READ_ONLY_WORKFLOW_BLOCKED_TEXT = new RegExp(
  [
    "This task is read-only",
    "Editing is",
    "Verifying edit ownership",
    "Could not verify edit ownership",
  ].join("|"),
);

export async function expectReadOnlyWorkflowBlocked(
  page: Page,
  expectedText: string | RegExp = DEFAULT_READ_ONLY_WORKFLOW_BLOCKED_TEXT,
) {
  const dialog = await expectWorkflowActionBlocked(page);
  await expect(dialog).toContainText(expectedText);
  return dialog;
}

export async function waitForNoBlockingWorkflowModal(page: Page, timeout = 10_000) {
  await expect(page.getByRole("dialog", { name: "Workflow Action Blocked" })).toHaveCount(0, {
    timeout,
  });
}

export async function recoverEditSessionIfBlocked(page: Page) {
  const recoveryAction = page.getByRole("button", {
    name: /^(Take over editing|Request editing here)$/,
  });
  const actionVisible = await recoveryAction
    .first()
    .isVisible({ timeout: 2_000 })
    .catch(() => false);
  if (!actionVisible) {
    return false;
  }
  await recoveryAction.first().click();
  await waitForNoBlockingWorkflowModal(page, 10_000);
  await expect(page.getByTestId("workflow-edit-session-lock-notice")).toHaveCount(0, {
    timeout: 20_000,
  });
  return true;
}

export async function expectEditableWorkflowAfterLeaseRecovery(
  page: Page,
  textarea: string | Locator,
) {
  const target = typeof textarea === "string" ? page.getByTestId(textarea) : textarea;
  await expect
    .poll(
      async () => {
        await recoverEditSessionIfBlocked(page);
        if (!(await target.isVisible().catch(() => false))) {
          return false;
        }
        return target.evaluate((node) => {
          if (!(node instanceof HTMLTextAreaElement)) {
            return false;
          }
          return !node.disabled && !node.readOnly && node.getAttribute("aria-readonly") !== "true";
        });
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  await expect(target).toBeVisible();
}

export async function retryLocalSyncFromAttentionDialog(page: Page) {
  const dialog = await expectLocalSyncAttention(page);
  await dialog
    .getByRole("button", { name: /Try again|Refresh and retry sync|Retry sync/ })
    .first()
    .click();
  await expect(dialog).toHaveCount(0);
}

async function resolveLocalSyncAttentionRecoveryIfPresent(page: Page) {
  const dialog = localSyncAttentionDialog(page);
  const visible = await dialog
    .waitFor({ state: "visible", timeout: 1_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }

  const retrySync = dialog
    .getByRole("button", { name: /Try again|Refresh and retry sync|Retry sync/ })
    .first();
  if (await retrySync.isVisible().catch(() => false)) {
    await retrySync.click();
    await expect(dialog).toHaveCount(0);
    await page.waitForTimeout(500);
    return true;
  }

  throw new Error(
    "Local sync attention is visible without a retry action; refusing to clear a modal that may protect local draft work.",
  );
}

export async function triggerDurableWorkflowSyncScan(page: Page) {
  await page.evaluate(() => {
    window.dispatchEvent(new Event("online"));
    window.dispatchEvent(new Event("focus"));
    window.dispatchEvent(new Event("pageshow"));
    document.dispatchEvent(new Event("visibilitychange"));
  });
  const syncBadge = page.getByTestId("sync-status-badge");
  if (await syncBadge.isVisible().catch(() => false)) {
    await syncBadge.click({ timeout: 1_000 }).catch(() => undefined);
  }
}

export async function inspectLocalSyncAttentionState(page: Page) {
  const [summary, badgeText] = await Promise.all([
    getDurableWorkflowSyncRecordSummary(page),
    page
      .getByTestId("sync-status-badge")
      .textContent({ timeout: 1_000 })
      .then((text) => text?.trim() ?? null)
      .catch(() => null),
  ]);
  return {
    ...summary,
    badgeText,
    dialogVisible: await localSyncAttentionDialog(page)
      .isVisible()
      .catch(() => false),
  };
}

export async function triggerAndInspectLocalSyncAttentionAfterDurableSyncMutation(
  page: Page,
) {
  await triggerDurableWorkflowSyncScan(page);
  return inspectLocalSyncAttentionState(page);
}

export async function expectServerSynced(page: Page, timeout = 10_000) {
  await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
    timeout,
  });
}

export async function triggerSyncFromBadge(page: Page) {
  await page.getByTestId("sync-status-badge").click();
}

export async function syncLocalDraftKeepingLocalCopy(page: Page) {
  for (let attempt = 0; attempt < 10; attempt += 1) {
    if (await resolveRecoverableDraftConflictIfPresent(page)) {
      await page.waitForTimeout(250);
    }
    if (await resolveLocalSyncAttentionRecoveryIfPresent(page)) {
      await page.waitForTimeout(250);
      continue;
    }
    const badge = page.getByTestId("sync-status-badge");
    const label = (await badge.textContent())?.trim();
    if (label === "Server Synced") {
      return;
    }
    if (await badge.evaluate((node) => node instanceof HTMLButtonElement).catch(() => false)) {
      await badge.click({ timeout: 1_000 }).catch(() => undefined);
    }
    await page.waitForTimeout(500);
  }
  await resolveRecoverableDraftConflictIfPresent(page);
  if (await resolveLocalSyncAttentionRecoveryIfPresent(page)) {
    await resolveRecoverableDraftConflictIfPresent(page);
  }
  await expectServerSynced(page, 20_000);
  await expect(localSyncAttentionDialog(page)).toHaveCount(0);
}

export async function expectSameUrlAfter(page: Page, action: () => Promise<void>) {
  const url = page.url();
  await action();
  await expect(page).toHaveURL(url);
}

export async function openSameUrlInContext(context: BrowserContext, page: Page) {
  const sameUrlPage = await context.newPage();
  await sameUrlPage.goto(page.url(), { waitUntil: "domcontentloaded" });
  await expect(sameUrlPage).toHaveURL(page.url());
  return sameUrlPage;
}

export async function clearStudyAppStorage(
  page: Page,
  options: ClearStudyAppStorageOptions = {},
): Promise<ClearStudyAppStorageResult> {
  const result = await page.evaluate(async (options): Promise<ClearStudyAppStorageResult> => {
    const keyPrefixes = [...(options.keyPrefixes ?? ["study-app:", "study-app-"])];
    const databasePrefixes = [...(options.databasePrefixes ?? ["study-app-"])];
    const matchesPrefix = (value: string, prefixes: string[]) =>
      prefixes.some((prefix) => value.startsWith(prefix));
    const keysForSelection = (
      storage: Storage,
      selection: StudyAppStorageSelection | undefined,
    ) => {
      if (Array.isArray(selection)) {
        return [...selection];
      }
      if (selection === false) {
        return [];
      }
      const keys: string[] = [];
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (key && matchesPrefix(key, keyPrefixes)) {
          keys.push(key);
        }
      }
      return keys;
    };
    const removeStorageKeys = (storage: Storage, keys: string[]) => {
      const removed: string[] = [];
      for (const key of keys) {
        try {
          storage.removeItem(key);
          removed.push(key);
        } catch {
          continue;
        }
      }
      return removed;
    };
    const deleteDatabase = (name: string) =>
      new Promise<"blocked" | "deleted" | { error: string }>((resolve) => {
        const request = indexedDB.deleteDatabase(name);
        request.onerror = () => resolve({ error: request.error?.message ?? "unknown" });
        request.onblocked = () => resolve("blocked");
        request.onsuccess = () => resolve("deleted");
      });

    const localStorageKeys = keysForSelection(
      window.localStorage,
      options.localStorage,
    );
    const sessionStorageKeys = keysForSelection(
      window.sessionStorage,
      options.sessionStorage,
    );
    const localStorage = removeStorageKeys(window.localStorage, localStorageKeys);
    const sessionStorage = removeStorageKeys(window.sessionStorage, sessionStorageKeys);

    const indexedDBResult: ClearStudyAppStorageResult["indexedDB"] = {
      blocked: [],
      deleted: [],
      errors: [],
      requested: [],
    };
    if (options.indexedDB !== false) {
      let databaseNames =
        Array.isArray(options.indexedDB) && options.indexedDB.length > 0
          ? [...options.indexedDB]
          : ["study-app-task-timer-events", "study-app-workflow-sync"];
      if (!Array.isArray(options.indexedDB) && "databases" in indexedDB) {
        const databases = await indexedDB.databases();
        databaseNames = databases.flatMap((database) =>
          database.name && matchesPrefix(database.name, databasePrefixes)
            ? [database.name]
            : [],
        );
      }
      indexedDBResult.requested = databaseNames;
      for (const name of databaseNames) {
        const result = await deleteDatabase(name);
        if (result === "blocked") {
          indexedDBResult.blocked.push(name);
        } else if (result === "deleted") {
          indexedDBResult.deleted.push(name);
        } else {
          indexedDBResult.errors.push({ error: result.error, name });
        }
      }
    }

    const cookies: string[] = [];
    if (options.cookies) {
      const cookieNames = Array.isArray(options.cookies)
        ? [...options.cookies]
        : document.cookie
            .split(";")
            .map((cookie) => cookie.split("=")[0]?.trim())
            .filter((name): name is string => Boolean(name));
      for (const name of cookieNames) {
        document.cookie = `${encodeURIComponent(name)}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
        cookies.push(name);
      }
    }

    return {
      cookies,
      indexedDB: indexedDBResult,
      localStorage,
      sessionStorage,
    };
  }, options);

  if (
    options.indexedDB !== false &&
    (result.indexedDB.blocked.length > 0 || result.indexedDB.errors.length > 0)
  ) {
    const origin = new URL(page.url()).origin;
    const client = await page.context().newCDPSession(page).catch(() => null);
    if (client) {
      try {
        await client.send("Storage.clearDataForOrigin", {
          origin,
          storageTypes: "indexeddb",
        });
      } finally {
        await client.detach().catch(() => undefined);
      }
      const remainingDatabases = await page.evaluate(async (databaseNames) => {
        if (!("databases" in indexedDB)) {
          return databaseNames;
        }
        const databases = await indexedDB.databases();
        const remaining = new Set(
          databases.flatMap((database) => (database.name ? [database.name] : [])),
        );
        return databaseNames.filter((name) => remaining.has(name));
      }, result.indexedDB.requested);
      const remaining = new Set(remainingDatabases);
      const deleted = new Set(result.indexedDB.deleted);
      for (const name of result.indexedDB.requested) {
        if (!remaining.has(name)) {
          deleted.add(name);
        }
      }
      result.indexedDB.deleted = [...deleted];
      result.indexedDB.blocked = result.indexedDB.blocked.filter((name) => remaining.has(name));
      result.indexedDB.errors = result.indexedDB.errors.filter((entry) => remaining.has(entry.name));
    }
  }
  return result;
}

function buildE2ELeaseIdentity(
  taskId: string,
  taskWorkArtifactId: string,
): E2ELeaseIdentityRequest {
  return {
    client_device_id: `chaos-device-${taskId}`,
    client_session_id: `chaos-session-${taskId}`,
    tab_instance_id: `chaos-tab-${taskId}`,
    task_work_artifact_id: taskWorkArtifactId,
  };
}

function leaseIdentityFromEditLeaseResponse(
  requestIdentity: E2ELeaseIdentityRequest,
  response: E2EEditLeaseResponse | null,
  action: "acquire" | "renew" | "takeover",
  taskId: string,
): E2ELeaseIdentity {
  const leaseGeneration = response?.lease?.lease_generation;
  if (typeof leaseGeneration !== "number" || !Number.isFinite(leaseGeneration)) {
    throw new Error(
      `Edit lease ${action} for task ${taskId} did not return lease.lease_generation.`,
    );
  }
  return {
    ...requestIdentity,
    lease_generation: leaseGeneration,
  };
}

export async function getClientIdentitySnapshot(
  page: Page,
  options: { taskId?: string; taskWorkArtifactId?: string } = {},
): Promise<ClientIdentitySnapshot> {
  return page.evaluate((options) => {
    const getStorageItem = (storage: Storage, key: string) => {
      try {
        return storage.getItem(key);
      } catch {
        return null;
      }
    };
    const workflowEditLockPrefix = "study-app:workflow-edit-session-lock:v2:";
    const workflowEditLocks: WorkflowEditSessionLockSnapshot[] = [];
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const storageKey = window.localStorage.key(index);
      if (!storageKey?.startsWith(workflowEditLockPrefix)) {
        continue;
      }
      const rawValue = getStorageItem(window.localStorage, storageKey);
      if (!rawValue) {
        continue;
      }
      try {
        const record = JSON.parse(rawValue) as Record<string, unknown>;
        if (
          record.schemaVersion !== 2 ||
          typeof record.authenticatedUserId !== "string" ||
          typeof record.clientDeviceId !== "string" ||
          typeof record.clientSessionId !== "string" ||
          typeof record.taskId !== "string" ||
          typeof record.taskWorkArtifactId !== "string" ||
          typeof record.tabInstanceId !== "string" ||
          typeof record.tabRuntimeId !== "string" ||
          typeof record.acquiredAt !== "number" ||
          typeof record.heartbeatAt !== "number"
        ) {
          continue;
        }
        if (options.taskId && record.taskId !== options.taskId) {
          continue;
        }
        if (
          options.taskWorkArtifactId &&
          record.taskWorkArtifactId !== options.taskWorkArtifactId
        ) {
          continue;
        }
        workflowEditLocks.push({
          acquiredAt: record.acquiredAt,
          authenticatedUserId: record.authenticatedUserId,
          clientDeviceId: record.clientDeviceId,
          clientSessionId: record.clientSessionId,
          heartbeatAt: record.heartbeatAt,
          storageKey,
          tabInstanceId: record.tabInstanceId,
          tabRuntimeId: record.tabRuntimeId,
          taskId: record.taskId,
          taskWorkArtifactId: record.taskWorkArtifactId,
        });
      } catch {
        continue;
      }
    }
    return {
      authenticatedUserId: getStorageItem(
        window.sessionStorage,
        "study-app:authenticated-user-id:v1",
      ),
      clientDeviceId: getStorageItem(window.localStorage, "study-app:client-device-id:v1"),
      clientSessionId: getStorageItem(
        window.sessionStorage,
        "study-app:client-session-id:v1",
      ),
      tabInstanceId: getStorageItem(
        window.sessionStorage,
        "study-app:workflow-edit-tab-instance-id:v1",
      ),
      workflowEditLocks,
    };
  }, options);
}

export async function getOpenWorkflowLeaseIdentity(
  page: Page,
  taskId: string,
  taskWorkArtifactId: string,
): Promise<E2ELeaseIdentityRequest | null> {
  const snapshot = await getClientIdentitySnapshot(page, { taskId, taskWorkArtifactId });
  const lock = snapshot.workflowEditLocks.find(
    (candidate) =>
      candidate.taskId === taskId && candidate.taskWorkArtifactId === taskWorkArtifactId,
  );
  if (!lock) {
    return null;
  }
  return {
    client_device_id: lock.clientDeviceId,
    client_session_id: lock.clientSessionId,
    tab_instance_id: lock.tabInstanceId,
    task_work_artifact_id: taskWorkArtifactId,
  };
}

export async function staleOpenWorkflowEditSessionLock(
  page: Page,
  taskId: string,
  taskWorkArtifactId: string,
  options: { staleForMs?: number } = {},
): Promise<StaleWorkflowEditSessionLockSnapshot> {
  const staleForMs = options.staleForMs ?? 60_000;
  return page.evaluate(
    ({ staleForMs, taskId, taskWorkArtifactId }) => {
      const workflowEditLockPrefix = "study-app:workflow-edit-session-lock:v2:";
      for (let index = 0; index < window.localStorage.length; index += 1) {
        const storageKey = window.localStorage.key(index);
        if (!storageKey?.startsWith(workflowEditLockPrefix)) {
          continue;
        }
        const rawValue = window.localStorage.getItem(storageKey);
        if (!rawValue) {
          continue;
        }
        try {
          const record = JSON.parse(rawValue) as Record<string, unknown>;
          if (
            record.schemaVersion !== 2 ||
            record.taskId !== taskId ||
            record.taskWorkArtifactId !== taskWorkArtifactId ||
            typeof record.authenticatedUserId !== "string" ||
            typeof record.clientDeviceId !== "string" ||
            typeof record.clientSessionId !== "string" ||
            typeof record.tabInstanceId !== "string" ||
            typeof record.tabRuntimeId !== "string" ||
            typeof record.acquiredAt !== "number" ||
            typeof record.heartbeatAt !== "number"
          ) {
            continue;
          }
          const now = Date.now();
          const staleHeartbeatAt = now - staleForMs;
          const previousHeartbeatAt = record.heartbeatAt;
          const previousTabInstanceId = record.tabInstanceId;
          record.tabInstanceId = `stale-e2e-${previousTabInstanceId}`;
          record.heartbeatAt = staleHeartbeatAt;
          record.acquiredAt = Math.min(record.acquiredAt, staleHeartbeatAt);
          window.localStorage.setItem(storageKey, JSON.stringify(record));
          return {
            acquiredAt: record.acquiredAt,
            authenticatedUserId: record.authenticatedUserId,
            clientDeviceId: record.clientDeviceId,
            clientSessionId: record.clientSessionId,
            heartbeatAt: record.heartbeatAt,
            previousHeartbeatAt,
            previousTabInstanceId,
            storageKey,
            tabInstanceId: record.tabInstanceId,
            tabRuntimeId: record.tabRuntimeId,
            taskId: record.taskId,
            taskWorkArtifactId: record.taskWorkArtifactId,
          };
        } catch {
          continue;
        }
      }
      throw new Error(`No open workflow edit session lock was found for task ${taskId}.`);
    },
    { staleForMs, taskId, taskWorkArtifactId },
  );
}

function asJsonObject(value: unknown): JsonObject {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as JsonObject)
    : {};
}

async function acquireTaskLeaseForApiDraftSave(
  page: Page,
  taskId: string,
  taskWorkArtifactId: string,
): Promise<E2ELeaseIdentity> {
  const requestIdentity = buildE2ELeaseIdentity(taskId, taskWorkArtifactId);
  let acquireResponse: E2EEditLeaseResponse | null = null;
  try {
    acquireResponse = await apiJson<E2EEditLeaseResponse>(
      page,
      `/api/tasks/${taskId}/edit-lease/acquire`,
      {
        body: requestIdentity,
        method: "POST",
      },
    );
  } catch {
    const response = await apiJson<E2EEditLeaseResponse>(
      page,
      `/api/tasks/${taskId}/edit-lease/takeover`,
      {
        body: {
          ...requestIdentity,
          takeover_reason: "E2E deterministic workflow chaos draft mutation",
        },
        method: "POST",
      },
    );
    return leaseIdentityFromEditLeaseResponse(
      requestIdentity,
      response,
      "takeover",
      taskId,
    );
  }
  return leaseIdentityFromEditLeaseResponse(
    requestIdentity,
    acquireResponse,
    "acquire",
    taskId,
  );
}

async function ensureTaskLeaseForApiDraftSave(
  page: Page,
  taskId: string,
  leaseIdentity: E2ELeaseIdentityRequest,
): Promise<E2ELeaseIdentity> {
  if (typeof leaseIdentity.lease_generation === "number") {
    try {
      const renewResponse = await apiJson<E2EEditLeaseResponse>(
        page,
        `/api/tasks/${taskId}/edit-lease/renew`,
        {
          body: leaseIdentity,
          method: "POST",
        },
      );
      return leaseIdentityFromEditLeaseResponse(leaseIdentity, renewResponse, "renew", taskId);
    } catch {
      // Fall through to acquire/takeover below when a stored test identity is stale.
    }
  }
  let acquireResponse: E2EEditLeaseResponse | null = null;
  try {
    acquireResponse = await apiJson<E2EEditLeaseResponse>(
      page,
      `/api/tasks/${taskId}/edit-lease/acquire`,
      {
        body: leaseIdentity,
        method: "POST",
      },
    );
  } catch {
    const response = await apiJson<E2EEditLeaseResponse>(
      page,
      `/api/tasks/${taskId}/edit-lease/takeover`,
      {
        body: {
          ...leaseIdentity,
          takeover_reason: "E2E deterministic workflow chaos draft mutation",
        },
        method: "POST",
      },
    );
    return leaseIdentityFromEditLeaseResponse(
      leaseIdentity,
      response,
      "takeover",
      taskId,
    );
  }
  return leaseIdentityFromEditLeaseResponse(
    leaseIdentity,
    acquireResponse,
    "acquire",
    taskId,
  );
}

export async function saveTaskDraftBehindOpenPage(
  page: Page,
  taskId: string,
  patch: {
    formJson?: JsonObject;
    planText?: string;
    questionnaireJson?: JsonObject;
  },
) {
  const context = await getTaskContext(page, taskId);
  const artifact = context.current_work_artifact;
  if (!artifact) {
    throw new Error(`Task ${taskId} has no current work artifact for draft mutation.`);
  }
  const taskWorkArtifactId = String(artifact.id);
  const openPageLeaseIdentity = await getOpenWorkflowLeaseIdentity(
    page,
    taskId,
    taskWorkArtifactId,
  );
  const leaseIdentity = openPageLeaseIdentity
    ? await ensureTaskLeaseForApiDraftSave(page, taskId, openPageLeaseIdentity)
    : await acquireTaskLeaseForApiDraftSave(page, taskId, taskWorkArtifactId);
  return apiJson<unknown>(page, `/api/tasks/${taskId}/draft`, {
    body: {
      base_final_version: artifact.final_version,
      draft_version: artifact.draft_version,
      form_json: patch.formJson ?? asJsonObject(context.draft?.form_json),
      lease_identity: leaseIdentity,
      plan_text: patch.planText ?? context.draft?.plan_text ?? "",
      questionnaire_json:
        patch.questionnaireJson ?? asJsonObject(context.draft?.questionnaire_json),
    },
    method: "POST",
  });
}
