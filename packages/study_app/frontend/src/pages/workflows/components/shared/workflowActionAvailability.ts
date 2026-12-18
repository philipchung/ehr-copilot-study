import type {
  TerminalWorkflowCommandRecoveryDescriptor,
  TerminalWorkflowCommandRecoveryKind,
  WorkflowDraftSyncLike,
  WorkflowPendingWorkStatusView,
} from "./workflowCoordinatorShared";
import { ensureClientIdentity } from "../../../../stores/clientIdentity";
import {
  discardBlockedTaskTimerEventBatch,
  flushTaskTimerEventQueue,
  scanPendingTaskTimerEventQueue,
} from "../../../../stores/taskTimerEventQueue";
import type {
  TerminalWorkflowCommandJournalScan,
} from "../../../../stores/terminalWorkflowCommandJournal";
import {
  classifyWorkflowSyncFailureCause,
  classifyWorkflowSyncBatchResolution,
  discardBlockedDraftSyncBatch,
  drainDurableWorkflowSyncQueues,
  retryWorkflowSyncBatch,
  type WorkflowBlockedSyncResolutionKind,
  type WorkflowSyncFailureCause,
  type WorkflowSyncScope,
} from "../../../../stores/workflowSyncQueue";
import type { WorkflowEditBlockReason } from "./useWorkflowEditAuthority";
import type { ConnectivityQualityState } from "./WorkflowSyncNotices";
import {
  workflowSubmitConnectivityBlocker,
  type WorkflowConnectivitySnapshot,
} from "./workflowConnectivityCopy";
import { workflowReliabilityFromSyncFailureCause } from "./workflowReliabilityPolicy";
import { workflowLocalSyncUncertaintySentence } from "./workflowReliabilityCopy";
import {
  classifyTerminalWorkflowPreflight,
  type TerminalWorkflowCommandMode,
  type TerminalWorkflowPreflightPolicyResult,
} from "./terminalWorkflowPreflightPolicy";

export type WorkflowActionBlockerCode =
  | "terminal_action_in_flight"
  | "terminal_command_recovery_pending"
  | "terminal_command_recovery_unreachable"
  | "terminal_command_recovery_not_found"
  | "terminal_command_recovery_scan_failed"
  | "edit_session_locked"
  | "stale_auth"
  | "offline"
  | "draft_conflict"
  | "durable_sync_scan_pending"
  | "durable_sync_scan_failed"
  | "draft_sync_pending"
  | "draft_sync_failed"
  | "timer_sync_pending"
  | "timer_sync_failed"
  | "timing_evidence_missing"
  | "stale_confirmation"
  | "workflow_action_failed";

export type WorkflowActionBlocker = {
  code: WorkflowActionBlockerCode;
  title: string;
  message: string;
  details?: string[];
  failureCause?: WorkflowSyncFailureCause | null;
  resolutionKind?: WorkflowBlockedSyncResolutionKind;
  resolutionMessage?: string;
  actions?: WorkflowActionBlockerAction[];
  terminalBlocking?: boolean;
};

export type WorkflowActionBlockerAction = {
  id?: WorkflowActionBlockerActionId;
  label: string;
  onClick: () => void | Promise<void>;
  confirmMessage?: string;
  variant?: "primary" | "danger" | "secondary";
};

export type WorkflowActionBlockerActionId =
  | "clear_local_copy"
  | "refresh_status"
  | "submit_current_version"
  | "try_again";

export type WorkflowActionAvailability = {
  available: boolean;
  blockers: WorkflowActionBlocker[];
  primaryBlocker: WorkflowActionBlocker | null;
};

export type LocalSyncAttentionIssueKind = "draft" | "timer" | "scan";
export type LocalSyncAttentionTone = "pending" | "attention" | "support";
export type LocalSyncAttentionPrimaryAction =
  | "recover_sync"
  | "refresh_workflow"
  | "retry_sync"
  | "use_server_copy"
  | "acknowledge";

export type LocalSyncAttentionIssue = {
  key: string;
  kind: LocalSyncAttentionIssueKind;
  title: string;
  summary: string;
  severity: "attention" | "support";
  resolutionKind?: WorkflowBlockedSyncResolutionKind;
  details: string[];
};

export type LocalSyncAttentionState = {
  key: string;
  tone?: LocalSyncAttentionTone;
  title: string;
  message: string;
  issues: LocalSyncAttentionIssue[];
  primaryAction: LocalSyncAttentionPrimaryAction;
  canRetry: boolean;
  canRefresh: boolean;
  canDiscardSafeLocalCopy: boolean;
  actions: {
    discardSafeLocalCopy?: () => void | Promise<void>;
    recoverSync?: () => void | Promise<void>;
    refreshWorkflow?: () => void | Promise<void>;
    retrySync?: () => void | Promise<void>;
  };
};

const TRY_AGAIN_ACTION_LABEL = "Try again";
const SUBMIT_CURRENT_VERSION_ACTION_LABEL = "Submit current version";
const LEGACY_RETRY_SYNC_ACTION_LABEL = "Retry sync";
const REFRESH_STATUS_ACTION_LABEL = "Refresh status";
const CLEAR_LOCAL_COPY_ACTION_LABEL = "Clear local copy";
const LEGACY_DISCARD_LOCAL_COPY_ACTION_LABEL = "Discard local copy";
const CLEAR_LOCAL_COPY_CONFIRM_MESSAGE =
  "Clear locally saved data in this browser for this workflow and reload the server copy? This does not delete data already saved on the Study App server. Any edits or timer activity saved only in this browser may be lost. This cannot be undone.";
const WORKFLOW_SYNC_STATUS_REFRESH_EVENT = "workflow-sync-status-refresh";
const TRY_AGAIN_ACTION_ID: WorkflowActionBlockerActionId = "try_again";
const SUBMIT_CURRENT_VERSION_ACTION_ID: WorkflowActionBlockerActionId =
  "submit_current_version";
const REFRESH_STATUS_ACTION_ID: WorkflowActionBlockerActionId = "refresh_status";
const CLEAR_LOCAL_COPY_ACTION_ID: WorkflowActionBlockerActionId = "clear_local_copy";
export const EDIT_OWNERSHIP_PAUSED_RAIL_MESSAGE =
  `Editing paused: Study App cannot confirm this browser owns the edit session. ${workflowLocalSyncUncertaintySentence()}`;

export function shouldShowLocalSyncAttentionModal(options: {
  attention: LocalSyncAttentionState | null;
  dismissedKey: string | null;
  explicitBlocker: WorkflowActionBlocker | null;
  reviewRequested: boolean;
}) {
  if (!options.attention) {
    return false;
  }
  if (options.explicitBlocker) {
    return true;
  }
  if (options.attention.key === options.dismissedKey) {
    return false;
  }
  return options.reviewRequested;
}

const TRANSIENT_DIALOG_BLOCKER_CODES = new Set<WorkflowActionBlockerCode>([
  "durable_sync_scan_pending",
  "draft_sync_pending",
  "offline",
  "timer_sync_pending",
  "terminal_action_in_flight",
]);
const LOCAL_SYNC_ATTENTION_BLOCKER_CODES = new Set<WorkflowActionBlockerCode>([
  "durable_sync_scan_pending",
  "durable_sync_scan_failed",
  "draft_sync_pending",
  "draft_sync_failed",
  "timer_sync_pending",
  "timer_sync_failed",
]);
const TERMINAL_COMMAND_RECOVERY_BLOCKER_CODES = new Set<WorkflowActionBlockerCode>([
  "terminal_command_recovery_pending",
  "terminal_command_recovery_unreachable",
  "terminal_command_recovery_not_found",
  "terminal_command_recovery_scan_failed",
]);
const WORKFLOW_AVAILABILITY_DIALOG_BLOCKER_CODES = new Set<WorkflowActionBlockerCode>([
  "draft_conflict",
  "edit_session_locked",
  "stale_auth",
  "timing_evidence_missing",
  ...TERMINAL_COMMAND_RECOVERY_BLOCKER_CODES,
]);

