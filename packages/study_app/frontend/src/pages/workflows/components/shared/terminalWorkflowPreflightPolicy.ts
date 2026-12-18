import type {
  WorkflowBlockedSyncResolutionKind,
  WorkflowSyncFailureCause,
  WorkflowSyncScope,
} from "../../../../stores/workflowSyncQueue";

export type TerminalWorkflowCommandMode =
  | "final_submit"
  | "release"
  | "step_complete"
  | "workflow_action";

export type TerminalWorkflowPreflightOutcome =
  | "ready"
  | "background_timer_bundleable"
  | "timing_evidence_degraded_possible"
  | "draft_conflict_blocked"
  | "unsafe_local_work_blocked"
  | "scan_failed"
  | "scan_pending";

export type TerminalWorkflowPreflightBatchView = {
  batchId?: string;
  blockReason?: string | null;
  failureCause?: WorkflowSyncFailureCause | null;
  kind: "draft" | "timer";
  lastError?: string | null;
  resolutionKind?: WorkflowBlockedSyncResolutionKind | null;
  resolutionMessage?: string | null;
  status: "pending" | "syncing" | "failed" | "blocked" | "cleanup_pending";
  taskId?: string;
};

export type TerminalWorkflowPreflightPendingWorkView = {
  batches?: TerminalWorkflowPreflightBatchView[];
  blockedBatchCount?: number;
  draftCacheEntryCount?: number;
  failedBatchCount?: number;
  malformedOwnedTimerEventCount?: number;
  malformedTimerEventCount?: number;
  malformedUnknownOwnerTimerEventCount?: number;
  pendingBatchCount?: number;
  pendingDraftBatchCount?: number;
  pendingRawTimerEventCount?: number;
  pendingTimerBatchCount?: number;
  scanErrors?: string[];
  scanFailed?: boolean;
  status?: "idle" | "pending" | "failed" | "blocked" | "scan_failed";
};

export type TerminalWorkflowPreflightPolicyResult = {
  advisoryOnly: boolean;
  availabilityBlocking: boolean;
  blockerCode:
    | "draft_conflict"
    | "durable_sync_scan_failed"
    | "durable_sync_scan_pending"
    | "draft_sync_failed"
    | "timer_sync_failed"
    | null;
  commandMode: TerminalWorkflowCommandMode;
  malformedOwnedTimerEventCount: number;
  messageKey:
    | "ready"
    | "background_timer_bundleable"
    | "timing_evidence_degraded_possible"
    | "draft_conflict_blocked"
    | "unsafe_local_work_blocked"
    | "scan_failed"
    | "scan_pending";
  outcome: TerminalWorkflowPreflightOutcome;
  pendingBundleableTimerCount: number;
  syncScope?: WorkflowSyncScope;
  terminalBlocking: boolean;
  unsafeBatches: TerminalWorkflowPreflightBatchView[];
};

export type TerminalWorkflowPreflightPolicyOptions = {
  commandMode?: TerminalWorkflowCommandMode;
  draftConflict?: boolean;
  pendingWork?: TerminalWorkflowPreflightPendingWorkView | null;
  pendingWorkScanComplete?: boolean;
  syncScope?: WorkflowSyncScope;
};

function isSupportRequiredBatch(batch: TerminalWorkflowPreflightBatchView) {
  return (
    batch.resolutionKind === "support_required" ||
    batch.failureCause === "support_required"
  );
}

export function isUnsafeTerminalWorkflowPreflightBatch(
  batch: TerminalWorkflowPreflightBatchView,
) {
  if (isSupportRequiredBatch(batch)) {
    return true;
  }
  return batch.kind === "draft" && batch.status === "blocked";
}

