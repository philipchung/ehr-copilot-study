import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  acquireTaskEditLease,
  getTaskContext,
  recordTaskActivity,
  releaseTaskEditLease,
  saveTaskDraft,
} from "../../../../../api/workflows";
import { drainDurableWorkflowSyncQueues } from "../../../../../stores/workflowSyncQueue";
import {
  requireWorkflowTimerSyncComplete,
  WorkflowPendingTimerSyncBlockedError,
} from "../workflowCoordinatorShared";

async function expectWorkflowTimerSyncBlocked() {
  try {
    await requireWorkflowTimerSyncComplete();
  } catch (error) {
    expect(error).toBeInstanceOf(WorkflowPendingTimerSyncBlockedError);
    expect(error).toHaveProperty(
      "message",
      expect.stringContaining("sync locally stored timer activity"),
    );
    return;
  }
  throw new Error("Expected workflow timer sync to be blocked.");
}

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

vi.mock("../../../../../api/workflows", () => ({
  acquireTaskEditLease: vi.fn(async () => undefined),
  getTaskContext: vi.fn(),
  recordTaskActivity: vi.fn(async () => undefined),
  releaseTaskEditLease: vi.fn(async () => undefined),
  saveTaskDraft: vi.fn(async () => ({ draft: null })),
}));

vi.mock("../../../../../stores/clientIdentity", () => ({
  ensureClientIdentity: vi.fn(() => ({
    clientDeviceId: "device-shared",
    clientSessionId: "session-current",
    authenticatedUserId: "user-current",
  })),
}));

function setNavigatorOnline(value: boolean) {
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    value,
  });
}

function workflowSyncStore() {
  return idbMock.storeForName("study-app-workflow-sync/sync-batches");
}

function timerEventStore() {
  return idbMock.storeForName("study-app-task-timer-events/events");
}

function draftCacheStore() {
  return idbMock.storeForName("default");
}

function editLeaseResponse() {
  return {
    lease: {
      acquired_at: "2026-05-10T20:00:00.000Z",
      lease_generation: 1,
    },
    server_now: "2026-05-10T20:00:00.000Z",
    task_id: "task-1",
    task_uuid: "00000000-0000-0000-0000-000000000001",
    task_work_artifact_id: "artifact-1",
    ttl_seconds: 120,
  } as unknown as Awaited<ReturnType<typeof acquireTaskEditLease>>;
}

function timerPayload(activityId: string, taskWorkArtifactId = "artifact-1") {
  return {
    activity_id: activityId,
    event_type: "TASK_STARTED",
    metadata: {},
    raw_elapsed_seconds: 1,
    system_active_seconds: 1,
    task_work_artifact_id: taskWorkArtifactId,
  };
}

function timerBatch(options: {
  activityId: string;
  authenticatedUserId: string;
  clientSessionId: string;
  taskWorkArtifactId?: string;
}) {
  return {
    schemaVersion: 1,
    batchId: options.activityId,
    idempotencyKey: options.activityId,
    kind: "timer",
    taskId: "task-1",
    taskWorkArtifactId: options.taskWorkArtifactId ?? "artifact-1",
    clientDeviceId: "device-shared",
    clientSessionId: options.clientSessionId,
    authenticatedUserId: options.authenticatedUserId,
    createdAt: 1,
    updatedAt: 1,
    lastAttemptAt: null,
    attemptCount: 0,
    status: "pending",
    activityIds: [options.activityId],
    eventCount: 1,
    rawElapsedSeconds: 1,
    systemActiveSeconds: 1,
  };
}

function queuedTimerEvent(options: {
  activityId: string;
  authenticatedUserId: string;
  clientSessionId: string;
  taskWorkArtifactId?: string;
}) {
  const payload = timerPayload(options.activityId, options.taskWorkArtifactId);
  return {
    id: options.activityId,
    taskId: "task-1",
    payload,
    enqueuedAt: "2026-05-10T12:00:00.000Z",
    clientTimestamp: "2026-05-10T12:00:00.000Z",
    clientSequence: 1,
    clientDeviceId: "device-shared",
    clientSessionId: options.clientSessionId,
    authenticatedUserId: options.authenticatedUserId,
  };
}

function seedTimer(options: {
  activityId: string;
  authenticatedUserId: string;
  clientSessionId: string;
  taskWorkArtifactId?: string;
}) {
  workflowSyncStore().set(`workflow-sync-batch:${options.activityId}`, timerBatch(options));
  timerEventStore().set(`task-timer-event:${options.activityId}`, queuedTimerEvent(options));
}

