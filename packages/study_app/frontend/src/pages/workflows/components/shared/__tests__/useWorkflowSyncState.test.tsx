import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TerminalWorkflowCommandJournalScan } from "../../../../../stores/terminalWorkflowCommandJournal";
import type { WorkflowPendingWorkScan } from "../../../../../stores/workflowSyncQueue";
import { useWorkflowSyncState } from "../useWorkflowSyncState";

const syncQueueMock = vi.hoisted(() => {
  const workflowSubscribers = new Set<() => void>();
  const timerSubscribers = new Set<() => void>();
  const terminalCommandSubscribers = new Set<() => void>();
  const idleScan = (): WorkflowPendingWorkScan => ({
    batches: [],
    blockedBatchCount: 0,
    clientIdentity: {
      authenticatedUserId: "user-1",
      clientDeviceId: "device-1",
      clientSessionId: "session-1",
    },
    draftCacheEntryCount: 0,
    draftCacheKeys: [],
    failedBatchCount: 0,
    oldestPendingCreatedAt: null,
    pendingBatchCount: 0,
    pendingDraftBatchCount: 0,
    pendingRawTimerEventCount: 0,
    pendingTimerBatchCount: 0,
    scanErrors: [],
    scanFailed: false,
    status: "idle" as const,
  });
  const idleTerminalCommandJournalScan =
    (): TerminalWorkflowCommandJournalScan => ({
      activeRecords: [],
      notFoundCount: 0,
      pendingCount: 0,
      scanErrors: [],
      scanFailed: false,
      status: "idle" as const,
      unreachableCount: 0,
    });
  return {
    classifyWorkflowSyncBatchResolution: vi.fn(() => ({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      message: "Retry sync.",
      requiresConfirmation: false,
    })),
    discardBlockedDraftSyncBatch: vi.fn(async () => undefined),
    discardBlockedTaskTimerEventBatch: vi.fn(async () => undefined),
    drainDurableWorkflowSyncQueues: vi.fn(
      async (options?: {
        activeLeaseIdentity?: unknown;
        clientIdentity?: unknown;
        flushDraft?: () => Promise<unknown>;
        flushTimerQueue?: (options?: {
          clientIdentity?: unknown;
          scope?: unknown;
        }) => Promise<void>;
        scope?: unknown;
      }) => {
        await options?.flushDraft?.();
        await options?.flushTimerQueue?.({
          clientIdentity: options?.clientIdentity,
          ...(options?.scope ? { scope: options.scope } : {}),
        });
        return idleScan();
      },
    ),
    flushTaskTimerEventQueue: vi.fn(async () => undefined),
    idleScan,
    scanPendingWorkflowSyncWork: vi.fn(async (_options?: unknown) =>
      idleScan(),
    ),
    scanTerminalWorkflowCommandJournalForTask: vi.fn(async () =>
      idleTerminalCommandJournalScan(),
    ),
    createWorkflowPendingWorkScanFailure: vi.fn(
      ({ clientIdentity, error }) => ({
        batches: [],
        blockedBatchCount: 0,
        clientIdentity,
        draftCacheEntryCount: 0,
        draftCacheKeys: [],
        failedBatchCount: 0,
        oldestPendingCreatedAt: null,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 0,
        pendingRawTimerEventCount: 0,
        pendingTimerBatchCount: 0,
        scanErrors: [
          error instanceof Error ? error.message : "Workflow sync scan failed.",
        ],
        scanFailed: true,
        status: "scan_failed" as const,
      }),
    ),
    retryWorkflowSyncBatch: vi.fn(async () => undefined),
    scanPendingTaskTimerEventQueue: vi.fn(async () => ({
      eventIds: [],
      pendingTimerEventCount: 0,
      scanErrors: [],
      scanFailed: false,
    })),
    terminalCommandSubscribers,
    timerSubscribers,
    WORKFLOW_SYNC_STALE_MS: 15_000,
    workflowSubscribers,
  };
});
const diagnosticMock = vi.hoisted(() => ({
  emitWorkflowSyncDiagnosticEvent: vi.fn(),
}));

vi.mock("../../../../../hooks/useUnsavedChangesGuard", () => ({
  useUnsavedChangesGuard: vi.fn(() => ({ blocked: false })),
}));

vi.mock("../../../../../stores/clientIdentity", () => ({
  ensureClientIdentity: vi.fn(() => ({
    authenticatedUserId: "user-1",
    clientDeviceId: "device-1",
    clientSessionId: "session-1",
  })),
}));

vi.mock("../../../../../stores/workflowSyncQueue", () => ({
  classifyWorkflowSyncBatchResolution:
    syncQueueMock.classifyWorkflowSyncBatchResolution,
  createWorkflowPendingWorkScanFailure:
    syncQueueMock.createWorkflowPendingWorkScanFailure,
  discardBlockedDraftSyncBatch: syncQueueMock.discardBlockedDraftSyncBatch,
  drainDurableWorkflowSyncQueues: syncQueueMock.drainDurableWorkflowSyncQueues,
  retryWorkflowSyncBatch: syncQueueMock.retryWorkflowSyncBatch,
  scanPendingWorkflowSyncWork: syncQueueMock.scanPendingWorkflowSyncWork,
  subscribeWorkflowSyncQueue: vi.fn((listener: () => void) => {
    syncQueueMock.workflowSubscribers.add(listener);
    return () => syncQueueMock.workflowSubscribers.delete(listener);
  }),
  WORKFLOW_SYNC_STALE_MS: syncQueueMock.WORKFLOW_SYNC_STALE_MS,
}));

