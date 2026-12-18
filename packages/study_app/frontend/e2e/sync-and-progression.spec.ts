import { expect, test, type Page, type Route } from "./fixtures";

import {
  confirmPlanLock,
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  fillVisibleTextareas,
  login,
  prepareManualChartReviewSubmit,
  resetE2EDatabase,
} from "./testUtils";

test.describe.configure({ mode: "serial", timeout: 120_000 });

const INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Manual Chart Review & Plan is final and you will no longer be able to edit the Manual Chart Review or Anesthetic Plan before ChatEHR Chart Review.";

test.beforeEach(() => {
  resetE2EDatabase();
});

async function createAnesACase(page: Page, mrn: string, procedureName: string) {
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, mrn);
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill(procedureName);
  await page.getByTestId("create-case-submit").click();
  await expect(page.getByTestId("page-path-segment-2")).toHaveText(
    /Anes-A (Workflow|Manual Chart Review & Plan)/,
  );
}

async function saveServerDraftWithCurrentLease(page: Page, text: string) {
  const leaseIdentity = await page.evaluate(() => {
    const lockEntry = Object.entries(window.localStorage).find(([key]) =>
      key.startsWith("study-app:workflow-edit-session-lock:v2:"),
    );
    if (!lockEntry) {
      throw new Error("Workflow edit lock was not available.");
    }
    const lock = JSON.parse(lockEntry[1]) as {
      schemaVersion: number;
      clientDeviceId: string;
      clientSessionId: string;
      tabInstanceId: string;
      tabRuntimeId: string;
      taskId: string;
      taskWorkArtifactId: string;
    };
    if (lock.schemaVersion !== 2 || typeof lock.tabRuntimeId !== "string") {
      throw new Error("Workflow edit lock schema was not current.");
    }
    return {
      client_device_id: lock.clientDeviceId,
      client_session_id: lock.clientSessionId,
      tab_instance_id: lock.tabInstanceId,
      task_id: lock.taskId,
      task_work_artifact_id: lock.taskWorkArtifactId,
    };
  });
  const contextResponse = await page.request.get(`/api/tasks/${leaseIdentity.task_id}/context`);
  expect(contextResponse.ok()).toBeTruthy();
  const taskContext = (await contextResponse.json()) as {
    current_work_artifact: {
      draft_version: number;
      final_version: number;
    };
  };
  const acquireResponse = await page.request.post(
    `/api/tasks/${leaseIdentity.task_id}/edit-lease/acquire`,
    {
      data: {
        client_device_id: leaseIdentity.client_device_id,
        client_session_id: leaseIdentity.client_session_id,
        tab_instance_id: leaseIdentity.tab_instance_id,
        task_work_artifact_id: leaseIdentity.task_work_artifact_id,
      },
      headers: { "X-Study-App-CSRF": "1" },
    },
  );
  expect(acquireResponse.status(), await acquireResponse.text()).toBe(200);
  const acquireBody = (await acquireResponse.json()) as {
    lease?: { lease_generation?: unknown } | null;
  };
  const leaseGeneration = acquireBody.lease?.lease_generation;
  if (typeof leaseGeneration !== "number" || !Number.isFinite(leaseGeneration)) {
    throw new Error("Draft conflict helper did not receive lease.lease_generation.");
  }
  const saveResponse = await page.request.post(`/api/tasks/${leaseIdentity.task_id}/draft`, {
    data: {
      base_final_version: taskContext.current_work_artifact.final_version,
      draft_version: taskContext.current_work_artifact.draft_version,
      form_json: {
        manual_chart_review: {
          sections: [
            {
              entry: { explicit_blank: false, value: text },
              key: "patient_info",
            },
          ],
        },
      },
      lease_identity: {
        client_device_id: leaseIdentity.client_device_id,
        client_session_id: leaseIdentity.client_session_id,
        tab_instance_id: leaseIdentity.tab_instance_id,
        lease_generation: leaseGeneration,
        task_work_artifact_id: leaseIdentity.task_work_artifact_id,
      },
      plan_text: "",
      questionnaire_json: {},
    },
    headers: { "X-Study-App-CSRF": "1" },
  });
  expect(saveResponse.status(), await saveResponse.text()).toBe(200);
}

