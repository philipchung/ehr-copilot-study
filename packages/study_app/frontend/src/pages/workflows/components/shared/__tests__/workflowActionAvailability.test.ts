import { beforeEach, describe, expect, it, vi } from "vitest";

const workflowSyncQueueMocks = vi.hoisted(() => ({
  drainDurableWorkflowSyncQueues: vi.fn(),
  retryWorkflowSyncBatch: vi.fn(),
}));
const taskTimerEventQueueMocks = vi.hoisted(() => ({
  scanPendingTaskTimerEventQueue: vi.fn(async () => ({
    eventIds: [],
    pendingTimerEventCount: 0,
    scanErrors: [],
    scanFailed: false,
  })),
}));

vi.mock("../../../../../stores/workflowSyncQueue", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("../../../../../stores/workflowSyncQueue")>();
  return {
    ...actual,
    drainDurableWorkflowSyncQueues:
      workflowSyncQueueMocks.drainDurableWorkflowSyncQueues,
    retryWorkflowSyncBatch: workflowSyncQueueMocks.retryWorkflowSyncBatch,
  };
});

vi.mock("../../../../../stores/taskTimerEventQueue", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("../../../../../stores/taskTimerEventQueue")>();
  return {
    ...actual,
    scanPendingTaskTimerEventQueue:
      taskTimerEventQueueMocks.scanPendingTaskTimerEventQueue,
  };
});

import { ApiError } from "../../../../../api/client";
import { scanPendingTaskTimerEventQueue } from "../../../../../stores/taskTimerEventQueue";
import {
  drainDurableWorkflowSyncQueues,
  retryWorkflowSyncBatch,
} from "../../../../../stores/workflowSyncQueue";
import {
  WorkflowDraftFlushBlockedError,
  WorkflowDurableSyncScanFailedError,
  WorkflowPendingDurableSyncBlockedError,
  WorkflowPendingTimerSyncBlockedError,
  type TerminalWorkflowCommandRecoveryDescriptor,
  type WorkflowDraftFlushResult,
} from "../workflowCoordinatorShared";
import {
  buildLocalSyncAttentionState,
  buildWorkflowActionAvailability,
  firstWorkflowActionBlocker,
  isWorkflowAvailabilityDialogBlocker,
  shouldShowExplicitWorkflowActionBlockerDialog,
  shouldShowLocalSyncAttentionModal,
  shouldShowWorkflowActionBlockerDialog,
  terminalActionPendingBlocker,
  terminalWorkflowCommandJournalBlocker,
  workflowEditBlockerCopy,
  workflowActionBlockerDialogKey,
  workflowActionBlockerFromError,
} from "../workflowActionAvailability";