export function isLocalSyncAttentionBlocker(
  blocker: WorkflowActionBlocker | null | undefined,
): blocker is WorkflowActionBlocker {
  return Boolean(blocker && LOCAL_SYNC_ATTENTION_BLOCKER_CODES.has(blocker.code));
}

export function shouldShowWorkflowActionBlockerDialog(
  blocker: WorkflowActionBlocker | null | undefined,
): blocker is WorkflowActionBlocker {
  if (!blocker) {
    return false;
  }
  return (
    !TRANSIENT_DIALOG_BLOCKER_CODES.has(blocker.code) &&
    !LOCAL_SYNC_ATTENTION_BLOCKER_CODES.has(blocker.code)
  );
}

export function shouldShowExplicitWorkflowActionBlockerDialog(
  blocker: WorkflowActionBlocker | null | undefined,
): blocker is WorkflowActionBlocker {
  if (!blocker) {
    return false;
  }
  return blocker.code === "offline" || shouldShowWorkflowActionBlockerDialog(blocker);
}

export function isWorkflowAvailabilityDialogBlocker(
  blocker: WorkflowActionBlocker | null | undefined,
): blocker is WorkflowActionBlocker {
  return Boolean(
    blocker &&
      shouldShowWorkflowActionBlockerDialog(blocker) &&
      WORKFLOW_AVAILABILITY_DIALOG_BLOCKER_CODES.has(blocker.code),
  );
}

export function workflowActionBlockerDialogKey(
  blocker: WorkflowActionBlocker | null | undefined,
) {
  if (!blocker) {
    return null;
  }
  return JSON.stringify({
    code: blocker.code,
    details: blocker.details ?? [],
    failureCause: blocker.failureCause ?? null,
    message: blocker.message,
    resolutionKind: blocker.resolutionKind ?? null,
    resolutionMessage: blocker.resolutionMessage ?? null,
    title: blocker.title,
  });
}

function actionByLabel(blocker: WorkflowActionBlocker, label: string) {
  return blocker.actions?.find((action) => action.label === label)?.onClick;
}

function actionById(blocker: WorkflowActionBlocker, id: WorkflowActionBlockerActionId) {
  return blocker.actions?.find((action) => action.id === id)?.onClick;
}

function combineActions(
  blockers: WorkflowActionBlocker[],
  label: string | string[] | WorkflowActionBlockerActionId | WorkflowActionBlockerActionId[],
): (() => Promise<void>) | undefined {
  const labels = Array.isArray(label) ? label : [label];
  const actions = Array.from(new Set(
    blockers
      .flatMap((blocker) =>
        labels.flatMap((candidateLabel) => {
          const action =
            actionById(blocker, candidateLabel as WorkflowActionBlockerActionId) ??
            actionByLabel(blocker, candidateLabel);
          return action ? [action] : [];
        }),
      )
      .filter((action): action is () => void | Promise<void> => Boolean(action)),
  ));
  if (!actions.length) {
    return undefined;
  }
  return async () => {
    for (const action of actions) {
      await action();
    }
  };
}

function localSyncIssueKind(code: WorkflowActionBlockerCode): LocalSyncAttentionIssueKind | null {
  if (code === "draft_sync_failed" || code === "draft_sync_pending") {
    return "draft";
  }
  if (code === "timer_sync_failed" || code === "timer_sync_pending") {
    return "timer";
  }
  if (code === "durable_sync_scan_failed" || code === "durable_sync_scan_pending") {
    return "scan";
  }
  return null;
}

function isPendingLocalSyncBlocker(blocker: WorkflowActionBlocker) {
  return (
    blocker.code === "durable_sync_scan_pending" ||
    blocker.code === "draft_sync_pending" ||
    blocker.code === "timer_sync_pending"
  );
}

function blockerDiagnosticText(blocker: WorkflowActionBlocker) {
  return [
    blocker.message,
    blocker.resolutionMessage,
    ...(blocker.details ?? []),
  ].join(" ").toLowerCase();
}

function localSyncConnectionIssueKind(blocker: WorkflowActionBlocker) {
  if (
    blocker.code !== "draft_sync_failed" &&
    blocker.code !== "timer_sync_failed" &&
    blocker.code !== "durable_sync_scan_failed"
  ) {
    return null;
  }
  if (
    workflowReliabilityFromSyncFailureCause(blocker.failureCause) === "server_unavailable"
  ) {
    return "server_unreachable" as const;
  }
  if (workflowReliabilityFromSyncFailureCause(blocker.failureCause) === "request_timeout") {
    return "sync_slow" as const;
  }
  if (blocker.failureCause) {
    return null;
  }
  const text = blockerDiagnosticText(blocker);
  if (
    text.includes("failed to fetch") ||
    text.includes("network") ||
    text.includes("request failed with status 0") ||
    text.includes("http_0") ||
    text.includes("cannot reach the server")
  ) {
    return "server_unreachable" as const;
  }
  if (
    text.includes("timeout") ||
    text.includes("timed out") ||
    text.includes("did not complete within") ||
    text.includes("taking longer") ||
    text.includes("stale sync threshold")
  ) {
    return "sync_slow" as const;
  }
  return null;
}

function localSyncConnectionIssueSummary(blocker: WorkflowActionBlocker) {
  const kind = localSyncConnectionIssueKind(blocker);
  if (kind === "server_unreachable") {
    return `Study App server is unavailable or cannot be reached. ${workflowLocalSyncUncertaintySentence()}`;
  }
  if (kind === "sync_slow") {
    return `Sync is taking longer than expected. Study App server may be slow or degraded. ${workflowLocalSyncUncertaintySentence()}`;
  }
  return null;
}

function localSyncIssueSummary(blocker: WorkflowActionBlocker) {
  const connectionSummary = localSyncConnectionIssueSummary(blocker);
  if (connectionSummary) {
    return connectionSummary;
  }
  if (blocker.code === "durable_sync_scan_failed") {
    return "Study App could not verify locally saved work in this browser.";
  }
  if (blocker.code === "durable_sync_scan_pending") {
    return "Study App is still checking locally saved work in this browser.";
  }
  if (blocker.code === "draft_sync_pending") {
    return "Study App is still syncing locally saved draft work.";
  }
  if (blocker.code === "timer_sync_pending") {
    return "Study App is still syncing locally saved timer activity.";
  }
  if (blocker.resolutionKind === "refresh_server_wins") {
    return blocker.code === "draft_sync_failed"
      ? "This browser has older locally saved draft data than the server."
      : "This browser has older locally saved workflow data than the server.";
  }
  if (blocker.resolutionKind === "lease_takeover_required") {
    return "The server edit lease changed before local work could sync.";
  }
  if (blocker.resolutionKind === "retry_after_reauth") {
    return "The sync attempt failed before the server accepted or rejected the local work.";
  }
  if (blocker.resolutionKind === "local_discard_confirmation") {
    return "The server appears to have the current workflow record, but this browser still has a stale local record.";
  }
  if (blocker.resolutionKind === "support_required") {
    return "Study App cannot safely resolve this local sync problem automatically.";
  }
  return blocker.message;
}