async function installLocalSyncAttentionOpenObserver(page: Page) {
  await page.evaluate(() => {
    type LocalSyncAttentionObserverWindow = Window & {
      __e2eLocalSyncAttentionOpenCount?: () => number;
      __e2eLocalSyncAttentionObserver?: MutationObserver;
    };
    const testWindow = window as LocalSyncAttentionObserverWindow;
    testWindow.__e2eLocalSyncAttentionObserver?.disconnect();

    let openCount = 0;
    const seenDialogs = new WeakSet<Element>();
    const scanForAttentionDialog = () => {
      for (const dialog of document.querySelectorAll('[role="dialog"]')) {
        if (seenDialogs.has(dialog)) {
          continue;
        }
        if (!dialog.textContent?.includes("Local Sync Needs Attention")) {
          continue;
        }
        seenDialogs.add(dialog);
        openCount += 1;
      }
    };

    const observer = new MutationObserver(scanForAttentionDialog);
    observer.observe(document.body, { childList: true, subtree: true });
    testWindow.__e2eLocalSyncAttentionObserver = observer;
    testWindow.__e2eLocalSyncAttentionOpenCount = () => openCount;
    scanForAttentionDialog();
  });
}

async function localSyncAttentionOpenCount(page: Page) {
  return page.evaluate(() => {
    const testWindow = window as Window & {
      __e2eLocalSyncAttentionOpenCount?: () => number;
    };
    return testWindow.__e2eLocalSyncAttentionOpenCount?.() ?? 0;
  });
}

async function installLocalSyncToastObserver(page: Page) {
  await page.evaluate(() => {
    type LocalSyncToastObserverWindow = Window & {
      __e2eLocalSyncToastCount?: () => number;
      __e2eLocalSyncToastObserver?: MutationObserver;
    };
    const testWindow = window as LocalSyncToastObserverWindow;
    testWindow.__e2eLocalSyncToastObserver?.disconnect();

    let toastCount = 0;
    const seenToasts = new WeakSet<Element>();
    const scanForLocalSyncToasts = () => {
      for (const toast of document.querySelectorAll(".app-toast")) {
        if (seenToasts.has(toast)) {
          continue;
        }
        const text = toast.textContent ?? "";
        if (!text.includes("Sync delayed") && !text.includes("Local sync recovered")) {
          continue;
        }
        seenToasts.add(toast);
        toastCount += 1;
      }
    };

    const observer = new MutationObserver(scanForLocalSyncToasts);
    observer.observe(document.body, { childList: true, subtree: true });
    testWindow.__e2eLocalSyncToastObserver = observer;
    testWindow.__e2eLocalSyncToastCount = () => toastCount;
    scanForLocalSyncToasts();
  });
}

async function localSyncToastCount(page: Page) {
  return page.evaluate(() => {
    const testWindow = window as Window & {
      __e2eLocalSyncToastCount?: () => number;
    };
    return testWindow.__e2eLocalSyncToastCount?.() ?? 0;
  });
}

async function installWorkflowSyncDiagnosticObserver(page: Page) {
  await page.evaluate(() => {
    type WorkflowSyncDiagnosticWindow = Window & {
      __e2eWorkflowSyncDiagnosticEvents?: () => Array<unknown>;
      __e2eWorkflowSyncDiagnosticListener?: EventListener;
    };
    const testWindow = window as WorkflowSyncDiagnosticWindow;
    if (testWindow.__e2eWorkflowSyncDiagnosticListener) {
      window.removeEventListener(
        "workflow-sync-diagnostic",
        testWindow.__e2eWorkflowSyncDiagnosticListener,
      );
    }

    const events: Array<unknown> = [];
    const listener: EventListener = (event) => {
      events.push(event instanceof CustomEvent ? event.detail : null);
    };
    window.addEventListener("workflow-sync-diagnostic", listener);
    testWindow.__e2eWorkflowSyncDiagnosticListener = listener;
    testWindow.__e2eWorkflowSyncDiagnosticEvents = () => events.slice();
  });
}

async function workflowSyncDiagnosticEventCount(page: Page, eventName: string) {
  return page.evaluate((name) => {
    const testWindow = window as Window & {
      __e2eWorkflowSyncDiagnosticEvents?: () => Array<unknown>;
    };
    return (testWindow.__e2eWorkflowSyncDiagnosticEvents?.() ?? []).filter((event) => {
      return Boolean(
        event && typeof event === "object" && "event" in event && event.event === name,
      );
    }).length;
  }, eventName);
}