describe("workflowActionAvailability", () => {
  beforeEach(() => {
    vi.mocked(drainDurableWorkflowSyncQueues).mockClear();
    vi.mocked(retryWorkflowSyncBatch).mockClear();
    vi.mocked(scanPendingTaskTimerEventQueue).mockClear();
  });

  it("blocks workflow actions while offline", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: false,
      draftSync: { conflict: null },
    });

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker?.code).toBe("offline");
    expect(availability.primaryBlocker?.message).toBe(
      "Your browser is offline. Study App has not confirmed local workflow changes on the server. Reconnect to the internet before submitting workflow progress.",
    );
  });

  it("offers terminal command retry for not-found recovery when supplied", () => {
    const refreshStatus = vi.fn();
    const retry = vi.fn();
    const blocker = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      terminalCommandJournal: {
        activeRecords: [],
        notFoundCount: 1,
        pendingCount: 0,
        scanErrors: [],
        scanFailed: false,
        status: "not_found",
        unreachableCount: 0,
      },
      syncResolutionActions: {
        refresh: refreshStatus,
        retryTerminalCommand: retry,
      },
    }).primaryBlocker;

    expect(blocker?.code).toBe("terminal_command_recovery_not_found");
    expect(blocker?.actions?.map((action) => action.label)).toEqual([
      "Try again",
      "Refresh status",
    ]);
    blocker?.actions?.find((action) => action.label === "Try again")?.onClick();
    expect(retry).toHaveBeenCalled();
  });

  it("always offers refresh status for terminal journal recovery blockers", () => {
    const blocker = terminalWorkflowCommandJournalBlocker({
      activeRecords: [],
      notFoundCount: 0,
      pendingCount: 1,
      scanErrors: [],
      scanFailed: false,
      status: "pending",
      unreachableCount: 0,
    });

    expect(blocker?.actions?.map((action) => [action.id, action.label])).toEqual([
      ["refresh_status", "Refresh status"],
    ]);
  });

  it("uses the selected terminal command descriptor when journal statuses are mixed", () => {
    const pendingRecord: TerminalWorkflowCommandRecoveryDescriptor["record"] = {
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
    const descriptor: TerminalWorkflowCommandRecoveryDescriptor = {
      canRefresh: true,
      canRetrySavedCommand: false,
      canSubmitCurrentVersion: false,
      commandId: pendingRecord.commandId,
      commandType: pendingRecord.commandType,
      projectionStatus: null,
      record: pendingRecord,
      recoveryKind: "pending_server_resolution",
    };
    const blocker = terminalWorkflowCommandJournalBlocker(
      {
        activeRecords: [pendingRecord],
        notFoundCount: 1,
        pendingCount: 1,
        scanErrors: [],
        scanFailed: false,
        status: "not_found",
        unreachableCount: 0,
      },
      { descriptor },
    );

    expect(blocker?.code).toBe("terminal_command_recovery_pending");
    expect(blocker?.actions?.map((action) => [action.id, action.label])).toEqual([
      ["refresh_status", "Refresh status"],
    ]);
  });

  it("labels changed not-found command recovery as submit current version", () => {
    const refreshStatus = vi.fn();
    const retry = vi.fn();
    const blocker = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      terminalCommandJournal: {
        activeRecords: [],
        notFoundCount: 1,
        pendingCount: 0,
        scanErrors: [],
        scanFailed: false,
        status: "not_found",
        unreachableCount: 0,
      },
      syncResolutionActions: {
        refresh: refreshStatus,
        retryTerminalCommand: retry,
        terminalCommandRecoveryKind: "submit_current_version",
      },
    }).primaryBlocker;

    expect(blocker?.code).toBe("terminal_command_recovery_not_found");
    expect(blocker?.title).toBe("Submit current version");
    expect(blocker?.message).toContain("updated local content");
    expect(blocker?.actions?.map((action) => [action.id, action.label])).toEqual([
      ["submit_current_version", "Submit current version"],
      ["refresh_status", "Refresh status"],
    ]);
    blocker?.actions
      ?.find((action) => action.id === "submit_current_version")
      ?.onClick();
    expect(retry).toHaveBeenCalled();
  });

  it("blocks workflow actions while a terminal command journal record is pending", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      terminalCommandJournal: {
        activeRecords: [],
        notFoundCount: 0,
        pendingCount: 1,
        scanErrors: [],
        scanFailed: false,
        status: "pending",
        unreachableCount: 0,
      },
    });

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker).toMatchObject({
      code: "terminal_command_recovery_pending",
      title: "Workflow command recovery pending",
    });
    expect(availability.primaryBlocker?.message).toContain(
      "Study App has not confirmed local workflow changes on the server",
    );
    expect(shouldShowWorkflowActionBlockerDialog(availability.primaryBlocker)).toBe(true);
  });

  it("does not block workflow actions for degraded connectivity quality by itself", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      connectivityQuality: {
        quality: "degraded",
        label: "Connection degraded",
        description: "Sync may take longer than usual.",
      },
      draftSync: { conflict: null },
    });

    expect(availability.available).toBe(true);
    expect(availability.blockers).toEqual([]);
    expect(availability.primaryBlocker).toBeNull();
  });

  it("blocks workflow actions while a draft conflict is unresolved", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: {
        conflict: {
          localDraft: {
            baseFinalVersion: 0,
            draftVersion: 1,
            formJson: {},
            planText: "local",
            questionnaireJson: {},
          },
          serverDraft: {
            baseFinalVersion: 0,
            draftVersion: 2,
            formJson: {},
            planText: "server",
            questionnaireJson: {},
          },
        },
      },
    });

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker?.code).toBe("draft_conflict");
  });

  it("does not offer discard actions for unresolved draft conflicts", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: {
        conflict: {
          localDraft: {
            baseFinalVersion: 0,
            draftVersion: 1,
            formJson: {},
            planText: "local",
            questionnaireJson: {},
          },
          serverDraft: {
            baseFinalVersion: 0,
            draftVersion: 2,
            formJson: {},
            planText: "server",
            questionnaireJson: {},
          },
        },
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: vi.fn(),
        refresh: vi.fn(),
        retry: vi.fn(),
      },
    });

    expect(availability.primaryBlocker?.code).toBe("draft_conflict");
    expect(availability.primaryBlocker?.actions).toBeUndefined();
  });

  it("blocks workflow actions while terminal actions or local sync work are pending", () => {
    expect(
      buildWorkflowActionAvailability({
        isOnline: true,
        draftSync: { conflict: null },
        terminalActionPending: true,
      }).primaryBlocker?.code,
    ).toBe("terminal_action_in_flight");

    expect(
      buildWorkflowActionAvailability({
        isOnline: true,
        draftSync: { conflict: null, hasPendingSync: true },
      }).primaryBlocker?.code,
    ).toBe("draft_sync_pending");

    const pendingTimerAvailability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [{ kind: "timer", status: "pending" }],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "pending",
      },
    });

    expect(pendingTimerAvailability.primaryBlocker?.code).toBe("timer_sync_pending");
    expect(pendingTimerAvailability.primaryBlocker?.message).toContain(
      "Background timer sync is pending",
    );
    expect(pendingTimerAvailability.primaryBlocker?.message).not.toContain(
      "must sync to the server before this workflow can be submitted",
    );
  });

  it.each([
    {
      commandMode: "step_complete" as const,
      expectedMessage: "in this step",
    },
    {
      commandMode: "final_submit" as const,
      expectedMessage: "in final submission",
    },
    {
      commandMode: "release" as const,
      expectedMessage: "in task release",
    },
    {
      commandMode: "workflow_action" as const,
      expectedMessage: "in this workflow action",
    },
  ])(
    "uses $commandMode copy for terminal-unsafe local work",
    ({ commandMode, expectedMessage }) => {
      const availability = buildWorkflowActionAvailability({
        commandMode,
        isOnline: true,
        draftSync: { conflict: null },
        pendingWork: {
          blockedBatchCount: 1,
          batches: [
            {
              batchId: "timer-support",
              failureCause: "support_required",
              kind: "timer",
              resolutionKind: "support_required",
              status: "blocked",
            },
          ],
          draftCacheEntryCount: 0,
          failedBatchCount: 1,
          pendingBatchCount: 0,
          pendingDraftBatchCount: 0,
          pendingTimerBatchCount: 1,
          status: "blocked",
        },
      });

      expect(availability.available).toBe(false);
      expect(availability.primaryBlocker?.code).toBe("timer_sync_failed");
      expect(availability.primaryBlocker?.message).toContain(expectedMessage);
    },
  );

  it("keeps transient and local sync blockers out of generic blocker dialogs", () => {
    expect(shouldShowWorkflowActionBlockerDialog(terminalActionPendingBlocker())).toBe(false);
    expect(
      shouldShowExplicitWorkflowActionBlockerDialog(terminalActionPendingBlocker()),
    ).toBe(false);
    expect(
      shouldShowWorkflowActionBlockerDialog({
        code: "durable_sync_scan_pending",
        title: "Checking locally saved work",
        message: "Wait for the Study App to check locally stored work before submitting.",
      }),
    ).toBe(false);
    expect(
      shouldShowWorkflowActionBlockerDialog({
        code: "draft_sync_pending",
        title: "Draft sync is still pending",
        message: "Wait for the saved draft to sync before submitting workflow progress.",
      }),
    ).toBe(false);
    expect(
      shouldShowWorkflowActionBlockerDialog({
        code: "timer_sync_pending",
        title: "Timer sync is still pending",
        message: "Wait for timer sync.",
      }),
    ).toBe(false);
    expect(
      shouldShowWorkflowActionBlockerDialog({
        code: "draft_sync_failed",
        title: "Draft sync did not complete",
        message: "The local draft could not be synced.",
      }),
    ).toBe(false);
    expect(
      shouldShowWorkflowActionBlockerDialog({
        code: "offline",
        title: "Workflow action unavailable offline",
        message:
          "Your browser is offline. Study App has not confirmed local workflow changes on the server. Reconnect to the internet before submitting workflow progress.",
      }),
    ).toBe(false);
  });

  it("shows offline blockers for explicit user actions", () => {
    const offlineBlocker = {
      code: "offline" as const,
      title: "Workflow action unavailable offline",
      message:
        "Your browser is offline. Study App has not confirmed local workflow changes on the server. Reconnect to the internet before submitting workflow progress.",
    };

    expect(shouldShowWorkflowActionBlockerDialog(offlineBlocker)).toBe(false);
    expect(shouldShowExplicitWorkflowActionBlockerDialog(offlineBlocker)).toBe(true);
    expect(
      shouldShowExplicitWorkflowActionBlockerDialog({
        code: "timer_sync_pending",
        title: "Timer sync is still pending",
        message: "Wait for timer sync.",
      }),
    ).toBe(false);
  });

  it("identifies availability-driven dialogs that should clear when resolved", () => {
    expect(
      isWorkflowAvailabilityDialogBlocker({
        code: "edit_session_locked",
        title: "Editing is open in another tab",
        message: "This task is read-only in the current tab.",
      }),
    ).toBe(true);
    expect(
      isWorkflowAvailabilityDialogBlocker({
        code: "workflow_action_failed",
        title: "Workflow action failed",
        message: "Try again.",
      }),
    ).toBe(false);
    expect(
      isWorkflowAvailabilityDialogBlocker({
        code: "terminal_command_recovery_pending",
        title: "Workflow command recovery pending",
        message: "Refresh workflow status before submitting more changes.",
      }),
    ).toBe(true);
  });

  it.each([
    {
      status: "scan_failed" as const,
      expectedCode: "terminal_command_recovery_scan_failed",
    },
    {
      status: "unreachable" as const,
      expectedCode: "terminal_command_recovery_unreachable",
    },
    {
      status: "not_found" as const,
      expectedCode: "terminal_command_recovery_not_found",
    },
    {
      status: "pending" as const,
      expectedCode: "terminal_command_recovery_pending",
    },
  ])(
    "uses explicit recovery blocker code for terminal journal $status",
    ({ status, expectedCode }) => {
      const refreshStatus = vi.fn();
      const blocker = buildWorkflowActionAvailability({
        isOnline: true,
        draftSync: { conflict: null },
        terminalCommandJournal: {
          activeRecords: [],
          notFoundCount: status === "not_found" ? 1 : 0,
          pendingCount: status === "pending" ? 1 : 0,
          scanErrors: status === "scan_failed" ? ["IndexedDB unavailable"] : [],
          scanFailed: status === "scan_failed",
          status,
          unreachableCount: status === "unreachable" ? 1 : 0,
        },
        syncResolutionActions: {
          refresh: refreshStatus,
        },
      }).primaryBlocker;

      expect(blocker).toMatchObject({
        code: expectedCode,
      });
      expect(shouldShowWorkflowActionBlockerDialog(blocker)).toBe(true);
      expect(blocker?.actions?.map((action) => action.label)).toEqual([
        "Refresh status",
      ]);
    },
  );

  it("uses blocker codes and recovery state for terminal retry allowances", () => {
    const localInFlightBlocker = {
      code: "terminal_action_in_flight" as const,
      title: "Workflow command recovery pending",
      message: "Wait for the current workflow action to finish before trying again.",
    };
    const recoveryBlocker = {
      code: "terminal_command_recovery_pending" as const,
      title: "Workflow action already in progress",
      message: "Refresh workflow status before submitting more changes.",
    };
    const notFoundRecoveryBlocker = {
      code: "terminal_command_recovery_not_found" as const,
      title: "Workflow action already in progress",
      message: "Retry the saved command.",
    };

    expect(
      firstWorkflowActionBlocker(
        {
          available: false,
          blockers: [localInFlightBlocker],
          primaryBlocker: localInFlightBlocker,
        },
        { allowTerminalCommandRecovery: true },
      ),
    ).toBe(localInFlightBlocker);
    expect(
      firstWorkflowActionBlocker(
        {
          available: false,
          blockers: [recoveryBlocker],
          primaryBlocker: recoveryBlocker,
        },
        { allowTerminalCommandRecovery: true },
      ),
    ).toBe(recoveryBlocker);
    expect(
      firstWorkflowActionBlocker(
        {
          available: false,
          blockers: [notFoundRecoveryBlocker],
          primaryBlocker: notFoundRecoveryBlocker,
        },
        { allowTerminalCommandRecovery: true },
      ),
    ).toBeNull();
  });

  it("builds a stable dialog key from blocker content", () => {
    const firstKey = workflowActionBlockerDialogKey({
      code: "timer_sync_failed",
      details: ["batch timer-batch-1 failed"],
      title: "Timer sync did not complete",
      message: "Locally stored timer activity could not sync to the server.",
      resolutionKind: "retry_after_reauth",
      resolutionMessage: "Retry sync.",
    });
    const secondKey = workflowActionBlockerDialogKey({
      code: "timer_sync_failed",
      details: ["batch timer-batch-1 failed"],
      title: "Timer sync did not complete",
      message: "Locally stored timer activity could not sync to the server.",
      resolutionKind: "retry_after_reauth",
      resolutionMessage: "Retry sync.",
      actions: [{ label: "Retry sync", onClick: vi.fn(), variant: "primary" }],
    });

    expect(firstKey).toEqual(secondKey);
  });

  it("creates a non-alarming local sync attention state for pending-only sync work", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null, hasPendingSync: true },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [{ kind: "timer", status: "pending" }],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "pending",
      },
    });

    const attention = buildLocalSyncAttentionState(availability);

    expect(attention).not.toBeNull();
    expect(attention?.tone).toBe("pending");
    expect(attention?.title).toBe("Sync in progress");
    expect(attention?.message).toBe(
      "Local workflow sync is still pending. Study App has not confirmed local workflow changes on the server.",
    );
    expect(attention?.issues.map((issue) => issue.kind)).toEqual([
      "timer",
      "draft",
    ]);
    expect(attention?.primaryAction).toBe("refresh_workflow");
  });

  it("surfaces terminal-unsafe draft sync failures in local sync attention", async () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 2,
        batches: [
          {
            batchId: "draft-batch-1",
            blockReason: "server_conflict",
            kind: "draft",
            status: "blocked",
          },
          {
            batchId: "timer-batch-1",
            blockReason: "http_422",
            kind: "timer",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 2,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.issues).toHaveLength(1);
    expect(state?.issues.map((issue) => issue.kind)).toEqual(["draft"]);
    expect(state?.issues.find((issue) => issue.kind === "draft")?.summary).toBe(
      "This browser has older locally saved draft data than the server.",
    );
    expect(state?.tone).toBe("attention");
    expect(state?.title).toBe("Local Sync Needs Attention");
    expect(state?.primaryAction).toBe("refresh_workflow");
    expect(state?.canRetry).toBe(false);
    expect(state?.canRefresh).toBe(true);
    expect(state?.canDiscardSafeLocalCopy).toBe(true);

    await state?.actions.retrySync?.();
    await state?.actions.refreshWorkflow?.();
    await state?.actions.discardSafeLocalCopy?.();

    expect(retry).not.toHaveBeenCalled();
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(discard).toHaveBeenCalledTimes(1);
  });

  it("uses server recovery as the primary action for server-conflict draft blockers", async () => {
    const refresh = vi.fn();
    const retry = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "draft-batch-1",
            blockReason: "server_conflict",
            kind: "draft",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.primaryAction).toBe("refresh_workflow");
    expect(state?.canRetry).toBe(false);
    expect(state?.canRefresh).toBe(true);
    expect(state?.canDiscardSafeLocalCopy).toBe(true);

    await state?.actions.discardSafeLocalCopy?.();
    await state?.actions.refreshWorkflow?.();
    await state?.actions.retrySync?.();

    expect(discard).toHaveBeenCalledTimes(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(retry).not.toHaveBeenCalled();
  });

  it("selects recovery as the local sync primary action for retryable failures", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [
          {
            batchId: "draft-batch-1",
            blockReason: "missing_authenticated_user",
            kind: "draft",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.primaryAction).toBe("recover_sync");
    expect(state?.canRetry).toBe(true);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);
    expect(
      availability.primaryBlocker?.actions?.map((action) => action.label),
    ).not.toContain("Clear local copy");
  });

  it("does not offer discard actions for sync timeout failures", () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-timeout-1",
            blockReason: "sync_timeout",
            kind: "timer",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(availability.primaryBlocker?.resolutionKind).toBe("retry_after_reauth");
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toEqual([
      "Try again",
      "Refresh status",
    ]);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);

    state?.actions.discardSafeLocalCopy?.();
    expect(discard).not.toHaveBeenCalled();
  });

  it("selects support tone and acknowledge as the local sync primary action for support-required failures", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [
          {
            batchId: "draft-batch-1",
            blockReason: "draft_cache_malformed",
            kind: "draft",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.tone).toBe("support");
    expect(state?.title).toBe("Local Sync Needs Support");
    expect(state?.issues[0]?.severity).toBe("support");
    expect(state?.primaryAction).toBe("acknowledge");
  });

  it("uses refresh as the primary action for scan-only local sync failures", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 0,
        scanErrors: ["Workflow sync queue scan failed: IndexedDB unavailable."],
        scanFailed: true,
        status: "scan_failed",
      },
      pendingWorkScanComplete: true,
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.issues.map((issue) => issue.kind)).toEqual(["scan"]);
    expect(state?.primaryAction).toBe("refresh_workflow");
    expect(state?.canRetry).toBe(false);
    expect(state?.canRefresh).toBe(true);
  });

  it("keeps local sync modal useful while offline without offering sync retry or discard", () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: false,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "http_422",
            kind: "timer",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(state?.message).toContain(
      "Study App has not confirmed local workflow changes on the server",
    );
    expect(state?.primaryAction).toBe("acknowledge");
    expect(state?.canRetry).toBe(false);
    expect(state?.canRefresh).toBe(false);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);

    state?.actions.refreshWorkflow?.();
    state?.actions.retrySync?.();
    state?.actions.discardSafeLocalCopy?.();
    expect(refresh).not.toHaveBeenCalled();
    expect(retry).not.toHaveBeenCalled();
    expect(discard).not.toHaveBeenCalled();
  });

  it("can build a local sync attention state from a direct submit-time sync error blocker", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
    });

    const state = buildLocalSyncAttentionState(availability, [
      workflowActionBlockerFromError(
        Object.assign(new Error("blocked:failed"), {
          name: "WorkflowDraftFlushBlockedError",
          status: "failed",
        }),
        "Fallback",
      ),
    ]);

    expect(state?.issues.map((issue) => issue.kind)).toEqual(["draft"]);
    expect(state?.primaryAction).toBe("refresh_workflow");
  });

  it("blocks workflow actions while accepted local work is waiting for cleanup", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [{ kind: "draft", status: "cleanup_pending" }],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "pending",
      },
    });

    expect(availability.available).toBe(true);
    expect(availability.primaryBlocker?.code).toBe("draft_sync_pending");
  });

  it("converts stale active draft sync into retryable local sync attention", async () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discardActiveDraft = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null, hasPendingSync: true, isSyncing: true },
      staleActiveDraftSync: true,
      syncResolutionActions: {
        discardActiveDraft,
        refresh,
        retry,
      },
    });

    expect(availability.available).toBe(true);
    expect(availability.primaryBlocker?.code).toBe("draft_sync_failed");
    expect(availability.blockers.map((blocker) => blocker.code)).not.toContain(
      "draft_sync_pending",
    );

    const state = buildLocalSyncAttentionState(availability);
    expect(state?.issues.map((issue) => issue.kind)).toEqual(["draft"]);
    expect(state?.message).toBe(
      "Sync is taking longer than expected. Study App has not confirmed local workflow changes on the server.",
    );
    expect(state?.issues[0]?.summary).toContain("Study App server may be slow or degraded");
    expect(state?.canRetry).toBe(true);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);
    expect(
      availability.primaryBlocker?.actions?.map((action) => action.label),
    ).not.toContain("Clear local copy");

    await state?.actions.recoverSync?.();
    await state?.actions.retrySync?.();
    await state?.actions.refreshWorkflow?.();
    await state?.actions.discardSafeLocalCopy?.();

    expect(retry).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalledTimes(2);
    expect(discardActiveDraft).not.toHaveBeenCalled();
  });

  it("uses server-unreachable copy for retryable failed local sync", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [
          {
            batchId: "draft-network",
            blockReason: "http_0",
            failureCause: "server_unreachable",
            kind: "draft",
            lastError: "Failed to fetch",
            status: "failed",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "failed",
      },
      syncResolutionActions: {
        refresh: vi.fn(),
        retry: vi.fn(),
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(availability.primaryBlocker?.code).toBe("draft_sync_failed");
    expect(shouldShowWorkflowActionBlockerDialog(availability.primaryBlocker)).toBe(false);
    expect(state?.message).toBe(
      "Study App server is unavailable or cannot be reached. Study App has not confirmed local workflow changes on the server.",
    );
    expect(state?.issues[0]?.summary).toBe(
      "Study App server is unavailable or cannot be reached. Study App has not confirmed local workflow changes on the server.",
    );
    expect(state?.canRetry).toBe(true);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);
  });

  it("keeps passive local sync attention out of a modal until the user asks for it", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null, hasPendingSync: true, isSyncing: true },
      staleActiveDraftSync: true,
      syncResolutionActions: {
        discardActiveDraft: vi.fn(),
        refresh: vi.fn(),
        retry: vi.fn(),
      },
    });
    const attention = buildLocalSyncAttentionState(availability);
    const blocker = availability.primaryBlocker;

    expect(attention).not.toBeNull();
    expect(shouldShowLocalSyncAttentionModal({
      attention,
      dismissedKey: null,
      explicitBlocker: null,
      reviewRequested: false,
    })).toBe(false);
    expect(shouldShowLocalSyncAttentionModal({
      attention,
      dismissedKey: null,
      explicitBlocker: null,
      reviewRequested: true,
    })).toBe(true);
    expect(shouldShowLocalSyncAttentionModal({
      attention,
      dismissedKey: null,
      explicitBlocker: blocker,
      reviewRequested: false,
    })).toBe(true);
    expect(shouldShowLocalSyncAttentionModal({
      attention,
      dismissedKey: attention?.key ?? null,
      explicitBlocker: blocker,
      reviewRequested: true,
    })).toBe(true);
  });

  it("keeps true draft conflicts in the blocking dialog contract, not local sync attention", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: {
        conflict: {
          localDraft: {
            baseFinalVersion: 0,
            draftVersion: 1,
            formJson: {},
            planText: "local",
            questionnaireJson: {},
          },
          serverDraft: {
            baseFinalVersion: 0,
            draftVersion: 2,
            formJson: {},
            planText: "server",
            questionnaireJson: {},
          },
        },
      },
    });
    const attention = buildLocalSyncAttentionState(availability);

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker?.code).toBe("draft_conflict");
    expect(shouldShowWorkflowActionBlockerDialog(availability.primaryBlocker)).toBe(true);
    expect(attention).toBeNull();
    expect(shouldShowLocalSyncAttentionModal({
      attention,
      dismissedKey: null,
      explicitBlocker: availability.primaryBlocker,
      reviewRequested: true,
    })).toBe(false);
  });

  it("maps terminal action timeouts to a refresh-oriented blocker", () => {
    const blocker = workflowActionBlockerFromError(
      Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      "Fallback",
    );

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App did not respond in time",
    });
    expect(blocker.message).not.toContain("Your work remains saved in this browser");
    expect(blocker.message).toContain("refresh workflow status");
  });

  it("maps pending timer sync errors to recovery-oriented timer copy", () => {
    const blocker = workflowActionBlockerFromError(
      new WorkflowPendingTimerSyncBlockedError(),
      "Fallback",
    );

    expect(blocker).toMatchObject({
      code: "timer_sync_pending",
      title: "Timer sync is still pending",
    });
    expect(blocker.message).toContain("Background timer sync is pending");
    expect(blocker.message).toContain("cannot be safely bundled");
    expect(blocker.message).not.toContain(
      "must sync to the server before this workflow can be submitted",
    );
  });

  it("maps terminal timing evidence failures outside local sync attention", () => {
    const blocker = workflowActionBlockerFromError(
      Object.assign(new Error("Durable timing evidence is required."), {
        name: "WorkflowTerminalCommandFailedError",
        status: {
          error_code: "timing_evidence_missing",
          error_message: "Durable timing evidence is required.",
        },
      }),
      "Fallback",
    );
    const localSyncAttention = buildLocalSyncAttentionState({
      available: false,
      blockers: [blocker],
      primaryBlocker: blocker,
    });

    expect(blocker).toMatchObject({
      code: "timing_evidence_missing",
      title: "Timer start evidence is missing",
    });
    expect(blocker.message).toContain("Start or resume the timer");
    expect(blocker.message).not.toContain("Local Sync");
    expect(shouldShowWorkflowActionBlockerDialog(blocker)).toBe(true);
    expect(isWorkflowAvailabilityDialogBlocker(blocker)).toBe(true);
    expect(localSyncAttention).toBeNull();
  });

  it("maps terminal action timeouts through supplied connectivity before generic timeout copy", () => {
    const offlineBlocker = workflowActionBlockerFromError(
      Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      "Fallback",
      {
        connectivity: {
          browserOnline: false,
          label: "Offline",
          quality: "offline",
          description: "Browser is offline.",
        },
      },
    );
    const serverBlocker = workflowActionBlockerFromError(
      Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      "Fallback",
      {
        connectivity: {
          apiReachable: false,
          browserOnline: true,
          label: "Server unavailable",
          quality: "server_unreachable",
          description: "Server cannot be reached.",
        },
      },
    );

    expect(offlineBlocker).toMatchObject({
      code: "offline",
      title: "Workflow action unavailable offline",
    });
    expect(offlineBlocker.message).toContain("Reconnect before submitting");
    expect(serverBlocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server unavailable",
    });
    expect(serverBlocker.message).toContain("server is unavailable or cannot be reached");
  });

  it("attaches supplied recovery actions to connectivity and timeout blockers", async () => {
    const retry = vi.fn();
    const refreshStatus = vi.fn();
    const blocker = workflowActionBlockerFromError(
      new ApiError(408, "Request timeout"),
      "Fallback",
      {
        connectivity: {
          browserOnline: true,
          label: "Online",
          quality: "online",
          description: "Online.",
        },
        refreshStatus,
        retry,
      },
    );
    const terminalTimeoutBlocker = workflowActionBlockerFromError(
      Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      "Fallback",
      {
        refreshStatus,
        retry,
      },
    );

    expect(blocker.actions?.map((action) => action.label)).toEqual([
      "Refresh status",
      "Try again",
    ]);
    expect(terminalTimeoutBlocker.actions?.map((action) => action.label)).toEqual([
      "Refresh status",
      "Try again",
    ]);

    await blocker.actions?.[0]?.onClick();
    await blocker.actions?.[1]?.onClick();
    await terminalTimeoutBlocker.actions?.[0]?.onClick();
    await terminalTimeoutBlocker.actions?.[1]?.onClick();

    expect(retry).toHaveBeenCalledTimes(2);
    expect(refreshStatus).toHaveBeenCalledTimes(2);
  });

  it("does not attach default dispatch actions in the error mapper", () => {
    const blocker = workflowActionBlockerFromError(
      new ApiError(408, "Request timeout"),
      "Fallback",
      {
        connectivity: {
          browserOnline: true,
          label: "Online",
          quality: "online",
          description: "Online.",
        },
      },
    );

    expect(blocker.actions).toBeUndefined();
  });

  it("blocks terminal workflow actions for a non-owner local edit session", () => {
    const availability = buildWorkflowActionAvailability({
      editSessionLocked: true,
      isOnline: true,
      draftSync: { conflict: null },
    });

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker?.code).toBe("edit_session_locked");
  });

  it("uses precise edit-lock copy for local tabs and server leases", () => {
    expect(workflowEditBlockerCopy("local_lock_unavailable").title).toBe(
      "Editing is owned by another local session",
    );
    expect(workflowEditBlockerCopy("local_lock_unavailable").message).toBe(
      "This task is read-only in the current tab because this browser profile has a different local edit session for the task. This can happen if another tab is open, or briefly after a reload or recovery.",
    );
    expect(
      workflowEditBlockerCopy(
        "server_lease_blocked",
        "Task edit lease is held by another session.",
      ),
    ).toMatchObject({
        details: ["Task edit lease is held by another session."],
        message:
          "This task is read-only here because another active tab, browser, or device owns editing on the server.",
    });
    const failedLeaseCopy = workflowEditBlockerCopy(
      "server_lease_failed",
      "Failed to fetch. Ensure the API server is running and reachable.",
    );
    expect(failedLeaseCopy.message).toBe(
      "Study App could not verify edit ownership because the server is slow or unreachable. This task is read-only until ownership can be confirmed. Study App has not confirmed local workflow changes on the server.",
    );
    expect(failedLeaseCopy.details).toBeUndefined();
  });

  it("offers takeover action for recoverable edit-session locks", () => {
    const takeOver = vi.fn();
    const availability = buildWorkflowActionAvailability({
      editSessionLocked: true,
      editBlockReason: "local_lock_unavailable",
      editSessionCanTakeOver: true,
      editSessionTakeOver: takeOver,
      isOnline: true,
      draftSync: { conflict: null },
    });

    expect(availability.primaryBlocker?.actions).toEqual([
      expect.objectContaining({
        label: "Take over editing",
        variant: "primary",
      }),
    ]);
  });

  it("surfaces an advisory while durable local work scan is pending", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: null,
      pendingWorkScanComplete: false,
    });

    expect(availability.available).toBe(true);
    expect(availability.primaryBlocker?.code).toBe("durable_sync_scan_pending");
  });

  it("blocks workflow actions when durable local work scan fails", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 0,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 0,
        scanErrors: ["Workflow sync queue scan failed: IndexedDB unavailable."],
        scanFailed: true,
        status: "scan_failed",
      },
      pendingWorkScanComplete: true,
    });

    expect(availability.available).toBe(false);
    expect(availability.primaryBlocker?.code).toBe("durable_sync_scan_failed");
    expect(availability.primaryBlocker?.details).toEqual([
      "Workflow sync queue scan failed: IndexedDB unavailable.",
    ]);
  });

  it("blocks workflow actions for terminal-unsafe draft sync work", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        batches: [
          {
            batchId: "draft-batch",
            blockReason: "server_conflict",
            kind: "draft",
            resolutionKind: "local_discard_confirmation",
            status: "blocked",
          },
        ],
        blockedBatchCount: 1,
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
      pendingWorkScanComplete: true,
    });

    expect(availability.available).toBe(false);
    expect(firstWorkflowActionBlocker(availability)?.code).toBe("draft_sync_failed");
  });

  it("blocks workflow actions for raw timer events missing sync metadata", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingRawTimerEventCount: 1,
        pendingTimerBatchCount: 1,
        status: "pending",
      },
    });

    expect(availability.available).toBe(true);
    expect(availability.primaryBlocker?.code).toBe("timer_sync_pending");
  });

  it("prioritizes failed sync work before pending draft work", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null, hasPendingSync: true },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [{ kind: "timer", status: "failed" }],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "failed",
      },
    });

    expect(availability.primaryBlocker?.code).toBe("timer_sync_failed");
    expect(availability.blockers.map((blocker) => blocker.code)).toContain("draft_sync_pending");
  });

  it("uses summary counts when batch details are absent", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 0,
        batches: [],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "failed",
      },
    });

    expect(availability.available).toBe(true);
    expect(availability.primaryBlocker?.code).toBe("timer_sync_failed");
  });

  it("adds user-safe batch diagnostics to failed blockers", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "http_409",
            kind: "timer",
            lastError: "Timer event conflicts with submitted work.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
    });

    expect(availability.primaryBlocker?.details).toEqual([
      "The server copy changed before this browser finished syncing.",
    ]);
  });

  it("keeps blocked sync reason user-safe even without a last error", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "draft-batch-1",
            blockReason: "owner_mismatch",
            kind: "draft",
            lastError: null,
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
    });

    expect(availability.primaryBlocker?.code).toBe("draft_sync_failed");
    expect(availability.primaryBlocker?.details).toEqual([
      "The server copy changed before this browser finished syncing.",
    ]);
  });

  it("adds retry, refresh, and confirm discard actions for safely obsolete blocked work", () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "http_422",
            kind: "timer",
            lastError: "Timer event conflicts with submitted work.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    expect(availability.primaryBlocker?.resolutionKind).toBe("local_discard_confirmation");
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toEqual([
      "Try again",
      "Refresh status",
      "Clear local copy",
    ]);
    expect(availability.primaryBlocker?.actions?.[2]?.confirmMessage).toBe(
      "Clear locally saved data in this browser for this workflow and reload the server copy? This does not delete data already saved on the Study App server. Any edits or timer activity saved only in this browser may be lost. This cannot be undone.",
    );
  });

  it("uses the workflow sync scope for default retry fallback actions", async () => {
    const syncScope = { taskId: "task-1", taskWorkArtifactId: "artifact-1" };
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      syncScope,
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "http_0",
            kind: "timer",
            status: "failed",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "failed",
      },
    });

    const retryAction = availability.primaryBlocker?.actions?.find(
      (action) => action.label === "Try again",
    );

    expect(retryAction).toBeDefined();
    await retryAction!.onClick();

    expect(retryWorkflowSyncBatch).toHaveBeenCalledWith("timer-batch-1");
    const drainOptions = vi.mocked(drainDurableWorkflowSyncQueues).mock.calls[0]?.[0];
    expect(drainOptions).toEqual(
      expect.objectContaining({
        mode: "foreground",
        reason: "manual",
        scope: syncScope,
      }),
    );

    await drainOptions?.scanRawTimerEvents?.();
    expect(scanPendingTaskTimerEventQueue).toHaveBeenCalledWith({
      clientIdentity: drainOptions?.clientIdentity,
      scope: syncScope,
    });
  });

  it("fails fast when a default retry fallback is invoked without a sync scope", async () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "http_0",
            kind: "timer",
            status: "failed",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "failed",
      },
    });

    const retryAction = availability.primaryBlocker?.actions?.find(
      (action) => action.label === "Try again",
    );

    expect(retryAction).toBeDefined();
    await expect(retryAction!.onClick()).rejects.toThrow(
      "without a workflow sync scope",
    );
    expect(retryWorkflowSyncBatch).not.toHaveBeenCalled();
    expect(drainDurableWorkflowSyncQueues).not.toHaveBeenCalled();
  });

  it("does not offer discard for grouped server-unreachable and obsolete batches", () => {
    const retry = vi.fn();
    const refresh = vi.fn();
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 2,
        batches: [
          {
            batchId: "timer-network",
            blockReason: "http_0",
            failureCause: "server_unreachable",
            kind: "timer",
            lastError: "Failed to fetch",
            status: "failed",
          },
          {
            batchId: "timer-obsolete",
            blockReason: "http_422",
            failureCause: "obsolete_local_copy",
            kind: "timer",
            lastError: "Timer event conflicts with submitted work.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 1,
        pendingBatchCount: 2,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 2,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
        refresh,
        retry,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(availability.primaryBlocker?.failureCause).toBe("server_unreachable");
    expect(availability.primaryBlocker?.resolutionKind).toBe("retry_after_reauth");
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toEqual([
      "Try again",
      "Refresh status",
    ]);
    expect(state?.canDiscardSafeLocalCopy).toBe(false);

    state?.actions.discardSafeLocalCopy?.();
    expect(discard).not.toHaveBeenCalled();
  });

  it("offers discard for grouped batches when every problem batch is obsolete", () => {
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 2,
        batches: [
          {
            batchId: "timer-http-422",
            blockReason: "http_422",
            kind: "timer",
            lastError: "Timer event conflicts with submitted work.",
            status: "blocked",
          },
          {
            batchId: "timer-artifact",
            blockReason: "artifact_mismatch",
            kind: "timer",
            lastError:
              "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 2,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 2,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(availability.primaryBlocker?.failureCause).toBe("obsolete_local_copy");
    expect(availability.primaryBlocker?.resolutionKind).toBe("local_discard_confirmation");
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toContain(
      "Clear local copy",
    );
    expect(state?.canDiscardSafeLocalCopy).toBe(true);
  });

  it("does not offer discard for grouped support-required and discardable batches", () => {
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 2,
        batches: [
          {
            batchId: "draft-support",
            blockReason: "unexpected_cache_state",
            kind: "draft",
            lastError: "Could not classify local draft.",
            status: "blocked",
          },
          {
            batchId: "draft-discardable",
            blockReason: "owner_mismatch",
            kind: "draft",
            lastError: null,
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 2,
        pendingDraftBatchCount: 2,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
      },
    });

    const state = buildLocalSyncAttentionState(availability);

    expect(availability.primaryBlocker?.failureCause).toBe("support_required");
    expect(availability.primaryBlocker?.resolutionKind).toBe("support_required");
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toEqual([
      "Try again",
      "Refresh status",
    ]);
    expect(state?.primaryAction).toBe("acknowledge");
    expect(state?.canDiscardSafeLocalCopy).toBe(false);

    state?.actions.discardSafeLocalCopy?.();
    expect(discard).not.toHaveBeenCalled();
  });

  it("classifies stale timer artifact blocks as discardable local sync attention", () => {
    const discard = vi.fn();
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "timer-batch-1",
            blockReason: "artifact_mismatch",
            kind: "timer",
            lastError:
              "Timer event targets workflow artifact artifact-1, but the active server artifact is artifact-2.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 0,
        pendingTimerBatchCount: 1,
        status: "blocked",
      },
      syncResolutionActions: {
        confirmDiscardSafeObsoleteLocalWork: discard,
      },
    });

    expect(availability.primaryBlocker?.code).toBe("timer_sync_failed");
    expect(availability.primaryBlocker?.resolutionKind).toBe("local_discard_confirmation");
    expect(availability.primaryBlocker?.resolutionMessage).toContain(
      "obsolete workflow artifact",
    );
    expect(availability.primaryBlocker?.actions?.map((action) => action.label)).toContain(
      "Clear local copy",
    );
  });

  it("shows support-required diagnostics for unknown blocked states", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 1,
        batches: [
          {
            batchId: "draft-batch-unknown",
            blockReason: "unexpected_cache_state",
            kind: "draft",
            lastError: "Could not parse local cache.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 1,
        pendingDraftBatchCount: 1,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
    });

    expect(availability.primaryBlocker?.resolutionKind).toBe("support_required");
    expect(availability.primaryBlocker?.resolutionMessage).toContain("could not safely classify");
    expect(availability.primaryBlocker?.details).toEqual([
      "Study team support is needed to resolve this locally saved work.",
    ]);
  });

  it("keeps mixed blocked sync resolution kind and message aligned", () => {
    const availability = buildWorkflowActionAvailability({
      isOnline: true,
      draftSync: { conflict: null },
      pendingWork: {
        blockedBatchCount: 2,
        batches: [
          {
            batchId: "draft-discardable",
            blockReason: "owner_mismatch",
            kind: "draft",
            lastError: null,
            status: "blocked",
          },
          {
            batchId: "draft-support",
            blockReason: "unexpected_cache_state",
            kind: "draft",
            lastError: "Could not classify local draft.",
            status: "blocked",
          },
        ],
        draftCacheEntryCount: 0,
        failedBatchCount: 0,
        pendingBatchCount: 2,
        pendingDraftBatchCount: 2,
        pendingTimerBatchCount: 0,
        status: "blocked",
      },
    });

    expect(availability.primaryBlocker?.resolutionKind).toBe("support_required");
    expect(availability.primaryBlocker?.resolutionMessage).toContain(
      "could not safely classify",
    );
    expect(availability.primaryBlocker?.resolutionMessage).not.toContain(
      "Discard it only",
    );
  });

  it("maps pending timer sync failures to a workflow blocker", () => {
    const blocker = workflowActionBlockerFromError(
      new WorkflowPendingTimerSyncBlockedError(),
      "Fallback",
    );

    expect(blocker.code).toBe("timer_sync_pending");
    expect(blocker.message).toContain("Background timer sync is pending");
    expect(blocker.message).toContain("cannot be safely bundled");
  });

  it("uses connectivity-aware copy for direct submit transport failures", () => {
    const blocker = workflowActionBlockerFromError(
      new ApiError(0, "Failed to fetch"),
      "Fallback submit failure.",
      {
        connectivity: {
          apiReachable: false,
          browserOnline: true,
          description: "Server unreachable",
          label: "Server unreachable",
          quality: "server_unreachable",
        },
      },
    );

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server unavailable",
      message: expect.stringContaining("server is unavailable or cannot be reached"),
    });
  });

  it.each([
    {
      name: "browser offline terminal timeout",
      error: Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      connectivity: {
        apiReachable: false,
        browserOnline: false,
        description: "Browser offline.",
        label: "Offline",
        quality: "offline" as const,
      },
      expectedCode: "offline",
      expectedTitle: "Workflow action unavailable offline",
      expectedMessage: "Reconnect before submitting",
    },
    {
      name: "server unreachable terminal timeout",
      error: Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      connectivity: {
        apiReachable: false,
        browserOnline: true,
        description: "Server unreachable.",
        label: "Server unavailable",
        quality: "server_unreachable" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Study App server unavailable",
      expectedMessage: "server is unavailable or cannot be reached",
    },
    {
      name: "online terminal timeout",
      error: Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
        name: "WorkflowTerminalActionTimeoutError",
      }),
      connectivity: {
        apiReachable: true,
        browserOnline: true,
        description: "Online.",
        label: "Online",
        quality: "online" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Study App did not respond in time",
      expectedMessage: "did not respond in time",
    },
    {
      name: "degraded server error",
      error: new ApiError(503, "Service unavailable"),
      connectivity: {
        apiReachable: true,
        browserOnline: true,
        description: "Degraded.",
        label: "Degraded",
        quality: "degraded" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Study App server is slow",
      expectedMessage: "server is responding slowly",
    },
    {
      name: "server busy",
      error: new ApiError(429, "Too many requests"),
      connectivity: {
        apiReachable: true,
        browserOnline: true,
        description: "Online.",
        label: "Online",
        quality: "online" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Study App is temporarily busy",
      expectedMessage: "temporarily busy",
    },
    {
      name: "server error",
      error: new ApiError(500, "Internal server error"),
      connectivity: {
        apiReachable: true,
        browserOnline: true,
        description: "Online.",
        label: "Online",
        quality: "online" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Study App server error",
      expectedMessage: "server did not complete",
    },
    {
      name: "unknown fetch failure",
      error: new ApiError(0, "Failed to fetch"),
      connectivity: {
        apiReachable: null,
        browserOnline: true,
        description: "Unknown.",
        label: "Unknown",
        quality: "unknown" as const,
      },
      expectedCode: "workflow_action_failed",
      expectedTitle: "Workflow request did not complete",
      expectedMessage: "refresh workflow status",
    },
  ])(
    "maps terminal failure path matrix case: $name",
    async ({ error, connectivity, expectedCode, expectedTitle, expectedMessage }) => {
      const refreshStatus = vi.fn();
      const retry = vi.fn();
      const blocker = workflowActionBlockerFromError(
        error,
        "Fallback submit failure.",
        {
          connectivity,
          refreshStatus,
          retry,
        },
      );

      expect(blocker).toMatchObject({
        code: expectedCode,
        title: expectedTitle,
      });
      expect(blocker.message).toContain(expectedMessage);
      expect(blocker.message).not.toContain("Your work remains saved in this browser");
      expect(blocker.actions?.map((action) => action.label)).toEqual([
        "Refresh status",
        "Try again",
      ]);

      await blocker.actions?.[0]?.onClick();
      await blocker.actions?.[1]?.onClick();
      expect(refreshStatus).toHaveBeenCalledTimes(1);
      expect(retry).toHaveBeenCalledTimes(1);
    },
  );

  it("does not override domain conflicts with connectivity copy", () => {
    const retry = vi.fn();
    const blocker = workflowActionBlockerFromError(
      new ApiError(409, "Server conflict"),
      "Fallback submit failure.",
      {
        connectivity: {
          apiReachable: false,
          browserOnline: true,
          description: "Server unreachable",
          label: "Server unreachable",
          quality: "server_unreachable",
        },
        retry,
      },
    );

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      message: "Fallback submit failure.",
    });
    expect(blocker.actions).toBeUndefined();
    expect(retry).not.toHaveBeenCalled();
  });

  it("maps pending durable draft sync failures to a draft workflow blocker", () => {
    const blocker = workflowActionBlockerFromError(
      new WorkflowPendingDurableSyncBlockedError({
        policy: "draft_and_timer",
        pendingWork: {
          batches: [],
          blockedBatchCount: 0,
          draftCacheEntryCount: 1,
          draftCacheKeys: ["draft-cache-key"],
          failedBatchCount: 0,
          oldestPendingCreatedAt: 1,
          pendingBatchCount: 1,
          pendingDraftBatchCount: 1,
          pendingRawTimerEventCount: 0,
          pendingTimerBatchCount: 0,
          scanErrors: [],
          scanFailed: false,
          status: "pending",
        },
      }),
      "Fallback",
    );

    expect(blocker.code).toBe("draft_sync_pending");
    expect(blocker.message).toContain("draft work must sync");
  });

  it("maps durable scan failures to a workflow blocker", () => {
    const blocker = workflowActionBlockerFromError(
      new WorkflowDurableSyncScanFailedError(["Timer event queue scan failed."]),
      "Fallback",
    );

    expect(blocker.code).toBe("durable_sync_scan_failed");
    expect(blocker.details).toEqual(["Timer event queue scan failed."]);
  });

  it("maps draft flush conflicts from stale confirmation handlers", () => {
    const flushResult: Extract<WorkflowDraftFlushResult, { status: "conflict" }> = {
      status: "conflict",
      draft: null,
    };
    const blocker = workflowActionBlockerFromError(
      new WorkflowDraftFlushBlockedError(flushResult),
      "Fallback",
    );

    expect(blocker.code).toBe("draft_conflict");
  });
});
