import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../../../../api/client";
import { sessionBrowserStorage } from "../../../../../browserStorage";
import type {
  QueuedTaskTimerEventSnapshot,
  TaskTimerTerminalBundle,
  TaskTimerEventQueueScan,
} from "../../../../../stores/taskTimerEventQueue";
import type {
  WorkflowPendingWorkScan,
  WorkflowSyncScope,
} from "../../../../../stores/workflowSyncQueue";

const idbStores = vi.hoisted(() => ({
  maps: [] as Array<Map<IDBValidKey, unknown>>,
  stores: new WeakMap<object, Map<IDBValidKey, unknown>>(),
}));
const durableSyncMocks = vi.hoisted(() => ({
  ensureClientIdentity: vi.fn(() => ({
    authenticatedUserId: "user-test",
    clientDeviceId: "device-test",
    clientSessionId: "session-test",
  })),
  flushTaskTimerEventQueue: vi.fn(async () => undefined),
  scanPendingTaskTimerEventQueue: vi.fn(
    async (_options?: unknown): Promise<TaskTimerEventQueueScan> => ({
      eventIds: [],
      pendingTimerEventCount: 0,
      scanErrors: [],
      scanFailed: false,
    }),
  ),
  readQueuedTaskTimerEventsForCommand: vi.fn(
    async (): Promise<QueuedTaskTimerEventSnapshot[]> => [],
  ),
  readTaskTimerTerminalBundleForCommand: vi.fn(
    async (): Promise<TaskTimerTerminalBundle> => ({
      degraded: { diagnostics: [], malformedTimerEventCount: 0 },
      diagnosticIds: [],
      malformedTimerEventIds: [],
      timerEventIds: [],
      timerEvents: [],
    }),
  ),
  cleanupAcceptedTaskTimerEventBatchesForScope: vi.fn(async () => undefined),
  clearQueuedTaskTimerEventsById: vi.fn(async () => undefined),
  clearTaskTimerIntegrityDiagnosticsById: vi.fn(async () => undefined),
  scanPendingWorkflowSyncWork: vi.fn(
    async (_options?: unknown): Promise<WorkflowPendingWorkScan> => ({
      batches: [],
      blockedBatchCount: 0,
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
    }),
  ),
}));

const workflowApiMocks = vi.hoisted(() => ({
  abandonWorkflowCommand: vi.fn(async () => ({
    command_id: "command-test",
    status: "abandoned" as const,
    result: { status: "abandoned" },
  })),
  submitWorkflowCommand: vi.fn(async () => ({
    command_id: "command-test",
    status: "completed" as const,
    result: { status: "ok" },
  })),
  getWorkflowCommandStatus: vi.fn(async () => ({
    command_id: "command-test",
    status: "completed" as const,
    result: { status: "ok" },
  })),
}));

function submittedWorkflowCommandPayloadAt(callIndex = 0) {
  return (workflowApiMocks.submitWorkflowCommand.mock.calls as Array<unknown[]>)[
    callIndex
  ]?.[1];
}

vi.mock("../../../../../stores/clientIdentity", () => ({
  ensureClientIdentity: durableSyncMocks.ensureClientIdentity,
}));

vi.mock("../../../../../stores/taskTimerEventQueue", () => ({
  cleanupAcceptedTaskTimerEventBatchesForScope:
    durableSyncMocks.cleanupAcceptedTaskTimerEventBatchesForScope,
  clearTaskTimerIntegrityDiagnosticsById:
    durableSyncMocks.clearTaskTimerIntegrityDiagnosticsById,
  clearQueuedTaskTimerEventsById: durableSyncMocks.clearQueuedTaskTimerEventsById,
  flushTaskTimerEventQueue: durableSyncMocks.flushTaskTimerEventQueue,
  readQueuedTaskTimerEventsForCommand: durableSyncMocks.readQueuedTaskTimerEventsForCommand,
  readTaskTimerTerminalBundleForCommand:
    durableSyncMocks.readTaskTimerTerminalBundleForCommand,
  scanPendingTaskTimerEventQueue: durableSyncMocks.scanPendingTaskTimerEventQueue,
}));

vi.mock("../../../../../stores/workflowSyncQueue", () => ({
  scanPendingWorkflowSyncWork: durableSyncMocks.scanPendingWorkflowSyncWork,
}));

vi.mock("../../../../../api/workflows", () => ({
  abandonWorkflowCommand: workflowApiMocks.abandonWorkflowCommand,
  getWorkflowCommandStatus: workflowApiMocks.getWorkflowCommandStatus,
  submitWorkflowCommand: workflowApiMocks.submitWorkflowCommand,
}));

vi.mock("idb-keyval", () => ({
  createStore: vi.fn(() => {
    const store = {};
    const map = new Map<IDBValidKey, unknown>();
    idbStores.maps.push(map);
    idbStores.stores.set(store, map);
    return store;
  }),
  del: vi.fn(async (key: IDBValidKey, store: object) => {
    idbStores.stores.get(store)?.delete(key);
  }),
  entries: vi.fn(async (store: object) =>
    Array.from(idbStores.stores.get(store)?.entries() ?? []),
  ),
  get: vi.fn(async (key: IDBValidKey, store: object) =>
    idbStores.stores.get(store)?.get(key),
  ),
  set: vi.fn(async (key: IDBValidKey, value: unknown, store: object) => {
    idbStores.stores.get(store)?.set(key, value);
  }),
}));

import {
  classifyTerminalWorkflowCommandRecovery,
  completedTerminalWorkflowCommandEffects,
  describeWorkflowPendingWorkStatus,
  FINAL_SUBMIT_DRAFT_FLUSH_TIMEOUT_MS,
  flushAndRequireWorkflowDurableSyncComplete,
  isRetryableWorkflowDraftFlushBlockedError,
  requireWorkflowDurableSyncComplete,
  requireWorkflowCompletionDraftVersion,
  requireWorkflowTimerSyncComplete,
  requireTerminalWorkflowDurableSyncReady,
  queueWorkflowDraft,
  recoverCompletedTerminalWorkflowCommandsForTask,
  runTerminalWorkflowCommand,
  submitWorkflowQuestionnaire,
  selectedTerminalWorkflowCommandRecoveryDescriptor,
  terminalWorkflowCommandCurrentContentFingerprint,
  WorkflowDraftFlushBlockedError,
  WorkflowPendingDurableSyncBlockedError,
  WorkflowPendingTimerSyncBlockedError,
  WorkflowTerminalActionTimeoutError,
  WorkflowTerminalCommandJournalWriteError,
  WorkflowTerminalCommandRecoveryBlockedError,
  WorkflowTerminalTimerQueueReadError,
} from "../workflowCoordinatorShared";
import {
  saveTerminalWorkflowCommandJournalRecord,
  TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION,
} from "../../../../../stores/terminalWorkflowCommandJournal";
import { set as idbSet } from "idb-keyval";

const leaseIdentity = {
  client_device_id: "device-test",
  client_session_id: "session-test",
  tab_instance_id: "tab-test",
  task_work_artifact_id: "artifact-test",
};

const preSubmitScope: WorkflowSyncScope = {
  taskId: "task-test",
  taskWorkArtifactId: "artifact-test",
};

function queuedTimerEvent(
  id: string,
  taskWorkArtifactId = "artifact-test",
): QueuedTaskTimerEventSnapshot {
  return {
    id,
    taskId: "task-test",
    payload: {
      activity_id: id,
      client_event_id: id,
      client_id: "device-test",
      client_occurred_at: "2026-05-10T12:00:00.000Z",
      client_sequence: 1,
      client_session_id: "session-test",
      event_type: "TASK_STARTED",
      lease_identity: {
        client_device_id: "device-test",
        client_session_id: "session-test",
        tab_instance_id: "tab-test",
        task_work_artifact_id: taskWorkArtifactId,
      },
      raw_elapsed_seconds: 4,
      system_active_seconds: 3,
      task_work_artifact_id: taskWorkArtifactId,
    },
    enqueuedAt: "2026-05-10T12:00:00.000Z",
    clientTimestamp: "2026-05-10T12:00:00.000Z",
    clientSequence: 1,
  };
}

function idlePendingWorkScan(): WorkflowPendingWorkScan {
  return {
    batches: [],
    blockedBatchCount: 0,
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
    status: "idle",
  };
}

function pendingTimerWorkScan(): WorkflowPendingWorkScan {
  return {
    ...idlePendingWorkScan(),
    oldestPendingCreatedAt: 1,
    pendingBatchCount: 1,
    pendingTimerBatchCount: 1,
    status: "pending",
  };
}

function pendingDraftWorkScan(): WorkflowPendingWorkScan {
  return {
    ...idlePendingWorkScan(),
    draftCacheKeys: ["draft-cache-key"],
    oldestPendingCreatedAt: 1,
    pendingBatchCount: 1,
    pendingDraftBatchCount: 1,
    status: "pending",
  };
}

type MockWorkflowSyncScanOptions = {
  scope?: WorkflowSyncScope;
  scanRawTimerEvents?: () => Promise<{ pendingTimerEventCount: number }>;
};

type MockTimerQueueScanOptions = {
  scope?: WorkflowSyncScope;
};