async function workflowSyncDiagnosticEvents(page: Page) {
  return page.evaluate(() => {
    const testWindow = window as Window & {
      __e2eWorkflowSyncDiagnosticEvents?: () => Array<unknown>;
    };
    return testWindow.__e2eWorkflowSyncDiagnosticEvents?.() ?? [];
  });
}

async function openWorkflowTaskIdentity(page: Page) {
  return page.evaluate(() => {
    const lockEntry = Object.entries(window.localStorage).find(([key]) =>
      key.startsWith("study-app:workflow-edit-session-lock:v2:"),
    );
    if (!lockEntry) {
      throw new Error("Workflow edit lock was not available.");
    }
    const lock = JSON.parse(lockEntry[1]) as {
      schemaVersion: number;
      taskId: string;
      taskWorkArtifactId: string;
    };
    if (lock.schemaVersion !== 2) {
      throw new Error("Workflow edit lock schema was not current.");
    }
    return {
      taskId: lock.taskId,
      taskWorkArtifactId: lock.taskWorkArtifactId,
    };
  });
}

async function injectUnrelatedMissingTaskTimerQueueItem(page: Page) {
  return page.evaluate(async () => {
    const clientDeviceId = window.localStorage.getItem("study-app:client-device-id:v1");
    const clientSessionId = window.sessionStorage.getItem("study-app:client-session-id:v1");
    const authenticatedUserId = window.sessionStorage.getItem(
      "study-app:authenticated-user-id:v1",
    );
    if (!clientDeviceId || !clientSessionId || !authenticatedUserId) {
      throw new Error("Client identity was not available.");
    }

    const now = Date.now();
    const clientTimestamp = new Date(now - 120_000).toISOString();
    const activityId = `e2e-unrelated-missing-task-timer-${crypto.randomUUID()}`;
    const taskId = `e2e-missing-task-${crypto.randomUUID()}`;
    const taskWorkArtifactId = `e2e-stale-artifact-${crypto.randomUUID()}`;
    const clientSequence = Number(
      window.localStorage.getItem("study-app:task-timer-client-sequence:v1") ?? "0",
    ) + 1;
    window.localStorage.setItem(
      "study-app:task-timer-client-sequence:v1",
      String(clientSequence),
    );
    const queuedTimerEvent = {
      id: activityId,
      taskId,
      payload: {
        activity_id: activityId,
        client_event_id: activityId,
        client_id: clientDeviceId,
        client_occurred_at: clientTimestamp,
        client_sequence: clientSequence,
        client_session_id: clientSessionId,
        event_type: "TASK_PAUSED",
        raw_elapsed_seconds: 12,
        system_active_seconds: 7,
        task_work_artifact_id: taskWorkArtifactId,
      },
      enqueuedAt: clientTimestamp,
      clientTimestamp,
      clientSequence,
      clientDeviceId,
      clientSessionId,
      authenticatedUserId,
    };
    const blockedTimerBatch = {
      schemaVersion: 1,
      batchId: activityId,
      idempotencyKey: activityId,
      kind: "timer",
      taskId,
      taskWorkArtifactId,
      clientDeviceId,
      clientSessionId,
      authenticatedUserId,
      createdAt: now - 120_000,
      updatedAt: now - 120_000,
      lastAttemptAt: now - 90_000,
      attemptCount: 1,
      status: "blocked",
      blockReason: "missing_task",
      lastError: "Task not found.",
      failureCause: "obsolete_local_copy",
      resolutionKind: "local_discard_confirmation",
      resolutionMessage: "Timer-only browser record for a missing task.",
      activityIds: [activityId],
      eventCount: 1,
      rawElapsedSeconds: 12,
      systemActiveSeconds: 7,
    };

    const putIndexedDbValue = (
      databaseName: string,
      storeName: string,
      key: string,
      value: unknown,
    ) =>
      new Promise<void>((resolve, reject) => {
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
          if (!database.objectStoreNames.contains(storeName)) {
            database.close();
            reject(new Error(`${databaseName}/${storeName} was not available.`));
            return;
          }
          const transaction = database.transaction(storeName, "readwrite");
          transaction.onerror = () => {
            database.close();
            reject(transaction.error);
          };
          transaction.oncomplete = () => {
            database.close();
            resolve();
          };
          transaction.objectStore(storeName).put(value, key);
        };
      });

    await putIndexedDbValue(
      "study-app-task-timer-events",
      "events",
      `task-timer-event:${activityId}`,
      queuedTimerEvent,
    );
    await putIndexedDbValue(
      "study-app-workflow-sync",
      "sync-batches",
      `workflow-sync-batch:${activityId}`,
      blockedTimerBatch,
    );

    return { activityId, taskId, taskWorkArtifactId };
  });
}