function localSyncAttentionMessage(options: {
  blockers: WorkflowActionBlocker[];
  isOffline: boolean;
  tone: LocalSyncAttentionTone;
}) {
  if (options.tone === "pending") {
    return `Local workflow sync is still pending. ${workflowLocalSyncUncertaintySentence()}`;
  }
  if (options.isOffline) {
    return `Reconnect to the internet and retry sync before submitting. ${workflowLocalSyncUncertaintySentence()}`;
  }
  if (
    options.blockers.some(
      (blocker) => localSyncConnectionIssueKind(blocker) === "server_unreachable",
    )
  ) {
    return `Study App server is unavailable or cannot be reached. ${workflowLocalSyncUncertaintySentence()}`;
  }
  if (
    options.blockers.some((blocker) => localSyncConnectionIssueKind(blocker) === "sync_slow")
  ) {
    return `Sync is taking longer than expected. ${workflowLocalSyncUncertaintySentence()}`;
  }
  return `Local sync needs attention before submission. ${workflowLocalSyncUncertaintySentence()}`;
}

function localSyncAttentionTone(blockers: WorkflowActionBlocker[]): LocalSyncAttentionTone {
  if (blockers.some((blocker) => blocker.resolutionKind === "support_required")) {
    return "support";
  }
  if (blockers.every(isPendingLocalSyncBlocker)) {
    return "pending";
  }
  return "attention";
}

function localSyncAttentionTitle(tone: LocalSyncAttentionTone) {
  if (tone === "pending") {
    return "Sync in progress";
  }
  if (tone === "support") {
    return "Local Sync Needs Support";
  }
  return "Local Sync Needs Attention";
}

function localSyncPrimaryAction(
  blockers: WorkflowActionBlocker[],
  options: {
    hasDiscard: boolean;
    hasRetry: boolean;
    isOffline: boolean;
  },
): LocalSyncAttentionPrimaryAction {
  if (blockers.some((blocker) => blocker.resolutionKind === "support_required")) {
    return "acknowledge";
  }
  if (options.isOffline) {
    return "acknowledge";
  }
  if (options.hasRetry) {
    return "recover_sync";
  }
  if (blockers.some((blocker) => blocker.resolutionKind === "refresh_server_wins")) {
    return "refresh_workflow";
  }
  if (
    blockers.some(
      (blocker) =>
        blocker.resolutionKind === "retry_after_reauth" ||
        blocker.resolutionKind === "lease_takeover_required",
    )
  ) {
    return "refresh_workflow";
  }
  if (blockers.some((blocker) => actionById(blocker, REFRESH_STATUS_ACTION_ID))) {
    return "refresh_workflow";
  }
  return "refresh_workflow";
}

export function buildLocalSyncAttentionState(
  availability: WorkflowActionAvailability,
  extraBlockers: WorkflowActionBlocker[] = [],
): LocalSyncAttentionState | null {
  const blockerByKey = new Map<string, WorkflowActionBlocker>();
  [...availability.blockers, ...extraBlockers]
    .filter(isLocalSyncAttentionBlocker)
    .forEach((blocker) => {
      blockerByKey.set(
        workflowActionBlockerDialogKey(blocker) ?? `${blocker.code}:${blocker.title}`,
        blocker,
      );
    });
  const blockers = Array.from(blockerByKey.values());
  if (!blockers.length) {
    return null;
  }
  const issues = blockers.flatMap((blocker): LocalSyncAttentionIssue[] => {
    const kind = localSyncIssueKind(blocker.code);
    if (!kind) {
      return [];
    }
    return [{
      key: workflowActionBlockerDialogKey(blocker) ?? `${blocker.code}:${blocker.title}`,
      kind,
      title: blocker.title,
      summary: localSyncIssueSummary(blocker),
      severity: blocker.resolutionKind === "support_required" ? "support" : "attention",
      resolutionKind: blocker.resolutionKind,
      details: [
        blocker.resolutionMessage ? `Resolution: ${blocker.resolutionMessage}` : null,
        ...(blocker.details ?? []),
      ].filter((detail): detail is string => Boolean(detail)),
    }];
  });
  if (!issues.length) {
    return null;
  }
  const isOffline = availability.blockers.some((blocker) => blocker.code === "offline");
  const retrySync = isOffline
    ? undefined
    : combineActions(blockers, [TRY_AGAIN_ACTION_LABEL, LEGACY_RETRY_SYNC_ACTION_LABEL]);
  const refreshWorkflow = isOffline
    ? undefined
    : combineActions(blockers, REFRESH_STATUS_ACTION_LABEL) ?? refreshWorkflowSyncStatus;
  const discardSafeLocalCopy = isOffline
    ? undefined
    : combineActions(blockers, [
        CLEAR_LOCAL_COPY_ACTION_LABEL,
        LEGACY_DISCARD_LOCAL_COPY_ACTION_LABEL,
      ]);
  const onlyServerCopyIssues = blockers.every(
    (blocker) => blocker.resolutionKind === "refresh_server_wins",
  );
  const effectiveRetrySync = onlyServerCopyIssues ? undefined : retrySync;
  const recoverSync = effectiveRetrySync
    ? async () => {
        await effectiveRetrySync();
        await refreshWorkflow?.();
      }
    : undefined;
  const primaryAction = localSyncPrimaryAction(blockers, {
    hasDiscard: Boolean(discardSafeLocalCopy),
    hasRetry: Boolean(recoverSync),
    isOffline,
  });
  const tone = localSyncAttentionTone(blockers);
  const key = JSON.stringify({
    kind: "local-sync-attention",
    issues: issues.map((issue) => ({
      details: issue.details,
      key: issue.key,
      resolutionKind: issue.resolutionKind ?? null,
      severity: issue.severity,
      summary: issue.summary,
      title: issue.title,
    })),
    primaryAction,
    isOffline,
    tone,
  });
  return {
    key,
    tone,
    title: localSyncAttentionTitle(tone),
    message: localSyncAttentionMessage({ blockers, isOffline, tone }),
    issues,
    primaryAction,
    canRetry: Boolean(effectiveRetrySync),
    canRefresh: Boolean(refreshWorkflow),
    canDiscardSafeLocalCopy: Boolean(discardSafeLocalCopy),
    actions: {
      discardSafeLocalCopy,
      recoverSync,
      refreshWorkflow,
      retrySync: effectiveRetrySync,
    },
  };
}

type PendingWorkBatchView = {
  batchId?: string;
  blockReason?: string | null;
  kind: "draft" | "timer";
  lastError?: string | null;
  resolutionKind?: WorkflowBlockedSyncResolutionKind | null;
  resolutionMessage?: string | null;
  failureCause?: WorkflowSyncFailureCause | null;
  status: "pending" | "syncing" | "failed" | "blocked" | "cleanup_pending";
  taskId?: string;
};

type WorkflowPendingWorkGateView = WorkflowPendingWorkStatusView & {
  batches?: PendingWorkBatchView[];
  pendingRawTimerEventCount?: number;
  scanErrors?: string[];
  scanFailed?: boolean;
};

function countBatches(
  pendingWork: WorkflowPendingWorkGateView | null | undefined,
  kind: "draft" | "timer",
  statuses: Array<PendingWorkBatchView["status"]>,
) {
  return (
    pendingWork?.batches?.filter(
      (batch) => batch.kind === kind && statuses.includes(batch.status),
    ).length ?? 0
  );
}

