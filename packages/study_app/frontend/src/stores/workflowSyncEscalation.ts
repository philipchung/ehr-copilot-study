export const WORKFLOW_SYNC_STALE_MS = 15_000;
export const WORKFLOW_SYNC_STALE_SECONDS = WORKFLOW_SYNC_STALE_MS / 1000;
export const WORKFLOW_SYNC_INACTIVE_RESET_GRACE_MS = 2_000;
export const WORKFLOW_SYNC_ACTIVE_NOTICE_GRACE_MS = 7_500;

const RECOVERABLE_WORKFLOW_SYNC_STATUSES = new Set(["failed", "blocked", "scan_failed"]);

export function nextWorkflowSyncStaleAt(startedAtMs: number) {
  return startedAtMs + WORKFLOW_SYNC_STALE_MS;
}

export function isWorkflowSyncStale(startedAtMs: number, referenceMs: number) {
  return referenceMs >= nextWorkflowSyncStaleAt(startedAtMs);
}

export function isWorkflowSyncInactivePastGrace(
  inactiveStartedAtMs: number,
  referenceMs: number,
) {
  return referenceMs - inactiveStartedAtMs >= WORKFLOW_SYNC_INACTIVE_RESET_GRACE_MS;
}

export function isRecoverableWorkflowSyncStatus(status: unknown) {
  return typeof status === "string" && RECOVERABLE_WORKFLOW_SYNC_STATUSES.has(status);
}

export function shouldNotifyLocalSyncRecovered(options: {
  canNotify: boolean;
  hasRecoverableProblem: boolean;
  recoverableProblemSeen: boolean;
  serverSynced: boolean;
}) {
  return (
    options.canNotify &&
    options.recoverableProblemSeen &&
    !options.hasRecoverableProblem &&
    options.serverSynced
  );
}