async function queuedTaskTimerEventExists(page: Page, activityId: string) {
  return page.evaluate(
    async (activityId) =>
      new Promise<boolean>((resolve, reject) => {
        const request = indexedDB.open("study-app-task-timer-events");
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const database = request.result;
          if (!database.objectStoreNames.contains("events")) {
            database.close();
            resolve(false);
            return;
          }
          const transaction = database.transaction("events", "readonly");
          const getRequest = transaction
            .objectStore("events")
            .get(`task-timer-event:${activityId}`);
          getRequest.onerror = () => {
            database.close();
            reject(getRequest.error);
          };
          getRequest.onsuccess = () => {
            database.close();
            resolve(Boolean(getRequest.result));
          };
        };
      }),
    activityId,
  );
}

function expectAggregateOnlyLocalSyncOpenedDiagnostic(
  event: unknown,
  forbiddenDiagnostics: string[],
) {
  expect(event).toEqual(
    expect.objectContaining({
      diagnosticId: expect.any(String),
      event: "local_sync_attention_opened",
      issueCount: expect.any(Number),
      issueCountsByKind: expect.objectContaining({
        draft: expect.any(Number),
        scan: expect.any(Number),
        timer: expect.any(Number),
      }),
      issueKinds: expect.any(Array),
      primaryAction: expect.any(String),
      source: expect.any(String),
    }),
  );
  expect(Object.keys(event as Record<string, unknown>).sort()).toEqual([
    "diagnosticId",
    "event",
    "issueCount",
    "issueCountsByKind",
    "issueKinds",
    "primaryAction",
    "reason",
    "source",
  ]);
  expect((event as { issueKinds: unknown[] }).issueKinds).toEqual(
    expect.arrayContaining(["draft"]),
  );

  const eventText = JSON.stringify(event);
  expect(eventText).not.toContain("Draft sync did not complete");
  expect(eventText).not.toContain("The local draft could not be synced");
  expect(eventText).not.toContain("Active draft sync exceeded");
  expect(eventText).not.toContain("local-sync-attention:");
  for (const forbiddenDiagnostic of forbiddenDiagnostics) {
    expect(eventText).not.toContain(forbiddenDiagnostic);
  }
}

async function collectWorkflowSyncRawDiagnostics(page: Page) {
  return page.evaluate(() => {
    const rawDiagnostics = new Set<string>();
    const rawFieldNames = new Set([
      "batchId",
      "idempotencyKey",
      "lastError",
      "serverError",
      "taskId",
      "taskWorkArtifactId",
    ]);
    const collect = (value: unknown) => {
      if (!value || typeof value !== "object") {
        return;
      }
      for (const [key, nestedValue] of Object.entries(value)) {
        if (rawFieldNames.has(key) && typeof nestedValue === "string") {
          rawDiagnostics.add(nestedValue);
        }
        collect(nestedValue);
      }
    };

    for (const key of Object.keys(window.localStorage)) {
      const value = window.localStorage.getItem(key);
      if (!value) {
        continue;
      }
      try {
        collect(JSON.parse(value));
      } catch {
        // Ignore non-JSON localStorage entries.
      }
    }
    return Array.from(rawDiagnostics).filter((value) => value.length >= 8);
  });
}

async function moveTextareaCaretToEnd(textarea: ReturnType<Page["getByTestId"]>) {
  await textarea.evaluate((node) => {
    if (!(node instanceof HTMLTextAreaElement)) {
      throw new Error("Expected a textarea.");
    }
    node.setSelectionRange(node.value.length, node.value.length);
  });
}

async function keepLocalDraftIfConflictVisible(page: Page, timeout = 1_000) {
  const conflictDialog = page.getByRole("dialog", { name: "Resolve draft conflict" });
  const visible = await conflictDialog
    .waitFor({ state: "visible", timeout })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  await conflictDialog.getByRole("button", { name: "Keep local copy" }).click();
  await expect(conflictDialog).toHaveCount(0);
  return true;
}