vi.mock("../../../../../stores/taskTimerEventQueue", () => ({
  discardBlockedTaskTimerEventBatch:
    syncQueueMock.discardBlockedTaskTimerEventBatch,
  flushTaskTimerEventQueue: syncQueueMock.flushTaskTimerEventQueue,
  scanPendingTaskTimerEventQueue: syncQueueMock.scanPendingTaskTimerEventQueue,
  subscribeTaskTimerEventQueue: vi.fn((listener: () => void) => {
    syncQueueMock.timerSubscribers.add(listener);
    return () => syncQueueMock.timerSubscribers.delete(listener);
  }),
}));

vi.mock("../../../../../stores/terminalWorkflowCommandJournal", () => ({
  scanTerminalWorkflowCommandJournalForTask:
    syncQueueMock.scanTerminalWorkflowCommandJournalForTask,
  subscribeTerminalWorkflowCommandJournal: vi.fn((listener: () => void) => {
    syncQueueMock.terminalCommandSubscribers.add(listener);
    return () => syncQueueMock.terminalCommandSubscribers.delete(listener);
  }),
}));

vi.mock("../workflowSyncDiagnostics", () => ({
  emitWorkflowSyncDiagnosticEvent:
    diagnosticMock.emitWorkflowSyncDiagnosticEvent,
}));

type TimerPendingWorkBatch = Extract<
  WorkflowPendingWorkScan["batches"][number],
  { kind: "timer" }
>;

function pendingWorkScanWithBatch(
  overrides: Partial<TimerPendingWorkBatch> = {},
): WorkflowPendingWorkScan {
  const batch: TimerPendingWorkBatch = {
    activityIds: ["activity-1"],
    batchId: "timer-batch-1",
    clientDeviceId: "device-1",
    clientSessionId: "session-1",
    authenticatedUserId: "user-1",
    attemptCount: 1,
    blockReason: null,
    createdAt: Date.now(),
    eventCount: 1,
    idempotencyKey: "timer-batch-1",
    kind: "timer",
    lastAttemptAt: Date.now(),
    lastError: null,
    rawElapsedSeconds: 1,
    schemaVersion: 1,
    status: "failed",
    systemActiveSeconds: 1,
    taskId: "task-1",
    taskWorkArtifactId: "artifact-1",
    updatedAt: Date.now(),
    ...overrides,
  };
  const isBlocked = batch.status === "blocked";
  const isFailed = batch.status === "failed";
  return {
    ...syncQueueMock.idleScan(),
    batches: [batch],
    blockedBatchCount: isBlocked ? 1 : 0,
    failedBatchCount: isFailed ? 1 : 0,
    pendingBatchCount: 1,
    pendingDraftBatchCount: 0,
    pendingTimerBatchCount: 1,
    status: isBlocked ? "blocked" : isFailed ? "failed" : "pending",
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve;
    reject = promiseReject;
  });
  return { promise, reject, resolve };
}