function draftSessionKey(options: {
  taskId?: string;
  draftVersion?: number;
  finalVersion?: number;
  taskWorkArtifactId?: string;
  assigneeUserId?: string;
}) {
  return [
    options.taskId ?? "task-1",
    options.draftVersion ?? 1,
    options.finalVersion ?? 0,
    "draft",
    options.taskWorkArtifactId ?? "artifact-1",
    "plan",
    "task_in_progress",
    options.assigneeUserId ?? "user-current",
  ].join(":");
}

function draftSession(options: {
  taskId?: string;
  draftVersion?: number;
  finalVersion?: number;
  taskWorkArtifactId?: string;
  assigneeUserId?: string;
} = {}) {
  const taskId = options.taskId ?? "task-1";
  const draftVersion = options.draftVersion ?? 1;
  const finalVersion = options.finalVersion ?? 0;
  const taskWorkArtifactId = options.taskWorkArtifactId ?? "artifact-1";
  const assigneeUserId = options.assigneeUserId ?? "user-current";
  return {
    taskId,
    draftVersion,
    finalVersion,
    draftPresent: true,
    taskWorkArtifactId,
    taskStep: "plan",
    status: "task_in_progress",
    assigneeUserId,
    sessionKey: draftSessionKey({
      taskId,
      draftVersion,
      finalVersion,
      taskWorkArtifactId,
      assigneeUserId,
    }),
  };
}

function taskContext(options: {
  taskId?: string;
  draftVersion?: number;
  finalVersion?: number;
  serverDraft?: {
    draftVersion?: number;
    finalVersion?: number;
    formJson?: Record<string, unknown>;
    planText?: string;
    questionnaireJson?: Record<string, unknown>;
  } | null;
  taskWorkArtifactId?: string;
  assigneeUserId?: string;
  canEdit?: boolean;
  artifactStatus?: string;
} = {}) {
  const taskId = options.taskId ?? "task-1";
  const taskWorkArtifactId = options.taskWorkArtifactId ?? "artifact-1";
  const assigneeUserId = options.assigneeUserId ?? "user-current";
  return {
    current_work_artifact: {
      draft_version: options.draftVersion ?? 1,
      final_version: options.finalVersion ?? 0,
      id: taskWorkArtifactId,
      owner_user_id: assigneeUserId,
      status: options.artifactStatus ?? "active",
    },
    draft: options.serverDraft
      ? {
          base_final_version:
            options.serverDraft.finalVersion ?? options.finalVersion ?? 0,
          draft_version:
            options.serverDraft.draftVersion ?? options.draftVersion ?? 1,
          form_json: options.serverDraft.formJson ?? {},
          id: "draft-server",
          last_autosaved_at: "2026-05-10T20:00:00.000Z",
          plan_text: options.serverDraft.planText ?? "",
          questionnaire_json: options.serverDraft.questionnaireJson ?? {},
          task_id: taskId,
          task_uuid: "00000000-0000-0000-0000-000000000001",
          task_work_artifact_id: taskWorkArtifactId,
        }
      : null,
    task: {
      assignee_user_id: assigneeUserId,
      current_work_artifact_id: taskWorkArtifactId,
      id: taskId,
      status: "task_in_progress",
    },
    workflow: {
      can_edit: options.canEdit ?? true,
    },
  };
}

function seedDraft(options: {
  authenticatedUserId?: string;
  ownerAuthenticatedUserId?: string | null;
  clientSessionId?: string;
  draftVersion?: number;
  finalVersion?: number;
  taskWorkArtifactId?: string;
}) {
  const authenticatedUserId = options.authenticatedUserId ?? "user-current";
  const clientSessionId = options.clientSessionId ?? "session-current";
  const draftVersion = options.draftVersion ?? 1;
  const finalVersion = options.finalVersion ?? 0;
  const taskWorkArtifactId = options.taskWorkArtifactId ?? "artifact-1";
  const session = draftSession({
    draftVersion,
    finalVersion,
    taskWorkArtifactId,
    assigneeUserId: authenticatedUserId,
  });
  workflowSyncStore().set(`workflow-sync-batch:draft:${session.sessionKey}`, {
    schemaVersion: 1,
    batchId: `draft:${session.sessionKey}`,
    idempotencyKey: `draft:${session.sessionKey}`,
    kind: "draft",
    taskId: "task-1",
    taskWorkArtifactId,
    clientDeviceId: "device-shared",
    clientSessionId,
    authenticatedUserId,
    createdAt: 1,
    updatedAt: 1,
    lastAttemptAt: null,
    attemptCount: 0,
    status: "pending",
    draftCacheKey: "study_app:draft-session:test-draft",
    draftSessionKey: session.sessionKey,
    draftVersion,
    baseFinalVersion: finalVersion,
  });
  draftCacheStore().set("study_app:draft-session:test-draft", {
    savedAt: 1,
    value: {
      schemaVersion: 4,
      savedAt: 1,
      owner: {
        authenticatedUserId: options.ownerAuthenticatedUserId ?? authenticatedUserId,
        clientDeviceId: "device-shared",
        clientSessionId,
      },
      session,
      draft: {
        draftVersion,
        baseFinalVersion: finalVersion,
        planText: "offline plan",
        formJson: { section: "value" },
        questionnaireJson: {},
      },
    },
  });
  return session;
}