function countBundleableTimerWork(
  pendingWork: TerminalWorkflowPreflightPendingWorkView | null | undefined,
  unsafeBatches: TerminalWorkflowPreflightBatchView[],
) {
  if (!pendingWork) {
    return 0;
  }
  const unsafeBatchIds = new Set(
    unsafeBatches.map((batch) => batch.batchId).filter(Boolean),
  );
  const bundleableTimerBatchCount =
    pendingWork.batches?.filter(
      (batch) =>
        batch.kind === "timer" &&
        !isSupportRequiredBatch(batch) &&
        (!batch.batchId || !unsafeBatchIds.has(batch.batchId)),
    ).length;
  if (typeof bundleableTimerBatchCount === "number" && pendingWork.batches?.length) {
    return bundleableTimerBatchCount + (pendingWork.pendingRawTimerEventCount ?? 0);
  }
  return (
    (pendingWork.pendingTimerBatchCount ?? 0) +
    (pendingWork.pendingRawTimerEventCount ?? 0)
  );
}

export function classifyTerminalWorkflowPreflight(
  options: TerminalWorkflowPreflightPolicyOptions,
): TerminalWorkflowPreflightPolicyResult {
  const commandMode = options.commandMode ?? "workflow_action";
  const pendingWork = options.pendingWork ?? null;
  const malformedOwnedTimerEventCount =
    pendingWork?.malformedOwnedTimerEventCount ?? 0;
  const unsafeBatches =
    pendingWork?.batches?.filter(isUnsafeTerminalWorkflowPreflightBatch) ?? [];
  const pendingBundleableTimerCount = countBundleableTimerWork(
    pendingWork,
    unsafeBatches,
  );
  const base = {
    commandMode,
    malformedOwnedTimerEventCount,
    pendingBundleableTimerCount,
    syncScope: options.syncScope,
    unsafeBatches,
  };

  if (options.draftConflict) {
    return {
      ...base,
      advisoryOnly: false,
      availabilityBlocking: true,
      blockerCode: "draft_conflict",
      messageKey: "draft_conflict_blocked",
      outcome: "draft_conflict_blocked",
      terminalBlocking: true,
    };
  }
  if (options.pendingWorkScanComplete === false) {
    return {
      ...base,
      advisoryOnly: true,
      availabilityBlocking: false,
      blockerCode: "durable_sync_scan_pending",
      messageKey: "scan_pending",
      outcome: "scan_pending",
      terminalBlocking: false,
    };
  }
  if (pendingWork?.scanFailed || pendingWork?.status === "scan_failed") {
    return {
      ...base,
      advisoryOnly: false,
      availabilityBlocking: true,
      blockerCode: "durable_sync_scan_failed",
      messageKey: "scan_failed",
      outcome: "scan_failed",
      terminalBlocking: true,
    };
  }
  if (unsafeBatches.length > 0) {
    const hasDraftUnsafe = unsafeBatches.some((batch) => batch.kind === "draft");
    return {
      ...base,
      advisoryOnly: false,
      availabilityBlocking: true,
      blockerCode: hasDraftUnsafe ? "draft_sync_failed" : "timer_sync_failed",
      messageKey: "unsafe_local_work_blocked",
      outcome: "unsafe_local_work_blocked",
      terminalBlocking: true,
    };
  }
  if (malformedOwnedTimerEventCount > 0) {
    return {
      ...base,
      advisoryOnly: true,
      availabilityBlocking: false,
      blockerCode: null,
      messageKey: "timing_evidence_degraded_possible",
      outcome: "timing_evidence_degraded_possible",
      terminalBlocking: false,
    };
  }
  if (pendingBundleableTimerCount > 0) {
    return {
      ...base,
      advisoryOnly: true,
      availabilityBlocking: false,
      blockerCode: null,
      messageKey: "background_timer_bundleable",
      outcome: "background_timer_bundleable",
      terminalBlocking: false,
    };
  }
  return {
    ...base,
    advisoryOnly: false,
    availabilityBlocking: false,
    blockerCode: null,
    messageKey: "ready",
    outcome: "ready",
    terminalBlocking: false,
  };
}