function hasBatchDetails(pendingWork: WorkflowPendingWorkGateView | null | undefined) {
  return Boolean(pendingWork?.batches?.length);
}

function countProblemBatches(
  pendingWork: WorkflowPendingWorkGateView | null | undefined,
  kind: "draft" | "timer",
) {
  const detailCount = countBatches(pendingWork, kind, ["failed", "blocked"]);
  if (detailCount > 0 || hasBatchDetails(pendingWork)) {
    return detailCount;
  }
  if (pendingWork?.status !== "failed" && pendingWork?.status !== "blocked") {
    return 0;
  }
  return kind === "draft"
    ? pendingWork.pendingDraftBatchCount
    : pendingWork.pendingTimerBatchCount;
}

function countPendingBatches(
  pendingWork: WorkflowPendingWorkGateView | null | undefined,
  kind: "draft" | "timer",
) {
  const detailCount = countBatches(pendingWork, kind, [
    "pending",
    "syncing",
    "cleanup_pending",
  ]);
  if (detailCount > 0 || hasBatchDetails(pendingWork)) {
    return detailCount;
  }
  if (pendingWork?.status !== "pending") {
    return 0;
  }
  return kind === "draft"
    ? pendingWork.pendingDraftBatchCount
    : pendingWork.pendingTimerBatchCount;
}

function batchDiagnostics(
  pendingWork: WorkflowPendingWorkGateView | null | undefined,
  kind: "draft" | "timer",
  statuses: Array<PendingWorkBatchView["status"]>,
) {
  return (
    pendingWork?.batches
      ?.filter((batch) => batch.kind === kind && statuses.includes(batch.status))
      .flatMap((batch) => {
        const details = [
          userSafeBatchReason(batch),
          batch.resolutionMessage ? `Next step: ${batch.resolutionMessage}` : null,
        ].filter((detail): detail is string => Boolean(detail));
        if (details.length === 0) {
          return [];
        }
        return [details.join(" ")];
      })
      .slice(0, 3) ?? []
  );
}

function userSafeBatchReason(batch: PendingWorkBatchView) {
  const failureCause = batch.failureCause ?? classifyWorkflowSyncFailureCause(batch);
  if (failureCause === "server_unreachable") {
    return "Study App could not reach the server for locally saved work.";
  }
  if (failureCause === "auth_session") {
    return "Your sign-in session needs to be refreshed before this work can sync.";
  }
  if (failureCause === "lease_changed") {
    return "The edit session changed before locally saved work finished syncing.";
  }
  if (failureCause === "server_conflict" || failureCause === "obsolete_local_copy") {
    return "The server copy changed before this browser finished syncing.";
  }
  if (failureCause === "dependency_unavailable" || failureCause === "unstable") {
    return "The server could not reliably accept the locally saved work yet.";
  }
  if (failureCause === "support_required") {
    return "Study team support is needed to resolve this locally saved work.";
  }
  if (batch.status === "blocked") {
    return "This locally saved work needs attention before it can sync.";
  }
  if (batch.status === "failed") {
    return "This locally saved work did not sync successfully.";
  }
  return null;
}

function problemBatches(
  pendingWork: WorkflowPendingWorkGateView | null | undefined,
  kind: "draft" | "timer",
) {
  return (
    pendingWork?.batches?.filter(
      (batch) =>
        batch.kind === kind && (batch.status === "failed" || batch.status === "blocked"),
    ) ?? []
  );
}

function prioritizedResolution(batches: PendingWorkBatchView[]) {
  if (!batches.length) {
    return undefined;
  }
  const resolutions = batches.map((batch) => classifyWorkflowSyncBatchResolution(batch));
  const priority: WorkflowBlockedSyncResolutionKind[] = [
    "support_required",
    "lease_takeover_required",
    "retry_after_reauth",
    "refresh_server_wins",
    "local_discard_confirmation",
  ];
  const prioritizedKind = priority.find((kind) =>
    resolutions.some((resolution) => resolution.kind === kind),
  );
  return resolutions.find((resolution) => resolution.kind === prioritizedKind);
}

const FAILURE_CAUSE_PRIORITY: WorkflowSyncFailureCause[] = [
  "support_required",
  "server_unreachable",
  "dependency_unavailable",
  "unstable",
  "auth_session",
  "lease_changed",
  "server_conflict",
  "obsolete_local_copy",
];

function aggregateFailureCause(batches: PendingWorkBatchView[]) {
  const causes = new Set(
    batches
      .map((batch) => batch.failureCause ?? classifyWorkflowSyncFailureCause(batch))
      .filter((cause): cause is WorkflowSyncFailureCause => Boolean(cause)),
  );
  return FAILURE_CAUSE_PRIORITY.find((cause) => causes.has(cause)) ?? null;
}

function canDiscardAllProblemBatches(batches: PendingWorkBatchView[]) {
  return (
    batches.length > 0 &&
    batches.every((batch) => classifyWorkflowSyncBatchResolution(batch).canDiscardLocalWork)
  );
}

function refreshWorkflowSyncStatus() {
  window.dispatchEvent(new Event(WORKFLOW_SYNC_STATUS_REFRESH_EVENT));
}

async function retryProblemSyncBatches(
  batches: PendingWorkBatchView[],
  syncScope?: WorkflowSyncScope,
) {
  if (!syncScope) {
    throw new Error(
      "Cannot retry workflow sync batches without a workflow sync scope. Pass syncScope or a custom retry action.",
    );
  }
  await Promise.all(
    batches.flatMap((batch) =>
      batch.batchId && (batch.status === "failed" || batch.status === "blocked")
        ? [retryWorkflowSyncBatch(batch.batchId)]
        : [],
    ),
  );
  const clientIdentity = ensureClientIdentity();
  await drainDurableWorkflowSyncQueues({
    clientIdentity,
    flushTimerQueue: flushTaskTimerEventQueue,
    mode: "foreground",
    reason: "manual",
    scope: syncScope,
    scanRawTimerEvents: () =>
      scanPendingTaskTimerEventQueue({ clientIdentity, scope: syncScope }),
  });
  refreshWorkflowSyncStatus();
}

async function discardSafeObsoleteProblemSyncBatches(batches: PendingWorkBatchView[]) {
  for (const batch of batches) {
    if (!batch.batchId || !classifyWorkflowSyncBatchResolution(batch).canDiscardLocalWork) {
      continue;
    }
    if (batch.kind === "draft") {
      await discardBlockedDraftSyncBatch(batch.batchId, { confirmed: true });
    } else {
      await discardBlockedTaskTimerEventBatch(batch.batchId, { confirmed: true });
    }
  }
  refreshWorkflowSyncStatus();
}

function syncResolutionActions(options: {
  batches: PendingWorkBatchView[];
  onConfirmDiscardSafeObsoleteLocalWork?: () => void | Promise<void>;
  onRefresh?: () => void | Promise<void>;
  onRetry?: () => void | Promise<void>;
  syncScope?: WorkflowSyncScope;
}) {
  const actions: WorkflowActionBlockerAction[] = [];
  const onRetry =
    options.onRetry ?? (() => retryProblemSyncBatches(options.batches, options.syncScope));
  const onRefresh = options.onRefresh ?? refreshWorkflowSyncStatus;
  const onConfirmDiscardSafeObsoleteLocalWork =
    options.onConfirmDiscardSafeObsoleteLocalWork ??
    (() => discardSafeObsoleteProblemSyncBatches(options.batches));
  if (options.batches.some((batch) => batch.batchId)) {
    actions.push({
      id: TRY_AGAIN_ACTION_ID,
      label: TRY_AGAIN_ACTION_LABEL,
      onClick: onRetry,
      variant: "primary",
    });
  }
  actions.push({
    id: REFRESH_STATUS_ACTION_ID,
    label: REFRESH_STATUS_ACTION_LABEL,
    onClick: onRefresh,
    variant: "secondary",
  });
  if (canDiscardAllProblemBatches(options.batches)) {
    actions.push({
      id: CLEAR_LOCAL_COPY_ACTION_ID,
      label: CLEAR_LOCAL_COPY_ACTION_LABEL,
      onClick: onConfirmDiscardSafeObsoleteLocalWork,
      confirmMessage: CLEAR_LOCAL_COPY_CONFIRM_MESSAGE,
      variant: "danger",
    });
  }
  return actions.length > 0 ? actions : undefined;
}

