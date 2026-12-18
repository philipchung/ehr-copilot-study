import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { getTaskContext, recordTaskActivity } from "../api/workflows";
import {
  WORKFLOW_SYNC_DIAGNOSTIC_EVENT,
  type WorkflowSyncDiagnosticPayload,
} from "../pages/workflows/components/shared/workflowSyncDiagnostics";
import {
  cleanupAcceptedTaskTimerEventBatchesForScope,
  clearQueuedTaskTimerEventsById,
  clearTaskTimerEventQueue,
  discardBlockedTaskTimerEventBatch,
  enqueueTaskTimerEvent,
  flushTaskTimerEventQueue,
  readQueuedTaskTimerEventsForCommand,
  readTaskTimerTerminalBundleForCommand,
  scanPendingTaskTimerEventQueue,
  sendOrQueueTaskTimerEvent,
} from "./taskTimerEventQueue";
import {
  classifyWorkflowSyncBatchResolution,
  createTimerSyncBatchMetadata,
  deleteWorkflowSyncBatchMetadata,
  listWorkflowSyncBatchMetadata,
  loadWorkflowSyncBatchMetadata,
  markWorkflowSyncBatchStatus,
  saveWorkflowSyncBatchMetadata,
} from "./workflowSyncQueue";

const idbMock = vi.hoisted(() => {
  type StoreRef = { __storeName: string };
  const stores = new Map<string, Map<IDBValidKey, unknown>>();
  const storeName = (store?: StoreRef) => store?.__storeName ?? "default";
  const storeFor = (store?: StoreRef) => {
    const name = storeName(store);
    let values = stores.get(name);
    if (!values) {
      values = new Map<IDBValidKey, unknown>();
      stores.set(name, values);
    }
    return values;
  };
  return {
    stores,
    createStore: vi.fn((databaseName: string, storeNameValue: string) => ({
      __storeName: `${databaseName}/${storeNameValue}`,
    })),
    del: vi.fn(async (key: IDBValidKey, store?: StoreRef) => {
      storeFor(store).delete(key);
    }),
    entries: vi.fn(async (store?: StoreRef) => Array.from(storeFor(store).entries())),
    get: vi.fn(async (key: IDBValidKey, store?: StoreRef) => storeFor(store).get(key)),
    set: vi.fn(async (key: IDBValidKey, value: unknown, store?: StoreRef) => {
      storeFor(store).set(key, value);
    }),
    storeForName: (name: string) => storeFor({ __storeName: name }),
  };
});

vi.mock("idb-keyval", () => ({
  createStore: idbMock.createStore,
  del: idbMock.del,
  entries: idbMock.entries,
  get: idbMock.get,
  set: idbMock.set,
}));

vi.mock("../api/workflows", () => ({
  getTaskContext: vi.fn(async () => ({
    task: {
      id: "task-1",
    },
    current_work_artifact: {
      id: "artifact-1",
      status: "active",
    },
  })),
  recordTaskActivity: vi.fn(async () => undefined),
}));

vi.mock("./clientIdentity", () => ({
  ensureClientIdentity: vi.fn(() => ({
    clientDeviceId: "device-test",
    clientSessionId: "session-test",
    authenticatedUserId: "user-test",
  })),
}));

vi.mock("./workflowSyncQueue", () => ({
  classifyWorkflowSyncBatchResolution: vi.fn(() => ({
    canDiscardLocalWork: true,
    kind: "local_discard_confirmation",
    message: "Timer work is obsolete.",
    requiresConfirmation: true,
  })),
  createTimerSyncBatchMetadata: vi.fn((options: { batchId: string }) => ({
    batchId: options.batchId,
  })),
  deleteWorkflowSyncBatchMetadata: vi.fn(async () => undefined),
  listWorkflowSyncBatchMetadata: vi.fn(async () => []),
  loadWorkflowSyncBatchMetadata: vi.fn(async () => null),
  markWorkflowSyncBatchStatus: vi.fn(async () => undefined),
  saveWorkflowSyncBatchMetadata: vi.fn(async () => undefined),
  WORKFLOW_SYNC_STALE_MS: 15_000,
}));

function payload(activityId: string, taskWorkArtifactId = "artifact-1") {
  return {
    activity_id: activityId,
    event_type: "TASK_STARTED" as const,
    lease_identity: {
      client_device_id: "device-test",
      client_session_id: "session-test",
      tab_instance_id: "tab-test",
      task_work_artifact_id: taskWorkArtifactId,
    },
    metadata: {},
    raw_elapsed_seconds: 1,
    system_active_seconds: 1,
    task_work_artifact_id: taskWorkArtifactId,
  };
}

function cleanupPendingTimerBatch(activityId: string, taskWorkArtifactId = "artifact-active") {
  return {
    activityIds: [activityId],
    batchId: activityId,
    clientDeviceId: "device-test",
    clientSessionId: "session-test",
    authenticatedUserId: "user-test",
    attemptCount: 1,
    blockReason: null,
    createdAt: Date.now(),
    eventCount: 1,
    failureCause: null,
    idempotencyKey: activityId,
    kind: "timer" as const,
    lastAttemptAt: Date.now(),
    lastError: null,
    rawElapsedSeconds: 1,
    resolutionKind: null,
    resolutionMessage: null,
    schemaVersion: 1 as const,
    status: "cleanup_pending" as const,
    systemActiveSeconds: 1,
    taskId: "task-1",
    taskWorkArtifactId,
    updatedAt: Date.now(),
  };
}

function setNavigatorOnline(value: boolean) {
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    value,
  });
}

function eventStore() {
  return idbMock.storeForName("study-app-task-timer-events/events");
}

function collectWorkflowSyncDiagnostics() {
  const events: WorkflowSyncDiagnosticPayload[] = [];
  const listener = (event: Event) => {
    events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
  };
  window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
  return {
    events,
    stop: () => window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener),
  };
}