async function expectServerSyncedKeepingLocalDraftOnConflict(page: Page) {
  const syncBadge = page.getByTestId("sync-status-badge");
  await expect
    .poll(
      async () => {
        if (await keepLocalDraftIfConflictVisible(page, 250)) {
          return "resolved conflict";
        }
        return ((await syncBadge.textContent()) ?? "").trim();
      },
      { timeout: 40_000 },
    )
    .toBe("Server Synced");
}

test("sync badge settles to synced after autosave and step progression advances", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9013", "Sync Transition Check");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  await firstArea.fill("Autosave sync text");

  await expect(page.getByTestId("sync-status-badge")).toHaveText(
    /Saved Locally|Sync pending|Server Synced/,
  );
  await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
    timeout: 5_000,
  });

  await fillVisibleTextareas(page, "Manual sync progression");
  const manualSubmit = await prepareManualChartReviewSubmit(page);
  await page.getByTestId("initial-plan-textarea").fill("Initial plan for sync progression");
  await manualSubmit.click();
  await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await expect(page.getByTestId("open-chat-ehr-modal")).toBeVisible();
  await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
    timeout: 5_000,
  });
});

test("clicking the sync badge forces a queued draft to flush", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9014", "Manual Sync Trigger");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  await firstArea.fill("Manual flush text");

  const syncBadge = page.getByTestId("sync-status-badge");
  await expect(syncBadge).toHaveText(/Saved Locally|Sync pending|Server Synced/);
  if ((await syncBadge.textContent())?.trim() !== "Server Synced") {
    await syncBadge.click();
  }
  await expect(syncBadge).toHaveText("Server Synced", { timeout: 5_000 });
});

test("offline local edits keep typing focused and auto-recover on reconnect", async ({
  page,
  context,
}) => {
  await page.setViewportSize({ width: 390, height: 780 });
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9019", "Offline Reconnect Recovery");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  const offlineStrip = page.getByTestId("workflow-offline-strip");
  const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  const syncBadge = page.getByTestId("sync-status-badge");
  await installLocalSyncAttentionOpenObserver(page);
  await installWorkflowSyncDiagnosticObserver(page);
  await expect(syncBadge).toHaveText("Server Synced", { timeout: 5_000 });

  await firstArea.click();
  await expect(firstArea).toBeFocused();
  await context.setOffline(true);
  await firstArea.type("Offline reconnect draft", { delay: 10 });

  await expect(offlineStrip).toBeVisible();
  await expect(attentionDialog).toHaveCount(0);
  await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
  await expect(firstArea).toBeFocused();
  await firstArea.type(" remains typeable", { delay: 10 });
  await expect(firstArea).toHaveValue("Offline reconnect draft remains typeable");
  await expect
    .poll(() => workflowSyncDiagnosticEventCount(page, "offline_local_edits_notice_visible"))
    .toBeGreaterThan(0);

  const recoveryActionCountBeforeReconnect = await workflowSyncDiagnosticEventCount(
    page,
    "local_sync_recovery_action",
  );
  await context.setOffline(false);
  await expect(offlineStrip).toHaveCount(0);
  await expect(syncBadge).toHaveText("Server Synced", { timeout: 20_000 });
  await expect(firstArea).toHaveValue("Offline reconnect draft remains typeable");
  await expect(attentionDialog).toHaveCount(0);
  await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
  await expect
    .poll(() => workflowSyncDiagnosticEventCount(page, "local_sync_recovery_action"))
    .toBe(recoveryActionCountBeforeReconnect);
});

test("unrelated stale timer queue work does not block the active task sync", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9021", "Unrelated Stale Timer Queue");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  const workflowBlockedDialog = page.getByRole("dialog", {
    name: "Workflow Action Blocked",
  });
  const syncBadge = page.getByTestId("sync-status-badge");
  await installLocalSyncAttentionOpenObserver(page);
  await installWorkflowSyncDiagnosticObserver(page);
  await expect(syncBadge).toHaveText("Server Synced", { timeout: 5_000 });

  const activeTask = await openWorkflowTaskIdentity(page);
  const staleTimer = await injectUnrelatedMissingTaskTimerQueueItem(page);
  expect(staleTimer.taskId).not.toBe(activeTask.taskId);
  expect(staleTimer.taskWorkArtifactId).not.toBe(activeTask.taskWorkArtifactId);
  await expect
    .poll(() => queuedTaskTimerEventExists(page, staleTimer.activityId))
    .toBe(true);

  await firstArea.click();
  await expect(firstArea).toBeFocused();
  await firstArea.type("Active task stays editable with unrelated stale timer work.", {
    delay: 10,
  });

  await expect(syncBadge).toHaveText("Server Synced", { timeout: 10_000 });
  await expect(firstArea).toBeFocused();
  await expect(firstArea).toHaveValue(
    "Active task stays editable with unrelated stale timer work.",
  );
  await expect(attentionDialog).toHaveCount(0);
  await expect(workflowBlockedDialog).toHaveCount(0);
  await expect(page.getByTestId("workflow-local-sync-status-strip")).toHaveCount(0);
  await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);

  await syncBadge.click();
  await expect(attentionDialog).toHaveCount(0);
  await expect(workflowBlockedDialog).toHaveCount(0);
  await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
  await expect
    .poll(() => workflowSyncDiagnosticEventCount(page, "local_sync_attention_opened"))
    .toBe(0);
});

