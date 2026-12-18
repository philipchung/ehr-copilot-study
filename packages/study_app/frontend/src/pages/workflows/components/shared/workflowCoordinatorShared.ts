import type { HeaderBadge } from "../../../../components/common/PageScaffold";
import type {
  TaskEditLeaseIdentityPayload,
  WorkflowCommandDecision,
  WorkflowCommandPayload,
  WorkflowCommandStatus,
  WorkflowCommandType,
} from "../../../../api/requestTypes";
import { ApiError } from "../../../../api/client";
import {
  abandonWorkflowCommand,
  getWorkflowCommandStatus,
  submitWorkflowCommand,
  type WorkflowStepDescriptor,
} from "../../../../api/workflows";
import { sessionBrowserStorage } from "../../../../browserStorage";
import type {
  WorkflowPendingWorkScan,
  WorkflowSyncScope,
} from "../../../../stores/workflowSyncQueue";
import { ensureClientIdentity } from "../../../../stores/clientIdentity";
import { toTerminalWorkflowTimerEvent } from "../../../../stores/taskTimerEventPayloads";
import {
  cleanupAcceptedTaskTimerEventBatchesForScope,
  clearQueuedTaskTimerEventsById,
  clearTaskTimerIntegrityDiagnosticsById,
  flushTaskTimerEventQueue,
  readTaskTimerTerminalBundleForCommand,
  scanPendingTaskTimerEventQueue,
  type TaskTimerIntegrityDiagnostic,
} from "../../../../stores/taskTimerEventQueue";
import {
  TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION,
  deleteTerminalWorkflowCommandJournalRecord,
  findActiveTerminalWorkflowCommandJournalRecord,
  findReusableTerminalWorkflowCommandJournalRecord,
  listTerminalWorkflowCommandJournalRecordsForTask,
  saveTerminalWorkflowCommandJournalRecord,
  updateTerminalWorkflowCommandJournalRecord,
  type TerminalWorkflowCommandJournalProjectionStatus,
  type TerminalWorkflowCommandJournalRecord,
  type TerminalWorkflowCommandJournalScan,
} from "../../../../stores/terminalWorkflowCommandJournal";
import { scanPendingWorkflowSyncWork } from "../../../../stores/workflowSyncQueue";
import type { DraftState } from "../workflowTypes";
import {
  classifyTerminalWorkflowPreflight,
  type TerminalWorkflowCommandMode,
  type TerminalWorkflowPreflightPolicyResult,
} from "./terminalWorkflowPreflightPolicy";

export type WorkflowDraftConflict = {
  localDraft: DraftState;
  serverDraft: DraftState;
};

export type WorkflowDraftFlushResult =
  | { status: "clean"; draft: DraftState | null }
  | { status: "saved"; draft: DraftState | null }
  | { status: "offline"; draft: DraftState | null }
  | { status: "conflict"; draft: DraftState | null }
  | { status: "failed"; draft: DraftState | null; error: unknown };

export type WorkflowDraftSyncLike = {
  activeSyncStartedAtMs?: number | null;
  hasPendingSync: boolean;
  isSyncing: boolean;
  conflict: WorkflowDraftConflict | null;
  flushDraft: () => Promise<WorkflowDraftFlushResult>;
};

export type WorkflowDraftController = WorkflowDraftSyncLike & {
  clearLocalDraft: () => Promise<void>;
  draftState: DraftState | null;
  queueDraft: (draft: DraftState) => Promise<void>;
};

export const TERMINAL_WORKFLOW_ACTION_TIMEOUT_MS = 30_000;
export const FINAL_SUBMIT_DRAFT_FLUSH_TIMEOUT_MS = 5_000;
const TERMINAL_TIMER_PREPARATION_TIMEOUT_MS = 3_000;
const TERMINAL_WORKFLOW_COMMAND_SUBMIT_TIMEOUT_MS = 25_000;
const TERMINAL_WORKFLOW_COMMAND_STATUS_POLL_INTERVAL_MS = 1_000;
const TERMINAL_WORKFLOW_COMMAND_STATUS_POLL_TIMEOUT_MS = 10_000;
const TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS = 5_000;
const TERMINAL_WORKFLOW_COMMAND_STORAGE_PREFIX =
  "study-app:terminal-workflow-command:v1";
const TERMINAL_WORKFLOW_COMMAND_SENT_AT_PREFIX =
  "study-app:terminal-workflow-command-sent-at:v1";
const TERMINAL_WORKFLOW_ACTION_LOCK_PREFIX = "study-app:terminal-workflow-action";
const TERMINAL_COMMAND_SENT_AT_MAX_DIRECT_PAST_SKEW_MS = 12 * 60 * 60 * 1000;
const TERMINAL_COMMAND_SENT_AT_MAX_FUTURE_SKEW_MS = 5 * 60 * 1000;
const TIMER_EVENT_TIMESTAMP_INVALID_DIAGNOSTIC_CODE =
  "timer_event_timestamp_invalid";
const terminalCommandMemoryStore = new Map<string, string>();
const terminalCommandSentAtMemoryStore = new Map<string, string>();

export type WorkflowTimerLike = {
  flushPendingEvents?: () => Promise<void>;
  isRunning: boolean;
  resumeTrackingAfterTerminalSubmitFailure?: () => void;
  start: () => Promise<void>;
  stopTracking?: () => void;
  suspendTrackingForTerminalSubmit?: (options?: { finalizesWorkflow?: boolean }) => void;
  touch: () => void;
};

export type WorkflowTimerSnapshotPayload = {
  timer_snapshot: {
    raw_elapsed_seconds: number;
    system_active_seconds: number;
  };
};

export type WorkflowNavigateToView<TView extends string> = (
  view?: TView,
  replace?: boolean,
) => Promise<void>;

export type WorkflowViewRoutingOptions<TView extends string> = {
  activeView: TView;
  requestedView?: TView;
  serverWorkflowStep?: TView;
  workflowSteps: WorkflowStepDescriptor[];
  navigateToView: WorkflowNavigateToView<TView>;
};

export type WorkflowViewRoutingResult<TView extends string> = {
  goToView: (
    view?: TView,
    replace?: boolean,
    deferNormalization?: boolean,
  ) => Promise<void>;
  pendingView: TView | null;
  clearPendingView: () => void;
};

export type WorkflowSyncStateResult = {
  activeDraftSyncStale: boolean;
  hasDraftConflict: boolean;
  pendingWork: WorkflowPendingWorkScan | null;
  pendingWorkScanComplete: boolean;
  retrySync: (() => Promise<void>) | undefined;
  syncBadge: HeaderBadge;
  syncStatus: string;
  unsavedChangesGuard: {
    shouldWarn: boolean;
    isBlocked: boolean;
    proceed: (() => void) | undefined;
    reset: (() => void) | undefined;
  };
};

export type WorkflowPendingWorkStatusView = Pick<
  WorkflowPendingWorkScan,
  | "blockedBatchCount"
  | "draftCacheEntryCount"
  | "failedBatchCount"
  | "pendingBatchCount"
  | "pendingDraftBatchCount"
  | "pendingTimerBatchCount"
  | "status"
> &
  Partial<
    Pick<
      WorkflowPendingWorkScan,
      | "malformedOwnedTimerEventCount"
      | "malformedTimerEventCount"
      | "malformedUnknownOwnerTimerEventCount"
      | "pendingRawTimerEventCount"
      | "scanErrors"
      | "scanFailed"
    >
  >;

export function describeWorkflowPendingWorkStatus(scan: WorkflowPendingWorkStatusView) {
  if (scan.status === "idle") {
    return "No pending local work.";
  }
  if (scan.status === "scan_failed" || scan.scanFailed) {
    return "Could not check locally saved work.";
  }
  if (scan.status === "blocked") {
    return `${scan.blockedBatchCount} blocked local sync batch${
      scan.blockedBatchCount === 1 ? "" : "es"
    }.`;
  }
  if (scan.status === "failed") {
    return `${scan.failedBatchCount} failed local sync batch${
      scan.failedBatchCount === 1 ? "" : "es"
    }.`;
  }
  const details = [
    scan.pendingDraftBatchCount > 0
      ? `${scan.pendingDraftBatchCount} draft batch${
          scan.pendingDraftBatchCount === 1 ? "" : "es"
        }`
      : null,
    scan.pendingTimerBatchCount > 0
      ? `${scan.pendingTimerBatchCount} timer batch${
          scan.pendingTimerBatchCount === 1 ? "" : "es"
        }`
      : null,
    scan.draftCacheEntryCount > 0
      ? `${scan.draftCacheEntryCount} draft cache entr${
          scan.draftCacheEntryCount === 1 ? "y" : "ies"
        }`
      : null,
  ].filter(Boolean);
  return details.length > 0
    ? `Pending local work: ${details.join(", ")}.`
    : `${scan.pendingBatchCount} pending local sync batch${
        scan.pendingBatchCount === 1 ? "" : "es"
      }.`;
}

export type WorkflowAdminReviewState = {
  isAdminDetailsDrawerOpen: boolean;
  toggleAdminDetailsDrawer: () => void;
  correctionReason: string;
  setCorrectionReason: (value: string) => void;
  correctionPlan: string;
  setCorrectionPlan: (value: string) => void;
  submitCorrection: (
    submitter: (payload: { reason: string; planText: string }) => Promise<void>,
  ) => Promise<void>;
};

export type WorkflowTaskVersionState = {
  draftVersion: number;
  finalVersion: number;
};

export class WorkflowDraftFlushBlockedError extends Error {
  readonly status: Exclude<WorkflowDraftFlushResult["status"], "clean" | "saved">;
  readonly originalError: unknown;

  constructor(result: Exclude<WorkflowDraftFlushResult, { status: "clean" | "saved" }>) {
    const message =
      result.status === "offline"
        ? "Draft sync is offline."
        : result.status === "conflict"
          ? "Draft sync has a conflict."
          : "Draft sync failed.";
    super(message);
    this.name = "WorkflowDraftFlushBlockedError";
    this.status = result.status;
    this.originalError = result.status === "failed" ? result.error : null;
  }
}

export class WorkflowPendingTimerSyncBlockedError extends Error {
  constructor() {
    super(
      "Study App must sync locally stored timer activity before this workflow can continue. Your timer data remains saved in this browser; wait a moment, then retry sync.",
    );
    this.name = "WorkflowPendingTimerSyncBlockedError";
  }
}

export class WorkflowTerminalTimerQueueReadError extends Error {
  readonly originalError: unknown;

  constructor(error: unknown) {
    super(
      "Study App could not read locally stored timer activity for this workflow. Timer data remains saved in this browser; retry or send a report to the study team.",
    );
    this.name = "WorkflowTerminalTimerQueueReadError";
    this.originalError = error;
  }
}

export type WorkflowDurableSyncPreSubmitPolicy =
  | "timer_only"
  | "draft_and_timer"
  | "terminal_payload";

export class WorkflowPendingDurableSyncBlockedError extends Error {
  readonly pendingWork: WorkflowPendingWorkScan;
  readonly policy: WorkflowDurableSyncPreSubmitPolicy;
  readonly preflightResult?: TerminalWorkflowPreflightPolicyResult;

  constructor(options: {
    pendingWork: WorkflowPendingWorkScan;
    policy: WorkflowDurableSyncPreSubmitPolicy;
    preflightResult?: TerminalWorkflowPreflightPolicyResult;
  }) {
    const hasDraftWork =
      options.pendingWork.pendingDraftBatchCount > 0 ||
      options.pendingWork.draftCacheEntryCount > 0;
    super(
      hasDraftWork
        ? "Study App has locally stored draft work that needs to be synced to the server. Please sync your work and try again."
        : "Study App has locally stored workflow data that needs to be synced to the server. Please sync your work and try again.",
    );
    this.name = "WorkflowPendingDurableSyncBlockedError";
    this.pendingWork = options.pendingWork;
    this.policy = options.policy;
    this.preflightResult = options.preflightResult;
  }
}

