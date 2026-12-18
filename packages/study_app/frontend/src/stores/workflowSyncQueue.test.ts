import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ClientIdentity } from "./clientIdentity";
import type { DraftSessionCacheEnvelope } from "../pages/workflows/components/shared/draftSession";

const idbStores = vi.hoisted(() => new WeakMap<object, Map<IDBValidKey, unknown>>());
const draftCacheMock = vi.hoisted(() => ({
  clearDraftCache: vi.fn(async (key: string) => {
    draftCacheMock.loadedDraftCaches.delete(key);
  }),
  listDraftCacheEntries: vi.fn(async () => draftCacheMock.entries),
  loadDraftCache: vi.fn(async (key: string) => draftCacheMock.loadedDraftCaches.get(key)),
  saveDraftCache: vi.fn(async (key: string, value: unknown) => {
    draftCacheMock.loadedDraftCaches.set(key, value);
  }),
  entries: [] as Array<[string, unknown]>,
  loadedDraftCaches: new Map<string, unknown>(),
}));
const workflowApiMock = vi.hoisted(() => ({
  acquireTaskEditLease: vi.fn(),
  getTaskContext: vi.fn(async () => ({
    task: {
      assignee_user_id: "user-1",
      id: "task-1",
    },
    workflow: {
      can_edit: true,
    },
    current_work_artifact: {
      draft_version: 3,
      final_version: 2,
      id: "artifact-1",
      owner_user_id: "user-1",
      status: "active",
    },
  })),
  releaseTaskEditLease: vi.fn(async () => undefined),
  saveTaskDraft: vi.fn(async () => undefined),
}));

vi.mock("idb-keyval", () => ({
  createStore: vi.fn(() => {
    const store = {};
    idbStores.set(store, new Map());
    return store;
  }),
  del: vi.fn(async (key: IDBValidKey, store: object) => {
    idbStores.get(store)?.delete(key);
  }),
  entries: vi.fn(async (store: object) => Array.from(idbStores.get(store)?.entries() ?? [])),
  get: vi.fn(async (key: IDBValidKey, store: object) => idbStores.get(store)?.get(key)),
  set: vi.fn(async (key: IDBValidKey, value: unknown, store: object) => {
    idbStores.get(store)?.set(key, value);
  }),
}));

vi.mock("../api/workflows", () => workflowApiMock);

vi.mock("./draftCache", () => ({
  clearDraftCache: draftCacheMock.clearDraftCache,
  listDraftCacheEntries: draftCacheMock.listDraftCacheEntries,
  loadDraftCache: draftCacheMock.loadDraftCache,
  saveDraftCache: draftCacheMock.saveDraftCache,
}));

import { ApiError } from "../api/client";
import {
  classifyWorkflowSyncFailureCause,
  classifyWorkflowSyncBatchResolution,
  createDraftSyncBatchMetadata,
  createTimerSyncBatchMetadata,
  discardBlockedDraftSyncBatch,
  drainDurableWorkflowSyncQueues,
  loadWorkflowSyncBatchMetadata,
  markWorkflowSyncBatchStatus,
  scanPendingWorkflowSyncWork,
  saveWorkflowSyncBatchMetadata,
} from "./workflowSyncQueue";

const clientIdentity: ClientIdentity = {
  authenticatedUserId: "user-1",
  clientDeviceId: "device-1",
  clientSessionId: "session-1",
};

function createDraftCacheEnvelope(): DraftSessionCacheEnvelope {
  return {
    schemaVersion: 4,
    savedAt: 1,
    owner: {
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      clientDeviceId: clientIdentity.clientDeviceId,
      clientSessionId: clientIdentity.clientSessionId,
    },
    session: {
      assigneeUserId: "user-1",
      draftPresent: true,
      draftVersion: 3,
      finalVersion: 2,
      sessionKey: "session-key-1",
      status: "active",
      taskId: "task-1",
      taskStep: "initial_plan",
      taskWorkArtifactId: "artifact-1",
    },
    draft: {
      baseFinalVersion: 2,
      draftVersion: 3,
      formJson: { plan: "form" },
      planText: "Draft replay plan",
      questionnaireJson: { ready: true },
    },
  };
}

function expectServerSideResolutionCopy(message: string) {
  const normalized = message.toLowerCase();
  [
    ["checking your session", "and connection"].join(" "),
    ["stable", "internet"].join(" "),
    ["check your", "connection"].join(" "),
    ["your connection", "is stable"].join(" "),
    "your session",
  ].forEach((forbiddenPhrase) => {
    expect(normalized).not.toContain(forbiddenPhrase);
  });
}