test("continuous typing does not show delayed sync toasts before autosave starts", async ({
  page,
}) => {
  test.setTimeout(75_000);
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9022", "Continuous Typing Sync Policy");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  const syncBadge = page.getByTestId("sync-status-badge");
  const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  let draftSaveCount = 0;
  const draftSaveRoute = async (route: Route) => {
    if (route.request().method() === "POST") {
      draftSaveCount += 1;
    }
    await route.continue();
  };

  await expect(syncBadge).toHaveText("Server Synced", { timeout: 5_000 });
  await page.route("**/api/tasks/*/draft", draftSaveRoute);
  await installLocalSyncAttentionOpenObserver(page);
  await installLocalSyncToastObserver(page);

  try {
    await firstArea.click();
    await expect(firstArea).toBeFocused();
    const longTypingText = Array.from(
      { length: 460 },
      (_, index) => String.fromCharCode(97 + (index % 26)),
    ).join("");

    await firstArea.type(longTypingText, { delay: 50 });

    expect(draftSaveCount).toBe(0);
    await expect(attentionDialog).toHaveCount(0);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
    await expect.poll(() => localSyncToastCount(page)).toBe(0);

    await expect(syncBadge).toHaveText("Server Synced", { timeout: 10_000 });
    await expect(firstArea).toHaveValue(longTypingText);
    await expect.poll(() => localSyncToastCount(page)).toBe(0);
  } finally {
    await page.unroute("**/api/tasks/*/draft", draftSaveRoute);
  }
});

test("rapid same-tab edits do not open a false draft conflict", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9016", "Single Tab Sync Race");

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  await firstArea.fill("First local value");
  await page.waitForTimeout(300);
  await firstArea.fill("Second local value");
  await page.waitForTimeout(300);
  await firstArea.fill("Final local value");

  await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
    timeout: 5_000,
  });
  await expect(page.getByRole("dialog", { name: "Resolve draft conflict" })).toHaveCount(0);
});