describe("workflowCoordinatorShared", () => {
  beforeEach(() => {
    idbStores.maps.forEach((store) => store.clear());
    window.sessionStorage.clear();
    sessionBrowserStorage.clear();
    durableSyncMocks.ensureClientIdentity.mockClear();
    durableSyncMocks.ensureClientIdentity.mockImplementation(() => ({
      authenticatedUserId: "user-test",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
    }));
    durableSyncMocks.flushTaskTimerEventQueue.mockClear();
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockClear();
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockResolvedValue({
      eventIds: [],
      pendingTimerEventCount: 0,
      scanErrors: [],
      scanFailed: false,
    });
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockClear();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([]);
    durableSyncMocks.readTaskTimerTerminalBundleForCommand.mockClear();
    durableSyncMocks.readTaskTimerTerminalBundleForCommand.mockImplementation(async () => {
      const timerEvents = await durableSyncMocks.readQueuedTaskTimerEventsForCommand();
      return {
        degraded: { diagnostics: [], malformedTimerEventCount: 0 },
        diagnosticIds: [],
        malformedTimerEventIds: [],
        timerEventIds: timerEvents.map((event) => event.id),
        timerEvents,
      };
    });
    durableSyncMocks.clearQueuedTaskTimerEventsById.mockClear();
    durableSyncMocks.cleanupAcceptedTaskTimerEventBatchesForScope.mockClear();
    durableSyncMocks.cleanupAcceptedTaskTimerEventBatchesForScope.mockResolvedValue(undefined);
    durableSyncMocks.clearTaskTimerIntegrityDiagnosticsById.mockClear();
    durableSyncMocks.scanPendingWorkflowSyncWork.mockClear();
    workflowApiMocks.abandonWorkflowCommand.mockClear();
    workflowApiMocks.abandonWorkflowCommand.mockResolvedValue({
      command_id: "command-test",
      status: "abandoned",
      result: { status: "abandoned" },
    });
    workflowApiMocks.submitWorkflowCommand.mockClear();
    workflowApiMocks.submitWorkflowCommand.mockResolvedValue({
      command_id: "command-test",
      status: "completed",
      result: { status: "ok" },
    });
    workflowApiMocks.getWorkflowCommandStatus.mockClear();
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: "command-test",
      status: "completed",
      result: { status: "ok" },
    });
    vi.mocked(idbSet).mockClear();
    vi.mocked(idbSet).mockImplementation(async (key, value, store) => {
      idbStores.stores.get(store as object)?.set(key, value);
    });
  });

  it("classifies completed terminal command effects by command and result", () => {
    expect(
      completedTerminalWorkflowCommandEffects("TASK_SUBMIT", { status: "submitted" }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: true,
      returnsToDashboard: true,
      stopsTimerTracking: true,
    });
    expect(
      completedTerminalWorkflowCommandEffects("TASK_PLAN_COMPLETE", {
        next_view: "utility_questionnaire",
      }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: false,
      returnsToDashboard: false,
      stopsTimerTracking: false,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_INITIAL_PLAN_COMPLETE", {
        next_view: "chat_ehr_chart_review",
      }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: false,
      refreshesCurrentWorkflow: true,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE", {
        next_view: "updated_plan",
        subset_selected: true,
      }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: false,
      stopsTimerTracking: false,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE", {
        next_view: "submitted",
        subset_selected: false,
      }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: true,
      returnsToDashboard: false,
      stopsTimerTracking: true,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE", {
        draft_reset: true,
        revisited: true,
        subset_selected: true,
      }),
    ).toMatchObject({
      finalizesWorkflow: false,
      refreshesCurrentWorkflow: true,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE", {
        status: "partial",
      }),
    ).toMatchObject({
      finalizesWorkflow: false,
      stopsTimerTracking: false,
    });
    expect(
      completedTerminalWorkflowCommandEffects("ANES_A_UPDATED_PLAN_COMPLETE", {
        next_view: "utility_questionnaire",
      }),
    ).toMatchObject({
      clearsLocalDraft: true,
      finalizesWorkflow: false,
    });

    for (const commandType of [
      "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
      "ANES_C_REVIEWER_ELIGIBILITY_DECISION",
      "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
      "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
      "ANES_C_ASSIGNMENT_CONCERN_RESPONSE",
      "ANES_D_ASSIGNMENT_CONCERN_RESPONSE",
    ] as const) {
      expect(
        completedTerminalWorkflowCommandEffects(commandType, {
          task_released: true,
        }),
      ).toMatchObject({
        clearsLocalDraft: true,
        finalizesWorkflow: true,
        returnsToDashboard: true,
        stopsTimerTracking: true,
      });
      expect(
        completedTerminalWorkflowCommandEffects(commandType, {
          task_released: false,
        }),
      ).toMatchObject({
        clearsLocalDraft: false,
        finalizesWorkflow: false,
        returnsToDashboard: false,
        stopsTimerTracking: false,
      });
    }
  });

  it("classifies terminal command recovery by current content", () => {
    const originalContent = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      formJson: { plan: "original form" },
      planText: "Original plan",
    };
    const originalContentFingerprint =
      terminalWorkflowCommandCurrentContentFingerprint(originalContent);
    type RecoveryRecord = Parameters<
      typeof classifyTerminalWorkflowCommandRecovery
    >[0]["record"];
    const record: RecoveryRecord = {
      authenticatedUserId: "user-test",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      cleanup: {},
      commandId: "command-recovery-kind",
      commandPayload: {
        command_id: "command-recovery-kind",
        command_type: "TASK_PLAN_COMPLETE",
        expected_final_version: 4,
        expected_task_work_artifact_id: "artifact-test",
        form_json: { plan: "original form" },
        lease_identity: leaseIdentity,
        plan_text: "Original plan",
        self_reported_inactive_seconds: 0,
        timer_events: [],
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      },
      commandType: "TASK_PLAN_COMPLETE",
      contentFingerprint: originalContentFingerprint,
      includedTimerEventIds: [],
      materialFingerprint: "fp-original",
      schemaVersion: 1,
      sentAt: "2026-05-10T12:00:00.000Z",
      status: "not_found",
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
      updatedAt: "2026-05-10T12:00:00.000Z",
    };

    expect(
      classifyTerminalWorkflowCommandRecovery({
        ...originalContent,
        record,
      }),
    ).toBe("retry_saved_command");
    expect(
      classifyTerminalWorkflowCommandRecovery({
        ...originalContent,
        planText: "Changed plan",
        record,
      }),
    ).toBe("submit_current_version");
    expect(
      classifyTerminalWorkflowCommandRecovery({
        ...originalContent,
        planText: "Changed plan",
        record: {
          ...record,
          commandPayload: null,
        },
      }),
    ).toBe("legacy_unrecoverable");
  });

  it("selects pending terminal command recovery before not-found retries", async () => {
    type RecoveryRecord = Parameters<
      typeof classifyTerminalWorkflowCommandRecovery
    >[0]["record"];
    const pendingRecord: RecoveryRecord = {
      authenticatedUserId: "user-test",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
      cleanup: {},
      commandId: "command-pending",
      commandPayload: null,
      commandType: "TASK_PLAN_COMPLETE",
      contentFingerprint: null,
      includedTimerEventIds: [],
      materialFingerprint: "fp-pending",
      schemaVersion: 1,
      sentAt: "2026-05-10T12:00:00.000Z",
      status: "pending",
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
      updatedAt: "2026-05-10T12:00:00.000Z",
    };
    const selectedRecord: RecoveryRecord = {
      ...pendingRecord,
      commandId: "command-selected-not-found",
      materialFingerprint: "fp-selected",
      sentAt: "2026-05-10T12:01:00.000Z",
      status: "not_found",
    };
    const retry = vi.fn(async () => undefined);
    const descriptor = selectedTerminalWorkflowCommandRecoveryDescriptor({
      classify: () => "retry_saved_command",
      retry,
      scan: {
        activeRecords: [pendingRecord, selectedRecord],
        notFoundCount: 1,
        pendingCount: 1,
        scanErrors: [],
        scanFailed: false,
        status: "not_found",
        unreachableCount: 0,
      },
    });

    expect(descriptor?.record.commandId).toBe("command-pending");
    expect(descriptor?.commandId).toBe("command-pending");
    await descriptor?.retry?.();
    expect(retry).not.toHaveBeenCalled();
  });

  it("describes startup pending work status for durable sync queues", () => {
    expect(
      describeWorkflowPendingWorkStatus({
        status: "pending",
        pendingBatchCount: 3,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 1,
        failedBatchCount: 0,
        blockedBatchCount: 0,
        draftCacheEntryCount: 1,
      }),
    ).toBe("Pending local work: 1 draft batch, 1 timer batch, 1 draft cache entry.");

    expect(
      describeWorkflowPendingWorkStatus({
        status: "idle",
        pendingBatchCount: 0,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 0,
        failedBatchCount: 0,
        blockedBatchCount: 0,
        draftCacheEntryCount: 0,
      }),
    ).toBe("No pending local work.");
  });

  it("uses neutral server-sync copy for pending timer pre-submit work", async () => {
    durableSyncMocks.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
      batches: [],
      blockedBatchCount: 0,
      draftCacheEntryCount: 0,
      draftCacheKeys: [],
      failedBatchCount: 0,
      oldestPendingCreatedAt: 1,
      pendingBatchCount: 1,
      pendingDraftBatchCount: 0,
      pendingRawTimerEventCount: 0,
      pendingTimerBatchCount: 1,
      scanErrors: [],
      scanFailed: false,
      status: "pending" as const,
    });

    const timerSyncPromise = requireWorkflowTimerSyncComplete();
    await expect(timerSyncPromise).rejects.toBeInstanceOf(
      WorkflowPendingTimerSyncBlockedError,
    );
    await expect(timerSyncPromise).rejects.toThrow(
      "Study App must sync locally stored timer activity before this workflow can continue. Your timer data remains saved in this browser; wait a moment, then retry sync.",
    );
    await expect(timerSyncPromise).rejects.not.toThrow(/internet|stable internet/i);
  });

  it("passes pre-submit scope to timer scans so unrelated timer work is ignored", async () => {
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockTimerQueueScanOptions | undefined;
        return scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId
          ? {
              eventIds: [],
              pendingTimerEventCount: 0,
              scanErrors: [],
              scanFailed: false,
            }
          : {
              eventIds: ["unrelated-timer-event"],
              pendingTimerEventCount: 1,
              scanErrors: [],
              scanFailed: false,
            };
      },
    );
    durableSyncMocks.scanPendingWorkflowSyncWork.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockWorkflowSyncScanOptions | undefined;
        const rawTimerScan = await scanOptions?.scanRawTimerEvents?.();
        return scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId &&
          rawTimerScan?.pendingTimerEventCount === 0
          ? idlePendingWorkScan()
          : pendingTimerWorkScan();
      },
    );

    await expect(requireWorkflowTimerSyncComplete(preSubmitScope)).resolves.toBeUndefined();

    expect(durableSyncMocks.flushTaskTimerEventQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: preSubmitScope,
      }),
    );
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: false,
        scope: preSubmitScope,
      }),
    );
    expect(durableSyncMocks.scanPendingTaskTimerEventQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: preSubmitScope,
      }),
    );
  });

  it("blocks timer pre-submit when matching scoped timer work remains", async () => {
    durableSyncMocks.scanPendingWorkflowSyncWork.mockResolvedValueOnce(
      pendingTimerWorkScan(),
    );

    await expect(requireWorkflowTimerSyncComplete(preSubmitScope)).rejects.toBeInstanceOf(
      WorkflowPendingTimerSyncBlockedError,
    );

    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: false,
        scope: preSubmitScope,
      }),
    );
  });

  it("bootstraps a draft from task versions when no server draft exists", async () => {
    const queueDraft = vi.fn(async () => undefined);

    await queueWorkflowDraft({
      draft: null,
      draftSync: {
        draftState: null,
        queueDraft,
      },
      taskVersionState: {
        draftVersion: 4,
        finalVersion: 2,
      },
      formJson: { manual_chart_review: { sections: [] } },
      planText: "Bootstrap plan",
      questionnaireJson: { sections: [] },
    });

    expect(queueDraft).toHaveBeenCalledWith({
      draftVersion: 4,
      baseFinalVersion: 2,
      planText: "Bootstrap plan",
      formJson: { manual_chart_review: { sections: [] } },
      questionnaireJson: { sections: [] },
    });
  });

  it("bootstraps ChatEHR and snapshot keys intact when no server draft exists", async () => {
    const queueDraft = vi.fn(async () => undefined);

    await queueWorkflowDraft({
      draft: null,
      draftSync: {
        draftState: null,
        queueDraft,
      },
      taskVersionState: {
        draftVersion: 6,
        finalVersion: 3,
      },
      formJson: {
        chat_ehr_chart_review: {
          raw_text: "ChatEHR Allergies\nLocal content",
          lookback: {
            option: "custom",
            custom_start_date: "2030-03-01",
            custom_end_date: "2030-03-05",
          },
          sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
        },
        initial_plan_snapshot: "Initial plan",
        updated_plan_snapshot: "Updated plan",
      },
      planText: "Bootstrap ChatEHR draft",
      questionnaireJson: {},
    });

    expect(queueDraft).toHaveBeenCalledWith({
      draftVersion: 6,
      baseFinalVersion: 3,
      planText: "Bootstrap ChatEHR draft",
      formJson: {
        chat_ehr_chart_review: {
          raw_text: "ChatEHR Allergies\nLocal content",
          lookback: {
            option: "custom",
            custom_start_date: "2030-03-01",
            custom_end_date: "2030-03-05",
          },
          sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
        },
        initial_plan_snapshot: "Initial plan",
        updated_plan_snapshot: "Updated plan",
      },
      questionnaireJson: {},
    });
  });

  it("submits terminal payload without expected draft version when no draft has been created yet", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const afterSubmit = vi.fn(async () => undefined);
    const navigateHome = vi.fn(async () => undefined);
    const onSuccess = vi.fn();
    const resumeTrackingAfterSubmitFailure = vi.fn();
    const stopTracking = vi.fn();
    const suspendTrackingForSubmit = vi.fn();
    const flushDraft = vi.fn(async () => ({ status: "clean" as const, draft: null }));

    await submitWorkflowQuestionnaire({
      afterSubmit,
      draft: null,
      draftSync: {
        clearLocalDraft,
        draftState: null,
        flushDraft,
      },
      formJson: { plan: "draftless" },
      navigateHome,
      onSuccess,
      planText: "Draftless plan",
      questionnaireJson: { near_miss: false },
      resumeTrackingAfterSubmitFailure,
      stopTracking,
      suspendTrackingForSubmit,
      taskVersionState: {
        draftVersion: 7,
        finalVersion: 3,
      },
      leaseIdentity,
      taskId: "task-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
    });

    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledWith(
      "task-test",
      expect.objectContaining({
        command_type: "TASK_SUBMIT",
        expected_final_version: 3,
        plan_text: "Draftless plan",
        form_json: { plan: "draftless" },
        questionnaire_json: { near_miss: false },
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
      expect.objectContaining({
        operationLabel: "Submitting workflow command",
        signal: expect.any(AbortSignal),
        timeoutMs: 25_000,
      }),
    );
    expect(stopTracking).toHaveBeenCalled();
    expect(clearLocalDraft).toHaveBeenCalled();
    expect(afterSubmit).toHaveBeenCalled();
    expect(onSuccess).toHaveBeenCalled();
    expect(navigateHome).toHaveBeenCalled();
  });

  it("classifies transient draft flush failures as retryable", () => {
    const networkError = new WorkflowDraftFlushBlockedError({
      status: "failed",
      draft: null,
      error: new ApiError(0, "Failed to fetch."),
    });
    const authError = new WorkflowDraftFlushBlockedError({
      status: "failed",
      draft: null,
      error: new ApiError(401, "Authentication required."),
    });
    const pendingChangesError = new WorkflowDraftFlushBlockedError({
      status: "failed",
      draft: null,
      error: new Error("Draft still has pending changes after flush."),
    });

    expect(isRetryableWorkflowDraftFlushBlockedError(networkError)).toBe(true);
    expect(isRetryableWorkflowDraftFlushBlockedError(authError)).toBe(true);
    expect(isRetryableWorkflowDraftFlushBlockedError(pendingChangesError)).toBe(true);
  });

  it("does not classify non-transient draft flush blockers as retryable", () => {
    const forbiddenError = new WorkflowDraftFlushBlockedError({
      status: "failed",
      draft: null,
      error: new ApiError(403, "Forbidden."),
    });
    const malformedResponseError = new WorkflowDraftFlushBlockedError({
      status: "failed",
      draft: null,
      error: new Error("Draft save response did not include a draft."),
    });
    const conflictError = new WorkflowDraftFlushBlockedError({
      status: "conflict",
      draft: null,
    });

    expect(isRetryableWorkflowDraftFlushBlockedError(forbiddenError)).toBe(false);
    expect(isRetryableWorkflowDraftFlushBlockedError(malformedResponseError)).toBe(false);
    expect(isRetryableWorkflowDraftFlushBlockedError(conflictError)).toBe(false);
  });

  it("continues submit cleanup and navigation when cleanup steps reject", async () => {
    const clearLocalDraft = vi.fn(async () => {
      throw new Error("draft clear failed");
    });
    const afterSubmit = vi.fn(async () => {
      throw new Error("after submit failed");
    });
    const navigateHome = vi.fn(async () => undefined);
    const onSuccess = vi.fn();
    const resumeTrackingAfterSubmitFailure = vi.fn();
    const stopTracking = vi.fn();
    const suspendTrackingForSubmit = vi.fn();
    const flushDraft = vi.fn(async () => ({ status: "clean" as const, draft: null }));
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);

    await submitWorkflowQuestionnaire({
      afterSubmit,
      draft: null,
      draftSync: {
        clearLocalDraft,
        draftState: null,
        flushDraft,
      },
      formJson: { plan: "resilient" },
      navigateHome,
      onSuccess,
      planText: "Resilient plan",
      questionnaireJson: { submitted: true },
      resumeTrackingAfterSubmitFailure,
      stopTracking,
      suspendTrackingForSubmit,
      taskVersionState: {
        draftVersion: 9,
        finalVersion: 3,
      },
      leaseIdentity,
      taskId: "task-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
    });

    await Promise.resolve();

    expect(stopTracking).toHaveBeenCalledTimes(1);
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    expect(afterSubmit).toHaveBeenCalledTimes(1);
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(navigateHome).toHaveBeenCalledTimes(1);
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      "Workflow cleanup failed during final_submit draft clear.",
      expect.any(Error),
    );
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      "Workflow cleanup failed during workflow submission follow-up.",
      expect.any(Error),
    );

    consoleErrorSpy.mockRestore();
  });

  it("suspends tracking before the workflow command and commits stop after submit", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const afterSubmit = vi.fn(async () => undefined);
    const navigateHome = vi.fn(async () => undefined);
    const onSuccess = vi.fn();
    const resumeTrackingAfterSubmitFailure = vi.fn();
    const stopTracking = vi.fn();
    const suspendTrackingForSubmit = vi.fn();
    const flushDraft = vi.fn(async () => ({ status: "clean" as const, draft: null }));

    await submitWorkflowQuestionnaire({
      afterSubmit,
      draft: null,
      draftSync: {
        clearLocalDraft,
        draftState: null,
        flushDraft,
      },
      formJson: { plan: "ordered" },
      navigateHome,
      onSuccess,
      planText: "Ordered plan",
      questionnaireJson: { submitted: true },
      resumeTrackingAfterSubmitFailure,
      stopTracking,
      suspendTrackingForSubmit,
      taskVersionState: {
        draftVersion: 8,
        finalVersion: 3,
      },
      leaseIdentity,
      taskId: "task-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
    });

    expect(flushDraft.mock.invocationCallOrder[0]).toBeLessThan(
      workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0],
    );
    expect(suspendTrackingForSubmit.mock.invocationCallOrder[0]).toBeLessThan(
      workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0],
    );
    expect(workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0]).toBeLessThan(
      stopTracking.mock.invocationCallOrder[0],
    );
    expect(workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0]).toBeLessThan(
      clearLocalDraft.mock.invocationCallOrder[0],
    );
    expect(stopTracking.mock.invocationCallOrder[0]).toBeLessThan(
      clearLocalDraft.mock.invocationCallOrder[0],
    );
    expect(clearLocalDraft.mock.invocationCallOrder[0]).toBeLessThan(
      afterSubmit.mock.invocationCallOrder[0],
    );
    expect(afterSubmit.mock.invocationCallOrder[0]).toBeLessThan(
      onSuccess.mock.invocationCallOrder[0],
    );
    expect(onSuccess.mock.invocationCallOrder[0]).toBeLessThan(
      navigateHome.mock.invocationCallOrder[0],
    );
  });

  it("does not clear the local draft when final command fails", async () => {
    const submitError = new Error("submit failed");
    const clearLocalDraft = vi.fn(async () => undefined);
    const afterSubmit = vi.fn(async () => undefined);
    const navigateHome = vi.fn(async () => undefined);
    const onSuccess = vi.fn();
    const resumeTrackingAfterSubmitFailure = vi.fn();
    const stopTracking = vi.fn();
    const suspendTrackingForSubmit = vi.fn();
    const flushDraft = vi.fn(async () => ({ status: "clean" as const, draft: null }));
    workflowApiMocks.submitWorkflowCommand.mockRejectedValueOnce(submitError);

    await expect(
      submitWorkflowQuestionnaire({
        afterSubmit,
        draft: null,
        draftSync: {
          clearLocalDraft,
          draftState: null,
          flushDraft,
        },
        formJson: { plan: "failed" },
        navigateHome,
        onSuccess,
        planText: "Failed plan",
        questionnaireJson: { submitted: true },
        resumeTrackingAfterSubmitFailure,
        stopTracking,
        suspendTrackingForSubmit,
        taskVersionState: {
          draftVersion: 8,
          finalVersion: 3,
        },
        leaseIdentity,
        taskId: "task-test",
        getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
      }),
    ).rejects.toBe(submitError);

    expect(suspendTrackingForSubmit).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterSubmitFailure).toHaveBeenCalledTimes(1);
    expect(stopTracking).not.toHaveBeenCalled();
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(clearLocalDraft).not.toHaveBeenCalled();
    expect(afterSubmit).not.toHaveBeenCalled();
    expect(onSuccess).not.toHaveBeenCalled();
    expect(navigateHome).not.toHaveBeenCalled();
  });

  it("blocks terminal commands when the same-scope timer queue read is malformed", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const suspendTracking = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockRejectedValueOnce(
      new Error("Timer event queue contains malformed same-task timer activity."),
    );

    await expect(
      runTerminalWorkflowCommand({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
      }),
    ).rejects.toBeInstanceOf(WorkflowTerminalTimerQueueReadError);

    expect(suspendTracking).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    expect(workflowApiMocks.submitWorkflowCommand).not.toHaveBeenCalled();
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).not.toHaveBeenCalled();
  });

  it("blocks terminal command submit when the durable command journal write fails", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const suspendTracking = vi.fn();
    vi.mocked(idbSet).mockRejectedValueOnce(new Error("IndexedDB unavailable"));

    await expect(
      runTerminalWorkflowCommand({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Durability blocked plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
      }),
    ).rejects.toBeInstanceOf(WorkflowTerminalCommandJournalWriteError);

    expect(suspendTracking).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    expect(workflowApiMocks.submitWorkflowCommand).not.toHaveBeenCalled();
    expect(clearLocalDraft).not.toHaveBeenCalled();
  });

  it("uses a fresh command id after a terminal command is rejected", async () => {
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID")
      .mockReturnValueOnce("00000000-0000-4000-8000-000000000001")
      .mockReturnValueOnce("00000000-0000-4000-8000-000000000002");
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const suspendTracking = vi.fn();
    workflowApiMocks.submitWorkflowCommand
      .mockResolvedValueOnce({
        command_id: "00000000-0000-4000-8000-000000000001",
        detail: "Draft version conflict.",
        status: "rejected",
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>)
      .mockResolvedValueOnce({
        command_id: "00000000-0000-4000-8000-000000000002",
        result: { next_view: "questionnaire" },
        status: "completed",
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Step plan",
      resumeTrackingAfterFailure,
      suspendTracking,
      taskId: "task-test",
    };

    await expect(runTerminalWorkflowCommand(baseOptions)).rejects.toThrow(
      "Draft version conflict.",
    );
    await runTerminalWorkflowCommand({
      ...baseOptions,
      expectedDraftVersion: 12,
      planText: "Corrected step plan",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[0]?.[1].command_id).toBe("00000000-0000-4000-8000-000000000001");
    expect(commandCalls[1]?.[1].command_id).toBe("00000000-0000-4000-8000-000000000002");
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
  });

  it("uses the draft version returned by a successful flush for completion", () => {
    const draftVersion = requireWorkflowCompletionDraftVersion({
      draft: {
        draftVersion: 3,
        baseFinalVersion: 1,
        planText: "Older draft",
        formJson: {},
        questionnaireJson: {},
      },
      draftSync: {
        draftState: {
          draftVersion: 4,
          baseFinalVersion: 1,
          planText: "Current draft",
          formJson: {},
          questionnaireJson: {},
        },
      },
      flushResult: {
        status: "saved",
        draft: {
          draftVersion: 5,
          baseFinalVersion: 1,
          planText: "Synced draft",
          formJson: {},
          questionnaireJson: {},
        },
      },
      taskVersionState: {
        draftVersion: 2,
        finalVersion: 1,
      },
    });

    expect(draftVersion).toBe(5);
  });

  it("flushes the draft and drains in-memory timer writes before submitting questionnaire terminal commands", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const flushDraft = vi.fn(async () => ({ status: "clean" as const, draft: null }));
    const flushPendingTimerEvents = vi.fn(async () => undefined);

    await submitWorkflowQuestionnaire({
      afterSubmit: vi.fn(async () => undefined),
      draft: null,
      draftSync: {
        clearLocalDraft,
        draftState: null,
        flushDraft,
      },
      formJson: {},
      navigateHome: vi.fn(async () => undefined),
      onSuccess: vi.fn(),
      planText: "Offline plan",
      questionnaireJson: {},
      resumeTrackingAfterSubmitFailure: vi.fn(),
      stopTracking: vi.fn(),
      suspendTrackingForSubmit: vi.fn(),
      taskVersionState: {
        draftVersion: 9,
        finalVersion: 3,
      },
      leaseIdentity,
      taskId: "task-test",
      flushPendingTimerEvents,
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
    });

    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(flushDraft).toHaveBeenCalledTimes(1);
    expect(flushPendingTimerEvents).toHaveBeenCalledTimes(1);
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
  });

  it("continues questionnaire terminal submit when final draft flush fails on the network", async () => {
    const consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const clearLocalDraft = vi.fn(async () => undefined);
    const flushDraft = vi.fn(async () => {
      throw new ApiError(0, "Failed to fetch.");
    });

    await submitWorkflowQuestionnaire({
      afterSubmit: vi.fn(async () => undefined),
      draft: null,
      draftSync: {
        clearLocalDraft,
        draftState: null,
        flushDraft,
      },
      formJson: { plan: "network" },
      navigateHome: vi.fn(async () => undefined),
      onSuccess: vi.fn(),
      planText: "Network plan",
      questionnaireJson: {},
      resumeTrackingAfterSubmitFailure: vi.fn(),
      stopTracking: vi.fn(),
      suspendTrackingForSubmit: vi.fn(),
      taskVersionState: {
        draftVersion: 9,
        finalVersion: 3,
      },
      leaseIdentity,
      taskId: "task-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 10,
          system_active_seconds: 8,
        },
      }),
    });

    expect(flushDraft).toHaveBeenCalledTimes(1);
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    consoleWarnSpy.mockRestore();
  });

  it("continues questionnaire terminal submit when final draft flush times out", async () => {
    vi.useFakeTimers();
    const consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const clearLocalDraft = vi.fn(async () => undefined);
    const flushDraft = vi.fn(() => new Promise<never>(() => undefined));

    try {
      const submitPromise = submitWorkflowQuestionnaire({
        afterSubmit: vi.fn(async () => undefined),
        draft: null,
        draftSync: {
          clearLocalDraft,
          draftState: null,
          flushDraft,
        },
        formJson: { plan: "timeout" },
        navigateHome: vi.fn(async () => undefined),
        onSuccess: vi.fn(),
        planText: "Timeout plan",
        questionnaireJson: {},
        resumeTrackingAfterSubmitFailure: vi.fn(),
        stopTracking: vi.fn(),
        suspendTrackingForSubmit: vi.fn(),
        taskVersionState: {
          draftVersion: 9,
          finalVersion: 3,
        },
        leaseIdentity,
        taskId: "task-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 10,
            system_active_seconds: 8,
          },
        }),
      });

      await vi.advanceTimersByTimeAsync(FINAL_SUBMIT_DRAFT_FLUSH_TIMEOUT_MS);
      await expect(submitPromise).resolves.toBeUndefined();
      expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    } finally {
      consoleWarnSpy.mockRestore();
      vi.useRealTimers();
    }
  });

  it("blocks questionnaire terminal submit when final draft flush reports a conflict", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const flushDraft = vi.fn(async () => ({
      status: "conflict" as const,
      draft: {
        baseFinalVersion: 2,
        draftVersion: 10,
        formJson: {},
        planText: "Conflicting plan",
        questionnaireJson: {},
      },
    }));

    await expect(
      submitWorkflowQuestionnaire({
        afterSubmit: vi.fn(async () => undefined),
        draft: null,
        draftSync: {
          clearLocalDraft,
          draftState: null,
          flushDraft,
        },
        formJson: { plan: "conflict" },
        navigateHome: vi.fn(async () => undefined),
        onSuccess: vi.fn(),
        planText: "Conflict plan",
        questionnaireJson: {},
        resumeTrackingAfterSubmitFailure: vi.fn(),
        stopTracking: vi.fn(),
        suspendTrackingForSubmit: vi.fn(),
        taskVersionState: {
          draftVersion: 9,
          finalVersion: 3,
        },
        leaseIdentity,
        taskId: "task-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 10,
            system_active_seconds: 8,
          },
        }),
      }),
    ).rejects.toBeInstanceOf(WorkflowDraftFlushBlockedError);

    expect(workflowApiMocks.submitWorkflowCommand).not.toHaveBeenCalled();
  });

  it("runs step completion through command submit and local cleanup order", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
    const stopTracking = vi.fn();
    const flushPendingTimerEvents = vi.fn(async () => undefined);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-step",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    const result = await runTerminalWorkflowCommand<{ next_view: string }>({
      commandId: "command-step",
      commandType: "TASK_PLAN_COMPLETE",
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      flushPendingTimerEvents,
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete",
      planText: "Step plan",
      resumeTrackingAfterFailure,
      stopTracking,
      suspendTracking,
      taskId: "task-test",
    });

    expect(result).toEqual({ next_view: "utility_questionnaire" });
    expect(flushPendingTimerEvents).toHaveBeenCalledTimes(1);
    expect(durableSyncMocks.flushTaskTimerEventQueue).not.toHaveBeenCalled();
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledWith(
      "task-test",
      {
        command_id: "command-step",
        command_type: "TASK_PLAN_COMPLETE",
        expected_final_version: 4,
        expected_task_work_artifact_id: "artifact-test",
        lease_identity: leaseIdentity,
        plan_text: "Step plan",
        self_reported_inactive_seconds: 0,
        timer_events: [],
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      },
      expect.objectContaining({
        operationLabel: "Submitting workflow command",
        signal: expect.any(AbortSignal),
        timeoutMs: 25_000,
      }),
    );
    expect(submittedWorkflowCommandPayloadAt()).not.toHaveProperty(
      "expected_draft_version",
    );
    expect(suspendTracking.mock.invocationCallOrder[0]).toBeLessThan(
      workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0],
    );
    expect(workflowApiMocks.submitWorkflowCommand.mock.invocationCallOrder[0]).toBeLessThan(
      clearLocalDraft.mock.invocationCallOrder[0],
    );
    expect(stopTracking).not.toHaveBeenCalled();
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
  });

  it("continues terminal submit when pre-submit timer flush does not settle", async () => {
    vi.useFakeTimers();
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
    const flushPendingTimerEvents = vi.fn(() => new Promise<never>(() => undefined));

    try {
      const mutation = runTerminalWorkflowCommand<{ next_view: string }>({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        flushPendingTimerEvents,
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
        timeoutMs: 25,
      });

      await vi.advanceTimersByTimeAsync(25);
      await expect(mutation).resolves.toEqual({ status: "ok" });
      expect(flushPendingTimerEvents).toHaveBeenCalledTimes(1);
      expect(suspendTracking).toHaveBeenCalledTimes(1);
      expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
      expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
      expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("consumes same-scope queued timer events and clears only included event ids after success", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockImplementationOnce(async () => {
      expect(suspendTracking).toHaveBeenCalledTimes(1);
      return [
        queuedTimerEvent("activity-included-1"),
        queuedTimerEvent("activity-included-2"),
      ];
    });
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-with-timers",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    await expect(
      runTerminalWorkflowCommand<{ next_view: string }>({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
      }),
    ).resolves.toEqual({ next_view: "utility_questionnaire" });

    const submittedPayload = submittedWorkflowCommandPayloadAt();
    expect(submittedPayload).toEqual(
      expect.objectContaining({
        timer_events: [
          expect.objectContaining({ client_event_id: "activity-included-1" }),
          expect.objectContaining({ client_event_id: "activity-included-2" }),
        ],
      }),
    );
    expect(suspendTracking.mock.invocationCallOrder[0]).toBeLessThan(
      durableSyncMocks.readQueuedTaskTimerEventsForCommand.mock.invocationCallOrder[0],
    );
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-included-1",
      "activity-included-2",
    ]);
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
  });

  it("submits terminal timer bundles with stable event identity and send-attempt metadata", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
	    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValueOnce([
	      {
	        id: "queue-row-1",
	        taskId: "task-test",
	        payload: {
	          activity_id: "00000000-0000-4000-8000-000000000101",
          client_event_id: "client-event-stable-1",
          client_id: "device-stable",
          client_occurred_at: "2026-05-10T12:01:00.000Z",
          client_sent_at: "2026-05-10T12:01:05.000Z",
          client_sequence: 42,
          client_session_id: "session-stable",
          event_type: "TASK_HEARTBEAT",
          lease_identity: leaseIdentity,
          raw_elapsed_seconds: 14,
          system_active_seconds: 11,
          task_work_artifact_id: "artifact-test",
        },
        enqueuedAt: "2026-05-10T12:01:00.000Z",
        clientTimestamp: "2026-05-10T12:01:00.000Z",
        clientSequence: 42,
      },
    ]);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-with-stable-timer",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    await expect(
      runTerminalWorkflowCommand<{ next_view: string }>({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
      }),
    ).resolves.toEqual({ next_view: "utility_questionnaire" });

    const submittedTimerEvent = (
      submittedWorkflowCommandPayloadAt() as {
        timer_events: Array<Record<string, unknown>>;
      }
    ).timer_events[0];
	    expect(submittedTimerEvent).toEqual(
	      expect.objectContaining({
	        activity_id: "00000000-0000-4000-8000-000000000101",
        client_event_id: "client-event-stable-1",
        client_id: "device-stable",
        client_occurred_at: "2026-05-10T12:01:00.000Z",
        client_sequence: 42,
        client_session_id: "session-stable",
        raw_elapsed_seconds: 14,
        system_active_seconds: 11,
        task_work_artifact_id: "artifact-test",
      }),
    );
    expect(submittedTimerEvent.client_sent_at).toEqual(expect.any(String));
    expect(submittedTimerEvent.client_sent_at).not.toBe("2026-05-10T12:01:05.000Z");
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "queue-row-1",
    ]);
  });

  it("submits stale timer diagnostics while omitting stale timer events from terminal commands", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
    const diagnosticId = "diagnostic:stale-current:timer_event_timestamp_invalid";
    durableSyncMocks.readTaskTimerTerminalBundleForCommand.mockResolvedValueOnce({
      degraded: {
        diagnostics: [
          {
            id: diagnosticId,
            diagnosticVersion: 1,
            eventId: "stale-current",
            issues: ["timer_event_timestamp_invalid"],
            observedAt: "2026-05-18T12:00:00.000Z",
            reason: "terminal_timer_timestamp_invalid",
            taskId: "task-test",
            taskWorkArtifactId: "artifact-test",
            clientDeviceId: "device-test",
            clientSessionId: "session-test",
            authenticatedUserId: "user-test",
          },
        ],
        malformedTimerEventCount: 1,
      },
      diagnosticIds: [diagnosticId],
      malformedTimerEventIds: ["stale-current"],
      timerEventIds: [],
      timerEvents: [],
    });
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-with-stale-diagnostic",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    await expect(
      runTerminalWorkflowCommand<{ next_view: string }>({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
      }),
    ).resolves.toEqual({ next_view: "utility_questionnaire" });

    expect(submittedWorkflowCommandPayloadAt()).toEqual(
      expect.objectContaining({
        malformed_timer_diagnostics: [
          {
            client_event_id: "stale-current",
            client_sequence: null,
            code: "timer_event_timestamp_invalid",
            event_type: null,
          },
        ],
        timer_events: [],
        timing_degradation_reason: "malformed_same_scope_timer_evidence",
        timing_evidence_degraded: true,
      }),
    );
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "stale-current",
    ]);
    expect(durableSyncMocks.clearTaskTimerIntegrityDiagnosticsById).toHaveBeenCalledWith([
      diagnosticId,
    ]);
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
  });

  it("refreshes stale terminal command client sent timestamps before replaying queued timers", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-05-10T12:00:00.000Z"));
    const clearLocalDraft = vi.fn(async () => undefined);
    const submitOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Step plan",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
    };
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-stale-sent-at"),
    ]);

    try {
      await runTerminalWorkflowCommand<{ next_view: string }>(submitOptions);
      vi.setSystemTime(new Date("2026-05-11T01:00:01.000Z"));
      await runTerminalWorkflowCommand<{ next_view: string }>(submitOptions);

      const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
        [string, { timer_events: Array<{ client_sent_at: string }> }]
      >;
      expect(commandCalls[0]?.[1].timer_events[0]?.client_sent_at).toBe(
        "2026-05-10T12:00:00.000Z",
      );
      expect(commandCalls[1]?.[1].timer_events[0]?.client_sent_at).toBe(
        "2026-05-11T01:00:01.000Z",
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("preserves queued timer events when a terminal command is rejected", async () => {
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValueOnce([
      queuedTimerEvent("activity-rejected"),
    ]);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-rejected-with-timer",
      detail: "Draft version conflict.",
      status: "rejected",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);

    await expect(
      runTerminalWorkflowCommand({
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Step plan",
        resumeTrackingAfterFailure,
        suspendTracking: vi.fn(),
        taskId: "task-test",
      }),
    ).rejects.toThrow("Draft version conflict.");

    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).not.toHaveBeenCalled();
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
  });

  it("does not block terminal commands when valid current-client timer work exists outside the current artifact", async () => {
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockImplementation(
      async (options?: unknown) => {
        const scanOptions = options as MockTimerQueueScanOptions | undefined;
        const inTerminalScope =
          scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId;
        return inTerminalScope
          ? {
              eventIds: [],
              pendingTimerEventCount: 0,
              scanErrors: [],
              scanFailed: false,
            }
          : {
              eventIds: ["outside-artifact-timer-event"],
              pendingTimerEventCount: 1,
              scanErrors: [],
              scanFailed: false,
            };
      },
    );
    durableSyncMocks.scanPendingWorkflowSyncWork.mockImplementation(
      async (options?: unknown) => {
        const scanOptions = options as MockWorkflowSyncScanOptions | undefined;
        const rawTimerScan = await scanOptions?.scanRawTimerEvents?.();
        const pendingRawTimerEventCount = rawTimerScan?.pendingTimerEventCount ?? 0;
        return {
          ...idlePendingWorkScan(),
          oldestPendingCreatedAt: pendingRawTimerEventCount > 0 ? 1 : null,
          pendingBatchCount: pendingRawTimerEventCount,
          pendingRawTimerEventCount,
          pendingTimerBatchCount: pendingRawTimerEventCount,
          status: pendingRawTimerEventCount > 0 ? "pending" : "idle",
        };
      },
    );

    await expect(
      requireTerminalWorkflowDurableSyncReady(undefined, preSubmitScope),
    ).resolves.toBeUndefined();

    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledTimes(1);
  });

  it("allows terminal preflight to continue when malformed timer work will be carried by the command bundle", async () => {
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockResolvedValueOnce({
      eventIds: [],
      malformedOwnedTimerEventCount: 1,
      malformedTimerEventCount: 1,
      malformedUnknownOwnerTimerEventCount: 0,
      pendingTimerEventCount: 0,
      scanErrors: [],
      scanFailed: false,
    });
    durableSyncMocks.scanPendingWorkflowSyncWork.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockWorkflowSyncScanOptions | undefined;
        await scanOptions?.scanRawTimerEvents?.();
        return idlePendingWorkScan();
      },
    );

    await expect(
      requireTerminalWorkflowDurableSyncReady(undefined, preSubmitScope),
    ).resolves.toBeUndefined();

    expect(durableSyncMocks.scanPendingTaskTimerEventQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: preSubmitScope,
      }),
    );
  });

  it("blocks terminal preflight when a draft conflict is known", async () => {
    durableSyncMocks.scanPendingWorkflowSyncWork.mockResolvedValueOnce(
      idlePendingWorkScan(),
    );

    await expect(
      requireTerminalWorkflowDurableSyncReady(undefined, preSubmitScope, {
        draftConflict: true,
      }),
    ).rejects.toBeInstanceOf(WorkflowPendingDurableSyncBlockedError);
  });

  it("preserves terminal command mode on durable preflight blockers", async () => {
    durableSyncMocks.scanPendingWorkflowSyncWork.mockResolvedValueOnce({
      ...idlePendingWorkScan(),
      batches: [
        {
          activityIds: ["activity-support"],
          attemptCount: 1,
          batchId: "timer-support",
          clientDeviceId: "device-test",
          clientSessionId: "session-test",
          createdAt: 1,
          eventCount: 1,
          failureCause: "support_required",
          idempotencyKey: "timer-support-key",
          kind: "timer",
          lastAttemptAt: 1,
          rawElapsedSeconds: 1,
          resolutionKind: "support_required",
          schemaVersion: 1,
          status: "blocked",
          systemActiveSeconds: 1,
          taskId: "task-test",
          taskWorkArtifactId: "artifact-test",
          updatedAt: 1,
        },
      ],
      blockedBatchCount: 1,
      failedBatchCount: 1,
      pendingTimerBatchCount: 1,
      status: "blocked",
    });

    const durableSyncPromise = requireTerminalWorkflowDurableSyncReady(
      undefined,
      preSubmitScope,
      {
        commandMode: "release",
      },
    );

    await expect(durableSyncPromise).rejects.toMatchObject({
      name: "WorkflowPendingDurableSyncBlockedError",
      preflightResult: expect.objectContaining({
        commandMode: "release",
        outcome: "unsafe_local_work_blocked",
      }),
    });
  });

  it("scopes terminal command timer replay and recovery cleanup to included events", async () => {
    vi.useFakeTimers();
    const clearLocalDraft = vi.fn(async () => undefined);
    const suspendTracking = vi.fn();
    const resumeTrackingAfterFailure = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand
      .mockResolvedValueOnce([
        {
          id: "activity-active",
          taskId: "task-test",
	          payload: {
	            activity_id: "00000000-0000-4000-8000-000000000202",
	            client_event_id: "activity-active",
	            client_id: "device-test",
	            client_occurred_at: "2026-05-10T12:00:00.000Z",
	            client_sequence: 1,
	            client_session_id: "session-test",
	            event_type: "TASK_STARTED",
            lease_identity: leaseIdentity,
            raw_elapsed_seconds: 4,
            system_active_seconds: 3,
            task_work_artifact_id: "artifact-test",
          },
          enqueuedAt: "2026-05-10T12:00:00.000Z",
          clientTimestamp: "2026-05-10T12:00:00.000Z",
          clientSequence: 1,
        },
      ]);
    workflowApiMocks.submitWorkflowCommand.mockImplementationOnce(
      () => new Promise<never>(() => undefined),
    );
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: "command-recovered",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    try {
      const resultPromise = runTerminalWorkflowCommand<{ next_view: string }>({
        commandId: "command-recovered",
        commandType: "TASK_PLAN_COMPLETE",
        draftSync: {
          clearLocalDraft,
          draftState: null,
        },
        expectedDraftVersion: 11,
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "step_complete",
        planText: "Recovered step plan",
        resumeTrackingAfterFailure,
        suspendTracking,
        taskId: "task-test",
        timeoutMs: 25,
      });

      await vi.advanceTimersByTimeAsync(25);
      await expect(resultPromise).resolves.toEqual({ next_view: "utility_questionnaire" });

      expect(durableSyncMocks.readTaskTimerTerminalBundleForCommand).toHaveBeenNthCalledWith(1, {
        clientIdentity: {
          authenticatedUserId: "user-test",
          clientDeviceId: "device-test",
          clientSessionId: "session-test",
        },
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
      });
      expect(durableSyncMocks.readTaskTimerTerminalBundleForCommand).toHaveBeenCalledTimes(1);
      expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledWith(
        "task-test",
        expect.objectContaining({
          timer_events: [
	            {
	              activity_id: "00000000-0000-4000-8000-000000000202",
	              client_event_id: "activity-active",
	              client_id: "device-test",
	              client_occurred_at: "2026-05-10T12:00:00.000Z",
	              client_sent_at: expect.any(String),
	              client_sequence: 1,
	              client_session_id: "session-test",
              event_type: "TASK_STARTED",
              raw_elapsed_seconds: 4,
              system_active_seconds: 3,
              task_work_artifact_id: "artifact-test",
            },
          ],
        }),
        expect.objectContaining({
          operationLabel: "Submitting workflow command",
          signal: expect.any(AbortSignal),
          timeoutMs: 25_000,
        }),
      );
      expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
        "activity-active",
      ]);
      expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("times out terminal workflow commands that do not settle", async () => {
    vi.useFakeTimers();
    const resumeTrackingAfterFailure = vi.fn();
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-timeout",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: "command-timeout",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);
    const mutation = runTerminalWorkflowCommand({
      commandId: "command-timeout",
      commandType: "TASK_PLAN_COMPLETE",
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete",
      planText: "Timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    });

    const timeoutExpectation = expect(mutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(11_000);

    await timeoutExpectation;
    await expect(mutation).rejects.toThrow(
      "The workflow action or server status check did not finish within 1 second. Refresh workflow status before trying again.",
    );
    const statusPollCountAfterBoundedRecovery =
      workflowApiMocks.getWorkflowCommandStatus.mock.calls.length;
    await vi.advanceTimersByTimeAsync(30_000);
    expect(workflowApiMocks.getWorkflowCommandStatus).toHaveBeenCalledTimes(
      statusPollCountAfterBoundedRecovery,
    );
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("keeps tracking suspended while a final submit command is unresolved", async () => {
    vi.useFakeTimers();
    const resumeTrackingAfterFailure = vi.fn();
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-final-submit-timeout",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: "command-final-submit-timeout",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);
    const mutation = runTerminalWorkflowCommand({
      commandId: "command-final-submit-timeout",
      commandType: "TASK_SUBMIT",
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      formJson: {},
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "final_submit",
      planText: "Final timeout plan",
      questionnaireJson: { complete: true },
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    });

    const timeoutExpectation = expect(mutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(11_000);

    await timeoutExpectation;
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("keeps tracking suspended while a pre-existing final submit command is unresolved", async () => {
    vi.useFakeTimers();
    const commandId = "command-final-submit-pre-existing-timeout";
    const resumeTrackingAfterFailure = vi.fn();
    const contentFingerprint = terminalWorkflowCommandCurrentContentFingerprint({
      commandType: "TASK_SUBMIT",
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      formJson: {},
      planText: "Final timeout plan",
      questionnaireJson: { complete: true },
    });
    await saveTerminalWorkflowCommandJournalRecord({
      ...durableSyncMocks.ensureClientIdentity(),
      absenceConfirmedAt: null,
      checkedAt: null,
      cleanup: {},
      commandId,
      commandPayload: null,
      commandType: "TASK_SUBMIT",
      contentFingerprint,
      includedTimerDiagnosticIds: [],
      includedTimerEventIds: [],
      lastProjection: { checkedAt: "2026-05-10T12:00:00.000Z", status: "running" },
      materialFingerprint: "fp-existing",
      schemaVersion: TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION,
      sentAt: "2026-05-10T12:00:00.000Z",
      status: "pending",
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
      updatedAt: "2026-05-10T12:00:00.000Z",
    });
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    try {
      const mutation = runTerminalWorkflowCommand({
        commandId,
        commandType: "TASK_SUBMIT",
        draftSync: {
          clearLocalDraft: vi.fn(async () => undefined),
          draftState: null,
        },
        expectedFinalVersion: 4,
        expectedTaskWorkArtifactId: "artifact-test",
        formJson: {},
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 22,
            system_active_seconds: 20,
          },
        }),
        leaseIdentity,
        mode: "final_submit",
        planText: "Final timeout plan",
        questionnaireJson: { complete: true },
        resumeTrackingAfterFailure,
        suspendTracking: vi.fn(),
        taskId: "task-test",
        timeoutMs: 25,
      });

      const timeoutExpectation = expect(mutation).rejects.toBeInstanceOf(
        WorkflowTerminalActionTimeoutError,
      );
      await vi.advanceTimersByTimeAsync(11_000);
      await timeoutExpectation;
      expect(workflowApiMocks.submitWorkflowCommand).not.toHaveBeenCalled();
      expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("recovers an unresolved command before sending a changed-payload retry", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000301";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID")
      .mockReturnValueOnce(commandId)
      .mockReturnValueOnce("00000000-0000-4000-8000-000000000302");
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    durableSyncMocks.readQueuedTaskTimerEventsForCommand
      .mockResolvedValueOnce([queuedTimerEvent("activity-original")])
      .mockResolvedValueOnce([
        queuedTimerEvent("activity-original"),
        queuedTimerEvent("activity-new-after-timeout"),
      ]);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;
    window.sessionStorage.clear();
    sessionBrowserStorage.clear();

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(
      runTerminalWorkflowCommand({
        ...baseOptions,
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 999,
            system_active_seconds: 888,
          },
        }),
      }),
    ).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(submittedWorkflowCommandPayloadAt()).toEqual(
      expect.objectContaining({
        command_id: commandId,
        timer_events: [
          expect.objectContaining({ client_event_id: "activity-original" }),
        ],
      }),
    );
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-original",
    ]);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("polls command status with bounded request timeout options", async () => {
    vi.useFakeTimers();
    const resumeTrackingAfterFailure = vi.fn();
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-status-options",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: "command-status-options",
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const mutation = runTerminalWorkflowCommand<{ next_view: string }>({
      commandId: "command-status-options",
      commandType: "TASK_PLAN_COMPLETE",
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete",
      planText: "Status options plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
    });

    await vi.advanceTimersByTimeAsync(1_000);
    await expect(mutation).resolves.toEqual({ next_view: "utility_questionnaire" });

    expect(workflowApiMocks.getWorkflowCommandStatus).toHaveBeenCalledWith(
      "task-test",
      "command-status-options",
      expect.objectContaining({
        operationLabel: "Checking workflow command status",
        signal: expect.any(AbortSignal),
        timeoutMs: 5_000,
      }),
    );
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("recovers the stored unresolved terminal command id after a local timeout", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000099";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-timeout"),
    ]);
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };

    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;
    await expect(timeoutMutation).rejects.toThrow(
      "The workflow action or server status check did not finish within 1 second. Refresh workflow status before trying again.",
    );
    await expect(timeoutMutation).rejects.not.toThrow(
      /stable internet|cannot connect to the internet/i,
    );

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string; timer_events: Array<{ client_sent_at: string }> }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(commandCalls[0]?.[1].command_id).toBe(commandId);
    const firstClientSentAt = commandCalls[0]?.[1].timer_events[0]?.client_sent_at;
    expect(firstClientSentAt).toEqual(expect.any(String));
    expect(firstClientSentAt).not.toBe("2026-05-10T12:00:00.000Z");
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-timeout",
    ]);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("cleans completed unresolved terminal commands during status refresh recovery", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000109";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-refresh-recovery"),
    ]);
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };

    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;
    window.sessionStorage.clear();
    sessionBrowserStorage.clear();

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(
      recoverCompletedTerminalWorkflowCommandsForTask({
        clearLocalDraft,
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
      }),
    ).resolves.toEqual([
      {
        commandId,
        commandType: "TASK_PLAN_COMPLETE",
        effects: {
          clearsIncludedTimerEvents: true,
          clearsLocalDraft: true,
          finalizesWorkflow: false,
          refreshesCurrentWorkflow: true,
          returnsToDashboard: false,
          stopsTimerTracking: false,
        },
        result: { next_view: "utility_questionnaire" },
        taskWorkArtifactId: "artifact-test",
      },
    ]);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-refresh-recovery",
    ]);
    expect(
      durableSyncMocks.cleanupAcceptedTaskTimerEventBatchesForScope,
    ).toHaveBeenCalledWith({
      clientIdentity: expect.objectContaining({
        authenticatedUserId: "user-test",
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
      }),
      scope: {
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
      },
    });
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);

    await expect(
      recoverCompletedTerminalWorkflowCommandsForTask({
        clearLocalDraft,
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
      }),
    ).resolves.toEqual([]);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("retries included timer cleanup when completed command cleanup partially fails", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000109";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-partial-cleanup"),
    ]);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand({
      commandType: "TASK_PLAN_COMPLETE",
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete",
      planText: "Partial cleanup plan",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    });
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;

    durableSyncMocks.clearQueuedTaskTimerEventsById.mockRejectedValueOnce(
      new Error("IndexedDB delete failed"),
    );
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await recoverCompletedTerminalWorkflowCommandsForTask({
      clearLocalDraft,
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
    });
    await recoverCompletedTerminalWorkflowCommandsForTask({
      clearLocalDraft,
      taskId: "task-test",
      taskWorkArtifactId: "artifact-test",
    });

    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledTimes(2);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenNthCalledWith(1, [
      "activity-partial-cleanup",
    ]);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenNthCalledWith(2, [
      "activity-partial-cleanup",
    ]);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("applies reviewer release effects during status refresh recovery", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000110";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const stopTracking = vi.fn();
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-reviewer-release"),
    ]);

    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand({
      commandType: "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
      decision: "declined_prior_care",
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      finalizesWorkflow: (result) =>
        Boolean((result as { task_released?: boolean }).task_released),
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "release",
      planText: "",
      resumeTrackingAfterFailure: vi.fn(),
      stopTracking: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    });
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { task_released: true },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(
      recoverCompletedTerminalWorkflowCommandsForTask({
        clearLocalDraft,
        stopTracking,
        taskId: "task-test",
        taskWorkArtifactId: "artifact-test",
      }),
    ).resolves.toEqual([
      {
        commandId,
        commandType: "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
        effects: {
          clearsIncludedTimerEvents: true,
          clearsLocalDraft: true,
          finalizesWorkflow: true,
          refreshesCurrentWorkflow: false,
          returnsToDashboard: true,
          stopsTimerTracking: true,
        },
        result: { task_released: true },
        taskWorkArtifactId: "artifact-test",
      },
    ]);
    expect(stopTracking).toHaveBeenCalledTimes(1);
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-reviewer-release",
    ]);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("recovers the stored unresolved terminal command id after a retryable submit timeout", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000199";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "API timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };

    workflowApiMocks.submitWorkflowCommand.mockRejectedValueOnce(
      new ApiError(0, "Submitting workflow command timed out.", null, {
        retryable: true,
        timedOut: true,
      }),
    );
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(commandCalls[0]?.[1].command_id).toBe(commandId);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("preserves unresolved command state when the first recovery status check is 404", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000281";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "First 404 is not final",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    durableSyncMocks.readQueuedTaskTimerEventsForCommand.mockResolvedValue([
      queuedTimerEvent("activity-first-404"),
    ]);
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus
      .mockRejectedValueOnce(new ApiError(404, "Workflow command not found."))
      .mockResolvedValue({
        command_id: commandId,
        status: "running",
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;

    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValueOnce({
      command_id: commandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-first-404",
    ]);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("abandons a missing command before submitting changed content with a fresh id", async () => {
    vi.useFakeTimers();
    const firstCommandId = "00000000-0000-4000-8000-000000000282";
    const secondCommandId = "00000000-0000-4000-8000-000000000284";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID")
      .mockReturnValueOnce(firstCommandId)
      .mockReturnValueOnce(secondCommandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Original absent snapshot command",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand.mockRejectedValueOnce(
      new ApiError(0, "Submitting workflow command timed out.", null, {
        retryable: true,
        timedOut: true,
      }),
    );
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );

    const lostSubmit = runTerminalWorkflowCommand(baseOptions);
    const lostSubmitExpectation = expect(lostSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await lostSubmitExpectation;

    await expect(
      runTerminalWorkflowCommand({
        ...baseOptions,
        planText: "Changed after confirmed absence",
      }),
    ).resolves.toEqual({ status: "ok" });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    const abandonCalls = workflowApiMocks.abandonWorkflowCommand.mock.calls as unknown as Array<
      [string, string]
    >;
    expect(workflowApiMocks.abandonWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(abandonCalls[0]?.[1]).toBe(firstCommandId);
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[0]?.[1].command_id).toBe(firstCommandId);
    expect(commandCalls[1]?.[1].command_id).toBe(secondCommandId);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(2);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("starts a fresh command when only timer material changed after bounded absence confirmation", async () => {
    vi.useFakeTimers();
    const firstCommandId = "00000000-0000-4000-8000-000000000283";
    const secondCommandId = "00000000-0000-4000-8000-000000000285";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID")
      .mockReturnValueOnce(firstCommandId)
      .mockReturnValueOnce(secondCommandId);
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Original absent command",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand.mockRejectedValueOnce(
      new ApiError(0, "Submitting workflow command timed out.", null, {
        retryable: true,
        timedOut: true,
      }),
    ).mockResolvedValueOnce({
      command_id: secondCommandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );

    const lostSubmit = runTerminalWorkflowCommand(baseOptions);
    const lostSubmitExpectation = expect(lostSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await lostSubmitExpectation;

    await expect(
      runTerminalWorkflowCommand({
        ...baseOptions,
        getTimerSnapshot: () => ({
          timer_snapshot: {
            raw_elapsed_seconds: 23,
            system_active_seconds: 20,
          },
        }),
      }),
    ).resolves.toEqual({ next_view: "utility_questionnaire" });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string; timer_snapshot: { raw_elapsed_seconds: number } }]
    >;
    const abandonCalls = workflowApiMocks.abandonWorkflowCommand.mock.calls as unknown as Array<
      [string, string]
    >;
    expect(workflowApiMocks.abandonWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(abandonCalls[0]?.[1]).toBe(firstCommandId);
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[0]?.[1].command_id).toBe(firstCommandId);
    expect(commandCalls[1]?.[1].command_id).toBe(secondCommandId);
    expect(commandCalls[1]?.[1].timer_snapshot.raw_elapsed_seconds).toBe(23);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(2);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("recovers if the original command completes during abandon recovery", async () => {
    vi.useFakeTimers();
    const firstCommandId = "00000000-0000-4000-8000-000000000286";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(firstCommandId);
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Original absent command completed during abandon",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand.mockRejectedValueOnce(
      new ApiError(0, "Submitting workflow command timed out.", null, {
        retryable: true,
        timedOut: true,
      }),
    );
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );
    workflowApiMocks.abandonWorkflowCommand.mockResolvedValueOnce({
      command_id: firstCommandId,
      status: "completed",
      result: { next_view: "utility_questionnaire" },
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.abandonWorkflowCommand>>);

    const lostSubmit = runTerminalWorkflowCommand(baseOptions);
    const lostSubmitExpectation = expect(lostSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await lostSubmitExpectation;

    await expect(
      runTerminalWorkflowCommand({
        ...baseOptions,
        planText: "Changed local command after absence",
      }),
    ).resolves.toEqual({ next_view: "utility_questionnaire" });

    const abandonCalls = workflowApiMocks.abandonWorkflowCommand.mock.calls as unknown as Array<
      [string, string]
    >;
    expect(workflowApiMocks.abandonWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(abandonCalls[0]?.[1]).toBe(firstCommandId);
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("blocks a changed-payload retry while unresolved command recovery is inconclusive", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000284";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const flushPendingTimerEvents = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      flushPendingTimerEvents,
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Original unresolved command",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockResolvedValue({
      command_id: commandId,
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const timeoutMutation = runTerminalWorkflowCommand(baseOptions);
    const timeoutExpectation = expect(timeoutMutation).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(25);
    await vi.advanceTimersByTimeAsync(11_000);
    await timeoutExpectation;

    const changedRetry = runTerminalWorkflowCommand({
      ...baseOptions,
      planText: "Changed while unresolved",
    });
    const changedRetryExpectation = expect(changedRetry).rejects.toBeInstanceOf(
      WorkflowTerminalCommandRecoveryBlockedError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await changedRetryExpectation;

    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(1);
    expect(flushPendingTimerEvents).toHaveBeenCalledTimes(2);
    expect(randomUUIDSpy).toHaveBeenCalledTimes(1);
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("retries a same-fingerprint command with the same id after bounded absence confirmation", async () => {
    vi.useFakeTimers();
    const firstCommandId = "00000000-0000-4000-8000-000000000291";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(firstCommandId);
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Retry after lost submit",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    const aliasEventId = "00000000-0000-4000-8000-000000000292";
    const aliasEvent = queuedTimerEvent(aliasEventId);
    const { activity_id: _activityId, ...clientAliasPayload } = aliasEvent.payload;
    const { client_event_id: _clientEventId, ...activityAliasPayload } = aliasEvent.payload;
    const secondEvent = queuedTimerEvent("activity-retry-after-not-found-2");
    durableSyncMocks.readQueuedTaskTimerEventsForCommand
      .mockResolvedValueOnce([
        {
          ...aliasEvent,
          payload: { ...clientAliasPayload, activity_id: null },
        },
        secondEvent,
      ])
      .mockResolvedValue([
        secondEvent,
        {
          ...aliasEvent,
          payload: { ...activityAliasPayload, client_event_id: null },
        },
      ]);
    workflowApiMocks.submitWorkflowCommand
      .mockRejectedValueOnce(
        new ApiError(0, "Submitting workflow command timed out.", null, {
          retryable: true,
          timedOut: true,
        }),
      )
      .mockResolvedValueOnce({
        command_id: firstCommandId,
        status: "completed",
        result: { next_view: "utility_questionnaire" },
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );

    const lostSubmit = runTerminalWorkflowCommand(baseOptions);
    const lostSubmitExpectation = expect(lostSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await lostSubmitExpectation;

    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[0]?.[1].command_id).toBe(firstCommandId);
    expect(commandCalls[1]?.[1].command_id).toBe(firstCommandId);
    expect(durableSyncMocks.clearQueuedTaskTimerEventsById).toHaveBeenCalledWith([
      "activity-retry-after-not-found-2",
      aliasEventId,
    ]);
    expect(resumeTrackingAfterFailure).toHaveBeenCalledTimes(1);
    expect(randomUUIDSpy).toHaveBeenCalled();
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("retries legacy absent journal records without a content fingerprint by material", async () => {
    vi.useFakeTimers();
    const commandId = "00000000-0000-4000-8000-000000000295";
    const randomUUIDSpy = vi.spyOn(crypto, "randomUUID").mockReturnValue(commandId);
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Legacy journal retry",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand
      .mockRejectedValueOnce(
        new ApiError(0, "Submitting workflow command timed out.", null, {
          retryable: true,
          timedOut: true,
        }),
      )
      .mockResolvedValueOnce({
        command_id: commandId,
        status: "completed",
        result: { next_view: "utility_questionnaire" },
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );

    const lostSubmit = runTerminalWorkflowCommand(baseOptions);
    const lostSubmitExpectation = expect(lostSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await lostSubmitExpectation;

    for (const store of idbStores.maps) {
      for (const [key, value] of store.entries()) {
        if (
          typeof key === "string" &&
          typeof value === "object" &&
          value !== null &&
          (value as { commandId?: string }).commandId === commandId
        ) {
          const { contentFingerprint: _contentFingerprint, ...legacyRecord } =
            value as Record<string, unknown>;
          store.set(key, legacyRecord);
        }
      }
    }

    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[1]?.[1].command_id).toBe(commandId);
    expect(randomUUIDSpy).toHaveBeenCalled();
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("does not reuse an absent command id across authenticated users", async () => {
    vi.useFakeTimers();
    const firstCommandId = "00000000-0000-4000-8000-000000000293";
    const secondCommandId = "00000000-0000-4000-8000-000000000294";
    const randomUUIDSpy = vi
      .spyOn(crypto, "randomUUID")
      .mockReturnValueOnce(firstCommandId)
      .mockReturnValueOnce(secondCommandId);
    let authenticatedUserId = "user-test";
    durableSyncMocks.ensureClientIdentity.mockImplementation(() => ({
      authenticatedUserId,
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
    }));
    const baseOptions = {
      commandType: "TASK_PLAN_COMPLETE" as const,
      draftSync: {
        clearLocalDraft: vi.fn(async () => undefined),
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete" as const,
      planText: "Same browser different user",
      resumeTrackingAfterFailure: vi.fn(),
      suspendTracking: vi.fn(),
      taskId: "task-test",
      timeoutMs: 25,
    };
    workflowApiMocks.submitWorkflowCommand
      .mockRejectedValueOnce(
        new ApiError(0, "Submitting workflow command timed out.", null, {
          retryable: true,
          timedOut: true,
        }),
      )
      .mockResolvedValueOnce({
        command_id: secondCommandId,
        status: "completed",
        result: { next_view: "utility_questionnaire" },
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus.mockRejectedValue(
      new ApiError(404, "Workflow command not found."),
    );

    const firstUserSubmit = runTerminalWorkflowCommand(baseOptions);
    const firstUserExpectation = expect(firstUserSubmit).rejects.toBeInstanceOf(
      WorkflowTerminalActionTimeoutError,
    );
    await vi.advanceTimersByTimeAsync(11_000);
    await firstUserExpectation;

    authenticatedUserId = "user-other";
    await expect(runTerminalWorkflowCommand(baseOptions)).resolves.toEqual({
      next_view: "utility_questionnaire",
    });

    const commandCalls = workflowApiMocks.submitWorkflowCommand.mock.calls as unknown as Array<
      [string, { command_id: string }]
    >;
    expect(workflowApiMocks.submitWorkflowCommand).toHaveBeenCalledTimes(2);
    expect(commandCalls[0]?.[1].command_id).toBe(firstCommandId);
    expect(commandCalls[1]?.[1].command_id).toBe(secondCommandId);
    expect(randomUUIDSpy).toHaveBeenCalled();
    randomUUIDSpy.mockRestore();
    vi.useRealTimers();
  });

  it("recovers a retryable command status timeout through bounded status recovery", async () => {
    vi.useFakeTimers();
    const clearLocalDraft = vi.fn(async () => undefined);
    const resumeTrackingAfterFailure = vi.fn();
    workflowApiMocks.submitWorkflowCommand.mockResolvedValueOnce({
      command_id: "command-status-timeout",
      status: "running",
    } as unknown as Awaited<ReturnType<typeof workflowApiMocks.submitWorkflowCommand>>);
    workflowApiMocks.getWorkflowCommandStatus
      .mockRejectedValueOnce(
        new ApiError(0, "Checking workflow command status timed out.", null, {
          retryable: true,
          timedOut: true,
        }),
      )
      .mockResolvedValueOnce({
        command_id: "command-status-timeout",
        status: "completed",
        result: { next_view: "utility_questionnaire" },
      } as unknown as Awaited<ReturnType<typeof workflowApiMocks.getWorkflowCommandStatus>>);

    const mutation = runTerminalWorkflowCommand<{ next_view: string }>({
      commandId: "command-status-timeout",
      commandType: "TASK_PLAN_COMPLETE",
      draftSync: {
        clearLocalDraft,
        draftState: null,
      },
      expectedDraftVersion: 11,
      expectedFinalVersion: 4,
      expectedTaskWorkArtifactId: "artifact-test",
      getTimerSnapshot: () => ({
        timer_snapshot: {
          raw_elapsed_seconds: 22,
          system_active_seconds: 20,
        },
      }),
      leaseIdentity,
      mode: "step_complete",
      planText: "Status timeout plan",
      resumeTrackingAfterFailure,
      suspendTracking: vi.fn(),
      taskId: "task-test",
    });

    await vi.advanceTimersByTimeAsync(1_000);
    await expect(mutation).resolves.toEqual({ next_view: "utility_questionnaire" });

    expect(workflowApiMocks.getWorkflowCommandStatus).toHaveBeenNthCalledWith(
      2,
      "task-test",
      "command-status-timeout",
      expect.objectContaining({
        operationLabel: "Recovering workflow command status",
        timeoutMs: 5_000,
      }),
    );
    expect(clearLocalDraft).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterFailure).not.toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("passes pre-submit scope to durable scans so unrelated durable work is ignored", async () => {
    durableSyncMocks.scanPendingTaskTimerEventQueue.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockTimerQueueScanOptions | undefined;
        return scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId
          ? {
              eventIds: [],
              pendingTimerEventCount: 0,
              scanErrors: [],
              scanFailed: false,
            }
          : {
              eventIds: ["unrelated-timer-event"],
              pendingTimerEventCount: 1,
              scanErrors: [],
              scanFailed: false,
            };
      },
    );
    durableSyncMocks.scanPendingWorkflowSyncWork.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockWorkflowSyncScanOptions | undefined;
        const rawTimerScan = await scanOptions?.scanRawTimerEvents?.();
        return scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId &&
          rawTimerScan?.pendingTimerEventCount === 0
          ? idlePendingWorkScan()
          : pendingDraftWorkScan();
      },
    );

    await expect(requireWorkflowDurableSyncComplete(preSubmitScope)).resolves.toBeUndefined();

    expect(durableSyncMocks.flushTaskTimerEventQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: preSubmitScope,
      }),
    );
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
    expect(durableSyncMocks.scanPendingTaskTimerEventQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        scope: preSubmitScope,
      }),
    );
  });

  it("forwards durable pre-submit scope after flushing pending events", async () => {
    const flushPendingEvents = vi.fn(async () => undefined);
    durableSyncMocks.scanPendingWorkflowSyncWork.mockImplementationOnce(
      async (options?: unknown) => {
        const scanOptions = options as MockWorkflowSyncScanOptions | undefined;
        return scanOptions?.scope?.taskId === preSubmitScope.taskId &&
          scanOptions.scope.taskWorkArtifactId === preSubmitScope.taskWorkArtifactId
          ? idlePendingWorkScan()
          : pendingDraftWorkScan();
      },
    );

    await expect(
      flushAndRequireWorkflowDurableSyncComplete(flushPendingEvents, preSubmitScope),
    ).resolves.toBeUndefined();

    expect(flushPendingEvents).toHaveBeenCalledTimes(1);
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
  });

  it("uses a durable sync pre-submit policy error for pending draft work", async () => {
    durableSyncMocks.scanPendingWorkflowSyncWork.mockResolvedValueOnce(
      pendingDraftWorkScan(),
    );

    const durableSyncPromise = requireWorkflowDurableSyncComplete(preSubmitScope);
    await expect(durableSyncPromise).rejects.toBeInstanceOf(
      WorkflowPendingDurableSyncBlockedError,
    );
    await expect(durableSyncPromise).rejects.toMatchObject({
      name: "WorkflowPendingDurableSyncBlockedError",
      policy: "draft_and_timer",
      pendingWork: expect.objectContaining({
        pendingDraftBatchCount: 1,
      }),
    });
    expect(durableSyncMocks.scanPendingWorkflowSyncWork).toHaveBeenCalledWith(
      expect.objectContaining({
        includeDraftCaches: true,
        scope: preSubmitScope,
      }),
    );
  });
});