export class WorkflowDurableSyncScanFailedError extends Error {
  readonly preflightResult?: TerminalWorkflowPreflightPolicyResult;
  readonly scanErrors: string[];

  constructor(
    scanErrors: string[] = [],
    options?: { preflightResult?: TerminalWorkflowPreflightPolicyResult },
  ) {
    super(
      "Study App could not check locally stored workflow data. Please refresh and try again.",
    );
    this.name = "WorkflowDurableSyncScanFailedError";
    this.preflightResult = options?.preflightResult;
    this.scanErrors = scanErrors;
  }
}

export class WorkflowTerminalActionTimeoutError extends Error {
  readonly timeoutMs: number;

  constructor(timeoutMs = TERMINAL_WORKFLOW_ACTION_TIMEOUT_MS) {
    const timeoutSeconds = Math.max(1, Math.ceil(timeoutMs / 1000));
    const timeoutUnit = timeoutSeconds === 1 ? "second" : "seconds";
    super(
      `The workflow action or server status check did not finish within ${timeoutSeconds} ${timeoutUnit}. Refresh workflow status before trying again.`,
    );
    this.name = "WorkflowTerminalActionTimeoutError";
    this.timeoutMs = timeoutMs;
  }
}

export class WorkflowTerminalCommandRecoveryBlockedError extends Error {
  constructor() {
    super(
      "A previous workflow command is still being recovered. Refresh workflow status or retry after recovery completes before changing this command.",
    );
    this.name = "WorkflowTerminalCommandRecoveryBlockedError";
  }
}

export class WorkflowTerminalCommandJournalWriteError extends Error {
  readonly originalError: unknown;

  constructor(error: unknown) {
    super(
      "Study App could not durably save this workflow command before sending it. No workflow command was sent. Study App has not confirmed local workflow changes on the server; refresh and try again.",
    );
    this.name = "WorkflowTerminalCommandJournalWriteError";
    this.originalError = error;
  }
}

class WorkflowTerminalActionAbortedError extends Error {
  constructor() {
    super("The workflow action was aborted locally.");
    this.name = "WorkflowTerminalActionAbortedError";
  }
}

export class WorkflowTerminalCommandFailedError extends Error {
  readonly status: WorkflowCommandStatus;

  constructor(status: WorkflowCommandStatus) {
    const detail =
      typeof status.detail === "string"
        ? status.detail
        : typeof status.error_message === "string"
          ? status.error_message
          : typeof status.error === "string"
            ? status.error
            : "The workflow command failed.";
    super(detail);
    this.name = "WorkflowTerminalCommandFailedError";
    this.status = status;
  }
}

export function isWorkflowDraftFlushSuccessful(
  result: WorkflowDraftFlushResult,
): result is Extract<WorkflowDraftFlushResult, { status: "clean" | "saved" }> {
  return result.status === "clean" || result.status === "saved";
}

export function isRetryableWorkflowDraftFlushBlockedError(
  error: unknown,
): error is WorkflowDraftFlushBlockedError {
  if (!(error instanceof WorkflowDraftFlushBlockedError) || error.status !== "failed") {
    return false;
  }
  const originalError = error.originalError;
  if (originalError instanceof ApiError) {
    return (
      originalError.retryable ||
      originalError.timedOut ||
      originalError.status === 0 ||
      originalError.status === 401 ||
      originalError.status === 408 ||
      originalError.status === 429 ||
      originalError.status >= 500
    );
  }
  return (
    originalError instanceof Error &&
    (originalError.message.includes("pending changes after flush") ||
      originalError.message.includes("waiting for edit authority"))
  );
}

export function requireWorkflowCompletionDraftVersion(options: {
  draft: DraftState | null | undefined;
  draftSync: Pick<WorkflowDraftController, "draftState">;
  flushResult: WorkflowDraftFlushResult;
  taskVersionState: WorkflowTaskVersionState;
}) {
  if (!isWorkflowDraftFlushSuccessful(options.flushResult)) {
    throw new WorkflowDraftFlushBlockedError(options.flushResult);
  }
  return (
    options.flushResult.draft?.draftVersion ??
    options.draftSync.draftState?.draftVersion ??
    options.draft?.draftVersion ??
    options.taskVersionState.draftVersion
  );
}

export async function requireWorkflowTimerSyncComplete(scope?: WorkflowSyncScope) {
  const clientIdentity = ensureClientIdentity();
  const scopeOptions = scope ? { scope } : {};
  await flushTaskTimerEventQueue({ clientIdentity, ...scopeOptions });
  const pendingWork = await scanPendingWorkflowSyncWork({
    clientIdentity,
    includeDraftCaches: false,
    ...scopeOptions,
    scanRawTimerEvents: () =>
      scanPendingTaskTimerEventQueue({
        clientIdentity,
        ...scopeOptions,
      }),
  });
  if (pendingWork.scanFailed) {
    throw new WorkflowDurableSyncScanFailedError(pendingWork.scanErrors);
  }
  if (pendingWork.pendingTimerBatchCount > 0) {
    throw new WorkflowPendingTimerSyncBlockedError();
  }
}

export async function requireWorkflowDurableSyncComplete(scope?: WorkflowSyncScope) {
  const clientIdentity = ensureClientIdentity();
  const scopeOptions = scope ? { scope } : {};
  await flushTaskTimerEventQueue({ clientIdentity, ...scopeOptions });
  const pendingWork = await scanPendingWorkflowSyncWork({
    clientIdentity,
    includeDraftCaches: true,
    ...scopeOptions,
    scanRawTimerEvents: () =>
      scanPendingTaskTimerEventQueue({
        clientIdentity,
        ...scopeOptions,
      }),
  });
  if (pendingWork.scanFailed) {
    throw new WorkflowDurableSyncScanFailedError(pendingWork.scanErrors);
  }
  if (pendingWork.pendingBatchCount > 0) {
    throw new WorkflowPendingDurableSyncBlockedError({
      pendingWork,
      policy: "draft_and_timer",
    });
  }
}

export async function flushAndRequireWorkflowDurableSyncComplete(
  flushPendingEvents?: () => Promise<void>,
  scope?: WorkflowSyncScope,
) {
  if (flushPendingEvents) {
    await flushPendingEvents();
  }
  await requireWorkflowDurableSyncComplete(scope);
}

export async function requireTerminalWorkflowDurableSyncReady(
  flushPendingEvents?: () => Promise<void>,
  scope?: WorkflowSyncScope,
  options?: {
    commandMode?: TerminalWorkflowCommandMode;
    draftConflict?: boolean;
    timerFlushTimeoutMs?: number;
  },
) {
  if (flushPendingEvents) {
    await runBestEffortTerminalTimerWork(
      flushPendingEvents,
      "Timer background flush failed before terminal workflow command; terminal command will attempt to bundle queued same-scope timer events.",
      options?.timerFlushTimeoutMs,
    );
  }
  const clientIdentity = ensureClientIdentity();
  const scopeOptions = scope ? { scope } : {};
  const pendingWork = await scanPendingWorkflowSyncWork({
    clientIdentity,
    includeDraftCaches: true,
    ...scopeOptions,
    scanRawTimerEvents: async () => {
      return scanPendingTaskTimerEventQueue({
        clientIdentity,
        ...scopeOptions,
      });
    },
  });
  const preflightResult = classifyTerminalWorkflowPreflight({
    commandMode: options?.commandMode,
    draftConflict: options?.draftConflict,
    pendingWork,
    pendingWorkScanComplete: true,
    syncScope: scope,
  });
  if (preflightResult.outcome === "scan_failed") {
    throw new WorkflowDurableSyncScanFailedError(pendingWork.scanErrors, {
      preflightResult,
    });
  }
  if (preflightResult.terminalBlocking) {
    throw new WorkflowPendingDurableSyncBlockedError({
      pendingWork,
      policy: "terminal_payload",
      preflightResult,
    });
  }
}