function terminalCommandActionCopy(mode: TerminalWorkflowCommandMode) {
  if (mode === "step_complete") {
    return {
      actionLabel: "this step",
      actionVerb: "complete this step",
      actionNoun: "step completion",
    };
  }
  if (mode === "final_submit") {
    return {
      actionLabel: "final submission",
      actionVerb: "submit the final workflow",
      actionNoun: "final submission",
    };
  }
  if (mode === "release") {
    return {
      actionLabel: "task release",
      actionVerb: "release this task",
      actionNoun: "task release",
    };
  }
  return {
    actionLabel: "this workflow action",
    actionVerb: "continue this workflow action",
    actionNoun: "workflow action",
  };
}

function workflowActionBlockerFromTerminalPreflight(
  preflight: TerminalWorkflowPreflightPolicyResult,
  options: {
    pendingWork?: WorkflowPendingWorkGateView | null;
    syncResolutionActions?: {
      confirmDiscardSafeObsoleteLocalWork?: () => void | Promise<void>;
      refresh?: () => void | Promise<void>;
      retry?: () => void | Promise<void>;
    };
    syncScope?: WorkflowSyncScope;
  },
): WorkflowActionBlocker | null {
  if (preflight.outcome === "ready") {
    return null;
  }
  const copy = terminalCommandActionCopy(preflight.commandMode);
  if (preflight.outcome === "draft_conflict_blocked") {
    return {
      code: "draft_conflict",
      title: "Resolve the draft conflict first",
      message: `Choose which draft to keep before ${copy.actionLabel}.`,
    };
  }
  if (preflight.outcome === "scan_pending") {
    return {
      code: "durable_sync_scan_pending",
      title: "Checking locally saved work",
      message: `Study App is checking locally saved work before ${copy.actionLabel}.`,
    };
  }
  if (preflight.outcome === "scan_failed") {
    return {
      code: "durable_sync_scan_failed",
      title: "Could not check locally saved work",
      message:
        `Study App could not verify locally stored work. Refresh workflow status and retry before you ${copy.actionVerb}.`,
      details: options.pendingWork?.scanErrors?.slice(0, 3),
      actions: [
        {
          id: REFRESH_STATUS_ACTION_ID,
          label: REFRESH_STATUS_ACTION_LABEL,
          onClick: options.syncResolutionActions?.refresh ?? refreshWorkflowSyncStatus,
          variant: "primary",
        },
      ],
    };
  }
  if (preflight.outcome === "unsafe_local_work_blocked") {
    const batches = preflight.unsafeBatches;
    const resolution = prioritizedResolution(batches);
    const hasDraft = batches.some((batch) => batch.kind === "draft");
    return {
      code: preflight.blockerCode ?? (hasDraft ? "draft_sync_failed" : "timer_sync_failed"),
      title: hasDraft
        ? "Local draft work needs attention"
        : "Local timer work needs attention",
      message:
        `Study App cannot safely include some locally saved work in ${copy.actionLabel}. Try again or contact the study team.`,
      details: batches
        .flatMap((batch) => {
          const details = [
            userSafeBatchReason(batch),
            batch.resolutionMessage ? `Next step: ${batch.resolutionMessage}` : null,
          ].filter((detail): detail is string => Boolean(detail));
          return details.length > 0 ? [details.join(" ")] : [];
        })
        .slice(0, 3),
      failureCause: aggregateFailureCause(batches),
      resolutionKind: resolution?.kind,
      resolutionMessage:
        resolution?.message ?? `Resolve unsafe locally saved work before ${copy.actionNoun}.`,
      terminalBlocking: true,
      actions: syncResolutionActions({
        batches,
        onConfirmDiscardSafeObsoleteLocalWork:
          options.syncResolutionActions?.confirmDiscardSafeObsoleteLocalWork,
        onRefresh: options.syncResolutionActions?.refresh,
        onRetry: options.syncResolutionActions?.retry,
        syncScope: options.syncScope,
      }),
    };
  }
  return null;
}

const OFFLINE_WORKFLOW_ACTION_MESSAGE =
  `Your browser is offline. ${workflowLocalSyncUncertaintySentence()} Reconnect to the internet before submitting workflow progress.`;