test("delayed draft sync does not steal focus with local sync attention while typing", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9018", "Passive Local Sync Attention");

  let releaseDraftSaves!: () => void;
  const draftSavesReleased = new Promise<void>((resolve) => {
    releaseDraftSaves = resolve;
  });
  let heldDraftSaveCount = 0;
  const delayedDraftRoute = async (route: Route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    heldDraftSaveCount += 1;
    await draftSavesReleased;
    try {
      await route.continue();
    } catch (error) {
      if (error instanceof Error && error.message.includes("Route is already handled")) {
        return;
      }
      throw error;
    }
  };
  await page.route("**/api/tasks/*/draft", delayedDraftRoute);

  try {
    const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
    const firstArea = page.getByTestId("section-editor-textarea-patient_info");
    const syncBadge = page.getByTestId("sync-status-badge");
    await installLocalSyncAttentionOpenObserver(page);
    await installWorkflowSyncDiagnosticObserver(page);
    await firstArea.click();

    let expectedText = "Passive local sync attention should not steal focus.";
    await firstArea.fill(expectedText);
    await expect.poll(() => heldDraftSaveCount, { timeout: 5_000 }).toBeGreaterThan(0);

    const startedAt = Date.now();
    while (Date.now() - startedAt < 24_000) {
      const chunk = " Still typing.";
      expectedText += chunk;
      await firstArea.type(chunk, { delay: 10 });
      await page.waitForTimeout(500);
      await expect(attentionDialog).toHaveCount(0);
      await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
      await expect(firstArea).toBeFocused();
    }

    await expect(syncBadge).toHaveText("Sync delayed; server unconfirmed", { timeout: 5_000 });
    await expect(attentionDialog).toHaveCount(0);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
    await expect(firstArea).toBeFocused();
    await expect(firstArea).toHaveValue(expectedText);

    const recoveryActionCountBeforeReview = await workflowSyncDiagnosticEventCount(
      page,
      "local_sync_recovery_action",
    );
    await syncBadge.click();
    await expect(attentionDialog).toBeVisible();
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(1);
    const attentionButtons = await attentionDialog
      .getByRole("button")
      .evaluateAll((buttons) =>
        buttons.map((button) => button.textContent?.trim() ?? "").filter(Boolean),
      );
    expect(attentionButtons).toEqual([
      "Show details",
      "Try again",
      "Send report to study team",
      "Close",
    ]);
    expect(attentionButtons).not.toContain("Clear local copy");
    expect(attentionButtons).not.toContain("Use server copy");
    expect(attentionButtons.filter((label) => label === "Try again")).toHaveLength(1);
    expect(attentionButtons.filter((label) => /report/i.test(label))).toHaveLength(1);
    // Destructive clear-local-copy behavior remains unit-covered; this E2E only checks inventory.

    const localRawDiagnostics = await collectWorkflowSyncRawDiagnostics(page);
    const openedDiagnostics = (await workflowSyncDiagnosticEvents(page)).filter((event) => {
      return Boolean(
        event &&
          typeof event === "object" &&
          "event" in event &&
          event.event === "local_sync_attention_opened",
      );
    });
    expect(openedDiagnostics).toHaveLength(1);
    const openedDiagnostic = openedDiagnostics[0] as { diagnosticId: string };
    expectAggregateOnlyLocalSyncOpenedDiagnostic(openedDiagnostic, localRawDiagnostics);

    await attentionDialog.getByRole("button", { name: "Close" }).click();
    await expect(attentionDialog).toHaveCount(0);
    const closeRecoveryActions = (await workflowSyncDiagnosticEvents(page)).filter((event) => {
      return Boolean(
        event &&
          typeof event === "object" &&
          "event" in event &&
          event.event === "local_sync_recovery_action",
      );
    });
    expect(closeRecoveryActions).toHaveLength(recoveryActionCountBeforeReview + 1);
    const closeOnlyRecoveryActions = closeRecoveryActions.slice(recoveryActionCountBeforeReview);
    expect(closeOnlyRecoveryActions).toHaveLength(1);
    expect(closeOnlyRecoveryActions[0]).toMatchObject({
      action: "acknowledge",
      diagnosticId: openedDiagnostic.diagnosticId,
      event: "local_sync_recovery_action",
    });
    expect(
      closeOnlyRecoveryActions.some(
        (event) =>
          event &&
          typeof event === "object" &&
          "action" in event &&
          ["recover_sync", "refresh_workflow", "retry_sync", "use_server_copy"].includes(
            String(event.action),
          ),
      ),
    ).toBe(false);

    await firstArea.click();
    await expect(firstArea).toBeFocused();
    await moveTextareaCaretToEnd(firstArea);
    const continuedText = " Continued after closing local sync attention.";
    expectedText += continuedText;
    await firstArea.type(continuedText);
    await expect(firstArea).toHaveValue(expectedText);
    await expect(attentionDialog).toHaveCount(0);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(1);

    await syncBadge.click();
    await expect(attentionDialog).toBeVisible();
    releaseDraftSaves();
    await attentionDialog.getByRole("button", { name: "Try again" }).click();
    await expect(attentionDialog).toHaveCount(0);
  } finally {
    releaseDraftSaves();
    await page.unroute("**/api/tasks/*/draft", delayedDraftRoute);
  }
  await expectServerSyncedKeepingLocalDraftOnConflict(page);
});