describe("taskTimerEventQueue", () => {
  beforeEach(async () => {
    idbMock.stores.clear();
    idbMock.del.mockImplementation(async (key: IDBValidKey, store?: { __storeName: string }) => {
      idbMock.storeForName(store?.__storeName ?? "default").delete(key);
    });
    vi.mocked(getTaskContext).mockClear();
    vi.mocked(getTaskContext).mockResolvedValue({
      task: {
        id: "task-1",
      },
      current_work_artifact: {
        id: "artifact-1",
        status: "active",
      },
    } as never);
    vi.mocked(recordTaskActivity).mockClear();
    vi.mocked(classifyWorkflowSyncBatchResolution).mockClear();
    vi.mocked(classifyWorkflowSyncBatchResolution).mockReturnValue({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      message: "Timer work is obsolete.",
      requiresConfirmation: true,
    });
    vi.mocked(deleteWorkflowSyncBatchMetadata).mockClear();
    vi.mocked(listWorkflowSyncBatchMetadata).mockClear();
    vi.mocked(listWorkflowSyncBatchMetadata).mockResolvedValue([]);
    vi.mocked(loadWorkflowSyncBatchMetadata).mockClear();
    vi.mocked(loadWorkflowSyncBatchMetadata).mockResolvedValue(null);
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(saveWorkflowSyncBatchMetadata).mockClear();
    setNavigatorOnline(true);
    Object.defineProperty(navigator, "locks", {
      configurable: true,
      value: undefined,
    });
    await clearTaskTimerEventQueue();
  });

  it("persists queued timer events as individual IndexedDB records", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    await enqueueTaskTimerEvent("task-1", payload("activity-2"));

    expect(Array.from(eventStore().keys()).sort()).toEqual([
      "task-timer-event:activity-1",
      "task-timer-event:activity-2",
    ]);
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledTimes(2);
  });

  it("scans raw queued timer events for the current client identity", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-current"));
    eventStore().set("task-timer-event:activity-prior", {
      id: "activity-prior",
      taskId: "task-1",
      payload: payload("activity-prior"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-prior",
      authenticatedUserId: "user-prior",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-current",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan.scanFailed).toBe(false);
    expect(scan.eventIds).toEqual(["activity-current"]);
    expect(scan.pendingTimerEventCount).toBe(1);
  });

  it("scopes raw queued timer event scans to matching task and artifact events", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-match", "artifact-active"));
    await enqueueTaskTimerEvent("task-1", payload("activity-other-artifact", "artifact-prior"));
    await enqueueTaskTimerEvent("task-2", payload("activity-other-task", "artifact-active"));

    const clientIdentity = {
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    };
    const unscopedScan = await scanPendingTaskTimerEventQueue({ clientIdentity });
    const scopedScan = await scanPendingTaskTimerEventQueue({
      clientIdentity,
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      },
    });

    expect(unscopedScan.eventIds).toEqual([
      "activity-match",
      "activity-other-artifact",
      "activity-other-task",
    ]);
    expect(unscopedScan.pendingTimerEventCount).toBe(3);
    expect(scopedScan.eventIds).toEqual(["activity-match"]);
    expect(scopedScan.pendingTimerEventCount).toBe(1);
    expect(scopedScan.scanFailed).toBe(false);
  });

  it("reports malformed current-user and unknown-owner timer records in scan scope", async () => {
    eventStore().set("task-timer-event:activity-current-malformed", {
      id: "activity-current-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-current-malformed", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    eventStore().set("task-timer-event:activity-unknown-owner-malformed", {
      id: "activity-unknown-owner-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-unknown-owner-malformed", "artifact-active"),
        system_active_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:01.000Z",
      clientTimestamp: "2026-05-10T12:00:01.000Z",
      clientSequence: 2,
    });
    eventStore().set("task-timer-event:activity-other-artifact-malformed", {
      id: "activity-other-artifact-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-other-artifact-malformed", "artifact-prior"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:02.000Z",
      clientTimestamp: "2026-05-10T12:00:02.000Z",
      clientSequence: 3,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      },
    });

    expect(scan.eventIds).toEqual([]);
    expect(scan.pendingTimerEventCount).toBe(0);
    expect(scan.malformedOwnedTimerEventCount).toBe(1);
    expect(scan.malformedUnknownOwnerTimerEventCount).toBe(1);
    expect(scan.malformedTimerEventCount).toBe(2);
    expect(scan.scanFailed).toBe(false);
  });

  it("does not report malformed prior-user timer records for the current reviewer", async () => {
    eventStore().set("task-timer-event:activity-prior-malformed", {
      id: "activity-prior-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-prior-malformed", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-prior",
      authenticatedUserId: "user-prior",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-current",
        authenticatedUserId: "user-test",
      },
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      },
    });

    expect(scan.pendingTimerEventCount).toBe(0);
    expect(scan.malformedTimerEventCount).toBe(0);
  });

  it("reads command timer events only for the active task artifact", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-active", "artifact-active"));
    await enqueueTaskTimerEvent("task-1", payload("activity-prior", "artifact-prior"));
    await enqueueTaskTimerEvent("task-2", payload("activity-other-task", "artifact-active"));
    eventStore().set("task-timer-event:activity-missing-artifact", {
      id: "activity-missing-artifact",
      taskId: "task-1",
      payload: {
        ...payload("activity-missing-artifact", "artifact-active"),
        task_work_artifact_id: "artifact-prior",
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const events = await readQueuedTaskTimerEventsForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });

    expect(events.map((event) => event.id)).toEqual(["activity-active"]);
    expect(events.map((event) => event.payload.activity_id)).toEqual([undefined]);
    expect(events.map((event) => event.payload.client_event_id)).toEqual(["activity-active"]);
  });

  it("reports legacy timer records with missing terminal identity as degraded", async () => {
    const legacyPayload = {
      ...payload("legacy-activity", "artifact-active"),
      activity_id: undefined,
      client_event_id: undefined,
      client_id: undefined,
      client_occurred_at: undefined,
      client_sequence: undefined,
      client_session_id: undefined,
    };
    eventStore().set("task-timer-event:queue-legacy", {
      taskId: "task-1",
      payload: legacyPayload,
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 7,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const bundle = await readTaskTimerTerminalBundleForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });

    expect(bundle.timerEvents).toEqual([]);
    expect(bundle.degraded.malformedTimerEventCount).toBe(1);
    expect(bundle.malformedTimerEventIds).toEqual(["queue-legacy"]);
    expect(bundle.degraded.diagnostics[0]).toEqual(
      expect.objectContaining({
        eventId: "queue-legacy",
        issues: expect.arrayContaining([
          "missing_client_occurred_at",
          "missing_timer_event_identity",
        ]),
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      }),
    );
  });

  it("omits stale queued terminal timer events and converts them to timestamp diagnostics", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-05-18T12:00:00.000Z"));
    const clientIdentity = {
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    };

    try {
      eventStore().set("task-timer-event:stale-current", {
        id: "stale-current",
        taskId: "task-1",
        payload: {
          ...payload("stale-current", "artifact-active"),
          client_event_id: "stale-current",
          client_id: "device-test",
          client_occurred_at: "2026-05-10T11:59:00.000Z",
          client_sequence: 1,
          client_session_id: "session-test",
        },
        enqueuedAt: "2026-05-10T11:59:00.000Z",
        clientTimestamp: "2026-05-10T11:59:00.000Z",
        clientSequence: 1,
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      });
      eventStore().set("task-timer-event:fresh-current", {
        id: "fresh-current",
        taskId: "task-1",
        payload: {
          ...payload("fresh-current", "artifact-active"),
          client_event_id: "fresh-current",
          client_id: "device-test",
          client_occurred_at: "2026-05-18T11:59:00.000Z",
          client_sequence: 2,
          client_session_id: "session-test",
        },
        enqueuedAt: "2026-05-18T11:59:00.000Z",
        clientTimestamp: "2026-05-18T11:59:00.000Z",
        clientSequence: 2,
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      });

      const bundle = await readTaskTimerTerminalBundleForCommand({
        clientIdentity,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      });

      expect(bundle.timerEvents.map((event) => event.id)).toEqual(["fresh-current"]);
      expect(bundle.timerEventIds).toEqual(["fresh-current"]);
      expect(bundle.malformedTimerEventIds).toEqual(["stale-current"]);
      expect(bundle.degraded.malformedTimerEventCount).toBe(1);
      expect(bundle.degraded.diagnostics[0]).toEqual(
        expect.objectContaining({
          eventId: "stale-current",
          issues: ["timer_event_timestamp_invalid"],
          reason: "terminal_timer_timestamp_invalid",
          taskId: "task-1",
          taskWorkArtifactId: "artifact-active",
        }),
      );
      await expect(
        readQueuedTaskTimerEventsForCommand({
          clientIdentity,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-active",
        }),
      ).rejects.toThrow("Timer event queue contains malformed same-task timer activity.");
    } finally {
      vi.useRealTimers();
    }
  });

  it("excludes cleanup-pending accepted timer events from terminal bundles after failed raw cleanup", async () => {
    const activityId = "accepted-cleanup-pending";
    eventStore().set(`task-timer-event:${activityId}`, {
      id: activityId,
      taskId: "task-1",
      payload: {
        ...payload(activityId, "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(listWorkflowSyncBatchMetadata).mockResolvedValue([
      cleanupPendingTimerBatch(activityId),
    ]);
    idbMock.del.mockImplementation(async (key: IDBValidKey, store?: { __storeName: string }) => {
      if (key === `task-timer-event:${activityId}`) {
        throw new Error("IndexedDB delete failed");
      }
      idbMock.storeForName(store?.__storeName ?? "default").delete(key);
    });

    const bundle = await readTaskTimerTerminalBundleForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });

    expect(eventStore().has(`task-timer-event:${activityId}`)).toBe(true);
    expect(bundle.timerEvents).toEqual([]);
    expect(bundle.timerEventIds).toEqual([]);
    expect(bundle.degraded.malformedTimerEventCount).toBe(0);
    expect(bundle.diagnosticIds).toEqual([]);
    expect(bundle.malformedTimerEventIds).toEqual([]);
  });

  it("clears malformed timer records committed through terminal degraded timing", async () => {
    eventStore().set("task-timer-event:malformed-current", {
      taskId: "task-1",
      payload: {
        ...payload("malformed-current", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 7,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    eventStore().set("task-timer-event:malformed-other-task", {
      taskId: "task-2",
      payload: {
        ...payload("malformed-other-task", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 8,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const bundle = await readTaskTimerTerminalBundleForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });
    await clearQueuedTaskTimerEventsById(bundle.malformedTimerEventIds);

    expect(eventStore().has("task-timer-event:malformed-current")).toBe(false);
    expect(eventStore().has("task-timer-event:malformed-other-task")).toBe(true);
  });

  it("moves legacy non-UUID activity ids to client_event_id before direct replay", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("legacy-activity", "artifact-1"));
    vi.mocked(recordTaskActivity).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "legacy-activity",
        task_work_artifact_id: "artifact-1",
      }),
      expect.any(Object),
    );
  });

  it("does not block command timer reads on malformed prior-user records", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-active", "artifact-active"));
    eventStore().set("task-timer-event:activity-prior-malformed", {
      id: "activity-prior-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-prior-malformed", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-prior",
      authenticatedUserId: "user-prior",
    });

    const events = await readQueuedTaskTimerEventsForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });

    expect(events.map((event) => event.id)).toEqual(["activity-active"]);
  });

  it("blocks command timer reads on malformed current-user records", async () => {
    eventStore().set("task-timer-event:activity-current-malformed", {
      id: "activity-current-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-current-malformed", "artifact-active"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    await expect(
      readQueuedTaskTimerEventsForCommand({
        clientIdentity: {
          clientDeviceId: "device-test",
          clientSessionId: "session-test",
          authenticatedUserId: "user-test",
        },
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      }),
    ).rejects.toThrow("Timer event queue contains malformed same-task timer activity.");
  });

  it("does not block command timer reads on malformed current-user records for another artifact", async () => {
    setNavigatorOnline(false);

    await enqueueTaskTimerEvent("task-1", payload("activity-active", "artifact-active"));
    eventStore().set("task-timer-event:activity-other-artifact-malformed", {
      id: "activity-other-artifact-malformed",
      taskId: "task-1",
      payload: {
        ...payload("activity-other-artifact-malformed", "artifact-prior"),
        raw_elapsed_seconds: -1,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const events = await readQueuedTaskTimerEventsForCommand({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
      taskId: "task-1",
      taskWorkArtifactId: "artifact-active",
    });

    expect(events.map((event) => event.id)).toEqual(["activity-active"]);
  });

  it("blocks command timer reads on current-user records missing timer payload scope", async () => {
    eventStore().set("task-timer-event:activity-current-missing-payload", {
      id: "activity-current-missing-payload",
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    await expect(
      readQueuedTaskTimerEventsForCommand({
        clientIdentity: {
          clientDeviceId: "device-test",
          clientSessionId: "session-test",
          authenticatedUserId: "user-test",
        },
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      }),
    ).rejects.toThrow("Timer event queue contains malformed same-task timer activity.");
  });

  it("blocks command timer reads on overlong timer event identity", async () => {
    const overlongId = "x".repeat(129);
    eventStore().set("task-timer-event:activity-current-overlong-id", {
      id: "activity-current-overlong-id",
      taskId: "task-1",
      payload: {
        ...payload("activity-current-overlong-id", "artifact-active"),
        client_event_id: overlongId,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const clientIdentity = {
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    };
    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity,
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      },
    });

    expect(scan.malformedOwnedTimerEventCount).toBe(1);
    await expect(
      readQueuedTaskTimerEventsForCommand({
        clientIdentity,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      }),
    ).rejects.toThrow("Timer event queue contains malformed same-task timer activity.");
  });

  it("blocks command timer reads on non-canonical client occurrence timestamp", async () => {
    eventStore().set("task-timer-event:activity-current-bad-timestamp", {
      id: "activity-current-bad-timestamp",
      taskId: "task-1",
      payload: {
        ...payload("activity-current-bad-timestamp", "artifact-active"),
        client_occurred_at: undefined,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-02-31T00:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    await expect(
      readQueuedTaskTimerEventsForCommand({
        clientIdentity: {
          clientDeviceId: "device-test",
          clientSessionId: "session-test",
          authenticatedUserId: "user-test",
        },
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      }),
    ).rejects.toThrow("Timer event queue contains malformed same-task timer activity.");
  });

  it("reports raw timer queue scan failures explicitly", async () => {
    idbMock.entries.mockRejectedValueOnce(new Error("IndexedDB unavailable"));

    const scan = await scanPendingTaskTimerEventQueue();

    expect(scan.scanFailed).toBe(true);
    expect(scan.scanErrors).toEqual([
      "Timer event queue scan failed: IndexedDB unavailable",
    ]);
  });

  it("promotes orphan current-artifact raw timer events into pending timer metadata during scan", async () => {
    eventStore().set("task-timer-event:activity-orphan-current", {
      id: "activity-orphan-current",
      taskId: "task-1",
      payload: payload("activity-orphan-current", "artifact-1"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan).toMatchObject({
      eventIds: ["activity-orphan-current"],
      pendingTimerEventCount: 1,
      scanFailed: false,
      syncMetadataUpdated: true,
    });
    expect(createTimerSyncBatchMetadata).toHaveBeenCalledWith(
      expect.objectContaining({
        activityIds: ["activity-orphan-current"],
        batchId: "activity-orphan-current",
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledWith({
      batchId: "activity-orphan-current",
    });
    expect(markWorkflowSyncBatchStatus).not.toHaveBeenCalled();
  });

  it("promotes orphan stale raw timer events into blocked timer metadata during scan", async () => {
    eventStore().set("task-timer-event:activity-orphan-stale", {
      id: "activity-orphan-stale",
      taskId: "task-1",
      payload: payload("activity-orphan-stale", "artifact-stale"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan.syncMetadataUpdated).toBe(true);
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledWith({
      batchId: "activity-orphan-stale",
    });
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-orphan-stale",
      "blocked",
      {
        blockReason: "artifact_mismatch",
        lastError:
          "Timer event targets workflow artifact artifact-stale, but the active server artifact is artifact-1.",
      },
    );
  });

  it("uses one task context fetch when promoting multiple orphan timer events for the same task", async () => {
    eventStore().set("task-timer-event:activity-orphan-current", {
      id: "activity-orphan-current",
      taskId: "task-1",
      payload: payload("activity-orphan-current", "artifact-1"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    eventStore().set("task-timer-event:activity-orphan-stale", {
      id: "activity-orphan-stale",
      taskId: "task-1",
      payload: payload("activity-orphan-stale", "artifact-stale"),
      enqueuedAt: "2026-05-10T12:00:01.000Z",
      clientTimestamp: "2026-05-10T12:00:01.000Z",
      clientSequence: 2,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan.syncMetadataUpdated).toBe(true);
    expect(getTaskContext).toHaveBeenCalledTimes(1);
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-orphan-stale",
      "blocked",
      expect.objectContaining({ blockReason: "artifact_mismatch" }),
    );
  });

  it("promotes orphan raw timer events missing an artifact into blocked timer metadata during scan", async () => {
    eventStore().set("task-timer-event:activity-orphan-missing-artifact", {
      id: "activity-orphan-missing-artifact",
      taskId: "task-1",
      payload: {
        ...payload("activity-orphan-missing-artifact", "artifact-1"),
        task_work_artifact_id: null,
      },
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan.syncMetadataUpdated).toBe(true);
    expect(getTaskContext).not.toHaveBeenCalled();
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledWith({
      batchId: "activity-orphan-missing-artifact",
    });
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-orphan-missing-artifact",
      "blocked",
      {
        blockReason: "missing_task_work_artifact",
        lastError: "Timer event is missing a task work artifact and cannot be safely replayed.",
      },
    );
  });

  it("leaves orphan raw timer events unpromoted when task context cannot be fetched", async () => {
    eventStore().set("task-timer-event:activity-orphan-offline", {
      id: "activity-orphan-offline",
      taskId: "task-1",
      payload: payload("activity-orphan-offline", "artifact-1"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(getTaskContext).mockRejectedValueOnce(new Error("offline"));

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan).toMatchObject({
      eventIds: ["activity-orphan-offline"],
      pendingTimerEventCount: 1,
      scanFailed: false,
      syncMetadataUpdated: false,
    });
    expect(saveWorkflowSyncBatchMetadata).not.toHaveBeenCalled();
    expect(markWorkflowSyncBatchStatus).not.toHaveBeenCalled();
  });

  it("promotes orphan raw timer events for missing tasks into discardable blocked metadata", async () => {
    eventStore().set("task-timer-event:activity-orphan-missing-task", {
      id: "activity-orphan-missing-task",
      taskId: "missing-task",
      payload: payload("activity-orphan-missing-task", "artifact-1"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(getTaskContext).mockRejectedValueOnce(new ApiError(404, "Task not found"));

    const scan = await scanPendingTaskTimerEventQueue({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
      },
    });

    expect(scan.syncMetadataUpdated).toBe(true);
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledWith({
      batchId: "activity-orphan-missing-task",
    });
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-orphan-missing-task",
      "blocked",
      {
        blockReason: "missing_task",
        lastError: "Task not found",
      },
    );
  });

  it("flushes queued events under the browser Web Lock and removes only sent records", async () => {
    const lockRequest = vi.fn(
      async (
        _name: string,
        _options: { mode: "exclusive" },
        callback: () => Promise<void>,
      ) => callback(),
    );
    Object.defineProperty(navigator, "locks", {
      configurable: true,
      value: { request: lockRequest },
    });
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    await enqueueTaskTimerEvent("task-1", payload("activity-2"));

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(lockRequest).toHaveBeenCalledWith(
      "study-app:task-timer-event-queue:flush",
      { mode: "exclusive" },
      expect.any(Function),
    );
    expect(recordTaskActivity).toHaveBeenCalledTimes(2);
    expect(vi.mocked(recordTaskActivity).mock.calls.map((call) => call[1].activity_id)).toEqual(
      [undefined, undefined],
    );
    expect(
      vi.mocked(recordTaskActivity).mock.calls.map((call) => call[1].client_event_id),
    ).toEqual(["activity-1", "activity-2"]);
    expect(vi.mocked(markWorkflowSyncBatchStatus).mock.calls).toEqual([
      ["activity-1", "syncing", { incrementAttempt: true }],
      ["activity-1", "cleanup_pending"],
      ["activity-2", "syncing", { incrementAttempt: true }],
      ["activity-2", "cleanup_pending"],
    ]);
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-2");
    expect(eventStore().size).toBe(0);
  });

  it("cleans safe obsolete timer-only records during background flush", async () => {
    const diagnostics = collectWorkflowSyncDiagnostics();
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("missing-task", payload("activity-missing-task"));
    setNavigatorOnline(true);
    vi.mocked(getTaskContext).mockRejectedValueOnce(new ApiError(404, "Task not found"));
    vi.mocked(classifyWorkflowSyncBatchResolution).mockReturnValueOnce({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      message: "Timer work is obsolete.",
      requiresConfirmation: false,
    });
    vi.mocked(loadWorkflowSyncBatchMetadata)
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({
        activityIds: ["activity-missing-task"],
        batchId: "activity-missing-task",
        blockReason: "missing_task",
        kind: "timer",
        status: "blocked",
      } as never);

    try {
      await flushTaskTimerEventQueue({ cleanupObsoleteLocalWork: true });
    } finally {
      diagnostics.stop();
    }

    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-missing-task",
      "blocked",
      {
        blockReason: "missing_task",
        lastError: "Task not found",
      },
    );
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-missing-task");
    expect(eventStore().has("task-timer-event:activity-missing-task")).toBe(false);
    expect(diagnostics.events).toEqual([
      {
        activityCount: 1,
        batchCount: 1,
        blockReasonCounts: { missing_task: 1 },
        event: "background_obsolete_timer_cleanup",
        outcome: "attempted",
        resolutionKind: "local_discard_confirmation",
      },
      {
        activityCount: 1,
        batchCount: 1,
        blockReasonCounts: { missing_task: 1 },
        event: "background_obsolete_timer_cleanup",
        outcome: "succeeded",
        resolutionKind: "local_discard_confirmation",
      },
    ]);
    expect(JSON.stringify(diagnostics.events)).not.toContain("activity-missing-task");
  });

  it("keeps obsolete timer records that still require confirmation during background flush", async () => {
    const diagnostics = collectWorkflowSyncDiagnostics();
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-confirm", "artifact-stale"));
    setNavigatorOnline(true);
    vi.mocked(getTaskContext).mockResolvedValueOnce({
      task: { id: "task-1" },
      current_work_artifact: {
        id: "artifact-1",
        status: "active",
      },
    } as never);
    vi.mocked(classifyWorkflowSyncBatchResolution).mockReturnValueOnce({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      message: "Timer work needs confirmation.",
      requiresConfirmation: true,
    });
    vi.mocked(loadWorkflowSyncBatchMetadata)
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({
        activityIds: ["activity-confirm"],
        batchId: "activity-confirm",
        blockReason: "artifact_mismatch",
        kind: "timer",
        status: "blocked",
      } as never);

    try {
      await flushTaskTimerEventQueue({ cleanupObsoleteLocalWork: true });
    } finally {
      diagnostics.stop();
    }

    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-confirm",
      "blocked",
      expect.objectContaining({
        blockReason: "artifact_mismatch",
      }),
    );
    expect(deleteWorkflowSyncBatchMetadata).not.toHaveBeenCalledWith("activity-confirm");
    expect(eventStore().has("task-timer-event:activity-confirm")).toBe(true);
    expect(diagnostics.events).toEqual([
      {
        activityCount: 1,
        batchCount: 1,
        blockReasonCounts: { artifact_mismatch: 1 },
        event: "background_obsolete_timer_cleanup",
        outcome: "skipped_confirmation_required",
        resolutionKind: "local_discard_confirmation",
      },
    ]);
    expect(JSON.stringify(diagnostics.events)).not.toContain("activity-confirm");
    expect(JSON.stringify(diagnostics.events)).not.toContain("artifact-stale");
  });

  it("emits aggregate diagnostics when safe obsolete timer cleanup fails", async () => {
    const diagnostics = collectWorkflowSyncDiagnostics();
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("missing-task", payload("activity-cleanup-fails"));
    setNavigatorOnline(true);
    vi.mocked(getTaskContext).mockRejectedValueOnce(new ApiError(404, "Task not found"));
    vi.mocked(classifyWorkflowSyncBatchResolution).mockReturnValueOnce({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      message: "Timer work is obsolete.",
      requiresConfirmation: false,
    });
    vi.mocked(loadWorkflowSyncBatchMetadata)
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({
        activityIds: ["activity-cleanup-fails"],
        batchId: "activity-cleanup-fails",
        blockReason: "missing_task",
        kind: "timer",
        status: "blocked",
      } as never);
    idbMock.del.mockImplementation(async (key: IDBValidKey, store?: { __storeName: string }) => {
      if (key === "task-timer-event:activity-cleanup-fails") {
        throw new Error("IndexedDB delete failed");
      }
      idbMock.storeForName(store?.__storeName ?? "default").delete(key);
    });

    try {
      await flushTaskTimerEventQueue({ cleanupObsoleteLocalWork: true });
    } finally {
      diagnostics.stop();
      consoleError.mockRestore();
    }

    expect(deleteWorkflowSyncBatchMetadata).not.toHaveBeenCalledWith(
      "activity-cleanup-fails",
    );
    expect(eventStore().has("task-timer-event:activity-cleanup-fails")).toBe(true);
    expect(diagnostics.events).toEqual([
      {
        activityCount: 1,
        batchCount: 1,
        blockReasonCounts: { missing_task: 1 },
        event: "background_obsolete_timer_cleanup",
        outcome: "attempted",
        resolutionKind: "local_discard_confirmation",
      },
      {
        activityCount: 1,
        batchCount: 1,
        blockReasonCounts: { missing_task: 1 },
        event: "background_obsolete_timer_cleanup",
        outcome: "failed",
        resolutionKind: "local_discard_confirmation",
      },
    ]);
    expect(JSON.stringify(diagnostics.events)).not.toContain("activity-cleanup-fails");
  });

  it("leaves accepted timer metadata cleanup pending when raw event cleanup fails", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    idbMock.del.mockImplementation(async (key: IDBValidKey, store?: { __storeName: string }) => {
      if (key === "task-timer-event:activity-1") {
        throw new Error("IndexedDB delete failed");
      }
      idbMock.storeForName(store?.__storeName ?? "default").delete(key);
    });

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-1",
      "cleanup_pending",
    );
    expect(deleteWorkflowSyncBatchMetadata).not.toHaveBeenCalledWith("activity-1");
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
  });

  it("cleans accepted raw timer events even when cleanup marker persistence fails", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(markWorkflowSyncBatchStatus).mockImplementation(async (batchId, status) => {
      if (batchId === "activity-1" && status === "syncing") {
        return;
      }
      throw new Error("IndexedDB metadata update failed");
    });

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith(
      "activity-1",
      "cleanup_pending",
    );
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
    expect(eventStore().has("task-timer-event:activity-1")).toBe(false);
    consoleError.mockRestore();
  });

  it("retries cleanup pending timer batches without resending to the server", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(loadWorkflowSyncBatchMetadata).mockResolvedValue({
      activityIds: ["activity-1"],
      batchId: "activity-1",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
      kind: "timer",
      status: "cleanup_pending",
    } as never);
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(recordTaskActivity).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(markWorkflowSyncBatchStatus).not.toHaveBeenCalledWith(
      "activity-1",
      "syncing",
      expect.anything(),
    );
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
    expect(eventStore().has("task-timer-event:activity-1")).toBe(false);
  });

  it("cleans orphan cleanup pending timer metadata without a raw event resend", async () => {
    vi.mocked(listWorkflowSyncBatchMetadata).mockResolvedValue([
      {
        activityIds: ["activity-1"],
        batchId: "activity-1",
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
        kind: "timer",
        status: "cleanup_pending",
      } as never,
    ]);

    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
  });

  it("cleans accepted cleanup pending timer batches for a command scope without resending", async () => {
    eventStore().set("task-timer-event:activity-1", {
      id: "activity-1",
      taskId: "task-1",
      payload: payload("activity-1", "artifact-active"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    eventStore().set("task-timer-event:activity-other", {
      id: "activity-other",
      taskId: "task-1",
      payload: payload("activity-other", "artifact-other"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 2,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(listWorkflowSyncBatchMetadata).mockResolvedValue([
      cleanupPendingTimerBatch("activity-1"),
      cleanupPendingTimerBatch("activity-other", "artifact-other"),
    ]);

    await cleanupAcceptedTaskTimerEventBatchesForScope({
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-active",
      },
    });

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
    expect(deleteWorkflowSyncBatchMetadata).not.toHaveBeenCalledWith("activity-other");
    expect(eventStore().has("task-timer-event:activity-1")).toBe(false);
    expect(eventStore().has("task-timer-event:activity-other")).toBe(true);
  });

  it("continues accepted cleanup batches after one raw timer cleanup fails", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    eventStore().set("task-timer-event:activity-1", {
      id: "activity-1",
      taskId: "task-1",
      payload: payload("activity-1"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    eventStore().set("task-timer-event:activity-2", {
      id: "activity-2",
      taskId: "task-1",
      payload: payload("activity-2"),
      enqueuedAt: "2026-05-10T12:00:01.000Z",
      clientTimestamp: "2026-05-10T12:00:01.000Z",
      clientSequence: 2,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(listWorkflowSyncBatchMetadata).mockResolvedValue([
      {
        activityIds: ["activity-1"],
        batchId: "activity-1",
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
        kind: "timer",
        status: "cleanup_pending",
      } as never,
      {
        activityIds: ["activity-2"],
        batchId: "activity-2",
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "user-test",
        kind: "timer",
        status: "cleanup_pending",
      } as never,
    ]);
    vi.mocked(loadWorkflowSyncBatchMetadata).mockImplementation(async (batchId) =>
      batchId === "activity-1"
        ? ({
            activityIds: ["activity-1"],
            batchId: "activity-1",
            clientDeviceId: "device-test",
            clientSessionId: "session-test",
            authenticatedUserId: "user-test",
            kind: "timer",
            status: "cleanup_pending",
          } as never)
        : null,
    );
    idbMock.del.mockImplementation(async (key: IDBValidKey, store?: { __storeName: string }) => {
      if (key === "task-timer-event:activity-1") {
        throw new Error("IndexedDB delete failed");
      }
      idbMock.storeForName(store?.__storeName ?? "default").delete(key);
    });

    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(deleteWorkflowSyncBatchMetadata).not.toHaveBeenCalledWith("activity-1");
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-2");
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
    expect(eventStore().has("task-timer-event:activity-2")).toBe(false);
    consoleError.mockRestore();
  });

  it("marks non-retryable timer flush failures as blocked with diagnostics", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(recordTaskActivity).mockRejectedValueOnce(
      new ApiError(409, "Timer event conflicts with submitted work."),
    );

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-1", "syncing", {
      incrementAttempt: true,
    });
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-1", "blocked", {
      blockReason: "http_409",
      lastError: "Timer event conflicts with submitted work.",
    });
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
  });

  it("does not automatically replay blocked timer batches during background flush", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-blocked"));
    vi.mocked(loadWorkflowSyncBatchMetadata).mockResolvedValue({
      activityIds: ["activity-blocked"],
      batchId: "activity-blocked",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
      kind: "timer",
      status: "blocked",
    } as never);
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(recordTaskActivity).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(markWorkflowSyncBatchStatus).not.toHaveBeenCalledWith(
      "activity-blocked",
      "syncing",
      expect.anything(),
    );
    expect(eventStore().has("task-timer-event:activity-blocked")).toBe(true);
  });

  it("blocks queued timer events with missing work artifact before replay", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", {
      ...payload("activity-1"),
      task_work_artifact_id: null as unknown as string,
    });
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(getTaskContext).not.toHaveBeenCalled();
    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(markWorkflowSyncBatchStatus).not.toHaveBeenCalled();
    expect(eventStore().has("task-timer-event:activity-1")).toBe(false);
    expect(
      Array.from(eventStore().keys()).some(
        (key) =>
          typeof key === "string" &&
          key.startsWith("task-timer-integrity-diagnostic:"),
      ),
    ).toBe(true);
  });

  it("blocks queued timer events for stale workflow artifacts before replay", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();
    vi.mocked(getTaskContext).mockResolvedValueOnce({
      task: {
        id: "task-1",
      },
      current_work_artifact: {
        id: "artifact-2",
        status: "active",
      },
    } as never);

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-1", "blocked", {
      blockReason: "artifact_mismatch",
      lastError:
        "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
    });
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
  });

  it("continues flushing current-artifact timer events after blocking stale artifact work", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-stale", "artifact-stale"));
    await enqueueTaskTimerEvent("task-1", payload("activity-current", "artifact-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
        task_work_artifact_id: "artifact-1",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-stale", "blocked", {
      blockReason: "artifact_mismatch",
      lastError:
        "Timer event targets workflow artifact artifact-stale, but the active server artifact is artifact-1.",
    });
    expect(eventStore().has("task-timer-event:activity-stale")).toBe(true);
    expect(eventStore().has("task-timer-event:activity-current")).toBe(false);
  });

  it("uses one task context fetch when flushing multiple queued events for the same task", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-stale", "artifact-stale"));
    await enqueueTaskTimerEvent("task-1", payload("activity-current", "artifact-1"));
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();

    expect(getTaskContext).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("sends current timer activity directly when only obsolete blocked timer work remains", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-stale", "artifact-stale"));
    vi.mocked(getTaskContext).mockResolvedValueOnce({
      task: {
        id: "task-1",
      },
      current_work_artifact: {
        id: "artifact-1",
        status: "active",
      },
    } as never);

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue();
    vi.mocked(recordTaskActivity).mockClear();
    vi.mocked(loadWorkflowSyncBatchMetadata).mockImplementation(async (batchId) =>
      batchId === "activity-stale"
        ? ({
            activityIds: ["activity-stale"],
            batchId: "activity-stale",
            blockReason: "artifact_mismatch",
            kind: "timer",
            status: "blocked",
          } as never)
        : null,
    );

    const result = await sendOrQueueTaskTimerEvent(
      "task-1",
      payload("activity-current", "artifact-1"),
    );

    expect(result).toBe("sent");
    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
        task_work_artifact_id: "artifact-1",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(eventStore().has("task-timer-event:activity-stale")).toBe(true);
    expect(eventStore().has("task-timer-event:activity-current")).toBe(false);
  });

  it("sends current timer activity when only orphan obsolete raw timer work remains", async () => {
    eventStore().set("task-timer-event:activity-orphan-stale", {
      id: "activity-orphan-stale",
      taskId: "task-1",
      payload: payload("activity-orphan-stale", "artifact-stale"),
      enqueuedAt: "2026-05-10T12:00:00.000Z",
      clientTimestamp: "2026-05-10T12:00:00.000Z",
      clientSequence: 1,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
    });
    vi.mocked(recordTaskActivity).mockClear();
    vi.mocked(loadWorkflowSyncBatchMetadata).mockResolvedValue(null);

    const result = await sendOrQueueTaskTimerEvent(
      "task-1",
      payload("activity-current", "artifact-1"),
    );

    expect(result).toBe("sent");
    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
        task_work_artifact_id: "artifact-1",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(eventStore().has("task-timer-event:activity-orphan-stale")).toBe(true);
    expect(eventStore().has("task-timer-event:activity-current")).toBe(false);
  });

  it("flushes only matching task artifact timer work when a flush scope is provided", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-current", "artifact-1"));
    await enqueueTaskTimerEvent("task-2", payload("activity-unrelated", "artifact-2"));
    vi.mocked(recordTaskActivity).mockClear();

    setNavigatorOnline(true);
    await flushTaskTimerEventQueue({
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      },
    });

    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
        task_work_artifact_id: "artifact-1",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(eventStore().has("task-timer-event:activity-current")).toBe(false);
    expect(eventStore().has("task-timer-event:activity-unrelated")).toBe(true);
  });

  it("sends current timer activity directly when unrelated retryable timer work remains queued", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-2", payload("activity-unrelated", "artifact-2"));
    vi.mocked(recordTaskActivity).mockClear();

    setNavigatorOnline(true);
    const result = await sendOrQueueTaskTimerEvent(
      "task-1",
      payload("activity-current", "artifact-1"),
    );

    expect(result).toBe("sent");
    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(recordTaskActivity).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        activity_id: undefined,
        client_event_id: "activity-current",
        task_work_artifact_id: "artifact-1",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(eventStore().has("task-timer-event:activity-unrelated")).toBe(true);
    expect(eventStore().has("task-timer-event:activity-current")).toBe(false);
  });

  it("persists direct online non-retryable send failures as blocked timer work", async () => {
    vi.mocked(recordTaskActivity).mockRejectedValueOnce(
      new ApiError(422, "Task activity does not match the active work artifact."),
    );

    const result = await sendOrQueueTaskTimerEvent("task-1", payload("activity-1"));

    expect(result).toBe("queued");
    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledTimes(1);
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-1", "blocked", {
      blockReason: "http_422",
      lastError: "Task activity does not match the active work artifact.",
    });
  });

  it("persists direct online stale-artifact timer sends as blocked local work without replaying", async () => {
    vi.mocked(getTaskContext).mockResolvedValueOnce({
      task: {
        id: "task-1",
      },
      current_work_artifact: {
        id: "artifact-2",
        status: "active",
      },
    } as never);

    const result = await sendOrQueueTaskTimerEvent("task-1", payload("activity-1"));

    expect(result).toBe("queued");
    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);
    expect(saveWorkflowSyncBatchMetadata).toHaveBeenCalledTimes(1);
    expect(markWorkflowSyncBatchStatus).toHaveBeenCalledWith("activity-1", "blocked", {
      blockReason: "artifact_mismatch",
      lastError:
        "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
    });
  });

  it("discards blocked obsolete timer work only after explicit confirmation", async () => {
    setNavigatorOnline(false);
    await enqueueTaskTimerEvent("task-1", payload("activity-1"));
    vi.mocked(loadWorkflowSyncBatchMetadata).mockResolvedValue({
      activityIds: ["activity-1"],
      batchId: "activity-1",
      blockReason: "artifact_mismatch",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      authenticatedUserId: "user-test",
      attemptCount: 1,
      createdAt: 1,
      eventCount: 1,
      idempotencyKey: "activity-1",
      kind: "timer",
      lastAttemptAt: 1,
      lastError:
        "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
      rawElapsedSeconds: 1,
      resolutionKind: "local_discard_confirmation",
      resolutionMessage: "Timer work is obsolete.",
      schemaVersion: 1,
      status: "blocked",
      systemActiveSeconds: 1,
      taskId: "task-1",
      taskWorkArtifactId: "artifact-1",
      updatedAt: 1,
    });

    await expect(discardBlockedTaskTimerEventBatch("activity-1")).rejects.toThrow(
      "requires explicit confirmation",
    );
    expect(eventStore().has("task-timer-event:activity-1")).toBe(true);

    await discardBlockedTaskTimerEventBatch("activity-1", { confirmed: true });

    expect(eventStore().has("task-timer-event:activity-1")).toBe(false);
    expect(deleteWorkflowSyncBatchMetadata).toHaveBeenCalledWith("activity-1");
  });
});