export function buildWorkflowActionAvailability(options: {
  editSessionLocked?: boolean;
  editBlockReason?: WorkflowEditBlockReason;
  editBlockDetail?: string | null;
  editSessionCanTakeOver?: boolean;
  editSessionTakeOver?: () => void | Promise<void>;
  isOnline: boolean;
  draftSync: Pick<WorkflowDraftSyncLike, "conflict"> &
    Partial<Pick<WorkflowDraftSyncLike, "hasPendingSync" | "isSyncing">>;
  pendingWork?: WorkflowPendingWorkGateView | null;
  pendingWorkScanComplete?: boolean;
  commandMode?: TerminalWorkflowCommandMode;
  connectivityQuality?: ConnectivityQualityState | null;
  syncScope?: WorkflowSyncScope;
  syncResolutionActions?: {
    confirmDiscardSafeObsoleteLocalWork?: () => void | Promise<void>;
    discardActiveDraft?: () => void | Promise<void>;
    refresh?: () => void | Promise<void>;
    retry?: () => void | Promise<void>;
    retryTerminalCommand?: () => void | Promise<void>;
    terminalCommandRecoveryDescriptor?: TerminalWorkflowCommandRecoveryDescriptor | null;
    terminalCommandRecoveryKind?: TerminalWorkflowCommandRecoveryKind;
  };
  staleAuth?: boolean;
  staleActiveDraftSync?: boolean;
  terminalActionPending?: boolean;
  terminalCommandJournal?: TerminalWorkflowCommandJournalScan | null;
}): WorkflowActionAvailability {
  const blockers: WorkflowActionBlocker[] = [];
  if (options.terminalActionPending) {
    blockers.push(terminalActionPendingBlocker());
  }
  const terminalCommandBlocker = terminalWorkflowCommandJournalBlocker(
    options.terminalCommandJournal,
    {
      descriptor: options.syncResolutionActions?.terminalCommandRecoveryDescriptor,
      refreshStatus: options.syncResolutionActions?.refresh,
      retry: options.syncResolutionActions?.retryTerminalCommand,
      recoveryKind: options.syncResolutionActions?.terminalCommandRecoveryKind,
    },
  );
  if (terminalCommandBlocker) {
    blockers.push(terminalCommandBlocker);
  }
  if (options.editSessionLocked) {
    blockers.push(
      editSessionLockedBlocker(options.editBlockReason, options.editBlockDetail, {
        canTakeOver: options.editSessionCanTakeOver,
        takeOver: options.editSessionTakeOver,
      }),
    );
  }
  if (options.staleAuth) {
    blockers.push({
      code: "stale_auth",
      title: "Session verification required",
      message: "Refresh your session before submitting workflow progress.",
    });
  }
  if (!options.isOnline) {
    blockers.push({
      code: "offline",
      title: "Workflow action unavailable offline",
      message: OFFLINE_WORKFLOW_ACTION_MESSAGE,
    });
  }
  const terminalPreflight = classifyTerminalWorkflowPreflight({
    commandMode: options.commandMode,
    draftConflict: Boolean(options.draftSync.conflict),
    pendingWork: options.pendingWork,
    pendingWorkScanComplete: options.pendingWorkScanComplete,
    syncScope: options.syncScope,
  });
  const terminalPreflightBlocker = workflowActionBlockerFromTerminalPreflight(
    terminalPreflight,
    options,
  );
  if (terminalPreflightBlocker) {
    blockers.push(terminalPreflightBlocker);
  }
  if (options.staleActiveDraftSync) {
    const actions: WorkflowActionBlockerAction[] = [];
    if (options.syncResolutionActions?.retry) {
      actions.push({
        id: TRY_AGAIN_ACTION_ID,
        label: TRY_AGAIN_ACTION_LABEL,
        onClick: options.syncResolutionActions.retry,
        variant: "primary",
      });
    }
    actions.push({
      id: REFRESH_STATUS_ACTION_ID,
      label: REFRESH_STATUS_ACTION_LABEL,
      onClick: options.syncResolutionActions?.refresh ?? refreshWorkflowSyncStatus,
      variant: "secondary",
    });
    blockers.push({
      code: "draft_sync_failed",
      title: "Draft sync is taking longer than expected",
      message:
        `The local draft sync has not completed within 15 seconds. Study App server may be slow or degraded. ${workflowLocalSyncUncertaintySentence({ subject: "draft" })}`,
      details: ["Active draft sync exceeded the 15-second stale sync threshold."],
      failureCause: "unstable",
      resolutionKind: "retry_after_reauth",
      resolutionMessage:
        "Refresh workflow status, then retry sync when Study App is responding normally.",
      actions,
    });
  }
  if (!terminalPreflight.availabilityBlocking) {
    const failedTimerCount = countProblemBatches(options.pendingWork, "timer");
    if (failedTimerCount > 0) {
      const batches = problemBatches(options.pendingWork, "timer");
      const resolution = prioritizedResolution(batches);
      blockers.push({
        code: "timer_sync_failed",
        title: "Timer sync did not complete",
        message:
          "Locally stored timer activity did not sync in the background. If it belongs to this workflow action, Study App will include it when you submit.",
        details: batchDiagnostics(options.pendingWork, "timer", ["failed", "blocked"]),
        failureCause: aggregateFailureCause(batches),
        resolutionKind: resolution?.kind,
        resolutionMessage:
          resolution?.message ??
          "Retry background sync if this timer activity is not included with submit.",
        actions: syncResolutionActions({
          batches,
          onConfirmDiscardSafeObsoleteLocalWork:
            options.syncResolutionActions?.confirmDiscardSafeObsoleteLocalWork,
          onRefresh: options.syncResolutionActions?.refresh,
          onRetry: options.syncResolutionActions?.retry,
          syncScope: options.syncScope,
        }),
      });
    }
    const failedDraftCount = countProblemBatches(options.pendingWork, "draft");
    if (failedDraftCount > 0) {
      const batches = problemBatches(options.pendingWork, "draft");
      const resolution = prioritizedResolution(batches);
      blockers.push({
        code: "draft_sync_failed",
        title: "Draft sync did not complete",
        message:
          "The local draft did not sync in the background. Study App will submit the current workflow content directly when possible.",
        details: batchDiagnostics(options.pendingWork, "draft", ["failed", "blocked"]),
        failureCause: aggregateFailureCause(batches),
        resolutionKind: resolution?.kind,
        resolutionMessage:
          resolution?.message ?? "Retry background draft sync if needed.",
        actions: syncResolutionActions({
          batches,
          onConfirmDiscardSafeObsoleteLocalWork:
            options.syncResolutionActions?.confirmDiscardSafeObsoleteLocalWork,
          onRefresh: options.syncResolutionActions?.refresh,
          onRetry: options.syncResolutionActions?.retry,
          syncScope: options.syncScope,
        }),
      });
    }
    const pendingTimerCount = countPendingBatches(options.pendingWork, "timer");
    if (pendingTimerCount > 0) {
      const copy = terminalCommandActionCopy(terminalPreflight.commandMode);
      blockers.push({
        code: "timer_sync_pending",
        title: "Timer sync is still pending",
        message:
          `Background timer sync is pending. Same-workflow timer activity will be included when you ${copy.actionVerb}.`,
      });
    }
  }
  const pendingDraftCount =
    !terminalPreflight.availabilityBlocking &&
    ((options.pendingWork?.draftCacheEntryCount ?? 0) ||
      countPendingBatches(options.pendingWork, "draft") ||
      (!options.staleActiveDraftSync &&
      (options.draftSync.hasPendingSync || options.draftSync.isSyncing)
        ? 1
        : 0));
  if (pendingDraftCount) {
    const copy = terminalCommandActionCopy(terminalPreflight.commandMode);
    blockers.push({
      code: "draft_sync_pending",
      title: "Draft sync is still pending",
      message:
        `Study App is saving draft work in the background. You can ${copy.actionVerb} when the workflow action is ready.`,
    });
  }
  const blockingBlockers = blockers.filter((blocker) => !isBackgroundSyncBlocker(blocker));
  return {
    available: blockingBlockers.length === 0,
    blockers,
    primaryBlocker: blockers[0] ?? null,
  };
}

function isBackgroundSyncBlocker(blocker: WorkflowActionBlocker) {
  if (blocker.terminalBlocking) {
    return false;
  }
  if (blocker.code === "durable_sync_scan_failed") {
    return false;
  }
  if (
    (blocker.code === "draft_sync_failed" || blocker.code === "timer_sync_failed") &&
    blocker.resolutionKind === "support_required"
  ) {
    return false;
  }
  return (
    blocker.code === "durable_sync_scan_pending" ||
    blocker.code === "draft_sync_pending" ||
    blocker.code === "draft_sync_failed" ||
    blocker.code === "timer_sync_pending" ||
    blocker.code === "timer_sync_failed"
  );
}

function userSafeServerLeaseFailureDetails(detail?: string | null) {
  if (!detail) {
    return undefined;
  }
  if (/failed to fetch|network request failed|api server/i.test(detail)) {
    return undefined;
  }
  return [detail];
}

export function workflowEditBlockerCopy(
  reason: WorkflowEditBlockReason | undefined,
  detail?: string | null,
): { title: string; message: string; details?: string[] } {
  if (reason === "server_lease_pending") {
    return {
      title: "Verifying edit ownership",
      message:
        "This task is read-only until Study App confirms this browser owns the server edit lease.",
    };
  }
  if (reason === "server_lease_blocked") {
    return {
      title: "Editing is open somewhere else",
      message:
        "This task is read-only here because another active tab, browser, or device owns editing on the server.",
      details: detail ? [detail] : undefined,
    };
  }
  if (reason === "server_lease_failed") {
    return {
      title: "Could not verify edit ownership",
      message:
        `Study App could not verify edit ownership because the server is slow or unreachable. This task is read-only until ownership can be confirmed. ${workflowLocalSyncUncertaintySentence()}`,
      details: userSafeServerLeaseFailureDetails(detail),
    };
  }
  return {
    title: "Editing is owned by another local session",
    message:
      "This task is read-only in the current tab because this browser profile has a different local edit session for the task. This can happen if another tab is open, or briefly after a reload or recovery.",
  };
}