function seedOrphanDraftCache() {
  const session = draftSession();
  draftCacheStore().set("study_app:draft-session:orphan-draft", {
    savedAt: 1,
    value: {
      schemaVersion: 4,
      savedAt: 1,
      owner: {
        authenticatedUserId: "user-current",
        clientDeviceId: "device-shared",
        clientSessionId: "session-prior",
      },
      session,
      draft: {
        draftVersion: 1,
        baseFinalVersion: 0,
        planText: "orphan offline plan",
        formJson: { orphan: true },
        questionnaireJson: {},
      },
    },
  });
  return session;
}

describe("workflow timer sync ownership", () => {
  beforeEach(() => {
    idbMock.stores.clear();
    vi.mocked(acquireTaskEditLease).mockClear();
    vi.mocked(recordTaskActivity).mockClear();
    vi.mocked(getTaskContext).mockReset();
    vi.mocked(releaseTaskEditLease).mockClear();
    vi.mocked(saveTaskDraft).mockClear();
    vi.mocked(acquireTaskEditLease).mockResolvedValue(editLeaseResponse());
    vi.mocked(getTaskContext).mockResolvedValue(taskContext() as never);
    vi.mocked(releaseTaskEditLease).mockResolvedValue(editLeaseResponse());
    setNavigatorOnline(true);
    Object.defineProperty(navigator, "locks", {
      configurable: true,
      value: undefined,
    });
  });

  it("does not let a prior user's queued timer event block current user progression", async () => {
    seedTimer({
      activityId: "prior-activity",
      authenticatedUserId: "user-prior",
      clientSessionId: "session-prior",
    });

    await expect(requireWorkflowTimerSyncComplete()).resolves.toBeUndefined();

    expect(recordTaskActivity).not.toHaveBeenCalled();
    expect(timerEventStore().has("task-timer-event:prior-activity")).toBe(true);
  });

  it("still blocks progression when the current user's timer event is pending", async () => {
    seedTimer({
      activityId: "current-activity",
      authenticatedUserId: "user-current",
      clientSessionId: "session-current",
    });
    setNavigatorOnline(false);

    await expectWorkflowTimerSyncBlocked();
  });

  it("blocks progression when a current user's raw timer event has no sync metadata", async () => {
    timerEventStore().set(
      "task-timer-event:orphan-current-activity",
      queuedTimerEvent({
        activityId: "orphan-current-activity",
        authenticatedUserId: "user-current",
        clientSessionId: "session-current",
      }),
    );
    setNavigatorOnline(false);

    await expectWorkflowTimerSyncBlocked();
  });

  it("blocks progression when durable sync storage cannot be scanned", async () => {
    idbMock.entries
      .mockRejectedValueOnce(new Error("IndexedDB unavailable"))
      .mockRejectedValueOnce(new Error("IndexedDB unavailable"))
      .mockRejectedValueOnce(new Error("IndexedDB unavailable"));

    await expect(requireWorkflowTimerSyncComplete()).rejects.toThrow(
      "could not check locally stored workflow data",
    );
  });

  it("drains current user's queued timer event after same-device session changes", async () => {
    seedTimer({
      activityId: "same-user-new-session",
      authenticatedUserId: "user-current",
      clientSessionId: "session-prior",
    });

    await drainDurableWorkflowSyncQueues({
      clientIdentity: {
        clientDeviceId: "device-shared",
        clientSessionId: "session-current",
        authenticatedUserId: "user-current",
      },
      flushTimerQueue: async (options) => {
        const { flushTaskTimerEventQueue } = await import("../../../../../stores/taskTimerEventQueue");
        await flushTaskTimerEventQueue(options);
      },
      includeDraftCaches: false,
    });

    expect(recordTaskActivity).toHaveBeenCalledTimes(1);
    expect(timerEventStore().has("task-timer-event:same-user-new-session")).toBe(false);
  });

  it("replays current user's durable draft batches without mounting the task page", async () => {
    seedDraft({});

    await drainDurableWorkflowSyncQueues({
      clientIdentity: {
        clientDeviceId: "device-shared",
        clientSessionId: "session-reauthed",
        authenticatedUserId: "user-current",
      },
      includeDraftCaches: false,
    });

    const leaseIdentity = {
      client_device_id: "device-shared",
      client_session_id: "session-current",
      tab_instance_id: expect.stringMatching(/^replay-/),
      task_work_artifact_id: "artifact-1",
    };
    const leaseIdentityWithGeneration = {
      ...leaseIdentity,
      lease_generation: 1,
    };
    expect(acquireTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      leaseIdentity,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(getTaskContext).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      {
        lease_identity: leaseIdentityWithGeneration,
        draft_version: 1,
        base_final_version: 0,
        plan_text: "offline plan",
        form_json: { section: "value" },
        questionnaire_json: {},
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(releaseTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      {
        ...leaseIdentityWithGeneration,
        lease_acquired_at: "2026-05-10T20:00:00.000Z",
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(draftCacheStore().has("study_app:draft-session:test-draft")).toBe(false);
  });

  it("repairs and replays owned orphan draft caches when batch metadata is missing", async () => {
    const session = seedOrphanDraftCache();

    await drainDurableWorkflowSyncQueues({
      clientIdentity: {
        clientDeviceId: "device-shared",
        clientSessionId: "session-current",
        authenticatedUserId: "user-current",
      },
      includeDraftCaches: true,
    });

    const leaseIdentity = {
      client_device_id: "device-shared",
      client_session_id: "session-current",
      tab_instance_id: expect.stringMatching(/^replay-/),
      task_work_artifact_id: "artifact-1",
    };
    const leaseIdentityWithGeneration = {
      ...leaseIdentity,
      lease_generation: 1,
    };
    expect(acquireTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      leaseIdentity,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      {
        lease_identity: leaseIdentityWithGeneration,
        draft_version: 1,
        base_final_version: 0,
        plan_text: "orphan offline plan",
        form_json: { orphan: true },
        questionnaire_json: {},
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(releaseTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      {
        ...leaseIdentityWithGeneration,
        lease_acquired_at: "2026-05-10T20:00:00.000Z",
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(workflowSyncStore().get(`workflow-sync-batch:draft:${session.sessionKey}`)).toBe(
      undefined,
    );
    expect(draftCacheStore().has("study_app:draft-session:orphan-draft")).toBe(false);
  });

  it("blocks durable draft replay when the current user does not own the cache entry", async () => {
    const session = seedDraft({ ownerAuthenticatedUserId: "user-prior" });

    await drainDurableWorkflowSyncQueues({
      clientIdentity: {
        clientDeviceId: "device-shared",
        clientSessionId: "session-current",
        authenticatedUserId: "user-current",
      },
      includeDraftCaches: false,
    });

    expect(getTaskContext).not.toHaveBeenCalled();
    expect(saveTaskDraft).not.toHaveBeenCalled();
    expect(
      workflowSyncStore().get(`workflow-sync-batch:draft:${session.sessionKey}`),
    ).toMatchObject({ blockReason: "owner_mismatch", status: "blocked" });
    expect(draftCacheStore().has("study_app:draft-session:test-draft")).toBe(true);
  });

  it("blocks durable draft replay when version drift includes conflicting server content", async () => {
    const session = seedDraft({});
    vi.mocked(getTaskContext).mockResolvedValue(
      taskContext({
        draftVersion: 2,
        serverDraft: {
          draftVersion: 2,
          formJson: { section: "server value" },
          planText: "server plan",
        },
      }) as never,
    );

    await drainDurableWorkflowSyncQueues({
      clientIdentity: {
        clientDeviceId: "device-shared",
        clientSessionId: "session-current",
        authenticatedUserId: "user-current",
      },
      includeDraftCaches: false,
    });

    expect(saveTaskDraft).not.toHaveBeenCalled();
    expect(
      workflowSyncStore().get(`workflow-sync-batch:draft:${session.sessionKey}`),
    ).toMatchObject({ blockReason: "server_conflict", status: "blocked" });
    expect(draftCacheStore().has("study_app:draft-session:test-draft")).toBe(true);
  });
});