test("server-unreachable draft sync does not auto-open local sync attention while typing", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9020", "Online Server Unreachable Draft Sync");

  let failedDraftSaveCount = 0;
  const failedDraftRoute = async (route: Route) => {
    if (route.request().method() === "POST") {
      failedDraftSaveCount += 1;
      await route.abort("failed");
      return;
    }
    await route.continue();
  };
  await page.route("**/api/tasks/*/draft", failedDraftRoute);

  try {
    const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
    const firstArea = page.getByTestId("section-editor-textarea-patient_info");
    const syncBadge = page.getByTestId("sync-status-badge");
    await installLocalSyncAttentionOpenObserver(page);

    await firstArea.click();
    await expect(firstArea).toBeFocused();
    await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(true);

    let expectedText = "Server unreachable draft sync should keep editing local.";
    await firstArea.fill(expectedText);
    await expect.poll(() => failedDraftSaveCount, { timeout: 5_000 }).toBeGreaterThan(0);
    await expect(syncBadge).toHaveText(
      /Saved Locally|Server unavailable; sync unconfirmed|Server unreachable; saved locally|Sync delayed; server unconfirmed|Sync delayed; saved locally/i,
      { timeout: 5_000 },
    );
    await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(true);
    await expect(attentionDialog).toHaveCount(0);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
    await expect(firstArea).toBeFocused();
    await expect(firstArea).toHaveValue(expectedText);

    await moveTextareaCaretToEnd(firstArea);
    const continuedText =
      " Still online and typing while the local draft waits for the server.";
    expectedText += continuedText;
    await firstArea.type(continuedText, { delay: 275 });

    await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(true);
    await expect(syncBadge).toHaveText(
      /Server unavailable; sync unconfirmed|Server unreachable; saved locally|Sync delayed; server unconfirmed|Sync delayed; saved locally/i,
      { timeout: 5_000 },
    );
    await expect(page.getByTestId("workflow-local-sync-status-strip")).toHaveCount(0);
    await expect(attentionDialog).toHaveCount(0);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(0);
    await expect(firstArea).toBeFocused();
    await expect(firstArea).toHaveValue(expectedText);

    await syncBadge.click();
    await expect(attentionDialog).toBeVisible();
    await expect(attentionDialog).toContainText(/server.*unconfirmed|not confirmed/i);
    await expect(attentionDialog).toContainText(/server|connection|sync/i);
    await expect.poll(() => localSyncAttentionOpenCount(page)).toBe(1);
    await expect(firstArea).toHaveValue(expectedText);
  } finally {
    await page.unroute("**/api/tasks/*/draft", failedDraftRoute);
  }
});

test("durable local draft replays after reload when draft save was unavailable", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9017", "Draft Replay After Reload");

  const draftRoute = async (route: Route) => {
    if (route.request().method() === "POST") {
      await route.abort("failed");
      return;
    }
    await route.continue();
  };
  await page.route("**/api/tasks/*/draft", draftRoute);

  const firstArea = page.getByTestId("section-editor-textarea-patient_info");
  await firstArea.fill("Durable local draft after failed save");
  await expect(page.getByTestId("sync-status-badge")).toHaveText(
    /Saved Locally|Server unavailable; sync unconfirmed|Server unreachable; saved locally|Sync delayed; server unconfirmed|Sync delayed; saved locally/,
    { timeout: 5_000 },
  );

  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("page-path-segment-2")).toHaveText(
    /Anes-A (Workflow|Manual Chart Review & Plan)/,
  );
  await expect(page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
    "Durable local draft after failed save",
  );

  await page.unroute("**/api/tasks/*/draft", draftRoute);
  await page.getByTestId("sync-status-badge").click();
  await expectServerSyncedKeepingLocalDraftOnConflict(page);
  await expect(page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
    "Durable local draft after failed save",
  );
});

test("draft conflicts open a blocking modal until the user chooses a resolution", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await createAnesACase(page, "TEST9015", "Draft Conflict Resolution");
  await expect(page.getByTestId("section-editor-textarea-patient_info")).toBeVisible();
  await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
    timeout: 5_000,
  });
  await saveServerDraftWithCurrentLease(page, "Server draft text");

  await page.getByTestId("section-editor-textarea-patient_info").fill("Local draft text");
  await expect(page.getByRole("dialog", { name: "Resolve draft conflict" })).toBeVisible({
    timeout: 5_000,
  });
  await expect(page.getByTestId("manual-chart-review-complete")).toBeDisabled();
  const conflictDialog = page.getByRole("dialog", { name: "Resolve draft conflict" });
  await expect(conflictDialog.getByRole("cell", { name: "Local draft text" })).toBeVisible();
  await expect(conflictDialog.getByRole("cell", { name: "Server draft text" })).toBeVisible();
  await expect(
    conflictDialog.getByRole("rowheader", { name: "Manual Chart Review / Patient Info" }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Use server version" }).click();
  await expect(page.getByRole("dialog", { name: "Resolve draft conflict" })).toHaveCount(0);
  await expect(page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
    "Server draft text",
  );
});