export function shouldShowEditOwnershipPausedRail(
  reason: WorkflowEditBlockReason | undefined,
) {
  return reason === "server_lease_pending" || reason === "server_lease_failed";
}

export function editSessionLockedBlocker(
  reason?: WorkflowEditBlockReason,
  detail?: string | null,
  options?: {
    canTakeOver?: boolean;
    takeOver?: () => void | Promise<void>;
  },
): WorkflowActionBlocker {
  const actions: WorkflowActionBlockerAction[] = [];
  if (options?.canTakeOver && options.takeOver) {
    actions.push({
      label: reason === "server_lease_blocked" ? "Request editing here" : "Take over editing",
      onClick: options.takeOver,
      variant: "primary",
    });
  }
  return {
    code: "edit_session_locked",
    ...workflowEditBlockerCopy(reason, detail),
    actions: actions.length ? actions : undefined,
  };
}

export function terminalActionPendingBlocker(): WorkflowActionBlocker {
  return {
    code: "terminal_action_in_flight",
    title: "Workflow action already in progress",
    message: "Wait for the current workflow action to finish before trying again.",
  };
}

function isTerminalCommandRecoveryBlocker(blocker: WorkflowActionBlocker) {
  return TERMINAL_COMMAND_RECOVERY_BLOCKER_CODES.has(blocker.code);
}

export function terminalWorkflowCommandJournalBlocker(
  scan: TerminalWorkflowCommandJournalScan | null | undefined,
  options: {
    descriptor?: TerminalWorkflowCommandRecoveryDescriptor | null;
    refreshStatus?: () => void | Promise<void>;
    recoveryKind?: TerminalWorkflowCommandRecoveryKind;
    retry?: () => void | Promise<void>;
  } = {},
): WorkflowActionBlocker | null {
  if (!scan || scan.status === "idle") {
    return null;
  }
  const refreshStatus = options.refreshStatus ?? refreshWorkflowSyncStatus;
  const actions: WorkflowActionBlockerAction[] = [
    {
      id: REFRESH_STATUS_ACTION_ID,
      label: REFRESH_STATUS_ACTION_LABEL,
      onClick: refreshStatus,
      variant: "primary",
    },
  ];
  if (scan.status === "scan_failed") {
    return {
      code: "terminal_command_recovery_scan_failed",
      title: "Could not check workflow command recovery",
      message:
        "Study App could not check a previous workflow command saved in this browser. Refresh workflow status before submitting more changes.",
      details: scan.scanErrors.slice(0, 3),
      actions,
    };
  }
  const descriptor = options.descriptor ?? null;
  const recoveryKind = descriptor?.recoveryKind ?? options.recoveryKind;
  const selectedRecordStatus = descriptor?.record.status ?? scan.status;
  if (scan.status === "unreachable" || recoveryKind === "server_unreachable") {
    return {
      code: "terminal_command_recovery_unreachable",
      title: "Workflow command recovery pending",
      message:
        `Study App could not reach the server to confirm a previous workflow command. ${workflowLocalSyncUncertaintySentence()} Refresh status or try again when the server is reachable.`,
      details: [`${scan.unreachableCount} command status check unreachable.`],
      actions,
    };
  }
  if (selectedRecordStatus === "not_found") {
    const notFoundActions: WorkflowActionBlockerAction[] = [];
    const resolvedRecoveryKind = recoveryKind ?? "retry_saved_command";
    const retry = options.retry;
    const canSubmitCurrentVersion =
      resolvedRecoveryKind === "submit_current_version" &&
      (descriptor ? descriptor.canSubmitCurrentVersion : true) &&
      retry;
    const canRetrySavedCommand =
      resolvedRecoveryKind === "retry_saved_command" &&
      (descriptor ? descriptor.canRetrySavedCommand : true) &&
      retry;
    if (canSubmitCurrentVersion) {
      notFoundActions.push({
        id: SUBMIT_CURRENT_VERSION_ACTION_ID,
        label: SUBMIT_CURRENT_VERSION_ACTION_LABEL,
        onClick: retry,
        variant: "primary",
      });
    } else if (canRetrySavedCommand) {
      notFoundActions.push({
        id: TRY_AGAIN_ACTION_ID,
        label: TRY_AGAIN_ACTION_LABEL,
        onClick: retry,
        variant: "primary",
      });
    }
    notFoundActions.push({
      id: REFRESH_STATUS_ACTION_ID,
      label: REFRESH_STATUS_ACTION_LABEL,
      onClick: refreshStatus,
      variant: notFoundActions.length ? "secondary" : "primary",
    });
    const message =
      resolvedRecoveryKind === "submit_current_version"
        ? "A previous workflow command was not found on the server, and this browser now has updated local content. Submit current version will safely fence the missing command id before sending the current local version."
        : resolvedRecoveryKind === "legacy_unrecoverable"
          ? "A previous workflow command was not found on the server, but this browser cannot verify a safe automatic retry. Refresh workflow status or send a report to the study team."
          : "A previous workflow command was not found on the server. Try again will safely retry the saved command id.";
    return {
      code: "terminal_command_recovery_not_found",
      title:
        resolvedRecoveryKind === "submit_current_version"
          ? "Submit current version"
          : "Workflow command needs retry",
      message,
      details: [`${scan.notFoundCount} command not found on the server.`],
      actions: notFoundActions.length ? notFoundActions : undefined,
    };
  }
  return {
    code: "terminal_command_recovery_pending",
    title: "Workflow command recovery pending",
    message:
      `Study App is checking a previous workflow command before more workflow changes can be submitted. ${workflowLocalSyncUncertaintySentence()}`,
    details: [`${scan.pendingCount || scan.activeRecords.length} command pending recovery.`],
    actions,
  };
}

export function stalePlanLockConfirmationBlocker(): WorkflowActionBlocker {
  return {
    code: "stale_confirmation",
    title: "Confirmation expired",
    message:
      "The task or draft changed after this confirmation opened. Review the current content and submit again.",
  };
}

export function firstWorkflowActionBlocker(
  availability: WorkflowActionAvailability,
  options: { allowTerminalCommandRecovery?: boolean } = {},
): WorkflowActionBlocker | null {
  return (
    availability.blockers.find(
      (blocker) =>
        !isBackgroundSyncBlocker(blocker) &&
        !(
          options.allowTerminalCommandRecovery &&
          blocker.code === "terminal_command_recovery_not_found" &&
          isTerminalCommandRecoveryBlocker(blocker)
        ),
    ) ?? null
  );
}

function errorStatus(error: unknown) {
  if (
    error instanceof Error &&
    error.name === "WorkflowDraftFlushBlockedError" &&
    "status" in error &&
    typeof error.status === "string"
  ) {
    return error.status;
  }
  if (error instanceof Error && error.message.startsWith("blocked:")) {
    return error.message.slice("blocked:".length);
  }
  return null;
}

function terminalCommandErrorCode(error: unknown) {
  if (
    error instanceof Error &&
    error.name === "WorkflowTerminalCommandFailedError" &&
    "status" in error
  ) {
    const status = (error as { status?: { error_code?: unknown } }).status;
    return typeof status?.error_code === "string" ? status.error_code : null;
  }
  return null;
}