export function getOrCreateTerminalWorkflowCommandId(options: {
  authenticatedUserId?: string | null;
  commandType: WorkflowCommandType;
  payloadFingerprint?: string | null;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const key = terminalWorkflowCommandStorageKey(options);
  const existing = readTerminalWorkflowCommandId(key);
  if (existing) {
    return existing;
  }
  const commandId = createTerminalWorkflowCommandId();
  writeTerminalWorkflowCommandId(key, commandId);
  return commandId;
}

function clearTerminalWorkflowCommandId(options: {
  authenticatedUserId?: string | null;
  commandId: string;
  commandType: WorkflowCommandType;
  payloadFingerprint?: string | null;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const key = terminalWorkflowCommandStorageKey(options);
  const existing = readTerminalWorkflowCommandId(key);
  if (existing === options.commandId) {
    terminalCommandMemoryStore.delete(key);
    sessionBrowserStorage.remove(key);
  }
}

function terminalWorkflowCommandStorageKey(options: {
  authenticatedUserId?: string | null;
  commandType: WorkflowCommandType;
  payloadFingerprint?: string | null;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const fingerprintSegment = options.payloadFingerprint
    ? `:${options.payloadFingerprint}`
    : "";
  return `${TERMINAL_WORKFLOW_COMMAND_STORAGE_PREFIX}:${
    options.authenticatedUserId ?? "anonymous"
  }:${options.taskId}:${
    options.taskWorkArtifactId ?? "none"
  }:${options.commandType}${fingerprintSegment}`;
}

function readTerminalWorkflowCommandId(key: string) {
  return sessionBrowserStorage.getString(key) ?? terminalCommandMemoryStore.get(key) ?? null;
}

function writeTerminalWorkflowCommandId(key: string, commandId: string) {
  terminalCommandMemoryStore.set(key, commandId);
  sessionBrowserStorage.setString(key, commandId);
}

function createTerminalWorkflowCommandId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `workflow-command-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function getOrCreateTerminalWorkflowCommandSentAt(options: {
  authenticatedUserId?: string | null;
  commandType: WorkflowCommandType;
  materialFingerprint: string;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const key = terminalWorkflowCommandSentAtStorageKey(options);
  const existing =
    sessionBrowserStorage.getString(key) ?? terminalCommandSentAtMemoryStore.get(key);
  if (existing && terminalWorkflowCommandSentAtIsPlausible(existing)) {
    return existing;
  }
  const sentAt = new Date().toISOString();
  terminalCommandSentAtMemoryStore.set(key, sentAt);
  sessionBrowserStorage.setString(key, sentAt);
  return sentAt;
}

function terminalWorkflowCommandSentAtIsPlausible(value: string, nowMs = Date.now()) {
  const parsedMs = new Date(value).getTime();
  if (!Number.isFinite(parsedMs) || new Date(parsedMs).toISOString() !== value) {
    return false;
  }
  if (parsedMs > nowMs + TERMINAL_COMMAND_SENT_AT_MAX_FUTURE_SKEW_MS) {
    return false;
  }
  return nowMs - parsedMs <= TERMINAL_COMMAND_SENT_AT_MAX_DIRECT_PAST_SKEW_MS;
}

function terminalWorkflowCommandSentAtStorageKey(options: {
  authenticatedUserId?: string | null;
  commandType: WorkflowCommandType;
  materialFingerprint: string;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  return `${TERMINAL_WORKFLOW_COMMAND_SENT_AT_PREFIX}:${
    options.authenticatedUserId ?? "anonymous"
  }:${options.taskId}:${
    options.taskWorkArtifactId ?? "none"
  }:${options.commandType}:${options.materialFingerprint}`;
}

type TerminalWorkflowCommandScope = {
  commandType: WorkflowCommandType;
  taskId: string;
  taskWorkArtifactId: string | null;
};

export type RecoveredTerminalWorkflowCommand = {
  commandId: string;
  commandType: WorkflowCommandType;
  effects: CompletedTerminalWorkflowCommandEffects;
  result: unknown;
  taskWorkArtifactId: string | null;
};

export type CompletedTerminalWorkflowCommandEffects = {
  clearsIncludedTimerEvents: boolean;
  clearsLocalDraft: boolean;
  finalizesWorkflow: boolean;
  refreshesCurrentWorkflow: boolean;
  returnsToDashboard: boolean;
  stopsTimerTracking: boolean;
};

function commandResultRecord(result: unknown): Record<string, unknown> | null {
  return result && typeof result === "object"
    ? (result as Record<string, unknown>)
    : null;
}

function commandResultBoolean(result: unknown, key: string) {
  const value = commandResultRecord(result)?.[key];
  return typeof value === "boolean" ? value : null;
}

function commandResultString(result: unknown, key: string) {
  const value = commandResultRecord(result)?.[key];
  return typeof value === "string" ? value : null;
}

function timerDiagnosticIdsFromCommandRecord(
  record: TerminalWorkflowCommandJournalRecord,
) {
  return record.includedTimerDiagnosticIds ?? [];
}

function isReviewerReleaseCommand(commandType: WorkflowCommandType) {
  return (
    commandType.endsWith("_REVIEWER_ELIGIBILITY_DECISION") ||
    commandType.endsWith("_ASSIGNMENT_CONCERN_RESPONSE")
  );
}

export function completedTerminalWorkflowCommandEffects(
  commandType: WorkflowCommandType,
  result: unknown,
): CompletedTerminalWorkflowCommandEffects {
  const taskReleased =
    isReviewerReleaseCommand(commandType) &&
    commandResultBoolean(result, "task_released") === true;
  const anesAChatEhrAutoSubmitted =
    commandType === "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE" &&
    (commandResultString(result, "next_view") === "submitted" ||
      commandResultBoolean(result, "subset_selected") === false);
  const taskSubmit = commandType === "TASK_SUBMIT";
  const finalizesWorkflow = taskSubmit || taskReleased || anesAChatEhrAutoSubmitted;
  const clearsLocalDraft =
    finalizesWorkflow ||
    commandType === "TASK_PLAN_COMPLETE" ||
    (commandType.startsWith("ANES_A_") && commandType.endsWith("_COMPLETE"));
  const returnsToDashboard = taskSubmit || taskReleased;

  return {
    clearsIncludedTimerEvents: true,
    clearsLocalDraft,
    finalizesWorkflow,
    refreshesCurrentWorkflow: !returnsToDashboard,
    returnsToDashboard,
    stopsTimerTracking: finalizesWorkflow,
  };
}

function shouldResumeTrackingAfterUnresolvedTerminalCommand(options: {
  commandMode: TerminalWorkflowCommandMode;
  commandNotFound?: boolean;
}) {
  if (options.commandNotFound) {
    return true;
  }
  return options.commandMode !== "final_submit";
}

function workflowCommandProjectionStatus(
  status: WorkflowCommandStatus,
): TerminalWorkflowCommandJournalProjectionStatus {
  if (status.status === "completed") {
    return "completed";
  }
  if (status.status === "failed") {
    return "failed";
  }
  if (status.status === "rejected") {
    return "rejected";
  }
  if (status.status === "abandoned") {
    return "abandoned";
  }
  if (status.status === "running") {
    return "running";
  }
  return "received";
}

function markTerminalWorkflowCommandJournalProjection(options: {
  commandId: string;
  status: TerminalWorkflowCommandJournalProjectionStatus;
}) {
  const checkedAt = new Date().toISOString();
  return updateTerminalWorkflowCommandJournalRecord(options.commandId, (record) => ({
    ...record,
    absenceConfirmedAt:
      options.status === "not_found" ? checkedAt : record.absenceConfirmedAt,
    checkedAt,
    lastProjection: {
      checkedAt,
      status: options.status,
    },
    status:
      options.status === "completed"
        ? "completed"
        : options.status === "abandoned"
          ? "abandoned"
          : options.status === "failed" || options.status === "rejected"
          ? "failed"
          : options.status === "not_found"
            ? "not_found"
            : "pending",
    updatedAt: checkedAt,
  }));
}

async function markTerminalWorkflowCommandJournalProjectionBestEffort(options: {
  commandId: string;
  contextLabel: string;
  status: TerminalWorkflowCommandJournalProjectionStatus;
}) {
  await markTerminalWorkflowCommandJournalProjection(options).catch((error) => {
    logWorkflowCleanupError(`${options.contextLabel} command journal projection`, error);
  });
}

async function markTerminalWorkflowCommandCleanupBestEffort(options: {
  commandId: string;
  includedTimerEventsCleared?: boolean;
  localDraftCleared?: boolean;
  pendingReason?: "included_timer_events" | "local_draft" | "mixed" | null;
}) {
  const updatedAt = new Date().toISOString();
  await updateTerminalWorkflowCommandJournalRecord(options.commandId, (record) => ({
    ...record,
    cleanup: {
      ...record.cleanup,
      includedTimerEventsClearedAt: options.includedTimerEventsCleared
        ? updatedAt
        : record.cleanup.includedTimerEventsClearedAt,
      localDraftClearedAt: options.localDraftCleared
        ? updatedAt
        : record.cleanup.localDraftClearedAt,
      pendingReason: options.pendingReason ?? null,
      updatedAt,
    },
    updatedAt,
  })).catch((error) => {
    logWorkflowCleanupError("command journal cleanup marker", error);
  });
}

async function finalizeTerminalWorkflowCommandJournalCleanup(options: {
  commandId: string;
  cleanupComplete: boolean;
  pendingReason?: "included_timer_events" | "local_draft" | "mixed" | null;
}) {
  if (options.cleanupComplete) {
    await deleteTerminalWorkflowCommandJournalRecord(options.commandId).catch((error) => {
      logWorkflowCleanupError("command journal cleanup clear", error);
    });
    return;
  }
  const completedAt = new Date().toISOString();
  await updateTerminalWorkflowCommandJournalRecord(options.commandId, (record) => ({
    ...record,
    cleanup: {
      ...record.cleanup,
      completedAt: null,
      pendingReason: options.pendingReason ?? null,
      updatedAt: completedAt,
    },
    status: "completed",
    updatedAt: completedAt,
  })).catch((error) => {
    logWorkflowCleanupError("command journal cleanup pending marker", error);
  });
}

async function cleanupRecoveredTerminalWorkflowCommand(options: {
  clearLocalDraft?: () => Promise<void>;
  effects: CompletedTerminalWorkflowCommandEffects;
  record: TerminalWorkflowCommandJournalRecord;
  stopTracking?: () => void;
}) {
  let timerCleanupFailed = false;
  let draftCleanupFailed = false;
  if (options.effects.stopsTimerTracking) {
    options.stopTracking?.();
  }
  if (options.clearLocalDraft && options.effects.clearsLocalDraft) {
    await options.clearLocalDraft().then(
      () =>
        markTerminalWorkflowCommandCleanupBestEffort({
          commandId: options.record.commandId,
          localDraftCleared: true,
        }),
      (error) => {
        draftCleanupFailed = true;
        logWorkflowCleanupError("status refresh draft clear", error);
      },
    );
  }
  await clearQueuedTaskTimerEventsById(options.record.includedTimerEventIds).then(
    () =>
      markTerminalWorkflowCommandCleanupBestEffort({
        commandId: options.record.commandId,
        includedTimerEventsCleared: true,
      }),
    (error) => {
      timerCleanupFailed = true;
      logWorkflowCleanupError("status refresh timer queue clear", error);
    },
  );
  await cleanupAcceptedTaskTimerEventBatchesForScope({
    clientIdentity: options.record,
    scope: {
      taskId: options.record.taskId,
      taskWorkArtifactId: options.record.taskWorkArtifactId,
    },
  }).catch((error) => {
    timerCleanupFailed = true;
    logWorkflowCleanupError("status refresh accepted timer cleanup", error);
  });
  await clearTaskTimerIntegrityDiagnosticsById(
    timerDiagnosticIdsFromCommandRecord(options.record),
  ).catch((error) => {
    timerCleanupFailed = true;
    logWorkflowCleanupError("status refresh timer diagnostics clear", error);
  });
  const pendingReason =
    timerCleanupFailed && draftCleanupFailed
      ? "mixed"
      : timerCleanupFailed
        ? "included_timer_events"
        : draftCleanupFailed
          ? "local_draft"
          : null;
  await finalizeTerminalWorkflowCommandJournalCleanup({
    cleanupComplete: !pendingReason,
    commandId: options.record.commandId,
    pendingReason,
  });
}

export async function recoverCompletedTerminalWorkflowCommandsForTask(options: {
  clearLocalDraft?: () => Promise<void>;
  stopTracking?: () => void;
  taskId: string;
  taskWorkArtifactId?: string | null;
}): Promise<RecoveredTerminalWorkflowCommand[]> {
  const recoveredCommands: RecoveredTerminalWorkflowCommand[] = [];
  const clientIdentity = ensureClientIdentity();
  const records = (
    await listTerminalWorkflowCommandJournalRecordsForTask({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      taskId: options.taskId,
      taskWorkArtifactId: options.taskWorkArtifactId,
    })
  ).filter(
    (record) =>
      record.status === "pending" ||
      record.status === "not_found" ||
      (record.status === "completed" && !record.cleanup.completedAt),
  );

  for (const record of records) {
    const status = await getWorkflowCommandStatus(options.taskId, record.commandId, {
      operationLabel: "Recovering workflow command status",
      timeoutMs: TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS,
    }).catch((error) => {
      if (error instanceof ApiError && error.status === 404) {
        return "not_found" as const;
      }
      if (isRetryableTerminalWorkflowCommandTransportError(error)) {
        return "unreachable" as const;
      }
      throw error;
    });
    if (status === "not_found") {
      await markTerminalWorkflowCommandJournalProjectionBestEffort({
        commandId: record.commandId,
        contextLabel: "status refresh",
        status: "not_found",
      });
      continue;
    }
    if (status === "unreachable") {
      await markTerminalWorkflowCommandJournalProjectionBestEffort({
        commandId: record.commandId,
        contextLabel: "status refresh",
        status: "unreachable",
      });
      continue;
    }
    await markTerminalWorkflowCommandJournalProjectionBestEffort({
      commandId: record.commandId,
      contextLabel: "status refresh",
      status: workflowCommandProjectionStatus(status),
    });
    if (workflowCommandStatusSucceeded(status)) {
      const result = workflowCommandResult(status);
      const effects = completedTerminalWorkflowCommandEffects(
        record.commandType,
        result,
      );
      await cleanupRecoveredTerminalWorkflowCommand({
        clearLocalDraft: options.clearLocalDraft,
        effects,
        record,
        stopTracking: options.stopTracking,
      });
      clearTerminalWorkflowCommandId({
        authenticatedUserId: record.authenticatedUserId ?? null,
        commandId: record.commandId,
        commandType: record.commandType,
        payloadFingerprint: record.materialFingerprint,
        taskId: options.taskId,
        taskWorkArtifactId: record.taskWorkArtifactId,
      });
      recoveredCommands.push({
        commandId: record.commandId,
        commandType: record.commandType,
        effects,
        result,
        taskWorkArtifactId: record.taskWorkArtifactId,
      });
      continue;
    }
    if (workflowCommandStatusFailed(status)) {
      await deleteTerminalWorkflowCommandJournalRecord(record.commandId).catch((error) => {
        logWorkflowCleanupError("failed command journal clear", error);
      });
      clearTerminalWorkflowCommandId({
        authenticatedUserId: record.authenticatedUserId ?? null,
        commandId: record.commandId,
        commandType: record.commandType,
        payloadFingerprint: record.materialFingerprint,
        taskId: options.taskId,
        taskWorkArtifactId: record.taskWorkArtifactId,
      });
    }
  }

  return recoveredCommands;
}

function terminalWorkflowCommandPayloadFingerprint(
  payload: Omit<WorkflowCommandPayload, "command_id">,
) {
  const serialized = stableSerializeForCommandFingerprint(
    canonicalWorkflowCommandPayloadForFingerprint(payload),
  );
  let hash = 0x811c9dc5;
  for (let index = 0; index < serialized.length; index += 1) {
    hash ^= serialized.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return `fp-${(hash >>> 0).toString(16).padStart(8, "0")}`;
}

function terminalWorkflowCommandContentFingerprint(
  payload: Omit<WorkflowCommandPayload, "command_id">,
) {
  const content = { ...(payload as Record<string, unknown>) };
  delete content.lease_identity;
  delete content.malformed_timer_diagnostics;
  delete content.timer_events;
  delete content.timer_snapshot;
  delete content.timing_degradation_reason;
  delete content.timing_evidence_degraded;
  return terminalWorkflowCommandPayloadFingerprint(
    content as Omit<WorkflowCommandPayload, "command_id">,
  );
}

function canonicalWorkflowCommandPayloadForFingerprint(
  payload: Omit<WorkflowCommandPayload, "command_id">,
) {
  const { timer_events: timerEvents, ...rest } = payload;
  return {
    ...rest,
    ...(timerEvents
      ? {
          timer_events: timerEvents
            .map(canonicalTimerEventForCommandFingerprint)
            .sort(compareCanonicalTimerEventsForFingerprint),
        }
      : {}),
  };
}

function canonicalTimerEventForCommandFingerprint(
  event: NonNullable<WorkflowCommandPayload["timer_events"]>[number],
) {
  const { client_sent_at: _clientSentAt, ...canonical } = event;
  const activityId = canonical.activity_id;
  const clientEventId = canonical.client_event_id;
  if (activityId == null && clientEventId == null) {
    const {
      activity_id: _activityId,
      client_event_id: _clientEventId,
      ...withoutAliases
    } = canonical;
    return withoutAliases;
  }
  if (
    activityId == null ||
    clientEventId == null ||
    String(activityId) === String(clientEventId)
  ) {
    const {
      activity_id: _activityId,
      client_event_id: _clientEventId,
      ...withoutAliases
    } = canonical;
    return {
      ...withoutAliases,
      timer_event_identity: String(activityId ?? clientEventId),
    };
  }
  return canonical;
}

function compareCanonicalTimerEventsForFingerprint(
  left: Record<string, unknown>,
  right: Record<string, unknown>,
) {
  return timerEventFingerprintSortKey(left).localeCompare(timerEventFingerprintSortKey(right));
}

function timerEventFingerprintSortKey(event: Record<string, unknown>) {
  const identity = event.timer_event_identity ?? event.client_event_id ?? event.activity_id ?? "";
  const sequence = typeof event.client_sequence === "number" ? event.client_sequence : 2 ** 31 - 1;
  const occurredAt = typeof event.client_occurred_at === "string" ? event.client_occurred_at : "";
  return `${String(identity)}\u0000${sequence.toString().padStart(12, "0")}\u0000${occurredAt}\u0000${stableSerializeForCommandFingerprint(event)}`;
}

function stableSerializeForCommandFingerprint(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value) ?? "null";
  }
  if (Array.isArray(value)) {
    return `[${value.map(stableSerializeForCommandFingerprint).join(",")}]`;
  }
  const record = value as Record<string, unknown>;
  const keys = Object.keys(record)
    .filter((key) => record[key] !== undefined)
    .sort();
  return `{${keys
    .map(
      (key) =>
        `${JSON.stringify(key)}:${stableSerializeForCommandFingerprint(record[key])}`,
    )
    .join(",")}}`;
}

type RunTerminalWorkflowCommandOptions<TResult> = {
  commandId?: string;
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  draftSync: Pick<WorkflowDraftController, "clearLocalDraft" | "draftState"> &
    Partial<Pick<WorkflowDraftController, "conflict">>;
  expectedDraftVersion?: number;
  expectedFinalVersion: number;
  expectedCommandMaterialFingerprint?: string | null;
  expectedTaskWorkArtifactId: string;
  finalizesWorkflow?: (result: TResult) => boolean;
  flushPendingTimerEvents?: () => Promise<void>;
  formJson?: Record<string, unknown>;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  mode: TerminalWorkflowCommandMode;
  onCommandIdentityResolved?: (identity: {
    commandId: string;
    payloadFingerprint: string | null;
    timerDiagnosticIds: string[];
    timerEventIds: string[];
  }) => void;
  onAfterSuccess?: (result: TResult) => Promise<void>;
  planText: string;
  prepareTimerForTerminalAction?: () => Promise<void>;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
  resumeTrackingAfterFailure: () => void;
  stopTracking?: () => void;
  suspendTracking: () => void;
  taskId: string;
  leaseIdentity: TaskEditLeaseIdentityPayload;
  timeoutMs?: number;
};

export async function runTerminalWorkflowCommand<TResult>(
  options: RunTerminalWorkflowCommandOptions<TResult>,
) {
  return withTerminalWorkflowActionLock(
    {
      taskId: options.taskId,
      taskWorkArtifactId: options.expectedTaskWorkArtifactId,
    },
    () => runTerminalWorkflowCommandUnlocked(options),
  );
}

async function withTerminalWorkflowActionLock<TResult>(
  scope: { taskId: string; taskWorkArtifactId: string | null },
  operation: () => Promise<TResult>,
) {
  const locks = (typeof navigator !== "undefined" ? navigator : undefined) as
    | (Navigator & {
        locks?: {
          request: <TResult>(
            name: string,
            options: { mode: "exclusive" },
            callback: () => Promise<TResult>,
          ) => Promise<TResult>;
        };
      })
    | undefined;
  if (!locks?.locks?.request) {
    return operation();
  }
  return locks.locks.request(
    `${TERMINAL_WORKFLOW_ACTION_LOCK_PREFIX}:${scope.taskId}:${
      scope.taskWorkArtifactId ?? "none"
    }`,
    { mode: "exclusive" },
    operation,
  );
}

async function runTerminalWorkflowCommandUnlocked<TResult>(
  options: RunTerminalWorkflowCommandOptions<TResult>,
) {
  const timeoutMs = options.timeoutMs ?? TERMINAL_WORKFLOW_ACTION_TIMEOUT_MS;
  const clientIdentity = ensureClientIdentity();
  let resolvedCommandId: string | null = options.commandId ?? null;
  let resolvedPayloadFingerprint: string | null = null;
  let resolvedTimerDiagnosticIds: string[] | null = null;
  let resolvedTimerEventIds: string[] | null = null;
  let retryCommandId = options.commandId ?? null;
  let retryCommandMaterialFingerprint: string | null | undefined = undefined;
  let preSubmitUnresolvedRecoveryBlocked = false;
  let terminalTrackingSuspended = false;
  let terminalTrackingResumedAfterFailure = false;
  const suspendTrackingForTerminalAction = () => {
    if (terminalTrackingSuspended) {
      return;
    }
    options.suspendTracking();
    terminalTrackingSuspended = true;
  };
  const resumeTrackingAfterTerminalFailure = () => {
    if (!terminalTrackingSuspended || terminalTrackingResumedAfterFailure) {
      return;
    }
    options.resumeTrackingAfterFailure();
    terminalTrackingResumedAfterFailure = true;
  };
  try {
    if (options.prepareTimerForTerminalAction) {
      await runBestEffortTerminalTimerWork(
        options.prepareTimerForTerminalAction,
        "Timer checkpoint failed before terminal workflow command; terminal command will use the current timer snapshot.",
        timeoutMs,
      );
    }
    suspendTrackingForTerminalAction();
    await runWithTerminalWorkflowActionTimeout(async (signal) => {
      await requireTerminalWorkflowDurableSyncReady(options.flushPendingTimerEvents, {
        taskId: options.taskId,
        taskWorkArtifactId: options.expectedTaskWorkArtifactId,
      }, {
        commandMode: options.mode,
        draftConflict: Boolean(options.draftSync.conflict),
        timerFlushTimeoutMs: timeoutMs,
      });
      throwIfTerminalWorkflowActionAborted(signal);
    }, timeoutMs);
    const recoveredUnresolved = await recoverUnresolvedTerminalWorkflowCommand<TResult>({
      ...options,
      resumeTrackingAfterFailure: resumeTrackingAfterTerminalFailure,
      suspendTracking: suspendTrackingForTerminalAction,
      timeoutMs,
    });
    if (recoveredUnresolved.recovered) {
      return recoveredUnresolved.result;
    }
    if (recoveredUnresolved.retryCommandId !== undefined) {
      retryCommandId = recoveredUnresolved.retryCommandId;
      retryCommandMaterialFingerprint =
        recoveredUnresolved.retryCommandMaterialFingerprint ?? null;
    }
    if (recoveredUnresolved.attempted) {
      preSubmitUnresolvedRecoveryBlocked = true;
      throw new WorkflowTerminalActionTimeoutError(timeoutMs);
    }
    const result = await runWithTerminalWorkflowActionTimeout(
      async (signal) => {
        throwIfTerminalWorkflowActionAborted(signal);
        return performTerminalWorkflowCommand({
          ...options,
          commandId: retryCommandId ?? undefined,
          expectedCommandMaterialFingerprint: retryCommandMaterialFingerprint,
          onCommandIdentityResolved: ({
            commandId,
            payloadFingerprint,
            timerDiagnosticIds,
            timerEventIds,
          }) => {
            resolvedCommandId = commandId;
            resolvedPayloadFingerprint = payloadFingerprint;
            resolvedTimerDiagnosticIds = timerDiagnosticIds;
            resolvedTimerEventIds = timerEventIds;
            options.onCommandIdentityResolved?.({
              commandId,
              payloadFingerprint,
              timerDiagnosticIds,
              timerEventIds,
            });
          },
          resumeTrackingAfterFailure: resumeTrackingAfterTerminalFailure,
          signal,
          suspendTracking: suspendTrackingForTerminalAction,
        });
      },
      timeoutMs,
    );
    if (resolvedCommandId) {
      clearTerminalWorkflowCommandId({
        authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
        commandId: resolvedCommandId,
        commandType: options.commandType,
        payloadFingerprint: resolvedPayloadFingerprint,
        taskId: options.taskId,
        taskWorkArtifactId: options.expectedTaskWorkArtifactId,
      });
    }
    return result;
  } catch (error) {
    if (
      error instanceof WorkflowTerminalActionTimeoutError ||
      isRetryableTerminalWorkflowCommandTransportError(error)
    ) {
      if (preSubmitUnresolvedRecoveryBlocked) {
        if (
          shouldResumeTrackingAfterUnresolvedTerminalCommand({
            commandMode: options.mode,
          })
        ) {
          resumeTrackingAfterTerminalFailure();
        }
        throw error;
      }
      if (!resolvedCommandId) {
        resumeTrackingAfterTerminalFailure();
        if (error instanceof WorkflowTerminalActionTimeoutError) {
          throw error;
        }
        throw new WorkflowTerminalActionTimeoutError(timeoutMs);
      }
      let unresolvedCommandNotFound = false;
      try {
        const recovered = await recoverTimedOutWorkflowCommand<TResult>({
          commandId: resolvedCommandId,
          taskId: options.taskId,
        });
        if (recovered.recovered) {
          await markTerminalWorkflowCommandJournalProjectionBestEffort({
            commandId: resolvedCommandId,
            contextLabel: "timeout recovery",
            status: "completed",
          });
          await cleanupSuccessfulTerminalWorkflowCommand({
            ...options,
            commandId: resolvedCommandId,
            result: recovered.result,
            timerDiagnosticIds: resolvedTimerDiagnosticIds ?? [],
            timerEventIds: resolvedTimerEventIds ?? [],
          });
          clearTerminalWorkflowCommandId({
            authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
            commandId: resolvedCommandId,
            commandType: options.commandType,
            payloadFingerprint: resolvedPayloadFingerprint,
            taskId: options.taskId,
            taskWorkArtifactId: options.expectedTaskWorkArtifactId,
          });
          return recovered.result;
        }
        if (recovered.notFound) {
          await markTerminalWorkflowCommandJournalProjectionBestEffort({
            commandId: resolvedCommandId,
            contextLabel: "timeout recovery",
            status: "not_found",
          });
          unresolvedCommandNotFound = true;
        } else if (recovered.unreachable) {
          await markTerminalWorkflowCommandJournalProjectionBestEffort({
            commandId: resolvedCommandId,
            contextLabel: "timeout recovery",
            status: "unreachable",
          });
        } else if (recovered.lastStatus) {
          await markTerminalWorkflowCommandJournalProjectionBestEffort({
            commandId: resolvedCommandId,
            contextLabel: "timeout recovery",
            status: workflowCommandProjectionStatus(recovered.lastStatus),
          });
        }
      } catch (recoveryError) {
        if (
          recoveryError instanceof WorkflowTerminalCommandFailedError &&
          workflowCommandStatusFailed(recoveryError.status)
        ) {
          await deleteTerminalWorkflowCommandJournalRecord(resolvedCommandId).catch((deleteError) => {
            logWorkflowCleanupError("failed command journal clear", deleteError);
          });
          clearTerminalWorkflowCommandId({
            authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
            commandId: resolvedCommandId,
            commandType: options.commandType,
            payloadFingerprint: resolvedPayloadFingerprint,
            taskId: options.taskId,
            taskWorkArtifactId: options.expectedTaskWorkArtifactId,
          });
        }
        if (
          recoveryError instanceof WorkflowTerminalCommandFailedError ||
          shouldResumeTrackingAfterUnresolvedTerminalCommand({
            commandMode: options.mode,
          })
        ) {
          resumeTrackingAfterTerminalFailure();
        }
        throw recoveryError;
      }
      if (
        shouldResumeTrackingAfterUnresolvedTerminalCommand({
          commandMode: options.mode,
          commandNotFound: unresolvedCommandNotFound,
        })
      ) {
        resumeTrackingAfterTerminalFailure();
      }
      if (!(error instanceof WorkflowTerminalActionTimeoutError)) {
        throw new WorkflowTerminalActionTimeoutError(timeoutMs);
      }
      throw error;
    }
    if (
      error instanceof WorkflowTerminalCommandFailedError &&
      workflowCommandStatusFailed(error.status)
    ) {
      if (resolvedCommandId) {
        await deleteTerminalWorkflowCommandJournalRecord(resolvedCommandId).catch((deleteError) => {
          logWorkflowCleanupError("failed command journal clear", deleteError);
        });
        clearTerminalWorkflowCommandId({
          authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
          commandId: resolvedCommandId,
          commandType: options.commandType,
          payloadFingerprint: resolvedPayloadFingerprint,
          taskId: options.taskId,
          taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        });
      }
    }
    resumeTrackingAfterTerminalFailure();
    throw error;
  }
}

async function recoverUnresolvedTerminalWorkflowCommand<TResult>(
  options: RunTerminalWorkflowCommandOptions<TResult> & { timeoutMs: number },
): Promise<
  | { recovered: true; result: TResult }
  | {
      recovered: false;
      attempted: boolean;
      retryCommandId?: string | null;
      retryCommandMaterialFingerprint?: string | null;
    }
> {
  const clientIdentity = ensureClientIdentity();
  const unresolved = await findActiveTerminalWorkflowCommandJournalRecord({
    authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
    commandId: options.commandId,
    commandType: options.commandType,
    taskId: options.taskId,
    taskWorkArtifactId: options.expectedTaskWorkArtifactId,
  });
  if (!unresolved) {
    return { recovered: false, attempted: false };
  }

  let absenceConfirmed =
    unresolved.status === "not_found" || Boolean(unresolved.absenceConfirmedAt);
  if (!absenceConfirmed) {
    try {
      const recovered = await recoverTimedOutWorkflowCommand<TResult>({
        commandId: unresolved.commandId,
        taskId: options.taskId,
      });
      if (recovered.recovered) {
        await markTerminalWorkflowCommandJournalProjectionBestEffort({
          commandId: unresolved.commandId,
          contextLabel: "pre-submit recovery",
          status: "completed",
        });
        await cleanupSuccessfulTerminalWorkflowCommand({
          ...options,
          commandId: unresolved.commandId,
          result: recovered.result,
          timerDiagnosticIds: timerDiagnosticIdsFromCommandRecord(unresolved),
          timerEventIds: unresolved.includedTimerEventIds,
        });
        clearTerminalWorkflowCommandId({
          authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
          commandId: unresolved.commandId,
          commandType: options.commandType,
          payloadFingerprint: unresolved.materialFingerprint,
          taskId: options.taskId,
          taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        });
        return { recovered: true, result: recovered.result };
      }
      absenceConfirmed = Boolean(recovered.notFound);
      if (recovered.notFound) {
        await markTerminalWorkflowCommandJournalProjectionBestEffort({
          commandId: unresolved.commandId,
          contextLabel: "pre-submit recovery",
          status: "not_found",
        });
      } else if (recovered.unreachable) {
        await markTerminalWorkflowCommandJournalProjectionBestEffort({
          commandId: unresolved.commandId,
          contextLabel: "pre-submit recovery",
          status: "unreachable",
        });
      } else if (recovered.lastStatus) {
        await markTerminalWorkflowCommandJournalProjectionBestEffort({
          commandId: unresolved.commandId,
          contextLabel: "pre-submit recovery",
          status: workflowCommandProjectionStatus(recovered.lastStatus),
        });
      }
    } catch (error) {
      if (
        error instanceof WorkflowTerminalCommandFailedError &&
        workflowCommandStatusFailed(error.status)
      ) {
        await deleteTerminalWorkflowCommandJournalRecord(unresolved.commandId).catch((deleteError) => {
          logWorkflowCleanupError("failed command journal clear", deleteError);
        });
        clearTerminalWorkflowCommandId({
          authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
          commandId: unresolved.commandId,
          commandType: options.commandType,
          payloadFingerprint: unresolved.materialFingerprint,
          taskId: options.taskId,
          taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        });
      }
      throw error;
    }
  }

  if (absenceConfirmed) {
    const currentMaterial = await prepareTerminalWorkflowCommandMaterial(options);
    if (unresolvedTerminalCommandContentMatches(unresolved, currentMaterial)) {
      if (currentMaterial.payloadFingerprint !== unresolved.materialFingerprint) {
        const abandoned = await abandonAbsentTerminalWorkflowCommand({
          ...options,
          record: unresolved,
        });
        if (abandoned.recovered) {
          return { recovered: true, result: abandoned.result };
        }
        return {
          recovered: false,
          attempted: false,
          retryCommandId: null,
          retryCommandMaterialFingerprint: undefined,
        };
      }
      writeTerminalWorkflowCommandId(
        terminalWorkflowCommandStorageKey({
          authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
          commandType: options.commandType,
          payloadFingerprint: unresolved.materialFingerprint,
          taskId: options.taskId,
          taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        }),
        unresolved.commandId,
      );
      return {
        recovered: false,
        attempted: false,
        retryCommandId: unresolved.commandId,
        retryCommandMaterialFingerprint: unresolved.materialFingerprint,
      };
    }
    const abandoned = await abandonAbsentTerminalWorkflowCommand({
      ...options,
      record: unresolved,
    });
    if (abandoned.recovered) {
      return { recovered: true, result: abandoned.result };
    }
    return {
      recovered: false,
      attempted: false,
      retryCommandId: null,
      retryCommandMaterialFingerprint: undefined,
    };
  }

  const currentMaterial = await prepareTerminalWorkflowCommandMaterial(options);
  if (!unresolvedTerminalCommandContentMatches(unresolved, currentMaterial)) {
    throw new WorkflowTerminalCommandRecoveryBlockedError();
  }
  return { recovered: false, attempted: true };
}

async function abandonAbsentTerminalWorkflowCommand<TResult>(
  options: RunTerminalWorkflowCommandOptions<TResult> & {
    record: TerminalWorkflowCommandJournalRecord;
  },
): Promise<{ recovered: true; result: TResult } | { recovered: false }> {
  const { record } = options;
  if (!record.commandPayload) {
    throw new WorkflowTerminalCommandRecoveryBlockedError();
  }
  try {
    const status = await getWorkflowCommandStatus(options.taskId, record.commandId, {
      operationLabel: "Rechecking workflow command status",
      timeoutMs: TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS,
    });
    await markTerminalWorkflowCommandJournalProjectionBestEffort({
      commandId: record.commandId,
      contextLabel: "abandon precheck",
      status: workflowCommandProjectionStatus(status),
    });
    if (workflowCommandStatusSucceeded(status)) {
      const result = workflowCommandResult<TResult>(status);
      await cleanupSuccessfulTerminalWorkflowCommand({
        ...options,
        commandId: record.commandId,
        result,
        timerDiagnosticIds: timerDiagnosticIdsFromCommandRecord(record),
        timerEventIds: record.includedTimerEventIds,
      });
      clearTerminalWorkflowCommandId({
        authenticatedUserId: record.authenticatedUserId ?? null,
        commandId: record.commandId,
        commandType: record.commandType,
        payloadFingerprint: record.materialFingerprint,
        taskId: record.taskId,
        taskWorkArtifactId: record.taskWorkArtifactId,
      });
      return { recovered: true, result };
    }
    if (workflowCommandStatusFailed(status)) {
      throw new WorkflowTerminalCommandFailedError(status);
    }
    throw new WorkflowTerminalCommandRecoveryBlockedError();
  } catch (error) {
    if (
      error instanceof WorkflowTerminalCommandRecoveryBlockedError ||
      error instanceof WorkflowTerminalCommandFailedError
    ) {
      throw error;
    }
    if (!(error instanceof ApiError && error.status === 404)) {
      if (isRetryableTerminalWorkflowCommandTransportError(error)) {
        await markTerminalWorkflowCommandJournalProjectionBestEffort({
          commandId: record.commandId,
          contextLabel: "abandon precheck",
          status: "unreachable",
        });
      }
      throw new WorkflowTerminalCommandRecoveryBlockedError();
    }
  }

  const status = await abandonWorkflowCommand(
    options.taskId,
    record.commandId,
    {
      abandon_reason: "submit current local version",
      command: record.commandPayload,
    },
    {
      operationLabel: "Abandoning missing workflow command",
      timeoutMs: TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS,
    },
  );
  await markTerminalWorkflowCommandJournalProjectionBestEffort({
    commandId: record.commandId,
    contextLabel: "abandon",
    status: workflowCommandProjectionStatus(status),
  });
  if (workflowCommandStatusSucceeded(status)) {
    const result = workflowCommandResult<TResult>(status);
    await cleanupSuccessfulTerminalWorkflowCommand({
      ...options,
      commandId: record.commandId,
      result,
      timerDiagnosticIds: timerDiagnosticIdsFromCommandRecord(record),
      timerEventIds: record.includedTimerEventIds,
    });
    clearTerminalWorkflowCommandId({
      authenticatedUserId: record.authenticatedUserId ?? null,
      commandId: record.commandId,
      commandType: record.commandType,
      payloadFingerprint: record.materialFingerprint,
      taskId: record.taskId,
      taskWorkArtifactId: record.taskWorkArtifactId,
    });
    return { recovered: true, result };
  }
  if (status.status !== "abandoned") {
    throw new WorkflowTerminalCommandRecoveryBlockedError();
  }
  await deleteTerminalWorkflowCommandJournalRecord(record.commandId).catch((error) => {
    logWorkflowCleanupError("abandoned command journal clear", error);
  });
  clearTerminalWorkflowCommandId({
    authenticatedUserId: record.authenticatedUserId ?? null,
    commandId: record.commandId,
    commandType: record.commandType,
    payloadFingerprint: record.materialFingerprint,
    taskId: record.taskId,
    taskWorkArtifactId: record.taskWorkArtifactId,
  });
  return { recovered: false };
}

function isRetryableTerminalWorkflowCommandTransportError(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.retryable ||
      error.timedOut ||
      error.status === 0 ||
      error.status === 408 ||
      error.status === 429 ||
      error.status >= 500)
  );
}

function runWithTerminalWorkflowActionTimeout<TResult>(
  actionFactory: (signal: AbortSignal) => Promise<TResult>,
  timeoutMs: number,
) {
  const controller = new AbortController();
  const action = actionFactory(controller.signal);
  const abortAwareAction = action.catch((error) => {
    if (controller.signal.aborted) {
      throw new WorkflowTerminalActionTimeoutError(timeoutMs);
    }
    throw error;
  });
  abortAwareAction.catch(() => undefined);
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  const timeout = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => {
      controller.abort();
      reject(new WorkflowTerminalActionTimeoutError(timeoutMs));
    }, timeoutMs);
  });
  return Promise.race([abortAwareAction, timeout]).finally(() => {
    if (timeoutId !== null) {
      clearTimeout(timeoutId);
    }
  });
}

async function runBestEffortTerminalTimerWork(
  action: () => Promise<void>,
  failureMessage: string,
  timeoutMs = TERMINAL_TIMER_PREPARATION_TIMEOUT_MS,
) {
  const effectiveTimeoutMs = Math.max(
    1,
    Math.min(timeoutMs, TERMINAL_TIMER_PREPARATION_TIMEOUT_MS),
  );
  const work = action();
  work.catch(() => undefined);
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  const result = await Promise.race<
    | { status: "complete" }
    | { status: "failed"; error: unknown }
    | { status: "timeout" }
  >([
    work.then(
      () => ({ status: "complete" }) as const,
      (error) => ({ status: "failed", error }) as const,
    ),
    new Promise<{ status: "timeout" }>((resolve) => {
      timeoutId = setTimeout(() => resolve({ status: "timeout" }), effectiveTimeoutMs);
    }),
  ]);
  if (timeoutId !== null) {
    clearTimeout(timeoutId);
  }
  if (result.status === "failed") {
    console.warn(failureMessage, result.error);
  } else if (result.status === "timeout") {
    console.warn(`${failureMessage} Timed out after ${effectiveTimeoutMs}ms.`);
  }
}

type TerminalWorkflowCommandPayloadMaterial = {
  clientIdentity: ReturnType<typeof ensureClientIdentity>;
  contentFingerprint: string;
  degradedTimerDiagnostics: TaskTimerIntegrityDiagnostic[];
  payloadCore: Omit<WorkflowCommandPayload, "command_id">;
  payloadFingerprint: string;
  sentAt: string;
  timerDiagnosticIds: string[];
  timerEventIds: string[];
};

type TerminalWorkflowCommandPayloadWithTimerDegradation =
  Omit<WorkflowCommandPayload, "command_id"> & {
    malformed_timer_diagnostics?: NonNullable<
      WorkflowCommandPayload["malformed_timer_diagnostics"]
    >;
    timing_degradation_reason?: WorkflowCommandPayload["timing_degradation_reason"];
    timing_evidence_degraded?: WorkflowCommandPayload["timing_evidence_degraded"];
  };
type TerminalMalformedTimerDiagnostic = NonNullable<
  WorkflowCommandPayload["malformed_timer_diagnostics"]
>[number];

function terminalMalformedTimerDiagnostics(
  diagnostics: TaskTimerIntegrityDiagnostic[],
): TerminalMalformedTimerDiagnostic[] {
  return diagnostics.map((diagnostic) => ({
    client_event_id: diagnostic.eventId || null,
    client_sequence: null,
    code: terminalMalformedTimerDiagnosticCode(diagnostic),
    event_type: null,
  }));
}

function terminalMalformedTimerDiagnosticCode(
  diagnostic: TaskTimerIntegrityDiagnostic,
): TerminalMalformedTimerDiagnostic["code"] {
  return diagnostic.issues.includes(TIMER_EVENT_TIMESTAMP_INVALID_DIAGNOSTIC_CODE)
    ? TIMER_EVENT_TIMESTAMP_INVALID_DIAGNOSTIC_CODE
    : "timer_event_queue_corrupt";
}

export type TerminalWorkflowCommandRecoveryKind =
  | "retry_saved_command"
  | "submit_current_version"
  | "legacy_unrecoverable"
  | "pending_server_resolution"
  | "server_unreachable";

export type TerminalWorkflowCommandRecoveryDescriptor = {
  canRefresh: boolean;
  canRetrySavedCommand: boolean;
  canSubmitCurrentVersion: boolean;
  commandId: string;
  commandType: WorkflowCommandType;
  projectionStatus: TerminalWorkflowCommandJournalProjectionStatus | null;
  record: TerminalWorkflowCommandJournalRecord;
  recoveryKind: TerminalWorkflowCommandRecoveryKind;
  retry?: () => void | Promise<void>;
};

function terminalWorkflowCommandRecoveryRecordPriority(
  record: TerminalWorkflowCommandJournalRecord,
) {
  if (record.lastProjection?.status === "unreachable") {
    return 0;
  }
  if (record.status === "pending") {
    return 1;
  }
  if (record.status === "not_found") {
    return 2;
  }
  if (record.status === "completed" && !record.cleanup.completedAt) {
    return 3;
  }
  return 4;
}

export function selectTerminalWorkflowCommandRecoveryRecord(
  scan: TerminalWorkflowCommandJournalScan | null | undefined,
) {
  if (!scan?.activeRecords.length) {
    return null;
  }
  return [...scan.activeRecords].sort((left, right) => {
    const priority =
      terminalWorkflowCommandRecoveryRecordPriority(left) -
      terminalWorkflowCommandRecoveryRecordPriority(right);
    return priority !== 0 ? priority : left.sentAt.localeCompare(right.sentAt);
  })[0] ?? null;
}

export function selectedTerminalWorkflowCommandRecoveryDescriptor(options: {
  canRetry?: (record: TerminalWorkflowCommandJournalRecord) => boolean;
  classify: (
    record: TerminalWorkflowCommandJournalRecord,
  ) => TerminalWorkflowCommandRecoveryKind | undefined;
  retry: (record: TerminalWorkflowCommandJournalRecord) => void | Promise<void>;
  scan: TerminalWorkflowCommandJournalScan | null | undefined;
}): TerminalWorkflowCommandRecoveryDescriptor | null {
  const record = selectTerminalWorkflowCommandRecoveryRecord(options.scan);
  if (!record) {
    return null;
  }
  let recoveryKind: TerminalWorkflowCommandRecoveryKind = "pending_server_resolution";
  if (record.lastProjection?.status === "unreachable") {
    recoveryKind = "server_unreachable";
  } else if (record.status === "not_found") {
    recoveryKind = options.classify(record) ?? "retry_saved_command";
  }
  const canRetryRecord =
    record.status === "not_found" && (options.canRetry?.(record) ?? true);
  const canRetrySavedCommand =
    canRetryRecord && recoveryKind === "retry_saved_command";
  const canSubmitCurrentVersion =
    canRetryRecord && recoveryKind === "submit_current_version";
  return {
    canRefresh: true,
    canRetrySavedCommand,
    canSubmitCurrentVersion,
    commandId: record.commandId,
    commandType: record.commandType,
    projectionStatus: record.lastProjection?.status ?? null,
    record,
    recoveryKind,
    retry:
      canRetrySavedCommand || canSubmitCurrentVersion
        ? () => options.retry(record)
        : undefined,
  };
}

function unresolvedTerminalCommandContentMatches(
  record: TerminalWorkflowCommandJournalRecord,
  currentMaterial: TerminalWorkflowCommandPayloadMaterial,
) {
  if (record.contentFingerprint) {
    return currentMaterial.contentFingerprint === record.contentFingerprint;
  }
  return currentMaterial.payloadFingerprint === record.materialFingerprint;
}

export function terminalWorkflowCommandCurrentContentFingerprint(options: {
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  expectedFinalVersion: number;
  expectedTaskWorkArtifactId: string | null;
  formJson?: Record<string, unknown>;
  planText: string;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
}) {
  const content = {
    command_type: options.commandType,
    expected_task_work_artifact_id: options.expectedTaskWorkArtifactId,
    expected_final_version: options.expectedFinalVersion,
    ...(options.formJson ? { form_json: options.formJson } : {}),
    plan_text: options.planText,
    ...(options.questionnaireJson ? { questionnaire_json: options.questionnaireJson } : {}),
    ...(options.decision ? { decision: options.decision } : {}),
    ...(options.reason ? { reason: options.reason } : {}),
    self_reported_inactive_seconds: 0,
  };
  return terminalWorkflowCommandPayloadFingerprint(
    content as Omit<WorkflowCommandPayload, "command_id">,
  );
}

export function classifyTerminalWorkflowCommandRecovery(options: {
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  expectedFinalVersion: number;
  expectedTaskWorkArtifactId: string | null;
  formJson?: Record<string, unknown>;
  planText: string;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
  record: TerminalWorkflowCommandJournalRecord;
}): TerminalWorkflowCommandRecoveryKind {
  if (options.record.lastProjection?.status === "unreachable") {
    return "server_unreachable";
  }
  if (options.record.status !== "not_found") {
    return "pending_server_resolution";
  }
  if (!options.record.contentFingerprint) {
    return "retry_saved_command";
  }
  const currentContentFingerprint = terminalWorkflowCommandCurrentContentFingerprint(options);
  if (currentContentFingerprint === options.record.contentFingerprint) {
    return "retry_saved_command";
  }
  return options.record.commandPayload ? "submit_current_version" : "legacy_unrecoverable";
}

async function prepareTerminalWorkflowCommandMaterial(options: {
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  expectedFinalVersion: number;
  expectedTaskWorkArtifactId: string;
  formJson?: Record<string, unknown>;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  leaseIdentity: TaskEditLeaseIdentityPayload;
  planText: string;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
  taskId: string;
}): Promise<TerminalWorkflowCommandPayloadMaterial> {
  const clientIdentity = ensureClientIdentity();
  const timerBundle = await readTaskTimerTerminalBundleForCommand({
    clientIdentity,
    taskId: options.taskId,
    taskWorkArtifactId: options.expectedTaskWorkArtifactId,
  }).catch((error) => {
    throw new WorkflowTerminalTimerQueueReadError(error);
  });
  const queuedTimerEvents = timerBundle.timerEvents;
  const materialTimerEvents = queuedTimerEvents.map((event) => ({
    ...toTerminalWorkflowTimerEvent(event),
    client_sent_at: "__terminal_command_send_time__",
  }));
  const degradedTimerDiagnostics = timerBundle.degraded.diagnostics;
  const payloadCore: TerminalWorkflowCommandPayloadWithTimerDegradation = {
    command_type: options.commandType,
    lease_identity: options.leaseIdentity,
    expected_task_work_artifact_id: options.expectedTaskWorkArtifactId,
    expected_final_version: options.expectedFinalVersion,
    ...(options.formJson ? { form_json: options.formJson } : {}),
    plan_text: options.planText,
    ...(options.questionnaireJson ? { questionnaire_json: options.questionnaireJson } : {}),
    ...(options.decision ? { decision: options.decision } : {}),
    ...(options.reason ? { reason: options.reason } : {}),
    self_reported_inactive_seconds: 0,
    timer_events: materialTimerEvents,
    timer_snapshot: options.getTimerSnapshot().timer_snapshot,
    ...(degradedTimerDiagnostics.length > 0
      ? {
          malformed_timer_diagnostics:
            terminalMalformedTimerDiagnostics(degradedTimerDiagnostics),
          timing_degradation_reason: "malformed_same_scope_timer_evidence",
          timing_evidence_degraded: true,
        }
      : {}),
  };
  const materialFingerprint = terminalWorkflowCommandPayloadFingerprint(payloadCore);
  const contentFingerprint = terminalWorkflowCommandContentFingerprint(payloadCore);
  const terminalClientSentAt = getOrCreateTerminalWorkflowCommandSentAt({
    authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
    commandType: options.commandType,
    materialFingerprint,
    taskId: options.taskId,
    taskWorkArtifactId: options.expectedTaskWorkArtifactId,
  });
  payloadCore.timer_events = queuedTimerEvents.map((event) =>
    toTerminalWorkflowTimerEvent(event, { clientSentAt: terminalClientSentAt }),
  );
  return {
    clientIdentity,
    contentFingerprint,
    degradedTimerDiagnostics,
    payloadCore,
    payloadFingerprint: terminalWorkflowCommandPayloadFingerprint(payloadCore),
    sentAt: terminalClientSentAt,
    timerDiagnosticIds: timerBundle.diagnosticIds,
    timerEventIds: [
      ...queuedTimerEvents.map((event) => event.id),
      ...timerBundle.malformedTimerEventIds,
    ],
  };
}

async function performTerminalWorkflowCommand<TResult>(options: {
  commandId?: string;
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  draftSync: Pick<WorkflowDraftController, "clearLocalDraft" | "draftState">;
  expectedDraftVersion?: number;
  expectedFinalVersion: number;
  expectedCommandMaterialFingerprint?: string | null;
  expectedTaskWorkArtifactId: string;
  finalizesWorkflow?: (result: TResult) => boolean;
  flushPendingTimerEvents?: () => Promise<void>;
  formJson?: Record<string, unknown>;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  mode: TerminalWorkflowCommandMode;
  onCommandIdentityResolved?: (identity: {
    commandId: string;
    payloadFingerprint: string | null;
    timerDiagnosticIds: string[];
    timerEventIds: string[];
  }) => void;
  onAfterSuccess?: (result: TResult) => Promise<void>;
  planText: string;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
  resumeTrackingAfterFailure: () => void;
  stopTracking?: () => void;
  suspendTracking: () => void;
  taskId: string;
  leaseIdentity: TaskEditLeaseIdentityPayload;
  signal: AbortSignal;
}) {
  let commandId: string | null = null;
  let payloadFingerprint: string | null = null;
  try {
    options.suspendTracking();
    const {
      clientIdentity,
      contentFingerprint,
      payloadCore,
      payloadFingerprint: preparedPayloadFingerprint,
      sentAt,
      timerDiagnosticIds,
      timerEventIds,
    } = await prepareTerminalWorkflowCommandMaterial(options);
    payloadFingerprint = preparedPayloadFingerprint;
    const commandStorageKey = terminalWorkflowCommandStorageKey({
      authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      commandType: options.commandType,
      payloadFingerprint,
      taskId: options.taskId,
      taskWorkArtifactId: options.expectedTaskWorkArtifactId,
    });
    const reusableJournalRecord = options.commandId
      ? null
      : await findReusableTerminalWorkflowCommandJournalRecord({
          authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
          commandType: options.commandType,
          materialFingerprint: payloadFingerprint,
          taskId: options.taskId,
          taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        });
    if (
      options.commandId &&
      options.expectedCommandMaterialFingerprint !== undefined &&
      payloadFingerprint !== options.expectedCommandMaterialFingerprint
    ) {
      throw new WorkflowTerminalCommandRecoveryBlockedError();
    }
    commandId =
      options.commandId ??
      reusableJournalRecord?.commandId ??
      readTerminalWorkflowCommandId(commandStorageKey) ??
      createTerminalWorkflowCommandId();
    const payload: WorkflowCommandPayload = {
      command_id: commandId,
      ...payloadCore,
    };
    try {
      await saveTerminalWorkflowCommandJournalRecord({
        ...clientIdentity,
        absenceConfirmedAt: null,
        checkedAt: null,
        cleanup: {},
        commandId,
        commandPayload: payload,
        commandType: options.commandType,
        contentFingerprint,
        decision: options.decision ?? null,
        includedTimerDiagnosticIds: timerDiagnosticIds,
        includedTimerEventIds: timerEventIds,
        lastProjection: null,
        materialFingerprint: payloadFingerprint,
        reason: options.reason ?? null,
        schemaVersion: TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION,
        sentAt,
        status: "pending",
        taskId: options.taskId,
        taskWorkArtifactId: options.expectedTaskWorkArtifactId,
        updatedAt: new Date().toISOString(),
      });
    } catch (error) {
      throw new WorkflowTerminalCommandJournalWriteError(error);
    }
    writeTerminalWorkflowCommandId(commandStorageKey, commandId);
    options.onCommandIdentityResolved?.({
      commandId,
      payloadFingerprint,
      timerDiagnosticIds,
      timerEventIds,
    });
    throwIfTerminalWorkflowActionAborted(options.signal);
    const initialStatus = await submitWorkflowCommand(options.taskId, payload, {
      operationLabel: "Submitting workflow command",
      signal: options.signal,
      timeoutMs: TERMINAL_WORKFLOW_COMMAND_SUBMIT_TIMEOUT_MS,
    });
    await markTerminalWorkflowCommandJournalProjectionBestEffort({
      commandId,
      contextLabel: "submit",
      status: workflowCommandProjectionStatus(initialStatus),
    });
    throwIfTerminalWorkflowActionAborted(options.signal);
    const result = await resolveWorkflowCommandResult<TResult>({
      initialStatus,
      commandId,
      taskId: options.taskId,
      signal: options.signal,
    });
    await markTerminalWorkflowCommandJournalProjectionBestEffort({
      commandId,
      contextLabel: "submit",
      status: "completed",
    });
    throwIfTerminalWorkflowActionAborted(options.signal);
    await cleanupSuccessfulTerminalWorkflowCommand({
      ...options,
      commandId,
      result,
      timerDiagnosticIds,
      timerEventIds,
    });
    return result;
  } catch (error) {
    if (options.signal.aborted) {
      throw new WorkflowTerminalActionAbortedError();
    }
    if (
      !(error instanceof WorkflowTerminalActionAbortedError) &&
      !isRetryableTerminalWorkflowCommandTransportError(error)
    ) {
      if (commandId) {
        await deleteTerminalWorkflowCommandJournalRecord(commandId).catch((deleteError) => {
          logWorkflowCleanupError("failed command journal clear", deleteError);
        });
      }
      options.resumeTrackingAfterFailure();
    }
    throw error;
  }
}

async function cleanupSuccessfulTerminalWorkflowCommand<TResult>(options: {
  commandId: string;
  commandType: WorkflowCommandType;
  decision?: WorkflowCommandDecision;
  draftSync: Pick<WorkflowDraftController, "clearLocalDraft" | "draftState">;
  expectedDraftVersion?: number;
  expectedFinalVersion: number;
  expectedTaskWorkArtifactId: string;
  finalizesWorkflow?: (result: TResult) => boolean;
  flushPendingTimerEvents?: () => Promise<void>;
  formJson?: Record<string, unknown>;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  leaseIdentity: TaskEditLeaseIdentityPayload;
  mode: TerminalWorkflowCommandMode;
  onAfterSuccess?: (result: TResult) => Promise<void>;
  planText: string;
  questionnaireJson?: Record<string, unknown>;
  reason?: string;
  result: TResult;
  resumeTrackingAfterFailure: () => void;
  stopTracking?: () => void;
  suspendTracking: () => void;
  timerDiagnosticIds?: string[];
  taskId: string;
  timerEventIds?: string[];
}) {
  const effects = completedTerminalWorkflowCommandEffects(
    options.commandType,
    options.result,
  );
  const finalizesWorkflow =
    effects.finalizesWorkflow ||
    options.mode === "final_submit" ||
    (options.mode === "release" ? (options.finalizesWorkflow?.(options.result) ?? true) : false);
  if (finalizesWorkflow || effects.stopsTimerTracking) {
    options.stopTracking?.();
  }
  let draftCleanupFailed = false;
  if (
    effects.clearsLocalDraft ||
    (options.mode === "final_submit" ||
      (options.mode === "release" && finalizesWorkflow))
  ) {
    await options.draftSync.clearLocalDraft().then(
      () =>
        markTerminalWorkflowCommandCleanupBestEffort({
          commandId: options.commandId,
          localDraftCleared: true,
        }),
      (error) => {
        draftCleanupFailed = true;
        logWorkflowCleanupError(`${options.mode} draft clear`, error);
      },
    );
  }
  const timerEventIds = options.timerEventIds ?? [];
  let timerCleanupFailed = false;
  await clearQueuedTaskTimerEventsById(timerEventIds).then(
    () =>
      markTerminalWorkflowCommandCleanupBestEffort({
        commandId: options.commandId,
        includedTimerEventsCleared: true,
      }),
    (error) => {
      timerCleanupFailed = true;
      logWorkflowCleanupError(`${options.mode} timer queue clear`, error);
    },
  );
  await cleanupAcceptedTaskTimerEventBatchesForScope({
    scope: {
      taskId: options.taskId,
      taskWorkArtifactId: options.expectedTaskWorkArtifactId,
    },
  }).catch((error) => {
    timerCleanupFailed = true;
    logWorkflowCleanupError(`${options.mode} accepted timer cleanup`, error);
  });
  await clearTaskTimerIntegrityDiagnosticsById(options.timerDiagnosticIds ?? []).catch(
    (error) => {
      timerCleanupFailed = true;
      logWorkflowCleanupError(`${options.mode} timer diagnostics clear`, error);
    },
  );
  const pendingReason =
    timerCleanupFailed && draftCleanupFailed
      ? "mixed"
      : timerCleanupFailed
        ? "included_timer_events"
        : draftCleanupFailed
          ? "local_draft"
          : null;
  await finalizeTerminalWorkflowCommandJournalCleanup({
    cleanupComplete: !pendingReason,
    commandId: options.commandId,
    pendingReason,
  });
  await options.onAfterSuccess?.(options.result).catch((error) => {
    logWorkflowCleanupError(`${options.mode} follow-up`, error);
  });
}

async function resolveWorkflowCommandResult<TResult>(options: {
  commandId: string;
  initialStatus: WorkflowCommandStatus;
  signal: AbortSignal;
  taskId: string;
}) {
  throwIfTerminalWorkflowActionAborted(options.signal);
  if (workflowCommandStatusSucceeded(options.initialStatus)) {
    return workflowCommandResult<TResult>(options.initialStatus);
  }
  if (workflowCommandStatusFailed(options.initialStatus)) {
    throw new WorkflowTerminalCommandFailedError(options.initialStatus);
  }
  if (!workflowCommandStatusPending(options.initialStatus)) {
    return workflowCommandResult<TResult>(options.initialStatus);
  }
  while (true) {
    await sleep(TERMINAL_WORKFLOW_COMMAND_STATUS_POLL_INTERVAL_MS, options.signal);
    throwIfTerminalWorkflowActionAborted(options.signal);
    const status = await getWorkflowCommandStatus(options.taskId, options.commandId, {
      operationLabel: "Checking workflow command status",
      signal: options.signal,
      timeoutMs: TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS,
    });
    throwIfTerminalWorkflowActionAborted(options.signal);
    if (workflowCommandStatusSucceeded(status)) {
      return workflowCommandResult<TResult>(status);
    }
    if (workflowCommandStatusFailed(status)) {
      throw new WorkflowTerminalCommandFailedError(status);
    }
  }
}

async function recoverTimedOutWorkflowCommand<TResult>(options: {
  commandId: string;
  taskId: string;
}): Promise<
  | { recovered: true; result: TResult }
  | { notFound: true; recovered: false }
  | {
      lastStatus?: WorkflowCommandStatus;
      notFound?: false;
      recovered: false;
      unreachable?: boolean;
    }
> {
  const deadline = Date.now() + TERMINAL_WORKFLOW_COMMAND_STATUS_POLL_TIMEOUT_MS;
  let lastStatus: WorkflowCommandStatus | null = null;
  let sawNotFound = false;
  let sawNonNotFoundOutcome = false;
  let sawUnreachable = false;
  while (Date.now() <= deadline) {
    try {
      const status = await getWorkflowCommandStatus(options.taskId, options.commandId, {
        operationLabel: "Recovering workflow command status",
        timeoutMs: TERMINAL_WORKFLOW_COMMAND_STATUS_REQUEST_TIMEOUT_MS,
      });
      lastStatus = status;
      sawNonNotFoundOutcome = true;
      if (workflowCommandStatusSucceeded(status)) {
        return { recovered: true, result: workflowCommandResult<TResult>(status) };
      }
      if (workflowCommandStatusFailed(status)) {
        throw new WorkflowTerminalCommandFailedError(status);
      }
    } catch (error) {
      if (error instanceof WorkflowTerminalCommandFailedError) {
        throw error;
      }
      if (error instanceof ApiError && error.status === 404) {
        sawNotFound = true;
      } else {
        if (isRetryableTerminalWorkflowCommandTransportError(error)) {
          sawUnreachable = true;
        }
        sawNonNotFoundOutcome = true;
      }
    }
    await sleep(TERMINAL_WORKFLOW_COMMAND_STATUS_POLL_INTERVAL_MS);
  }
  if (sawNotFound && !sawNonNotFoundOutcome) {
    return { recovered: false, notFound: true };
  }
  if (lastStatus) {
    return { recovered: false, lastStatus };
  }
  if (sawUnreachable) {
    return { recovered: false, unreachable: true };
  }
  return { recovered: false };
}

function workflowCommandStatusPending(status: WorkflowCommandStatus) {
  return (
    status.status === "received" ||
    status.status === "running"
  );
}

function workflowCommandStatusSucceeded(status: WorkflowCommandStatus) {
  return status.status === "completed";
}

function workflowCommandStatusFailed(status: WorkflowCommandStatus) {
  return (
    status.status === "failed" ||
    status.status === "rejected" ||
    status.status === "abandoned"
  );
}

function workflowCommandResult<TResult>(status: WorkflowCommandStatus) {
  return (status.result_json === undefined ? status.result ?? status : status.result_json) as TResult;
}

function throwIfTerminalWorkflowActionAborted(signal: AbortSignal) {
  if (signal.aborted) {
    throw new WorkflowTerminalActionAbortedError();
  }
}

function sleep(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new WorkflowTerminalActionAbortedError());
      return;
    }
    const timeoutId = setTimeout(() => {
      signal?.removeEventListener("abort", abortSleep);
      resolve();
    }, ms);
    const abortSleep = () => {
      clearTimeout(timeoutId);
      signal?.removeEventListener("abort", abortSleep);
      reject(new WorkflowTerminalActionAbortedError());
    };
    signal?.addEventListener("abort", abortSleep, { once: true });
  });
}

function synthesizeDraftState(options: {
  draft: DraftState | null | undefined;
  draftState: DraftState | null | undefined;
  taskVersionState: WorkflowTaskVersionState;
  formJson: Record<string, unknown>;
  planText: string;
  questionnaireJson: Record<string, unknown>;
}): DraftState {
  const baseDraft = options.draftState ?? options.draft;
  if (baseDraft) {
    return baseDraft;
  }
  return {
    draftVersion: options.taskVersionState.draftVersion,
    baseFinalVersion: options.taskVersionState.finalVersion,
    planText: options.planText,
    formJson: options.formJson,
    questionnaireJson: options.questionnaireJson,
  };
}

export function buildWorkflowDraft(options: {
  draft: DraftState | null | undefined;
  draftState: DraftState | null | undefined;
  taskVersionState: WorkflowTaskVersionState;
  formJson: Record<string, unknown>;
  planText: string;
  questionnaireJson: Record<string, unknown>;
  overrides?: Partial<DraftState>;
}): DraftState {
  const baseDraft = synthesizeDraftState(options);
  return {
    draftVersion: baseDraft.draftVersion,
    baseFinalVersion: baseDraft.baseFinalVersion,
    planText: options.planText,
    formJson: options.formJson,
    questionnaireJson: options.questionnaireJson,
    ...options.overrides,
  };
}

export async function queueWorkflowDraft(options: {
  draft: DraftState | null | undefined;
  draftSync: Pick<WorkflowDraftController, "draftState" | "queueDraft">;
  taskVersionState: WorkflowTaskVersionState;
  formJson: Record<string, unknown>;
  planText: string;
  questionnaireJson: Record<string, unknown>;
  overrides?: Partial<DraftState>;
}) {
  await options.draftSync.queueDraft(
    buildWorkflowDraft({
      draft: options.draft,
      draftState: options.draftSync.draftState,
      taskVersionState: options.taskVersionState,
      formJson: options.formJson,
      planText: options.planText,
      questionnaireJson: options.questionnaireJson,
      overrides: options.overrides,
    }),
  );
}

export async function engageWorkflowTimer(timer: Pick<WorkflowTimerLike, "isRunning" | "start" | "touch">) {
  if (timer.isRunning) {
    timer.touch();
    return;
  }
  await timer.start();
}

function logWorkflowCleanupError(contextLabel: string, error: unknown) {
  console.error(`Workflow cleanup failed during ${contextLabel}.`, error);
}

function workflowDraftFlushConflictError(options: {
  draft: DraftState | null | undefined;
  draftSync: Pick<WorkflowDraftController, "draftState"> &
    Partial<Pick<WorkflowDraftController, "conflict">>;
  flushDraft?: DraftState | null;
}) {
  return new WorkflowDraftFlushBlockedError({
    status: "conflict",
    draft:
      options.flushDraft ??
      options.draftSync.conflict?.localDraft ??
      options.draftSync.draftState ??
      options.draft ??
      null,
  });
}

function isExplicitWorkflowDraftFlushConflict(error: unknown) {
  if (error instanceof WorkflowDraftFlushBlockedError) {
    return error.status === "conflict";
  }
  return error instanceof ApiError && error.status === 409;
}

async function flushFinalSubmitDraftBestEffort(options: {
  draft: DraftState | null | undefined;
  draftSync: Pick<WorkflowDraftController, "draftState" | "flushDraft"> &
    Partial<Pick<WorkflowDraftController, "conflict">>;
}) {
  if (options.draftSync.conflict) {
    throw workflowDraftFlushConflictError(options);
  }
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  try {
    const flushResult = await Promise.race([
      options.draftSync.flushDraft(),
      new Promise<"timeout">((resolve) => {
        timeoutId = setTimeout(
          () => resolve("timeout"),
          FINAL_SUBMIT_DRAFT_FLUSH_TIMEOUT_MS,
        );
      }),
    ]);
    if (flushResult === "timeout") {
      console.warn("Final submit draft flush timed out; continuing terminal submit.");
      return;
    }
    if (flushResult.status === "conflict" || options.draftSync.conflict) {
      throw workflowDraftFlushConflictError({
        ...options,
        flushDraft: flushResult.draft,
      });
    }
    if (
      flushResult.status === "failed" &&
      isExplicitWorkflowDraftFlushConflict(flushResult.error)
    ) {
      throw workflowDraftFlushConflictError({
        ...options,
        flushDraft: flushResult.draft,
      });
    }
    if (!isWorkflowDraftFlushSuccessful(flushResult)) {
      console.warn("Final submit draft flush did not complete; continuing terminal submit.");
    }
  } catch (error) {
    if (error instanceof WorkflowDraftFlushBlockedError && error.status === "conflict") {
      throw error;
    }
    if (options.draftSync.conflict || isExplicitWorkflowDraftFlushConflict(error)) {
      throw workflowDraftFlushConflictError(options);
    }
    console.warn("Final submit draft flush failed; continuing terminal submit.", error);
  } finally {
    if (timeoutId !== null) {
      clearTimeout(timeoutId);
    }
  }
}

export async function submitWorkflowQuestionnaire<TQuestionnaire extends Record<string, unknown>>(options: {
  afterSubmit: () => Promise<void>;
  commandId?: string;
  draft: DraftState | null | undefined;
  draftSync: Pick<WorkflowDraftController, "clearLocalDraft" | "draftState" | "flushDraft"> &
    Partial<Pick<WorkflowDraftController, "conflict">>;
  formJson: Record<string, unknown>;
  navigateHome: () => Promise<void>;
  onSuccess: () => void;
  planText: string;
  prepareTimerForSubmit?: () => Promise<void>;
  resumeTrackingAfterSubmitFailure: () => void;
  questionnaireJson: TQuestionnaire;
  stopTracking: () => void;
  suspendTrackingForSubmit: () => void;
  taskVersionState: WorkflowTaskVersionState;
  leaseIdentity: TaskEditLeaseIdentityPayload;
  taskId: string;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  flushPendingTimerEvents?: () => Promise<void>;
}) {
  await flushFinalSubmitDraftBestEffort({
    draft: options.draft,
    draftSync: options.draftSync,
  });

  await runTerminalWorkflowCommand({
    commandId: options.commandId,
    commandType: "TASK_SUBMIT",
    draftSync: options.draftSync,
    expectedFinalVersion: options.taskVersionState.finalVersion,
    expectedTaskWorkArtifactId: options.leaseIdentity.task_work_artifact_id ?? null,
    flushPendingTimerEvents: options.flushPendingTimerEvents,
    formJson: options.formJson,
    getTimerSnapshot: options.getTimerSnapshot,
    leaseIdentity: options.leaseIdentity,
    mode: "final_submit",
    planText: options.planText,
    prepareTimerForTerminalAction: options.prepareTimerForSubmit,
    questionnaireJson: options.questionnaireJson,
    resumeTrackingAfterFailure: options.resumeTrackingAfterSubmitFailure,
    stopTracking: options.stopTracking,
    suspendTracking: options.suspendTrackingForSubmit,
    taskId: options.taskId,
  });
  await options.afterSubmit().catch((error) => {
    logWorkflowCleanupError("workflow submission follow-up", error);
  });
  options.onSuccess();
  await options.navigateHome().catch((error) => {
    logWorkflowCleanupError("workflow submission navigation", error);
  });
}