describe("useWorkflowSyncState", () => {
  beforeEach(() => {
    syncQueueMock.drainDurableWorkflowSyncQueues.mockClear();
    syncQueueMock.discardBlockedDraftSyncBatch.mockClear();
    syncQueueMock.discardBlockedTaskTimerEventBatch.mockClear();
    syncQueueMock.flushTaskTimerEventQueue.mockClear();
    syncQueueMock.classifyWorkflowSyncBatchResolution.mockClear();
    syncQueueMock.classifyWorkflowSyncBatchResolution.mockReturnValue({
      canDiscardLocalWork: false,
      kind: "retry_after_reauth",
      message: "Retry sync.",
      requiresConfirmation: false,
    });
    syncQueueMock.retryWorkflowSyncBatch.mockClear();
    syncQueueMock.scanPendingWorkflowSyncWork.mockClear();
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue(
      syncQueueMock.idleScan(),
    );
    syncQueueMock.scanTerminalWorkflowCommandJournalForTask.mockClear();
    syncQueueMock.scanTerminalWorkflowCommandJournalForTask.mockResolvedValue({
      activeRecords: [],
      notFoundCount: 0,
      pendingCount: 0,
      scanErrors: [],
      scanFailed: false,
      status: "idle",
      unreachableCount: 0,
    });
    syncQueueMock.scanPendingTaskTimerEventQueue.mockClear();
    syncQueueMock.createWorkflowPendingWorkScanFailure.mockClear();
    diagnosticMock.emitWorkflowSyncDiagnosticEvent.mockClear();
    syncQueueMock.workflowSubscribers.clear();
    syncQueueMock.timerSubscribers.clear();
    syncQueueMock.terminalCommandSubscribers.clear();
  });

  it("emits offline local edits diagnostic once per offline local-work episode", async () => {
    const { rerender } = renderHook(
      ({ hasPendingSync, isOnline }) =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline,
          draftSync: {
            hasPendingSync,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
          syncScope: {
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
          },
        }),
      {
        initialProps: {
          hasPendingSync: true,
          isOnline: false,
        },
      },
    );

    await waitFor(() =>
      expect(
        diagnosticMock.emitWorkflowSyncDiagnosticEvent,
      ).toHaveBeenCalledWith({
        event: "offline_local_edits_notice_visible",
      }),
    );
    expect(
      diagnosticMock.emitWorkflowSyncDiagnosticEvent,
    ).toHaveBeenCalledTimes(1);

    rerender({ hasPendingSync: true, isOnline: false });
    expect(
      diagnosticMock.emitWorkflowSyncDiagnosticEvent,
    ).toHaveBeenCalledTimes(1);

    rerender({ hasPendingSync: true, isOnline: true });
    rerender({ hasPendingSync: true, isOnline: false });

    await waitFor(() =>
      expect(
        diagnosticMock.emitWorkflowSyncDiagnosticEvent,
      ).toHaveBeenCalledTimes(2),
    );
  });

  it("exposes a flush action when sync is pending online without conflicts", async () => {
    const flushDraft = vi.fn(async () => ({
      status: "clean" as const,
      draft: null,
    }));
    const syncScope = {
      taskId: "task-1",
      taskWorkArtifactId: "artifact-1",
    };
    const leaseIdentity = {
      client_device_id: "device-1",
      client_session_id: "session-1",
      tab_instance_id: "tab-1",
      task_work_artifact_id: "artifact-1",
    };
    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: true,
          isSyncing: false,
          flushDraft,
          conflict: null,
        },
        leaseIdentity,
        syncScope,
      }),
    );

    expect(result.current.hasDraftConflict).toBe(false);
    expect(result.current.syncBadge.onClick).toBeTypeOf("function");
    await result.current.syncBadge.onClick?.();
    expect(syncQueueMock.drainDurableWorkflowSyncQueues).toHaveBeenCalledWith({
      activeLeaseIdentity: leaseIdentity,
      clientIdentity: {
        authenticatedUserId: "user-1",
        clientDeviceId: "device-1",
        clientSessionId: "session-1",
      },
      flushDraft,
      flushTimerQueue: syncQueueMock.flushTaskTimerEventQueue,
      mode: "foreground",
      reason: "manual",
      scope: syncScope,
      scanRawTimerEvents: expect.any(Function),
    });
    expect(flushDraft).toHaveBeenCalledTimes(1);
    expect(syncQueueMock.flushTaskTimerEventQueue).toHaveBeenCalledWith({
      clientIdentity: {
        authenticatedUserId: "user-1",
        clientDeviceId: "device-1",
        clientSessionId: "session-1",
      },
      scope: syncScope,
    });
  });

  it("suppresses the flush action when a draft conflict is present", () => {
    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: true,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: {
            localDraft: {
              draftVersion: 1,
              baseFinalVersion: 0,
              planText: "",
              formJson: {},
              questionnaireJson: {},
            },
            serverDraft: {
              draftVersion: 2,
              baseFinalVersion: 0,
              planText: "",
              formJson: {},
              questionnaireJson: {},
            },
          },
        },
      }),
    );

    expect(result.current.hasDraftConflict).toBe(true);
    expect(result.current.syncBadge.onClick).toBeUndefined();
  });

  it("does not report server synced before local sync scans complete", async () => {
    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    expect(result.current.syncBadge.label).toBe("Sync pending");
    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Server Synced"),
    );
  });

  it("does not report server synced when terminal command journal scan fails", async () => {
    const syncScope = {
      taskId: "task-1",
      taskWorkArtifactId: "artifact-1",
    };
    syncQueueMock.scanTerminalWorkflowCommandJournalForTask.mockResolvedValueOnce(
      {
        activeRecords: [],
        notFoundCount: 0,
        pendingCount: 0,
        scanErrors: ["Terminal command journal unavailable."],
        scanFailed: true,
        status: "scan_failed",
        unreachableCount: 0,
      },
    );

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
        syncScope,
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Local sync check failed"),
    );
  });

  it("ignores stale terminal command journal scans when a newer scan finishes first", async () => {
    const syncScope = {
      taskId: "task-1",
      taskWorkArtifactId: "artifact-1",
    };
    const firstScan = deferred<TerminalWorkflowCommandJournalScan>();
    syncQueueMock.scanTerminalWorkflowCommandJournalForTask
      .mockReturnValueOnce(firstScan.promise)
      .mockResolvedValueOnce({
        activeRecords: [],
        notFoundCount: 0,
        pendingCount: 0,
        scanErrors: [],
        scanFailed: false,
        status: "idle",
        unreachableCount: 0,
      });

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
        syncScope,
      }),
    );

    await waitFor(() =>
      expect(
        syncQueueMock.scanTerminalWorkflowCommandJournalForTask,
      ).toHaveBeenCalledTimes(1),
    );
    act(() => {
      syncQueueMock.terminalCommandSubscribers.forEach((listener) =>
        listener(),
      );
    });
    await waitFor(() =>
      expect(
        syncQueueMock.scanTerminalWorkflowCommandJournalForTask,
      ).toHaveBeenCalledTimes(2),
    );
    firstScan.resolve({
      activeRecords: [],
      notFoundCount: 0,
      pendingCount: 1,
      scanErrors: [],
      scanFailed: false,
      status: "pending",
      unreachableCount: 0,
    });

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Server Synced"),
    );
    expect(result.current.terminalCommandJournal?.status).toBe("idle");
  });

  it("refreshes pending durable work when sync queues mutate", async () => {
    renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        1,
      ),
    );

    syncQueueMock.workflowSubscribers.forEach((listener) => listener());
    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        2,
      ),
    );

    syncQueueMock.timerSubscribers.forEach((listener) => listener());
    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        3,
      ),
    );
  });

  it("passes sync scope to durable and raw timer work scans", async () => {
    const syncScope = {
      taskId: "task-scoped",
      taskWorkArtifactId: "artifact-scoped",
    };
    renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
        syncScope,
      }),
    );

    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        1,
      ),
    );
    expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledWith({
      clientIdentity: {
        authenticatedUserId: "user-1",
        clientDeviceId: "device-1",
        clientSessionId: "session-1",
      },
      scope: syncScope,
      scanRawTimerEvents: expect.any(Function),
    });

    const scanOptions = syncQueueMock.scanPendingWorkflowSyncWork.mock
      .calls[0]?.[0] as
      | { scanRawTimerEvents?: () => Promise<unknown> }
      | undefined;
    await scanOptions?.scanRawTimerEvents?.();
    expect(syncQueueMock.scanPendingTaskTimerEventQueue).toHaveBeenCalledWith({
      clientIdentity: {
        authenticatedUserId: "user-1",
        clientDeviceId: "device-1",
        clientSessionId: "session-1",
      },
      scope: syncScope,
    });
  });

  it("passes sync scope to manual durable retry drains", async () => {
    const syncScope = {
      taskId: "task-retry",
      taskWorkArtifactId: "artifact-retry",
    };
    const flushDraft = vi.fn(async () => ({
      status: "clean" as const,
      draft: null,
    }));
    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: true,
          isSyncing: false,
          flushDraft,
          conflict: null,
        },
        syncScope,
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.onClick).toBeTypeOf("function"),
    );
    await result.current.syncBadge.onClick?.();

    expect(syncQueueMock.drainDurableWorkflowSyncQueues).toHaveBeenCalledWith(
      expect.objectContaining({
        mode: "foreground",
        scope: syncScope,
        scanRawTimerEvents: expect.any(Function),
      }),
    );
    expect(syncQueueMock.flushTaskTimerEventQueue).toHaveBeenCalledWith({
      clientIdentity: {
        authenticatedUserId: "user-1",
        clientDeviceId: "device-1",
        clientSessionId: "session-1",
      },
      scope: syncScope,
    });
  });

  it.each([
    ["pending", "Sync pending"],
    ["failed", "Local sync needs attention"],
    ["blocked", "Local sync needs attention"],
    ["scan_failed", "Local sync check failed"],
  ] as const)(
    "labels durable %s local sync state",
    async (status, expectedLabel) => {
      const batchStatus = status === "scan_failed" ? "failed" : status;
      syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue({
        ...syncQueueMock.idleScan(),
        batches:
          status === "scan_failed"
            ? []
            : [
                {
                  activityIds: ["activity-1"],
                  batchId: "timer-batch-1",
                  clientDeviceId: "device-1",
                  clientSessionId: "session-1",
                  authenticatedUserId: "user-1",
                  attemptCount: 0,
                  blockReason: status === "blocked" ? "owner_mismatch" : null,
                  createdAt: Date.now(),
                  eventCount: 1,
                  idempotencyKey: "timer-batch-1",
                  kind: "timer",
                  lastAttemptAt: null,
                  lastError:
                    status === "failed" ? "Server rejected the sync." : null,
                  rawElapsedSeconds: 1,
                  schemaVersion: 1,
                  status: batchStatus,
                  systemActiveSeconds: 1,
                  taskId: "task-1",
                  taskWorkArtifactId: "artifact-1",
                  updatedAt: Date.now(),
                },
              ],
        blockedBatchCount: status === "blocked" ? 1 : 0,
        failedBatchCount: status === "failed" ? 1 : 0,
        pendingBatchCount: status === "scan_failed" ? 0 : 1,
        pendingTimerBatchCount: status === "scan_failed" ? 0 : 1,
        scanErrors: status === "scan_failed" ? ["IndexedDB unavailable."] : [],
        scanFailed: status === "scan_failed",
        status,
      });

      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            hasPendingSync: false,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      await waitFor(() =>
        expect(result.current.syncBadge.label).toBe(expectedLabel),
      );
    },
  );

  it("labels server-unreachable durable local sync without implying data loss", async () => {
    const lastAttemptAt = Date.now() - 30_000;
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-1"],
          batchId: "timer-batch-network",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 1,
          blockReason: "http_0",
          createdAt: Date.now(),
          eventCount: 1,
          idempotencyKey: "timer-batch-network",
          kind: "timer",
          lastAttemptAt,
          lastError: "Failed to fetch",
          rawElapsedSeconds: 1,
          schemaVersion: 1,
          status: "failed",
          systemActiveSeconds: 1,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
          updatedAt: Date.now(),
        },
      ],
      failedBatchCount: 1,
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "failed",
    });

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe(
        "Server unavailable; sync unconfirmed",
      ),
    );
    expect(result.current.lastLocalSyncAttemptAt).toBe(lastAttemptAt);
    expect(result.current.localSyncStatusNotice).toEqual({
      lastAttemptAt,
      message:
        "Server unavailable; sync unconfirmed. Study App has not confirmed local workflow changes on the server.",
    });
  });

  it.each([
    [
      "server_unreachable",
      "Server unavailable",
      "The server is unavailable.",
      "Server unavailable. Study App has not confirmed local workflow changes on the server. Sync will continue when the server is available.",
    ],
    [
      "degraded",
      "Sync delayed",
      "Sync may take longer than usual.",
      "Sync is taking longer than usual. Study App has not confirmed local workflow changes on the server.",
    ],
    [
      "offline",
      "Offline",
      "Reconnect to sync local edits.",
      "Offline. Reconnect to sync local edits. Study App has not confirmed local workflow changes on the server.",
    ],
  ] as const)(
    "uses %s connectivity quality copy for local sync notices",
    async (quality, label, description, expectedMessage) => {
      const lastAttemptAt = Date.now() - 30_000;
      syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
        ...syncQueueMock.idleScan(),
        batches: [
          {
            activityIds: ["activity-1"],
            batchId: "timer-batch-failed",
            clientDeviceId: "device-1",
            clientSessionId: "session-1",
            authenticatedUserId: "user-1",
            attemptCount: 1,
            blockReason: null,
            createdAt: Date.now(),
            eventCount: 1,
            idempotencyKey: "timer-batch-failed",
            kind: "timer",
            lastAttemptAt,
            lastError: "Server rejected the sync.",
            rawElapsedSeconds: 1,
            schemaVersion: 1,
            status: "failed",
            systemActiveSeconds: 1,
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
            updatedAt: Date.now(),
          },
        ],
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingTimerBatchCount: 1,
        status: "failed",
      });

      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          connectivityQuality: {
            quality,
            label,
            description,
          },
          draftSync: {
            hasPendingSync: false,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      await waitFor(() =>
        expect(result.current.localSyncStatusNotice).not.toBeNull(),
      );
      expect(result.current.localSyncStatusNotice).toEqual({
        lastAttemptAt,
        message: expectedMessage,
      });
    },
  );

  it("preserves existing local sync notice copy for unknown connectivity quality", async () => {
    const lastAttemptAt = Date.now() - 30_000;
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-1"],
          batchId: "timer-batch-failed",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 1,
          blockReason: null,
          createdAt: Date.now(),
          eventCount: 1,
          idempotencyKey: "timer-batch-failed",
          kind: "timer",
          lastAttemptAt,
          lastError: "Server rejected the sync.",
          rawElapsedSeconds: 1,
          schemaVersion: 1,
          status: "failed",
          systemActiveSeconds: 1,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
          updatedAt: Date.now(),
        },
      ],
      failedBatchCount: 1,
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "failed",
    });

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        connectivityQuality: {
          quality: "unknown",
          label: "Checking connection",
          description: "Connection probe has not completed.",
        },
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(result.current.localSyncStatusNotice).not.toBeNull(),
    );
    expect(result.current.localSyncStatusNotice).toEqual({
      lastAttemptAt,
      message:
        "Local sync needs attention. Study App has not confirmed local workflow changes on the server.",
    });
  });

  it("does not expose a local sync status notice for routine pending sync work", async () => {
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-1"],
          batchId: "timer-batch-pending",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 0,
          blockReason: null,
          createdAt: Date.now(),
          eventCount: 1,
          idempotencyKey: "timer-batch-pending",
          kind: "timer",
          lastAttemptAt: null,
          lastError: null,
          rawElapsedSeconds: 1,
          schemaVersion: 1,
          status: "pending",
          systemActiveSeconds: 1,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
          updatedAt: Date.now(),
        },
      ],
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "pending",
    });

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Sync pending"),
    );
    expect(result.current.lastLocalSyncAttemptAt).toBeNull();
    expect(result.current.localSyncStatusNotice).toBeNull();
  });

  it("resets failed durable batches to retry before manual drain", async () => {
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue({
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-1"],
          batchId: "timer-batch-retry",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 1,
          blockReason: null,
          createdAt: 1,
          eventCount: 1,
          idempotencyKey: "timer-batch-retry",
          kind: "timer",
          lastAttemptAt: 1,
          lastError: "Server rejected the sync.",
          rawElapsedSeconds: 1,
          resolutionKind: "retry_after_reauth",
          resolutionMessage: "Retry sync.",
          schemaVersion: 1,
          status: "failed",
          systemActiveSeconds: 1,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
          updatedAt: 1,
        },
      ],
      failedBatchCount: 1,
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "failed",
    });
    const flushDraft = vi.fn(async () => ({
      status: "clean" as const,
      draft: null,
    }));
    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft,
          conflict: null,
        },
        syncScope: {
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
        },
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Local sync needs attention"),
    );
    await result.current.syncBadge.onClick?.();

    expect(syncQueueMock.retryWorkflowSyncBatch).toHaveBeenCalledWith(
      "timer-batch-retry",
    );
    expect(syncQueueMock.drainDurableWorkflowSyncQueues).toHaveBeenCalledTimes(
      1,
    );
  });

  it("notifies once when blocked local sync recovers to server synced", async () => {
    const blockedScan: WorkflowPendingWorkScan = {
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-1"],
          batchId: "timer-batch-recovered",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 1,
          blockReason: "sync_timeout",
          createdAt: 1,
          eventCount: 1,
          idempotencyKey: "timer-batch-recovered",
          kind: "timer",
          lastAttemptAt: 1,
          lastError: "Timed out.",
          rawElapsedSeconds: 1,
          schemaVersion: 1,
          status: "blocked",
          systemActiveSeconds: 1,
          taskId: "task-1",
          taskWorkArtifactId: "artifact-1",
          updatedAt: 1,
        },
      ],
      blockedBatchCount: 1,
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "blocked",
    };
    const onLocalSyncRecovered = vi.fn();
    syncQueueMock.scanPendingWorkflowSyncWork
      .mockResolvedValueOnce(blockedScan)
      .mockResolvedValue(syncQueueMock.idleScan());

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
        onLocalSyncRecovered,
      }),
    );

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Local sync needs attention"),
    );
    expect(onLocalSyncRecovered).not.toHaveBeenCalled();

    syncQueueMock.workflowSubscribers.forEach((listener) => listener());

    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Server Synced"),
    );
    expect(onLocalSyncRecovered).toHaveBeenCalledTimes(1);

    syncQueueMock.workflowSubscribers.forEach((listener) => listener());
    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        3,
      ),
    );
    expect(onLocalSyncRecovered).toHaveBeenCalledTimes(1);
  });

  it("marks active draft sync stale after 15 seconds", () => {
    vi.useFakeTimers();
    try {
      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            activeSyncStartedAtMs: 0,
            hasPendingSync: true,
            isSyncing: true,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      expect(result.current.activeDraftSyncStale).toBe(false);
      expect(result.current.syncBadge.label).toBe("Syncing to server");

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS);
      });

      expect(result.current.activeDraftSyncStale).toBe(true);
      expect(result.current.syncBadge.label).toBe("Sync pending");
      expect(result.current.localSyncStatusNotice).toBeNull();

      act(() => {
        vi.advanceTimersByTime(7_500);
      });

      expect(result.current.syncBadge.label).toBe(
        "Sync delayed; server unconfirmed",
      );
      expect(result.current.localSyncStatusNotice).toEqual({
        lastAttemptAt: expect.any(Number),
        message:
          "Sync delayed; server unconfirmed. Study App has not confirmed local workflow changes on the server.",
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not age queued pending draft work into an active stale notice", () => {
    vi.useFakeTimers();
    try {
      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            hasPendingSync: true,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      expect(result.current.activeDraftSyncStale).toBe(false);
      expect(result.current.syncBadge.label).toBe("Sync pending");
      expect(result.current.syncBadge.onClick).toBeTypeOf("function");

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS + 7_500);
      });

      expect(result.current.activeDraftSyncStale).toBe(false);
      expect(result.current.syncBadge.label).toBe("Sync pending");
      expect(result.current.localSyncStatusNotice).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not treat syncing without an active start timestamp as active stale work", () => {
    vi.useFakeTimers();
    try {
      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            hasPendingSync: true,
            isSyncing: true,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      expect(result.current.syncBadge.label).toBe("Syncing to server");

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS + 7_500);
      });

      expect(result.current.activeDraftSyncStale).toBe(false);
      expect(result.current.syncBadge.label).toBe("Syncing to server");
      expect(result.current.localSyncStatusNotice).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not toast recovered for active draft sync that resolves before notice grace", async () => {
    vi.useFakeTimers();
    try {
      const onLocalSyncRecovered = vi.fn();
      type DraftSyncProps = {
        activeSyncStartedAtMs: number | null;
        hasPendingSync: boolean;
        isSyncing: boolean;
      };
      const initialProps: DraftSyncProps = {
        activeSyncStartedAtMs: 0,
        hasPendingSync: true,
        isSyncing: true,
      };
      const { result, rerender } = renderHook(
        ({
          activeSyncStartedAtMs,
          hasPendingSync,
          isSyncing,
        }: DraftSyncProps) =>
          useWorkflowSyncState({
            canEdit: true,
            isAdminView: false,
            isOnline: true,
            draftSync: {
              activeSyncStartedAtMs,
              hasPendingSync,
              isSyncing,
              flushDraft: vi.fn(async () => ({
                status: "clean" as const,
                draft: null,
              })),
              conflict: null,
            },
            onLocalSyncRecovered,
          }),
        {
          initialProps,
        },
      );

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS);
      });

      expect(result.current.activeDraftSyncStale).toBe(true);
      expect(result.current.localSyncStatusNotice).toBeNull();

      rerender({
        activeSyncStartedAtMs: null,
        hasPendingSync: false,
        isSyncing: false,
      });

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(result.current.syncBadge.label).toBe("Server Synced");
      expect(onLocalSyncRecovered).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("notifies recovered after active draft sync notice was visible", async () => {
    vi.useFakeTimers();
    try {
      const onLocalSyncRecovered = vi.fn();
      type DraftSyncProps = {
        activeSyncStartedAtMs: number | null;
        hasPendingSync: boolean;
        isSyncing: boolean;
      };
      const initialProps: DraftSyncProps = {
        activeSyncStartedAtMs: 0,
        hasPendingSync: true,
        isSyncing: true,
      };
      const { result, rerender } = renderHook(
        ({
          activeSyncStartedAtMs,
          hasPendingSync,
          isSyncing,
        }: DraftSyncProps) =>
          useWorkflowSyncState({
            canEdit: true,
            isAdminView: false,
            isOnline: true,
            draftSync: {
              activeSyncStartedAtMs,
              hasPendingSync,
              isSyncing,
              flushDraft: vi.fn(async () => ({
                status: "clean" as const,
                draft: null,
              })),
              conflict: null,
            },
            onLocalSyncRecovered,
          }),
        {
          initialProps,
        },
      );

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS + 7_500);
      });

      expect(result.current.localSyncStatusNotice).not.toBeNull();

      rerender({
        activeSyncStartedAtMs: null,
        hasPendingSync: false,
        isSyncing: false,
      });

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(result.current.syncBadge.label).toBe("Server Synced");
      expect(onLocalSyncRecovered).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not toast recovered when queued work resolves before any notice", async () => {
    vi.useFakeTimers();
    try {
      const onLocalSyncRecovered = vi.fn();
      type DraftSyncProps = {
        hasPendingSync: boolean;
        isSyncing: boolean;
      };
      const { result, rerender } = renderHook(
        ({ hasPendingSync, isSyncing }: DraftSyncProps) =>
          useWorkflowSyncState({
            canEdit: true,
            isAdminView: false,
            isOnline: true,
            draftSync: {
              hasPendingSync,
              isSyncing,
              flushDraft: vi.fn(async () => ({
                status: "clean" as const,
                draft: null,
              })),
              conflict: null,
            },
            onLocalSyncRecovered,
          }),
        {
          initialProps: {
            hasPendingSync: true,
            isSyncing: false,
          },
        },
      );

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS + 7_500);
      });

      expect(result.current.localSyncStatusNotice).toBeNull();

      rerender({ hasPendingSync: false, isSyncing: false });

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(result.current.syncBadge.label).toBe("Server Synced");
      expect(onLocalSyncRecovered).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not carry active draft stale age into a new workflow screen instance", () => {
    vi.useFakeTimers();
    try {
      const first = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            activeSyncStartedAtMs: 0,
            hasPendingSync: true,
            isSyncing: true,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      act(() => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS);
      });

      expect(first.result.current.activeDraftSyncStale).toBe(true);
      first.unmount();

      const second = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            activeSyncStartedAtMs: performance.now(),
            hasPendingSync: true,
            isSyncing: true,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      expect(second.result.current.activeDraftSyncStale).toBe(false);
      expect(second.result.current.syncBadge.label).toBe("Syncing to server");
    } finally {
      vi.useRealTimers();
    }
  });

  it("rescans durable pending sync work at the 15-second stale threshold", async () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(0);
      const pendingScan: WorkflowPendingWorkScan = {
        ...syncQueueMock.idleScan(),
        batches: [
          {
            activityIds: ["activity-1"],
            batchId: "timer-batch-stale",
            clientDeviceId: "device-1",
            clientSessionId: "session-1",
            authenticatedUserId: "user-1",
            attemptCount: 0,
            blockReason: null,
            createdAt: 0,
            eventCount: 1,
            idempotencyKey: "timer-batch-stale",
            kind: "timer",
            lastAttemptAt: null,
            lastError: null,
            rawElapsedSeconds: 1,
            schemaVersion: 1,
            status: "pending",
            systemActiveSeconds: 1,
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
            updatedAt: 0,
          },
        ],
        oldestPendingCreatedAt: 0,
        pendingBatchCount: 1,
        pendingTimerBatchCount: 1,
        status: "pending",
      };
      const blockedScan: WorkflowPendingWorkScan = {
        ...pendingScan,
        batches: pendingScan.batches.map((batch) => ({
          ...batch,
          blockReason: "sync_timeout",
          lastError:
            "This local sync attempt did not complete within 15 seconds.",
          status: "blocked" as const,
          updatedAt: 15_000,
        })),
        blockedBatchCount: 1,
        pendingBatchCount: 0,
        pendingTimerBatchCount: 0,
        status: "blocked",
      };
      syncQueueMock.scanPendingWorkflowSyncWork
        .mockResolvedValueOnce(pendingScan)
        .mockResolvedValueOnce(blockedScan);

      const { result } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          draftSync: {
            hasPendingSync: false,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
        }),
      );

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(result.current.syncBadge.label).toBe("Sync pending");

      await act(async () => {
        vi.advanceTimersByTime(syncQueueMock.WORKFLOW_SYNC_STALE_MS + 25);
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(result.current.syncBadge.label).toBe("Local sync needs attention");
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        2,
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("throttles automatic retry while the server is unreachable", async () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(0);
      syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue(
        pendingWorkScanWithBatch({
          batchId: "timer-batch-network",
          blockReason: "http_0",
          failureCause: "server_unreachable",
          lastError: "Failed to fetch",
          resolutionKind: "retry_after_reauth",
          resolutionMessage: "Retry sync.",
          status: "failed",
          updatedAt: 0,
        }),
      );

      const { rerender } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          connectivityQuality: {
            quality: "server_unreachable",
            label: "Server unavailable",
            description: "The server is unavailable.",
          },
          draftSync: {
            hasPendingSync: false,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
          syncScope: {
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
          },
        }),
      );

      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
      rerender();
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).not.toHaveBeenCalled();

      act(() => {
        vi.advanceTimersByTime(59_999);
      });
      await Promise.resolve();
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).not.toHaveBeenCalled();

      act(() => {
        vi.advanceTimersByTime(1);
      });
      await Promise.resolve();
      await Promise.resolve();
      expect(syncQueueMock.retryWorkflowSyncBatch).toHaveBeenCalledWith(
        "timer-batch-network",
      );
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("retries immediately when the browser returns online", async () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(0);
      syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue(
        pendingWorkScanWithBatch({
          batchId: "timer-batch-online",
          blockReason: "http_0",
          failureCause: "server_unreachable",
          lastError: "Failed to fetch",
          resolutionKind: "retry_after_reauth",
          resolutionMessage: "Retry sync.",
          status: "failed",
          updatedAt: 0,
        }),
      );
      type HookProps = { isOnline: boolean };
      const { rerender } = renderHook(
        ({ isOnline }: HookProps) =>
          useWorkflowSyncState({
            canEdit: true,
            isAdminView: false,
            isOnline,
            connectivityQuality: {
              quality: "server_unreachable",
              label: "Server unavailable",
              description: "The server is unavailable.",
            },
            draftSync: {
              hasPendingSync: false,
              isSyncing: false,
              flushDraft: vi.fn(async () => ({
                status: "clean" as const,
                draft: null,
              })),
              conflict: null,
            },
            syncScope: {
              taskId: "task-1",
              taskWorkArtifactId: "artifact-1",
            },
          }),
        {
          initialProps: { isOnline: false },
        },
      );

      await Promise.resolve();
      await Promise.resolve();
      rerender({ isOnline: false });
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).not.toHaveBeenCalled();

      act(() => {
        rerender({ isOnline: true });
      });
      await Promise.resolve();
      await Promise.resolve();
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not auto-retry nonretryable blocked 4xx local work", async () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(0);
      syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue(
        pendingWorkScanWithBatch({
          batchId: "timer-batch-422",
          blockReason: "http_422",
          failureCause: "obsolete_local_copy",
          lastError: "Timer event conflicts with submitted work.",
          resolutionKind: "local_discard_confirmation",
          resolutionMessage:
            "The server rejected this timer activity as obsolete or invalid.",
          status: "blocked",
          updatedAt: 0,
        }),
      );

      const { rerender } = renderHook(() =>
        useWorkflowSyncState({
          canEdit: true,
          isAdminView: false,
          isOnline: true,
          connectivityQuality: {
            quality: "server_unreachable",
            label: "Server unavailable",
            description: "The server is unavailable.",
          },
          draftSync: {
            hasPendingSync: false,
            isSyncing: false,
            flushDraft: vi.fn(async () => ({
              status: "clean" as const,
              draft: null,
            })),
            conflict: null,
          },
          syncScope: {
            taskId: "task-1",
            taskWorkArtifactId: "artifact-1",
          },
        }),
      );

      await Promise.resolve();
      await Promise.resolve();
      rerender();
      act(() => {
        vi.advanceTimersByTime(60_000);
        window.dispatchEvent(new Event("focus"));
        window.dispatchEvent(new Event("online"));
        document.dispatchEvent(new Event("visibilitychange"));
      });
      await Promise.resolve();
      await Promise.resolve();

      expect(syncQueueMock.retryWorkflowSyncBatch).not.toHaveBeenCalled();
      expect(
        syncQueueMock.drainDurableWorkflowSyncQueues,
      ).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("auto-discards blocked timer-only work for missing server tasks without surfacing attention", async () => {
    const discard = deferred<undefined>();
    const missingTaskScan: WorkflowPendingWorkScan = {
      ...syncQueueMock.idleScan(),
      batches: [
        {
          activityIds: ["activity-stale"],
          batchId: "timer-missing-task",
          clientDeviceId: "device-1",
          clientSessionId: "session-1",
          authenticatedUserId: "user-1",
          attemptCount: 1,
          blockReason: "missing_task",
          createdAt: Date.now(),
          eventCount: 1,
          failureCause: "obsolete_local_copy",
          idempotencyKey: "timer-missing-task",
          kind: "timer",
          lastAttemptAt: Date.now(),
          lastError: "Task not found.",
          rawElapsedSeconds: 1,
          resolutionKind: "local_discard_confirmation",
          resolutionMessage:
            "This local timer activity belongs to a task that is no longer available on the server.",
          schemaVersion: 1,
          status: "blocked",
          systemActiveSeconds: 1,
          taskId: "missing-task",
          taskWorkArtifactId: "artifact-1",
          updatedAt: Date.now(),
        },
      ],
      blockedBatchCount: 1,
      pendingBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "blocked",
    };
    syncQueueMock.scanPendingWorkflowSyncWork
      .mockResolvedValueOnce(missingTaskScan)
      .mockResolvedValue(syncQueueMock.idleScan());
    syncQueueMock.discardBlockedTaskTimerEventBatch.mockReturnValueOnce(
      discard.promise,
    );

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(
        syncQueueMock.discardBlockedTaskTimerEventBatch,
      ).toHaveBeenCalledWith("timer-missing-task"),
    );
    expect(result.current.pendingWork?.status).toBe("idle");
    expect(result.current.pendingWork?.pendingBatchCount).toBe(0);
    expect(result.current.retrySync).toBeUndefined();
    expect(result.current.syncBadge.label).toBe("Server Synced");
    expect(result.current.syncBadge.onClick).toBeUndefined();
    expect(result.current.localSyncStatusNotice).toBeNull();

    discard.resolve(undefined);
    await waitFor(() =>
      expect(syncQueueMock.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(
        2,
      ),
    );
  });

  it("surfaces missing-task timer work when automatic discard fails", async () => {
    const missingTaskScan = pendingWorkScanWithBatch({
      batchId: "timer-missing-task-failed-discard",
      blockReason: "missing_task",
      failureCause: "obsolete_local_copy",
      resolutionKind: "local_discard_confirmation",
      resolutionMessage:
        "This local timer activity belongs to a task that is no longer available on the server.",
      status: "blocked",
      taskId: "missing-task",
    });
    syncQueueMock.scanPendingWorkflowSyncWork.mockResolvedValue(
      missingTaskScan,
    );
    syncQueueMock.discardBlockedTaskTimerEventBatch.mockRejectedValueOnce(
      new Error("IndexedDB delete failed."),
    );

    const { result } = renderHook(() =>
      useWorkflowSyncState({
        canEdit: true,
        isAdminView: false,
        isOnline: true,
        draftSync: {
          hasPendingSync: false,
          isSyncing: false,
          flushDraft: vi.fn(async () => ({
            status: "clean" as const,
            draft: null,
          })),
          conflict: null,
        },
      }),
    );

    await waitFor(() =>
      expect(
        syncQueueMock.discardBlockedTaskTimerEventBatch,
      ).toHaveBeenCalledWith("timer-missing-task-failed-discard"),
    );
    await waitFor(() =>
      expect(result.current.syncBadge.label).toBe("Local sync needs attention"),
    );
    expect(result.current.pendingWork?.status).toBe("blocked");
    expect(result.current.pendingWork?.pendingTimerBatchCount).toBe(1);
  });
});