export function workflowActionBlockerFromError(
  error: unknown,
  fallbackMessage: string,
  options?: {
    connectivity?: (ConnectivityQualityState & Partial<WorkflowConnectivitySnapshot>) | null;
    refreshStatus?: () => void | Promise<void>;
    retry?: () => void | Promise<void>;
  },
): WorkflowActionBlocker {
  if (
    error instanceof Error &&
    "status" in error &&
    (error as { status?: unknown }).status === 401
  ) {
    return {
      code: "stale_auth",
      title: "Session verification required",
      message: "Sign in again or refresh your session before submitting workflow progress.",
    };
  }
  const status = errorStatus(error);
  if (status === "offline") {
    return {
      code: "offline",
      title: "Workflow action unavailable offline",
      message: OFFLINE_WORKFLOW_ACTION_MESSAGE,
    };
  }
  if (status === "conflict") {
    return {
      code: "draft_conflict",
      title: "Resolve the draft conflict first",
      message: "Choose which draft to keep before submitting workflow progress.",
    };
  }
  if (status === "failed") {
    return {
      code: "draft_sync_failed",
      title: "Draft sync did not complete",
      message:
        `The local draft could not be synced. ${workflowLocalSyncUncertaintySentence({ subject: "draft" })} Retry when Study App is available.`,
    };
  }
  if (terminalCommandErrorCode(error) === "timing_evidence_missing") {
    return {
      code: "timing_evidence_missing",
      title: "Timer start evidence is missing",
      message:
        "Study App could not find durable timer start evidence for this workflow action. Study App has not confirmed local workflow changes on the server. Start or resume the timer in this browser, then retry the action.",
      details: error instanceof Error && error.message ? [error.message] : undefined,
      actions: workflowActionRecoveryActions(options),
    };
  }
  if (error instanceof Error && error.name === "WorkflowPendingTimerSyncBlockedError") {
    return {
      code: "timer_sync_pending",
      title: "Timer sync is still pending",
      message:
        "Background timer sync is pending. If timer work cannot be safely bundled with this workflow action, recover timer sync before submitting.",
    };
  }
  if (error instanceof Error && error.name === "WorkflowTerminalTimerQueueReadError") {
    return {
      code: "timer_sync_failed",
      title: "Timer data needs support",
      message:
        `Study App could not read locally stored timer activity for this workflow. ${workflowLocalSyncUncertaintySentence({ subject: "timer data" })}`,
      resolutionKind: "support_required",
      resolutionMessage:
        "Retry after refreshing the workflow. If the issue persists, send a report to the study team.",
      details: [error.message],
    };
  }
  if (error instanceof Error && error.name === "WorkflowTerminalCommandRecoveryBlockedError") {
    return {
      code: "workflow_action_failed",
      title: "Refresh workflow status before retrying",
      message: error.message,
      actions: workflowActionRecoveryActions({
        refreshStatus: options?.refreshStatus,
      }),
    };
  }
  if (error instanceof Error && error.name === "WorkflowPendingDurableSyncBlockedError") {
    const preflight =
      "preflightResult" in error
        ? (error.preflightResult as TerminalWorkflowPreflightPolicyResult | undefined)
        : undefined;
    if (preflight?.outcome === "draft_conflict_blocked") {
      const copy = terminalCommandActionCopy(preflight.commandMode);
      return {
        code: "draft_conflict",
        title: "Resolve the draft conflict first",
        message: `Choose which draft to keep before ${copy.actionLabel}.`,
      };
    }
    if (preflight?.outcome === "unsafe_local_work_blocked") {
      const batches = preflight.unsafeBatches;
      const resolution = prioritizedResolution(batches);
      const hasDraft = batches.some((batch) => batch.kind === "draft");
      const copy = terminalCommandActionCopy(preflight.commandMode);
      return {
        code: preflight.blockerCode ?? (hasDraft ? "draft_sync_failed" : "timer_sync_failed"),
        title: hasDraft
          ? "Local draft work needs attention"
          : "Local timer work needs attention",
        message:
          `Study App cannot safely include some locally saved work in ${copy.actionLabel}. Try again or contact the study team.`,
        details: batches
          .flatMap((batch) => {
            const details = [
              userSafeBatchReason(batch),
              batch.resolutionMessage ? `Next step: ${batch.resolutionMessage}` : null,
            ].filter((detail): detail is string => Boolean(detail));
            return details.length > 0 ? [details.join(" ")] : [];
          })
          .slice(0, 3),
        failureCause: aggregateFailureCause(batches),
        resolutionKind: resolution?.kind,
        resolutionMessage:
          resolution?.message ?? `Resolve unsafe locally saved work before ${copy.actionNoun}.`,
        terminalBlocking: true,
        actions: workflowActionRecoveryActions(options),
      };
    }
    const pendingWork =
      "pendingWork" in error ? (error.pendingWork as WorkflowPendingWorkStatusView) : null;
    if (
      pendingWork &&
      (pendingWork.pendingDraftBatchCount > 0 || pendingWork.draftCacheEntryCount > 0)
    ) {
      return {
        code: "draft_sync_pending",
        title: "Draft sync is still pending",
        message:
          "Locally stored draft work must sync to the server before this workflow can be submitted.",
      };
    }
    return {
      code: "timer_sync_pending",
      title: "Timer sync is still pending",
      message:
        "Background timer sync is pending. If timer work cannot be safely bundled with this workflow action, recover timer sync before submitting.",
    };
  }
  if (error instanceof Error && error.name === "WorkflowDurableSyncScanFailedError") {
    const preflight =
      "preflightResult" in error
        ? (error.preflightResult as TerminalWorkflowPreflightPolicyResult | undefined)
        : undefined;
    const copy = terminalCommandActionCopy(preflight?.commandMode ?? "workflow_action");
    return {
      code: "durable_sync_scan_failed",
      title: "Could not check locally saved work",
      message:
        `Study App could not verify locally stored work. Refresh the page and retry before you ${copy.actionVerb}.`,
      details:
        "scanErrors" in error && Array.isArray(error.scanErrors)
          ? error.scanErrors.slice(0, 3)
          : undefined,
    };
  }
  const recoveryActions = workflowActionRecoveryActions(options);
  const connectivity = options?.connectivity;
  const connectivityBlocker = workflowSubmitConnectivityBlocker({
    connectivity:
      connectivity && typeof connectivity.browserOnline === "boolean"
        ? {
            apiReachable: connectivity.apiReachable ?? null,
            browserOnline: connectivity.browserOnline,
            quality: connectivity.quality,
          }
        : null,
    error,
  });
  if (connectivityBlocker) {
    return {
      ...connectivityBlocker,
      actions: recoveryActions,
    };
  }
  return {
    code: "workflow_action_failed",
    title: "Workflow action did not complete",
    message: fallbackMessage,
    details: error instanceof Error && error.message ? [error.message] : undefined,
  };
}

function workflowActionRecoveryActions(options?: {
  refreshStatus?: () => void | Promise<void>;
  retry?: () => void | Promise<void>;
}) {
  const actions: WorkflowActionBlockerAction[] = [];
  if (options?.refreshStatus) {
    actions.push({
      id: REFRESH_STATUS_ACTION_ID,
      label: REFRESH_STATUS_ACTION_LABEL,
      onClick: options.refreshStatus,
      variant: "primary",
    });
  }
  if (options?.retry) {
    actions.push({
      id: TRY_AGAIN_ACTION_ID,
      label: TRY_AGAIN_ACTION_LABEL,
      onClick: options.retry,
      variant: options.refreshStatus ? "secondary" : "primary",
    });
  }
  return actions.length ? actions : undefined;
}