describe("workflowSyncQueue", () => {
  beforeEach(() => {
    draftCacheMock.entries = [];
    draftCacheMock.loadedDraftCaches.clear();
    draftCacheMock.clearDraftCache.mockClear();
    draftCacheMock.listDraftCacheEntries.mockClear();
    draftCacheMock.loadDraftCache.mockClear();
    draftCacheMock.saveDraftCache.mockClear();
    workflowApiMock.acquireTaskEditLease.mockClear();
    workflowApiMock.acquireTaskEditLease.mockResolvedValue({
      lease: {
        acquired_at: "2026-05-11T00:00:00Z",
        lease_generation: 1,
      },
      task_work_artifact_id: "artifact-1",
    });
    workflowApiMock.getTaskContext.mockClear();
    workflowApiMock.releaseTaskEditLease.mockClear();
    workflowApiMock.releaseTaskEditLease.mockResolvedValue(undefined);
    workflowApiMock.saveTaskDraft.mockClear();
    workflowApiMock.saveTaskDraft.mockResolvedValue(undefined);
  });

  it("requires a scope for foreground durable drains", async () => {
    const invalidForegroundDrain = {
      clientIdentity,
      mode: "foreground" as const,
    };

    await expect(
      // @ts-expect-error Foreground drains require a workflow sync scope.
      drainDurableWorkflowSyncQueues(invalidForegroundDrain),
    ).rejects.toThrow("Foreground workflow sync drains require a workflow sync scope.");
  });

  it("allows background durable drains to scan global workflow sync work", async () => {
    const backgroundClientIdentity: ClientIdentity = {
      authenticatedUserId: "background-global-user",
      clientDeviceId: `background-global-device-${crypto.randomUUID()}`,
      clientSessionId: "background-global-session",
    };
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-background-global-1"],
        batchId: `timer:background-global-1:${crypto.randomUUID()}`,
        clientIdentity: backgroundClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        status: "pending",
        systemActiveSeconds: 10,
        taskId: "task-background-global-1",
        taskWorkArtifactId: "artifact-background-global-1",
      }),
    );
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-background-global-2"],
        batchId: `timer:background-global-2:${crypto.randomUUID()}`,
        clientIdentity: backgroundClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 20,
        status: "pending",
        systemActiveSeconds: 20,
        taskId: "task-background-global-2",
        taskWorkArtifactId: "artifact-background-global-2",
      }),
    );

    const scan = await drainDurableWorkflowSyncQueues({
      clientIdentity: backgroundClientIdentity,
      includeDraftCaches: false,
      mode: "background",
    });

    expect(scan.batches).toHaveLength(2);
    expect(scan.batches.map((batch) => batch.taskId).sort()).toEqual([
      "task-background-global-1",
      "task-background-global-2",
    ]);
  });

  it("clears stale lastError when a failed batch becomes blocked without a new error", async () => {
    const batchId = `timer:test-clear-blocked-last-error:${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-1"],
        batchId,
        clientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        status: "pending",
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await markWorkflowSyncBatchStatus(batchId, "failed", {
      lastError: "previous network failure",
    });
    await markWorkflowSyncBatchStatus(batchId, "blocked", {
      blockReason: "owner_mismatch",
    });

    expect(await loadWorkflowSyncBatchMetadata(batchId)).toMatchObject({
      blockReason: "owner_mismatch",
      lastError: null,
      status: "blocked",
    });
  });

  it("preserves explicit lastError diagnostics for blocked batches", async () => {
    const batchId = `timer:test-blocked-explicit-last-error:${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-1"],
        batchId,
        clientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        status: "pending",
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    await markWorkflowSyncBatchStatus(batchId, "blocked", {
      blockReason: "server_conflict",
      lastError: "Draft changed on the server.",
    });

    expect(await loadWorkflowSyncBatchMetadata(batchId)).toMatchObject({
      blockReason: "server_conflict",
      lastError: "Draft changed on the server.",
      status: "blocked",
    });
  });

  it("classifies obsolete timer artifact batches as confirmed local discard", () => {
    const missingArtifactResolution = classifyWorkflowSyncBatchResolution({
      blockReason: "obsolete_task_work_artifact",
      kind: "timer",
      lastError: "Timer event is missing a task work artifact.",
      status: "blocked",
    });
    const mismatchResolution = classifyWorkflowSyncBatchResolution({
      blockReason: "artifact_mismatch",
      kind: "timer",
      lastError:
        "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
      status: "blocked",
    });

    expect(missingArtifactResolution).toMatchObject({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      requiresConfirmation: true,
    });
    expect(missingArtifactResolution.message).toContain("local timer activity");
    expect(missingArtifactResolution.message).not.toContain("local draft");
    expect(mismatchResolution).toMatchObject({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      requiresConfirmation: true,
    });
    expect(mismatchResolution.message).toContain("obsolete workflow artifact");
    expect(mismatchResolution.message).toContain("Server response:");
  });

  it("classifies missing-task timer batches as auto-discardable local timer work", () => {
    const resolution = classifyWorkflowSyncBatchResolution({
      blockReason: "missing_task",
      kind: "timer",
      lastError: "Task not found.",
      status: "blocked",
    });

    expect(resolution).toMatchObject({
      canDiscardLocalWork: true,
      kind: "local_discard_confirmation",
      requiresConfirmation: false,
    });
    expect(resolution.message).toContain("timer-only browser record");
    expect(
      classifyWorkflowSyncFailureCause({
        blockReason: "missing_task",
        kind: "timer",
        lastError: "Task not found.",
        status: "blocked",
      }),
    ).toBe("obsolete_local_copy");
  });

  it("uses the first matching sync resolution policy", () => {
    const resolution = classifyWorkflowSyncBatchResolution({
      blockReason: "http_401",
      kind: "timer",
      lastError: "Timer request was unauthorized.",
      status: "blocked",
    });

    expect(resolution).toMatchObject({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      requiresConfirmation: false,
    });
  });

  it("classifies ApiError status 0 durable replay failures as retryable server unreachable work", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `api-zero-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-api-zero", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-api-zero", envelope);
    workflowApiMock.getTaskContext.mockRejectedValueOnce(
      new ApiError(0, "Failed to fetch. Ensure the API server is running and reachable."),
    );
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-api-zero",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    const batch = await loadWorkflowSyncBatchMetadata(batchId);
    expect(batch).toMatchObject({
      failureCause: "server_unreachable",
      lastError: "Failed to fetch. Ensure the API server is running and reachable.",
      resolutionKind: "retry_after_reauth",
      status: "failed",
    });
    const resolution = classifyWorkflowSyncBatchResolution(batch!);
    expect(resolution).toMatchObject({
      canDiscardLocalWork: false,
      message:
        "Study App could not reach the API before this local work was accepted or rejected. Retry sync. If it fails again, contact support. Server response: Failed to fetch. Ensure the API server is running and reachable.",
    });
    expectServerSideResolutionCopy(resolution.message);
  });

  it("classifies failed fetch diagnostics as retryable server unreachable work", () => {
    const batch = {
      blockReason: null,
      kind: "timer" as const,
      lastError: "TypeError: Failed to fetch",
      status: "failed" as const,
    };

    expect(classifyWorkflowSyncFailureCause(batch)).toBe("server_unreachable");
    const resolution = classifyWorkflowSyncBatchResolution(batch);
    expect(resolution).toMatchObject({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      message:
        "Study App could not reach the API before this local work was accepted or rejected. Retry sync. If it fails again, contact support. Server response: TypeError: Failed to fetch",
    });
    expectServerSideResolutionCopy(resolution.message);
  });

  it("classifies dependency unavailable diagnostics without connection-fix guidance", () => {
    const batch = {
      blockReason: "http_503",
      kind: "draft" as const,
      lastError: "503 Service unavailable",
      status: "failed" as const,
    };

    expect(classifyWorkflowSyncFailureCause(batch)).toBe("dependency_unavailable");
    const resolution = classifyWorkflowSyncBatchResolution(batch);
    expect(resolution).toMatchObject({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      message:
        "The server could not complete this sync because a backend dependency was unavailable. Retry sync. If it fails again, contact support. Server response: 503 Service unavailable",
    });
    expectServerSideResolutionCopy(resolution.message);
  });

  it("classifies sync timeouts as retryable unstable work without discard", () => {
    const batch = {
      blockReason: "sync_timeout",
      kind: "draft" as const,
      lastError: "This local sync attempt did not complete within 15 seconds.",
      status: "blocked" as const,
    };

    expect(classifyWorkflowSyncFailureCause(batch)).toBe("unstable");
    const resolution = classifyWorkflowSyncBatchResolution(batch);
    expect(resolution).toMatchObject({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      message:
        "This local draft sync did not complete within 15 seconds. Retry sync. If it fails again, contact support. Server response: This local sync attempt did not complete within 15 seconds.",
      requiresConfirmation: false,
    });
    expectServerSideResolutionCopy(resolution.message);
  });

  it("releases the temporary edit lease after successful durable draft replay", async () => {
    const envelope = createDraftCacheEnvelope();
    draftCacheMock.entries = [["draft-key-1", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-1", envelope);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-1",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    const leaseIdentity = {
      client_device_id: "device-1",
      client_session_id: "session-1",
      tab_instance_id: expect.stringMatching(/^replay-/),
      task_work_artifact_id: "artifact-1",
    };
    expect(workflowApiMock.acquireTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      leaseIdentity,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        lease_identity: expect.objectContaining(leaseIdentity),
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(workflowApiMock.releaseTaskEditLease).toHaveBeenCalledWith(
      "task-1",
      {
        ...leaseIdentity,
        lease_acquired_at: "2026-05-11T00:00:00Z",
        lease_generation: 1,
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(await loadWorkflowSyncBatchMetadata("draft:session-key-1")).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-1");
  });

  it("replays durable drafts through the active editor lease when one matches", async () => {
    const envelope = createDraftCacheEnvelope();
    draftCacheMock.entries = [["draft-key-active-lease", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-active-lease", envelope);
    const activeLeaseIdentity = {
      client_device_id: "device-1",
      client_session_id: "session-1",
      lease_generation: 1,
      tab_instance_id: "foreground-tab-1",
      task_work_artifact_id: "artifact-1",
    };
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-active-lease",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ activeLeaseIdentity, clientIdentity });

    expect(workflowApiMock.acquireTaskEditLease).not.toHaveBeenCalled();
    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({ lease_identity: activeLeaseIdentity }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(workflowApiMock.releaseTaskEditLease).not.toHaveBeenCalled();
    expect(await loadWorkflowSyncBatchMetadata("draft:session-key-1")).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-active-lease");
  });

  it("drains durable draft work only for the requested task artifact scope", async () => {
    const matchingEnvelope = createDraftCacheEnvelope();
    matchingEnvelope.session.sessionKey = "scoped-drain-matching";
    const unrelatedEnvelope = createDraftCacheEnvelope();
    unrelatedEnvelope.session.sessionKey = "scoped-drain-unrelated";
    unrelatedEnvelope.session.taskId = "task-2";
    unrelatedEnvelope.session.taskWorkArtifactId = "artifact-2";
    draftCacheMock.entries = [
      ["draft-key-scoped-drain-matching", matchingEnvelope],
      ["draft-key-scoped-drain-unrelated", unrelatedEnvelope],
    ];
    draftCacheMock.loadedDraftCaches.set("draft-key-scoped-drain-matching", matchingEnvelope);
    draftCacheMock.loadedDraftCaches.set("draft-key-scoped-drain-unrelated", unrelatedEnvelope);

    await drainDurableWorkflowSyncQueues({
      clientIdentity,
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      },
    });

    expect(workflowApiMock.getTaskContext).toHaveBeenCalledWith("task-1", {
      signal: expect.any(AbortSignal),
    });
    expect(workflowApiMock.getTaskContext).not.toHaveBeenCalledWith(
      "task-2",
      expect.anything(),
    );
    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledTimes(1);
    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({ plan_text: matchingEnvelope.draft.planText }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith(
      "draft-key-scoped-drain-matching",
    );
    expect(draftCacheMock.clearDraftCache).not.toHaveBeenCalledWith(
      "draft-key-scoped-drain-unrelated",
    );
    expect(await loadWorkflowSyncBatchMetadata("draft:scoped-drain-unrelated")).toBeNull();
  });

  it("leaves accepted durable draft replay cleanup pending when cache cleanup fails", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "cleanup-fails-user",
      clientDeviceId: "cleanup-fails-device",
      clientSessionId: "cleanup-fails-session",
    };
    const envelope = createDraftCacheEnvelope();
    envelope.owner = {
      authenticatedUserId: isolatedClientIdentity.authenticatedUserId ?? null,
      clientDeviceId: isolatedClientIdentity.clientDeviceId,
      clientSessionId: isolatedClientIdentity.clientSessionId,
    };
    envelope.session.assigneeUserId = "cleanup-fails-user";
    envelope.session.sessionKey = `cleanup-fails-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-cleanup-fails", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-cleanup-fails", envelope);
    draftCacheMock.clearDraftCache.mockRejectedValueOnce(new Error("IndexedDB delete failed"));
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "cleanup-fails-user",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: 3,
        final_version: 2,
        id: "artifact-1",
        owner_user_id: "cleanup-fails-user",
        status: "active",
      },
    });
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: isolatedClientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-cleanup-fails",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity: isolatedClientIdentity });

    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledTimes(1);
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toMatchObject({
      status: "cleanup_pending",
    });
    expect(draftCacheMock.loadedDraftCaches.has("draft-key-cleanup-fails")).toBe(true);
  });

  it("retries cleanup pending durable draft batches without replaying to the server", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "cleanup-retry-user",
      clientDeviceId: "cleanup-retry-device",
      clientSessionId: "cleanup-retry-session",
    };
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `cleanup-retry-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-cleanup-retry", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-cleanup-retry", envelope);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: isolatedClientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-cleanup-retry",
        identity: envelope.session,
      }),
    );
    await markWorkflowSyncBatchStatus(batchId, "cleanup_pending");
    workflowApiMock.saveTaskDraft.mockClear();

    await drainDurableWorkflowSyncQueues({ clientIdentity: isolatedClientIdentity });

    expect(workflowApiMock.saveTaskDraft).not.toHaveBeenCalled();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-cleanup-retry");
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
  });

  it("shows cleanup pending batches in pending work scans", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "cleanup-scan-user",
      clientDeviceId: "cleanup-scan-device",
      clientSessionId: "cleanup-scan-session",
    };
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `cleanup-scan-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: isolatedClientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-cleanup-scan",
        identity: envelope.session,
      }),
    );
    await markWorkflowSyncBatchStatus(batchId, "cleanup_pending");

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(scan).toMatchObject({
      pendingBatchCount: 1,
      pendingDraftBatchCount: 1,
      status: "pending",
    });
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        status: "cleanup_pending",
      }),
    ]);
  });

  it("cleans orphaned draft metadata during pending work scans", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "orphan-draft-user",
      clientDeviceId: "orphan-draft-device",
      clientSessionId: "orphan-draft-session",
    };
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `orphan-draft-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: isolatedClientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-orphan-scan",
        identity: envelope.session,
      }),
    );

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
    });

    expect(scan).toMatchObject({
      pendingBatchCount: 0,
      pendingDraftBatchCount: 0,
      status: "idle",
    });
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
  });

  it("filters persisted workflow sync batches to the requested task artifact scope", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "scope-batch-user",
      clientDeviceId: "scope-batch-device",
      clientSessionId: "scope-batch-session",
    };
    const matchingDraftEnvelope = createDraftCacheEnvelope();
    matchingDraftEnvelope.session.sessionKey = `scope-matching-draft-${crypto.randomUUID()}`;
    const matchingDraftBatchId = `draft:${matchingDraftEnvelope.session.sessionKey}`;
    const matchingTimerBatchId = `timer:scope-matching-${crypto.randomUUID()}`;
    const unrelatedTaskTimerBatchId = `timer:scope-unrelated-task-${crypto.randomUUID()}`;
    const unrelatedArtifactTimerBatchId = `timer:scope-unrelated-artifact-${crypto.randomUUID()}`;

    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: isolatedClientIdentity,
        draft: matchingDraftEnvelope.draft,
        draftCacheKey: "draft-key-scope-matching-batch",
        identity: matchingDraftEnvelope.session,
      }),
    );
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-matching"],
        batchId: matchingTimerBatchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 8,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-unrelated-task"],
        batchId: unrelatedTaskTimerBatchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 8,
        taskId: "task-2",
        taskWorkArtifactId: "artifact-1",
      }),
    );
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-unrelated-artifact"],
        batchId: unrelatedArtifactTimerBatchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 8,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-2",
      }),
    );
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: isolatedClientIdentity.authenticatedUserId ?? "",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: 3,
        final_version: 2,
        id: "artifact-1",
        owner_user_id: isolatedClientIdentity.authenticatedUserId ?? "",
        status: "active",
      },
    });

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      },
    });

    expect(scan).toMatchObject({
      pendingBatchCount: 2,
      pendingDraftBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "pending",
    });
    expect(scan.batches).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ batchId: matchingDraftBatchId }),
        expect.objectContaining({ batchId: matchingTimerBatchId }),
      ]),
    );
    expect(scan.batches).not.toEqual(
      expect.arrayContaining([
        expect.objectContaining({ batchId: unrelatedTaskTimerBatchId }),
        expect.objectContaining({ batchId: unrelatedArtifactTimerBatchId }),
      ]),
    );
    expect(workflowApiMock.getTaskContext).toHaveBeenCalledTimes(1);
    expect(workflowApiMock.getTaskContext).toHaveBeenCalledWith("task-1");
  });

  it("filters draft cache entries to the requested task artifact scope", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "scope-cache-user",
      clientDeviceId: "scope-cache-device",
      clientSessionId: "scope-cache-session",
    };
    const matchingEnvelope = createDraftCacheEnvelope();
    matchingEnvelope.owner = {
      authenticatedUserId: isolatedClientIdentity.authenticatedUserId ?? null,
      clientDeviceId: isolatedClientIdentity.clientDeviceId,
      clientSessionId: isolatedClientIdentity.clientSessionId,
    };
    matchingEnvelope.session.sessionKey = `scope-cache-matching-${crypto.randomUUID()}`;
    const unrelatedTaskEnvelope = createDraftCacheEnvelope();
    unrelatedTaskEnvelope.owner = matchingEnvelope.owner;
    unrelatedTaskEnvelope.session.taskId = "task-2";
    unrelatedTaskEnvelope.session.sessionKey = `scope-cache-unrelated-task-${crypto.randomUUID()}`;
    const unrelatedArtifactEnvelope = createDraftCacheEnvelope();
    unrelatedArtifactEnvelope.owner = matchingEnvelope.owner;
    unrelatedArtifactEnvelope.session.taskWorkArtifactId = "artifact-2";
    unrelatedArtifactEnvelope.session.sessionKey =
      `scope-cache-unrelated-artifact-${crypto.randomUUID()}`;
    draftCacheMock.entries = [
      ["draft-key-scope-cache-matching", matchingEnvelope],
      ["draft-key-scope-cache-unrelated-task", unrelatedTaskEnvelope],
      ["draft-key-scope-cache-unrelated-artifact", unrelatedArtifactEnvelope],
    ];

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      scope: {
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      },
    });

    expect(scan).toMatchObject({
      draftCacheEntryCount: 1,
      pendingBatchCount: 1,
      pendingDraftBatchCount: 1,
      status: "pending",
    });
    expect(scan.draftCacheKeys).toEqual(["draft-key-scope-cache-matching"]);
  });

  it("converts stale syncing timer batches into retryable blocked work", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "stale-sync-user",
      clientDeviceId: "stale-sync-device",
      clientSessionId: "stale-sync-session",
    };
    const batchId = `timer:stale-sync-${crypto.randomUUID()}`;
    const freshBatch = createTimerSyncBatchMetadata({
      activityIds: ["activity-1"],
      batchId,
      clientIdentity: isolatedClientIdentity,
      eventCount: 1,
      rawElapsedSeconds: 10,
      status: "syncing",
      systemActiveSeconds: 10,
      taskId: "task-1",
      taskWorkArtifactId: "artifact-1",
    });
    await saveWorkflowSyncBatchMetadata({
      ...freshBatch,
      lastAttemptAt: Date.now() - 16_000,
      updatedAt: Date.now() - 16_000,
    });

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(scan.status).toBe("blocked");
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        blockReason: "sync_timeout",
        resolutionKind: "retry_after_reauth",
        status: "blocked",
      }),
    ]);
    expect(
      classifyWorkflowSyncBatchResolution((await loadWorkflowSyncBatchMetadata(batchId))!)
        .canDiscardLocalWork,
    ).toBe(false);
  });

  it("classifies pending timer batches without a work artifact during scan", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "missing-timer-artifact-user",
      clientDeviceId: "missing-timer-artifact-device",
      clientSessionId: "missing-timer-artifact-session",
    };
    const batchId = `timer:missing-artifact-${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-1"],
        batchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: null,
      }),
    );

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(workflowApiMock.getTaskContext).not.toHaveBeenCalled();
    expect(scan.status).toBe("blocked");
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        blockReason: "missing_task_work_artifact",
        resolutionKind: "local_discard_confirmation",
        status: "blocked",
      }),
    ]);
  });

  it("classifies pending timer batches for inactive server artifacts during scan", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "stale-timer-artifact-user",
      clientDeviceId: "stale-timer-artifact-device",
      clientSessionId: "stale-timer-artifact-session",
    };
    const batchId = `timer:artifact-mismatch-${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-1"],
        batchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "stale-timer-artifact-user",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: 3,
        final_version: 2,
        id: "artifact-2",
        owner_user_id: "stale-timer-artifact-user",
        status: "active",
      },
    });

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(scan.status).toBe("blocked");
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        blockReason: "artifact_mismatch",
        resolutionKind: "local_discard_confirmation",
        status: "blocked",
      }),
    ]);
    expect(workflowApiMock.getTaskContext).toHaveBeenCalledWith("task-1");
  });

  it("uses one task context fetch when normalizing multiple timer batches for the same task", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "timer-normalize-cache-user",
      clientDeviceId: "timer-normalize-cache-device",
      clientSessionId: "timer-normalize-cache-session",
    };
    const currentBatchId = `timer:artifact-current-${crypto.randomUUID()}`;
    const staleBatchId = `timer:artifact-stale-${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-current"],
        batchId: currentBatchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-stale"],
        batchId: staleBatchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-stale",
      }),
    );

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(workflowApiMock.getTaskContext).toHaveBeenCalledTimes(1);
    expect(scan.batches).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          batchId: currentBatchId,
          status: "pending",
        }),
        expect.objectContaining({
          batchId: staleBatchId,
          blockReason: "artifact_mismatch",
          status: "blocked",
        }),
      ]),
    );
  });

  it("converts stale cleanup-pending draft batches into discardable blocked work", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "stale-cleanup-user",
      clientDeviceId: "stale-cleanup-device",
      clientSessionId: "stale-cleanup-session",
    };
    const envelope = createDraftCacheEnvelope();
    envelope.owner = {
      authenticatedUserId: isolatedClientIdentity.authenticatedUserId ?? null,
      clientDeviceId: isolatedClientIdentity.clientDeviceId,
      clientSessionId: isolatedClientIdentity.clientSessionId,
    };
    envelope.session.assigneeUserId = "stale-cleanup-user";
    envelope.session.sessionKey = `stale-cleanup-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    const freshBatch = createDraftSyncBatchMetadata({
      clientIdentity: isolatedClientIdentity,
      draft: envelope.draft,
      draftCacheKey: "draft-key-stale-cleanup",
      identity: envelope.session,
      status: "syncing",
    });
    await saveWorkflowSyncBatchMetadata({
      ...freshBatch,
      lastAttemptAt: Date.now() - 16_000,
      status: "cleanup_pending",
      updatedAt: Date.now() - 16_000,
    });

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(scan.status).toBe("blocked");
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        blockReason: "cleanup_timeout",
        resolutionKind: "local_discard_confirmation",
        status: "blocked",
      }),
    ]);
  });

  it("keeps recent syncing batches pending before the stale threshold", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "recent-sync-user",
      clientDeviceId: "recent-sync-device",
      clientSessionId: "recent-sync-session",
    };
    const batchId = `timer:recent-sync-${crypto.randomUUID()}`;
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: ["activity-1"],
        batchId,
        clientIdentity: isolatedClientIdentity,
        eventCount: 1,
        rawElapsedSeconds: 10,
        status: "syncing",
        systemActiveSeconds: 10,
        taskId: "task-1",
        taskWorkArtifactId: "artifact-1",
      }),
    );

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
    });

    expect(scan.status).toBe("pending");
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId,
        status: "syncing",
      }),
    ]);
  });

  it("marks replay save lease conflicts distinctly and still releases the lease", async () => {
    const envelope = createDraftCacheEnvelope();
    draftCacheMock.entries = [["draft-key-conflict", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-conflict", envelope);
    workflowApiMock.saveTaskDraft.mockRejectedValueOnce(
      new ApiError(409, "Task edit lease has expired."),
    );
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-conflict",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(workflowApiMock.releaseTaskEditLease).toHaveBeenCalledTimes(1);
    expect(await loadWorkflowSyncBatchMetadata("draft:session-key-1")).toMatchObject({
      blockReason: "lease_conflict",
      lastError: "Task edit lease has expired.",
      resolutionKind: "lease_takeover_required",
      status: "blocked",
    });
    expect(
      classifyWorkflowSyncBatchResolution(
        (await loadWorkflowSyncBatchMetadata("draft:session-key-1"))!,
      ).kind,
    ).toBe("lease_takeover_required");
    expect(draftCacheMock.clearDraftCache).not.toHaveBeenCalled();
  });

  it("rebases and replays durable draft same-content metadata drift", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `same-content-drift-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-same-content-drift", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-same-content-drift", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: envelope.draft.draftVersion + 1,
        final_version: envelope.draft.baseFinalVersion + 1,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
      },
      draft: {
        base_final_version: envelope.draft.baseFinalVersion + 1,
        draft_version: envelope.draft.draftVersion + 1,
        form_json: envelope.draft.formJson,
        id: "draft-1",
        last_autosaved_at: "2030-01-01T00:00:00Z",
        plan_text: envelope.draft.planText,
        questionnaire_json: envelope.draft.questionnaireJson,
        task_id: "task-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
      },
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-same-content-drift",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(draftCacheMock.saveDraftCache).toHaveBeenCalledWith(
      "draft-key-same-content-drift",
      expect.objectContaining({
        draft: expect.objectContaining({
          baseFinalVersion: envelope.draft.baseFinalVersion + 1,
          draftVersion: envelope.draft.draftVersion + 1,
          planText: envelope.draft.planText,
        }),
        session: expect.objectContaining({
          finalVersion: envelope.draft.baseFinalVersion + 1,
          draftVersion: envelope.draft.draftVersion + 1,
        }),
      }),
    );
    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: envelope.draft.draftVersion + 1,
        base_final_version: envelope.draft.baseFinalVersion + 1,
        plan_text: envelope.draft.planText,
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-same-content-drift");
  });

  it("rebases and replays durable draft no-content metadata drift", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `no-content-drift-${crypto.randomUUID()}`;
    envelope.draft = {
      baseFinalVersion: 2,
      draftVersion: 3,
      formJson: {},
      planText: "",
      questionnaireJson: {},
    };
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-no-content-drift", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-no-content-drift", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: 5,
        final_version: 4,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
      },
      draft: {
        base_final_version: 4,
        draft_version: 5,
        form_json: { sections: [] },
        id: "draft-empty",
        last_autosaved_at: "2030-01-01T00:00:00Z",
        plan_text: "",
        questionnaire_json: {},
        task_id: "task-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
      },
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-no-content-drift",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 5,
        base_final_version: 4,
        plan_text: "",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-no-content-drift");
  });

  it("rebases and replays durable authored local drafts over a missing server draft", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `missing-server-draft-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-missing-server-draft", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-missing-server-draft", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: envelope.draft.draftVersion + 1,
        final_version: envelope.draft.baseFinalVersion,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
        task_step: "initial_plan",
      },
      draft: null,
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-missing-server-draft",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(workflowApiMock.saveTaskDraft).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: envelope.draft.draftVersion + 1,
        base_final_version: envelope.draft.baseFinalVersion,
        plan_text: envelope.draft.planText,
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith(
      "draft-key-missing-server-draft",
    );
  });

  it("keeps durable draft replay blocked when drift has true content differences", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `content-conflict-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-content-conflict", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-content-conflict", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: envelope.draft.draftVersion + 1,
        final_version: envelope.draft.baseFinalVersion,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
      },
      draft: {
        base_final_version: envelope.draft.baseFinalVersion,
        draft_version: envelope.draft.draftVersion + 1,
        form_json: { plan: "server" },
        id: "draft-conflicting",
        last_autosaved_at: "2030-01-01T00:00:00Z",
        plan_text: "Server edited plan",
        questionnaire_json: { ready: false },
        task_id: "task-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
      },
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-content-conflict",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(workflowApiMock.saveTaskDraft).not.toHaveBeenCalled();
    expect(draftCacheMock.saveDraftCache).not.toHaveBeenCalled();
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toMatchObject({
      blockReason: "server_conflict",
      resolutionKind: "refresh_server_wins",
      status: "blocked",
    });
    expect(draftCacheMock.clearDraftCache).not.toHaveBeenCalled();
  });

  it("classifies durable draft replay final-version mismatches as server conflicts", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `final-conflict-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-final-conflict", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-final-conflict", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: envelope.draft.draftVersion,
        final_version: envelope.draft.baseFinalVersion + 1,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
      },
      draft: {
        base_final_version: envelope.draft.baseFinalVersion + 1,
        draft_version: envelope.draft.draftVersion,
        form_json: { plan: "server final" },
        id: "draft-final-conflict",
        last_autosaved_at: "2030-01-01T00:00:00Z",
        plan_text: "Server final-version draft",
        questionnaire_json: { ready: false },
        task_id: "task-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
      },
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-final-conflict",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    const batch = await loadWorkflowSyncBatchMetadata(batchId);
    expect(batch).toMatchObject({
      blockReason: "server_conflict",
      resolutionKind: "refresh_server_wins",
      status: "blocked",
    });
    expect(classifyWorkflowSyncBatchResolution(batch!).kind).toBe("refresh_server_wins");
    expect(classifyWorkflowSyncBatchResolution(batch!).canDiscardLocalWork).toBe(true);
    expect(classifyWorkflowSyncBatchResolution(batch!).message).toContain(
      "This browser has older locally saved draft data than the server.",
    );
    await expect(discardBlockedDraftSyncBatch(batchId)).rejects.toThrow(
      "requires explicit confirmation",
    );
    await discardBlockedDraftSyncBatch(batchId, { confirmed: true });
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-final-conflict");
    expect(workflowApiMock.acquireTaskEditLease).not.toHaveBeenCalled();
  });

  it("classifies durable draft replay draft-version mismatches as server conflicts", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `draft-conflict-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.entries = [["draft-key-draft-conflict", envelope]];
    draftCacheMock.loadedDraftCaches.set("draft-key-draft-conflict", envelope);
    workflowApiMock.getTaskContext.mockResolvedValueOnce({
      task: {
        assignee_user_id: "user-1",
        id: "task-1",
      },
      workflow: {
        can_edit: true,
      },
      current_work_artifact: {
        draft_version: envelope.draft.draftVersion + 1,
        final_version: envelope.draft.baseFinalVersion,
        id: "artifact-1",
        owner_user_id: "user-1",
        status: "active",
      },
      draft: {
        base_final_version: envelope.draft.baseFinalVersion,
        draft_version: envelope.draft.draftVersion + 1,
        form_json: { plan: "server draft" },
        id: "draft-version-conflict",
        last_autosaved_at: "2030-01-01T00:00:00Z",
        plan_text: "Server draft-version draft",
        questionnaire_json: { ready: false },
        task_id: "task-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
      },
    } as never);
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-draft-conflict",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    const batch = await loadWorkflowSyncBatchMetadata(batchId);
    expect(batch).toMatchObject({
      blockReason: "server_conflict",
      resolutionKind: "refresh_server_wins",
      status: "blocked",
    });
    expect(classifyWorkflowSyncBatchResolution(batch!).kind).toBe("refresh_server_wins");
    expect(classifyWorkflowSyncBatchResolution(batch!).canDiscardLocalWork).toBe(true);
    expect(classifyWorkflowSyncBatchResolution(batch!).message).toContain(
      "This browser has older locally saved draft data than the server.",
    );
    await discardBlockedDraftSyncBatch(batchId, { confirmed: true });
    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).toHaveBeenCalledWith("draft-key-draft-conflict");
    expect(workflowApiMock.acquireTaskEditLease).not.toHaveBeenCalled();
  });

  it("cleans missing draft cache metadata because no local payload remains recoverable", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `missing-cache-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-missing",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(await loadWorkflowSyncBatchMetadata(batchId)).toBeNull();
    expect(draftCacheMock.clearDraftCache).not.toHaveBeenCalledWith("draft-key-missing");
  });

  it("classifies malformed draft cache entries as support required and preserves them", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `malformed-cache-${crypto.randomUUID()}`;
    const batchId = `draft:${envelope.session.sessionKey}`;
    const malformedCache = { malformed: true };
    draftCacheMock.loadedDraftCaches.set("draft-key-malformed", malformedCache);
    draftCacheMock.entries = [["draft-key-malformed", malformedCache]];
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-malformed",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    const batch = await loadWorkflowSyncBatchMetadata(batchId);
    expect(batch).toMatchObject({
      blockReason: "draft_cache_malformed",
      resolutionKind: "support_required",
      status: "blocked",
    });
    expect(classifyWorkflowSyncBatchResolution(batch!).canDiscardLocalWork).toBe(false);
    await expect(
      discardBlockedDraftSyncBatch(batchId, { confirmed: true }),
    ).rejects.toThrow("cannot be discarded automatically");
    expect(await loadWorkflowSyncBatchMetadata(batchId)).not.toBeNull();
  });

  it("classifies missing work artifact batches as confirmed local discard", async () => {
    const envelope = createDraftCacheEnvelope();
    envelope.session.sessionKey = `missing-artifact-${crypto.randomUUID()}`;
    (envelope.session as { taskWorkArtifactId: string | null }).taskWorkArtifactId = null;
    const batchId = `draft:${envelope.session.sessionKey}`;
    draftCacheMock.loadedDraftCaches.set("draft-key-missing-artifact", envelope);
    draftCacheMock.entries = [["draft-key-missing-artifact", envelope]];
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity,
        draft: envelope.draft,
        draftCacheKey: "draft-key-missing-artifact",
        identity: envelope.session,
      }),
    );

    await drainDurableWorkflowSyncQueues({ clientIdentity });

    expect(await loadWorkflowSyncBatchMetadata(batchId)).toMatchObject({
      blockReason: "missing_task_work_artifact",
      resolutionKind: "local_discard_confirmation",
      status: "blocked",
    });
  });

  it("includes raw timer queue scan results after a durable drain", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "user-raw-timer",
      clientDeviceId: "device-raw-timer",
      clientSessionId: "session-raw-timer",
    };
    const scan = await drainDurableWorkflowSyncQueues({
      clientIdentity: isolatedClientIdentity,
      flushTimerQueue: vi.fn(async () => undefined),
      scanRawTimerEvents: vi.fn(async () => ({
        eventIds: ["raw-timer-event-1"],
        malformedOwnedTimerEventCount: 1,
        malformedTimerEventCount: 2,
        malformedUnknownOwnerTimerEventCount: 1,
        pendingTimerEventCount: 1,
        scanErrors: [],
        scanFailed: false,
      })),
    });

    expect(scan).toMatchObject({
      pendingBatchCount: 1,
      malformedOwnedTimerEventCount: 1,
      malformedTimerEventCount: 2,
      malformedUnknownOwnerTimerEventCount: 1,
      pendingRawTimerEventCount: 1,
      pendingTimerBatchCount: 1,
      status: "pending",
    });
  });

  it("re-lists timer metadata after raw timer scan promotion", async () => {
    const isolatedClientIdentity: ClientIdentity = {
      authenticatedUserId: "user-promoted-raw-timer",
      clientDeviceId: "device-promoted-raw-timer",
      clientSessionId: "session-promoted-raw-timer",
    };

    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: isolatedClientIdentity,
      includeDraftCaches: false,
      scanRawTimerEvents: vi.fn(async () => {
        await saveWorkflowSyncBatchMetadata(
          createTimerSyncBatchMetadata({
            activityIds: ["raw-timer-event-promoted"],
            batchId: "raw-timer-event-promoted",
            clientIdentity: isolatedClientIdentity,
            eventCount: 1,
            rawElapsedSeconds: 10,
            systemActiveSeconds: 8,
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
          }),
        );
        return {
          eventIds: ["raw-timer-event-promoted"],
          pendingTimerEventCount: 1,
          scanErrors: [],
          scanFailed: false,
          syncMetadataUpdated: true,
        };
      }),
    });

    expect(scan).toMatchObject({
      pendingBatchCount: 1,
      pendingRawTimerEventCount: 0,
      pendingTimerBatchCount: 1,
      status: "pending",
    });
    expect(scan.batches).toEqual([
      expect.objectContaining({
        batchId: "raw-timer-event-promoted",
        kind: "timer",
        status: "pending",
      }),
    ]);
  });
});
