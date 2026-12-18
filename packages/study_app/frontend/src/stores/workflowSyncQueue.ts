import { createStore, del, entries, get, set } from "idb-keyval";

import { ApiError } from "../api/client";
import {
  acquireTaskEditLease,
  getTaskContext,
  releaseTaskEditLease,
  saveTaskDraft,
} from "../api/workflows";
import {
  clearDraftCache,
  listDraftCacheEntries,
  loadDraftCache,
  saveDraftCache,
} from "./draftCache";
import type { ClientIdentity } from "./clientIdentity";
import type { TaskEditLeaseIdentityPayload } from "../api/requestTypes";
import { classifyDraftContentConflict } from "../hooks/draftContentComparison";
import {
  buildDraftSessionKey,
  type DraftCacheOwner,
  type DraftSessionCacheEnvelope,
  type DraftSessionIdentity,
} from "../pages/workflows/components/shared/draftSession";
import type { DraftState } from "../pages/workflows/components/workflowTypes";
import {
  createTimerReplayTargetInspector,
  type TimerReplayTargetInspector,
} from "./timerReplayInspection";
import {
  isWorkflowSyncStale,
  WORKFLOW_SYNC_STALE_MS,
  WORKFLOW_SYNC_STALE_SECONDS,
} from "./workflowSyncEscalation";

export const WORKFLOW_SYNC_QUEUE_SCHEMA_VERSION = 1;
export { WORKFLOW_SYNC_STALE_MS } from "./workflowSyncEscalation";

const workflowSyncQueueStore = createStore("study-app-workflow-sync", "sync-batches");
const WORKFLOW_SYNC_BATCH_KEY_PREFIX = "workflow-sync-batch:";
const WORKFLOW_SYNC_DRAIN_LOCK_NAME = "study-app:workflow-sync:drain";
const WORKFLOW_SYNC_BROADCAST_CHANNEL = "study-app:workflow-sync";

type WorkflowSyncBroadcastMessage = {
  type:
    | "workflow-sync-batch-mutated"
    | "workflow-sync-drain-requested"
    | "workflow-sync-drain-completed";
  reason?: WorkflowSyncDrainReason;
};

export type WorkflowSyncBatchKind = "draft" | "timer";
export type WorkflowSyncBatchStatus =
  | "pending"
  | "syncing"
  | "failed"
  | "blocked"
  | "cleanup_pending";
export type WorkflowBlockedSyncResolutionKind =
  | "retry_after_reauth"
  | "refresh_server_wins"
  | "lease_takeover_required"
  | "local_discard_confirmation"
  | "support_required";
export type WorkflowSyncFailureCause =
  | "server_unreachable"
  | "unstable"
  | "dependency_unavailable"
  | "auth_session"
  | "lease_changed"
  | "server_conflict"
  | "obsolete_local_copy"
  | "support_required";

export type WorkflowBlockedSyncResolution = {
  kind: WorkflowBlockedSyncResolutionKind;
  message: string;
  canDiscardLocalWork: boolean;
  requiresConfirmation: boolean;
};

export type WorkflowSyncBatchBase = ClientIdentity & {
  schemaVersion: typeof WORKFLOW_SYNC_QUEUE_SCHEMA_VERSION;
  batchId: string;
  idempotencyKey: string;
  kind: WorkflowSyncBatchKind;
  taskId: string;
  taskWorkArtifactId: string | null;
  createdAt: number;
  updatedAt: number;
  lastAttemptAt: number | null;
  attemptCount: number;
  status: WorkflowSyncBatchStatus;
  blockReason?: string | null;
  lastError?: string | null;
  failureCause?: WorkflowSyncFailureCause | null;
  resolutionKind?: WorkflowBlockedSyncResolutionKind | null;
  resolutionMessage?: string | null;
};

export type DraftSyncBatchMetadata = WorkflowSyncBatchBase & {
  kind: "draft";
  draftCacheKey: string;
  draftSessionKey: string;
  draftVersion: number;
  baseFinalVersion: number;
};

export type TimerSyncBatchMetadata = WorkflowSyncBatchBase & {
  kind: "timer";
  activityIds: string[];
  eventCount: number;
  rawElapsedSeconds: number;
  systemActiveSeconds: number;
};

export type WorkflowSyncBatchMetadata = DraftSyncBatchMetadata | TimerSyncBatchMetadata;

export type WorkflowSyncScope = {
  taskId: string;
  taskWorkArtifactId: string | null;
};

type DraftReplayPreflightResult =
  | { ok: true; batch: DraftSyncBatchMetadata; envelope: DraftSessionCacheEnvelope }
  | {
      ok: false;
      blockReason:
        | "missing_authenticated_user"
        | "missing_task"
        | "owner_mismatch"
        | "session_mismatch"
        | "missing_task_work_artifact"
        | "server_conflict";
    };

type WorkflowSyncBatchResolutionInput = Pick<
  WorkflowSyncBatchMetadata,
  "blockReason" | "kind" | "lastError" | "status"
>;

type WorkflowSyncResolutionPolicy = {
  matches: (
    batch: WorkflowSyncBatchResolutionInput,
    context: WorkflowSyncResolutionContext,
  ) => boolean;
  resolve: (
    batch: WorkflowSyncBatchResolutionInput,
    context: WorkflowSyncResolutionContext,
  ) => WorkflowBlockedSyncResolution;
};

type WorkflowSyncResolutionContext = {
  blockReason: string | null;
  diagnostic: string;
  httpStatus: number | null;
};

export type WorkflowPendingWorkStatus =
  | "idle"
  | "pending"
  | "failed"
  | "blocked"
  | "scan_failed";
export type WorkflowSyncDrainReason =
  | "login"
  | "online"
  | "focus"
  | "visible"
  | "pageshow"
  | "session-verified"
  | "manual";
export type WorkflowSyncDrainMode = "background" | "foreground";

type WorkflowSyncDrainBaseOptions = {
  activeLeaseIdentity?: TaskEditLeaseIdentityPayload | null;
  clientIdentity?: ClientIdentity;
  flushDraft?: () => Promise<unknown>;
  flushTimerQueue?: (options?: {
    cleanupObsoleteLocalWork?: boolean;
    clientIdentity?: ClientIdentity;
    scope?: WorkflowSyncScope;
  }) => Promise<void>;
  includeDraftCaches?: boolean;
  reason?: WorkflowSyncDrainReason;
  scanRawTimerEvents?: () => Promise<WorkflowRawTimerEventQueueScan>;
};

export type WorkflowSyncBackgroundDrainOptions = WorkflowSyncDrainBaseOptions & {
  mode?: "background";
  scope?: WorkflowSyncScope;
};

export type WorkflowSyncForegroundDrainOptions = WorkflowSyncDrainBaseOptions & {
  mode: "foreground";
  scope: WorkflowSyncScope;
};

export type WorkflowSyncDrainOptions =
  | WorkflowSyncBackgroundDrainOptions
  | WorkflowSyncForegroundDrainOptions;

export type WorkflowPendingWorkScan = {
  status: WorkflowPendingWorkStatus;
  pendingBatchCount: number;
  pendingDraftBatchCount: number;
  pendingTimerBatchCount: number;
  pendingRawTimerEventCount: number;
  malformedOwnedTimerEventCount?: number;
  malformedTimerEventCount?: number;
  malformedUnknownOwnerTimerEventCount?: number;
  failedBatchCount: number;
  blockedBatchCount: number;
  draftCacheEntryCount: number;
  oldestPendingCreatedAt: number | null;
  batches: WorkflowSyncBatchMetadata[];
  draftCacheKeys: string[];
  scanErrors: string[];
  scanFailed: boolean;
  clientIdentity?: ClientIdentity;
};

export type WorkflowRawTimerEventQueueScan = {
  eventIds: string[];
  malformedOwnedTimerEventCount?: number;
  malformedTimerEventCount?: number;
  malformedUnknownOwnerTimerEventCount?: number;
  pendingTimerEventCount: number;
  scanErrors?: string[];
  scanFailed?: boolean;
  syncMetadataUpdated?: boolean;
};

let workflowSyncBroadcastChannel: BroadcastChannel | null | undefined;
const workflowSyncMutationListeners = new Set<() => void>();

function workflowSyncBatchStorageKey(batchId: string) {
  return `${WORKFLOW_SYNC_BATCH_KEY_PREFIX}${batchId}`;
}

function nowMs() {
  return Date.now();
}

function isWorkflowSyncBatchMetadata(value: unknown): value is WorkflowSyncBatchMetadata {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    candidate.schemaVersion === WORKFLOW_SYNC_QUEUE_SCHEMA_VERSION &&
    typeof candidate.batchId === "string" &&
    typeof candidate.idempotencyKey === "string" &&
    (candidate.kind === "draft" || candidate.kind === "timer") &&
    typeof candidate.taskId === "string" &&
    (typeof candidate.taskWorkArtifactId === "string" || candidate.taskWorkArtifactId === null) &&
    typeof candidate.clientDeviceId === "string" &&
    typeof candidate.clientSessionId === "string" &&
    (typeof candidate.authenticatedUserId === "string" ||
      candidate.authenticatedUserId === null ||
      candidate.authenticatedUserId === undefined) &&
    typeof candidate.createdAt === "number" &&
    typeof candidate.updatedAt === "number" &&
    (typeof candidate.lastAttemptAt === "number" || candidate.lastAttemptAt === null) &&
    typeof candidate.attemptCount === "number" &&
    (candidate.status === "pending" ||
      candidate.status === "syncing" ||
      candidate.status === "failed" ||
      candidate.status === "blocked" ||
      candidate.status === "cleanup_pending") &&
    (candidate.blockReason === undefined ||
      candidate.blockReason === null ||
      typeof candidate.blockReason === "string") &&
    (candidate.lastError === undefined ||
      candidate.lastError === null ||
      typeof candidate.lastError === "string") &&
    (candidate.failureCause === undefined ||
      candidate.failureCause === null ||
      candidate.failureCause === "server_unreachable" ||
      candidate.failureCause === "unstable" ||
      candidate.failureCause === "dependency_unavailable" ||
      candidate.failureCause === "auth_session" ||
      candidate.failureCause === "lease_changed" ||
      candidate.failureCause === "server_conflict" ||
      candidate.failureCause === "obsolete_local_copy" ||
      candidate.failureCause === "support_required") &&
    (candidate.resolutionKind === undefined ||
      candidate.resolutionKind === null ||
      candidate.resolutionKind === "retry_after_reauth" ||
      candidate.resolutionKind === "refresh_server_wins" ||
      candidate.resolutionKind === "lease_takeover_required" ||
      candidate.resolutionKind === "local_discard_confirmation" ||
      candidate.resolutionKind === "support_required") &&
    (candidate.resolutionMessage === undefined ||
      candidate.resolutionMessage === null ||
      typeof candidate.resolutionMessage === "string")
  );
}

export function buildDraftSyncBatchId(identity: DraftSessionIdentity) {
  return `draft:${identity.sessionKey}`;
}

export function buildTimerSyncBatchId(options: {
  taskId: string;
  taskWorkArtifactId: string | null;
  authenticatedUserId: string;
  clientDeviceId: string;
  batchNonce: string;
}) {
  return [
    "timer",
    options.taskId,
    options.taskWorkArtifactId ?? "no-work-artifact",
    options.authenticatedUserId,
    options.clientDeviceId,
    options.batchNonce,
  ].join(":");
}

export function createDraftSyncBatchMetadata(options: {
  clientIdentity: ClientIdentity;
  draft: DraftState;
  draftCacheKey: string;
  identity: DraftSessionIdentity;
  status?: Extract<WorkflowSyncBatchStatus, "pending" | "syncing" | "failed" | "blocked">;
}): DraftSyncBatchMetadata {
  const createdAt = nowMs();
  const batchId = buildDraftSyncBatchId(options.identity);
  return {
    schemaVersion: WORKFLOW_SYNC_QUEUE_SCHEMA_VERSION,
    batchId,
    idempotencyKey: batchId,
    kind: "draft",
    taskId: options.identity.taskId,
    taskWorkArtifactId: options.identity.taskWorkArtifactId,
    clientDeviceId: options.clientIdentity.clientDeviceId,
    clientSessionId: options.clientIdentity.clientSessionId,
    authenticatedUserId: options.clientIdentity.authenticatedUserId ?? null,
    createdAt,
    updatedAt: createdAt,
    lastAttemptAt: null,
    attemptCount: 0,
    status: options.status ?? "pending",
    blockReason: null,
    lastError: null,
    failureCause: null,
    resolutionKind: null,
    resolutionMessage: null,
    draftCacheKey: options.draftCacheKey,
    draftSessionKey: options.identity.sessionKey,
    draftVersion: options.draft.draftVersion,
    baseFinalVersion: options.draft.baseFinalVersion,
  };
}

export function createTimerSyncBatchMetadata(options: {
  activityIds: string[];
  batchId: string;
  clientIdentity: ClientIdentity;
  eventCount: number;
  rawElapsedSeconds: number;
  status?: Extract<WorkflowSyncBatchStatus, "pending" | "syncing" | "failed" | "blocked">;
  systemActiveSeconds: number;
  taskId: string;
  taskWorkArtifactId: string | null;
}): TimerSyncBatchMetadata {
  const createdAt = nowMs();
  return {
    schemaVersion: WORKFLOW_SYNC_QUEUE_SCHEMA_VERSION,
    batchId: options.batchId,
    idempotencyKey: options.batchId,
    kind: "timer",
    taskId: options.taskId,
    taskWorkArtifactId: options.taskWorkArtifactId,
    clientDeviceId: options.clientIdentity.clientDeviceId,
    clientSessionId: options.clientIdentity.clientSessionId,
    authenticatedUserId: options.clientIdentity.authenticatedUserId ?? null,
    createdAt,
    updatedAt: createdAt,
    lastAttemptAt: null,
    attemptCount: 0,
    status: options.status ?? "pending",
    blockReason: null,
    lastError: null,
    failureCause: null,
    resolutionKind: null,
    resolutionMessage: null,
    activityIds: options.activityIds,
    eventCount: options.eventCount,
    rawElapsedSeconds: options.rawElapsedSeconds,
    systemActiveSeconds: options.systemActiveSeconds,
  };
}

export async function saveWorkflowSyncBatchMetadata(batch: WorkflowSyncBatchMetadata) {
  await set(workflowSyncBatchStorageKey(batch.batchId), batch, workflowSyncQueueStore);
  notifyWorkflowSyncQueueMutated();
}

export async function deleteWorkflowSyncBatchMetadata(batchId: string) {
  await del(workflowSyncBatchStorageKey(batchId), workflowSyncQueueStore);
  notifyWorkflowSyncQueueMutated();
}

export async function loadWorkflowSyncBatchMetadata(batchId: string) {
  const value = await get<unknown>(workflowSyncBatchStorageKey(batchId), workflowSyncQueueStore);
  return isWorkflowSyncBatchMetadata(value) ? value : null;
}

export async function markWorkflowSyncBatchStatus(
  batchId: string,
  status: WorkflowSyncBatchStatus,
  options: { blockReason?: string | null; incrementAttempt?: boolean; lastError?: string | null } = {},
) {
  const existing = await loadWorkflowSyncBatchMetadata(batchId);
  if (!existing) {
    return;
  }
  const clearsDiagnostics =
    status === "pending" || status === "syncing" || status === "cleanup_pending";
  const nextBatch = {
    ...existing,
    status,
    updatedAt: nowMs(),
    lastAttemptAt:
      status === "syncing" || options.incrementAttempt ? nowMs() : existing.lastAttemptAt,
    attemptCount: options.incrementAttempt ? existing.attemptCount + 1 : existing.attemptCount,
    blockReason: clearsDiagnostics
      ? null
      : options.blockReason ?? existing.blockReason ?? (status === "blocked" ? "blocked" : null),
    lastError: clearsDiagnostics
      ? null
      : Object.prototype.hasOwnProperty.call(options, "lastError")
        ? options.lastError ?? null
        : status === "blocked"
          ? null
          : existing.lastError ?? null,
  } satisfies WorkflowSyncBatchMetadata;
  const failureCause = clearsDiagnostics ? null : classifyWorkflowSyncFailureCause(nextBatch);
  const resolution = clearsDiagnostics ? null : classifyWorkflowSyncBatchResolution(nextBatch);
  await saveWorkflowSyncBatchMetadata({
    ...nextBatch,
    failureCause,
    resolutionKind: resolution?.kind ?? null,
    resolutionMessage: resolution?.message ?? null,
  });
}

export async function listWorkflowSyncBatchMetadata() {
  const storedEntries = await entries<IDBValidKey, unknown>(workflowSyncQueueStore);
  return storedEntries.flatMap(([, value]) => (isWorkflowSyncBatchMetadata(value) ? [value] : []));
}

export async function retryWorkflowSyncBatch(batchId: string) {
  const batch = await loadWorkflowSyncBatchMetadata(batchId);
  if (!batch || (batch.status !== "failed" && batch.status !== "blocked")) {
    return;
  }
  await markWorkflowSyncBatchStatus(batchId, "pending");
}

export async function discardBlockedDraftSyncBatch(
  batchId: string,
  options: { confirmed?: boolean } = {},
) {
  const batch = await loadWorkflowSyncBatchMetadata(batchId);
  if (!batch) {
    return;
  }
  if (batch.kind !== "draft") {
    throw new Error(`Workflow sync batch ${batchId} is not a draft batch.`);
  }
  assertCanDiscardBlockedBatch(batch, options);
  await clearDraftCache(batch.draftCacheKey).catch(() => undefined);
  await deleteWorkflowSyncBatchMetadata(batch.batchId);
}

function isOwnedByClientIdentity(
  batch: Pick<
    WorkflowSyncBatchMetadata,
    "authenticatedUserId" | "clientDeviceId"
  >,
  clientIdentity: ClientIdentity,
) {
  if (batch.clientDeviceId !== clientIdentity.clientDeviceId) {
    return false;
  }
  if (!batch.authenticatedUserId || !clientIdentity.authenticatedUserId) {
    return false;
  }
  return batch.authenticatedUserId === clientIdentity.authenticatedUserId;
}

function isDraftState(value: unknown): value is DraftState {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.draftVersion === "number" &&
    typeof candidate.baseFinalVersion === "number" &&
    typeof candidate.planText === "string" &&
    Boolean(candidate.formJson) &&
    typeof candidate.formJson === "object" &&
    Boolean(candidate.questionnaireJson) &&
    typeof candidate.questionnaireJson === "object"
  );
}

function isDraftCacheEnvelope(value: unknown): value is DraftSessionCacheEnvelope {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  const owner = candidate.owner as Record<string, unknown> | undefined;
  if (
    candidate.schemaVersion === 4 &&
    typeof candidate.savedAt === "number" &&
    typeof owner === "object" &&
    owner !== null &&
    (typeof owner.authenticatedUserId === "string" || owner.authenticatedUserId === null) &&
    typeof owner.clientDeviceId === "string" &&
    typeof owner.clientSessionId === "string" &&
    Boolean(candidate.session) &&
    typeof candidate.session === "object" &&
    isDraftState(candidate.draft)
  ) {
    const session = candidate.session as Record<string, unknown>;
    return (
      typeof session.taskId === "string" &&
      typeof session.draftVersion === "number" &&
      typeof session.finalVersion === "number" &&
      typeof session.draftPresent === "boolean" &&
      (typeof session.taskWorkArtifactId === "string" ||
        session.taskWorkArtifactId === null) &&
      typeof session.taskStep === "string" &&
      typeof session.status === "string" &&
      (typeof session.assigneeUserId === "string" || session.assigneeUserId === null) &&
      typeof session.sessionKey === "string"
    );
  }
  return false;
}

function draftCacheOwnerMatchesClientIdentity(
  owner: DraftCacheOwner | undefined,
  clientIdentity: ClientIdentity | undefined,
) {
  if (!owner || !clientIdentity?.authenticatedUserId) {
    return false;
  }
  return (
    owner.clientDeviceId === clientIdentity.clientDeviceId &&
    owner.authenticatedUserId === clientIdentity.authenticatedUserId
  );
}

function draftCacheSessionMatchesBatch(
  envelope: DraftSessionCacheEnvelope,
  batch: DraftSyncBatchMetadata,
) {
  return (
    envelope.session.taskId === batch.taskId &&
    envelope.session.taskWorkArtifactId === batch.taskWorkArtifactId &&
    envelope.session.sessionKey === batch.draftSessionKey &&
    envelope.draft.draftVersion === batch.draftVersion &&
    envelope.draft.baseFinalVersion === batch.baseFinalVersion
  );
}

function workflowSyncScopeMatchesTaskArtifact(
  candidate: Pick<WorkflowSyncScope, "taskId" | "taskWorkArtifactId">,
  scope: WorkflowSyncScope | undefined,
) {
  if (!scope) {
    return true;
  }
  return (
    candidate.taskId === scope.taskId &&
    candidate.taskWorkArtifactId === scope.taskWorkArtifactId
  );
}

function taskContextDraftToDraftState(
  context: Awaited<ReturnType<typeof getTaskContext>>,
): DraftState | null {
  if (!context.draft) {
    return null;
  }
  return {
    draftVersion: context.draft.draft_version,
    baseFinalVersion: context.draft.base_final_version,
    planText: context.draft.plan_text,
    formJson: context.draft.form_json,
    questionnaireJson: context.draft.questionnaire_json,
  };
}

function rebaseDraftReplayMetadata(
  batch: DraftSyncBatchMetadata,
  envelope: DraftSessionCacheEnvelope,
  context: Awaited<ReturnType<typeof getTaskContext>>,
): { batch: DraftSyncBatchMetadata; envelope: DraftSessionCacheEnvelope } {
  const currentWorkArtifact = context.current_work_artifact;
  if (!currentWorkArtifact) {
    return { batch, envelope };
  }
  const rebasedDraft = {
    ...envelope.draft,
    draftVersion: currentWorkArtifact.draft_version,
    baseFinalVersion: currentWorkArtifact.final_version,
  };
  const sessionWithoutKey = {
    ...envelope.session,
    taskId: context.task.id,
    draftVersion: currentWorkArtifact.draft_version,
    finalVersion: currentWorkArtifact.final_version,
    draftPresent: Boolean(context.draft),
    taskWorkArtifactId: currentWorkArtifact.id,
    taskStep: currentWorkArtifact.task_step ?? envelope.session.taskStep,
    status: context.task.status ?? envelope.session.status,
    assigneeUserId: context.task.assignee_user_id ?? null,
  };
  const rebasedSession = {
    ...sessionWithoutKey,
    sessionKey: buildDraftSessionKey(sessionWithoutKey),
  };
  return {
    batch: {
      ...batch,
      taskId: context.task.id,
      taskWorkArtifactId: currentWorkArtifact.id,
      updatedAt: nowMs(),
      blockReason: null,
      lastError: null,
      failureCause: null,
      resolutionKind: null,
      resolutionMessage: null,
      draftSessionKey: rebasedSession.sessionKey,
      draftVersion: rebasedDraft.draftVersion,
      baseFinalVersion: rebasedDraft.baseFinalVersion,
    },
    envelope: {
      ...envelope,
      savedAt: nowMs(),
      session: rebasedSession,
      draft: rebasedDraft,
    },
  };
}

function draftReplayMetadataChanged(
  batch: DraftSyncBatchMetadata,
  envelope: DraftSessionCacheEnvelope,
  rebased: { batch: DraftSyncBatchMetadata; envelope: DraftSessionCacheEnvelope },
) {
  return (
    rebased.batch.draftVersion !== batch.draftVersion ||
    rebased.batch.baseFinalVersion !== batch.baseFinalVersion ||
    rebased.batch.draftSessionKey !== batch.draftSessionKey ||
    rebased.batch.taskWorkArtifactId !== batch.taskWorkArtifactId ||
    rebased.envelope.session.sessionKey !== envelope.session.sessionKey ||
    rebased.envelope.draft.draftVersion !== envelope.draft.draftVersion ||
    rebased.envelope.draft.baseFinalVersion !== envelope.draft.baseFinalVersion
  );
}

function unwrapDraftCacheEntry(value: unknown) {
  if (!value || typeof value !== "object") {
    return value;
  }
  const candidate = value as Record<string, unknown>;
  return "savedAt" in candidate && "value" in candidate ? candidate.value : value;
}

function errorToMessage(error: unknown) {
  if (error instanceof ApiError) {
    return error.detail || error.message || `Request failed with status ${error.status}`;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Unknown error.";
}

async function runWorkflowSyncRequestWithTimeout<T>(
  label: string,
  operation: (signal: AbortSignal) => Promise<T>,
) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => {
    controller.abort();
  }, WORKFLOW_SYNC_STALE_MS);
  try {
    return await operation(controller.signal);
  } catch (error) {
    if (controller.signal.aborted) {
      throw new ApiError(
        0,
        `${label} did not complete within ${WORKFLOW_SYNC_STALE_SECONDS} seconds. The request was cancelled so it can be retried safely.`,
      );
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

function staleSyncMessage(batch: WorkflowSyncBatchMetadata) {
  if (batch.status === "cleanup_pending") {
    return `The server accepted this work, but Study App could not finish local cleanup within ${WORKFLOW_SYNC_STALE_SECONDS} seconds.`;
  }
  return `This local sync attempt did not complete within ${WORKFLOW_SYNC_STALE_SECONDS} seconds.`;
}

function staleSyncBlockReason(batch: WorkflowSyncBatchMetadata) {
  return batch.status === "cleanup_pending" ? "cleanup_timeout" : "sync_timeout";
}

function isStaleInProgressBatch(batch: WorkflowSyncBatchMetadata, referenceMs: number) {
  if (
    batch.status !== "pending" &&
    batch.status !== "syncing" &&
    batch.status !== "cleanup_pending"
  ) {
    return false;
  }
  const startedAt =
    batch.status === "pending"
      ? batch.updatedAt
      : batch.lastAttemptAt ?? batch.updatedAt;
  return isWorkflowSyncStale(startedAt, referenceMs);
}

async function normalizeStaleInProgressBatches(batches: WorkflowSyncBatchMetadata[]) {
  const referenceMs = nowMs();
  return Promise.all(
    batches.map(async (batch) => {
      if (!isStaleInProgressBatch(batch, referenceMs)) {
        return batch;
      }
      await markWorkflowSyncBatchStatus(batch.batchId, "blocked", {
        blockReason: staleSyncBlockReason(batch),
        lastError: staleSyncMessage(batch),
      });
      return (await loadWorkflowSyncBatchMetadata(batch.batchId)) ?? batch;
    }),
  );
}

async function normalizeObsoleteTimerArtifactBatches(batches: WorkflowSyncBatchMetadata[]) {
  const inspectReplayTarget: TimerReplayTargetInspector = createTimerReplayTargetInspector();
  return Promise.all(
    batches.map(async (batch) => {
      if (batch.kind !== "timer" || batch.status === "cleanup_pending") {
        return batch;
      }
      const inspection = await inspectReplayTarget({
        taskId: batch.taskId,
        taskWorkArtifactId: batch.taskWorkArtifactId,
      });
      if (inspection.kind !== "blocked") {
        return batch;
      }
      await markWorkflowSyncBatchStatus(batch.batchId, "blocked", {
        blockReason: inspection.blockReason,
        lastError: inspection.lastError,
      });
      return (await loadWorkflowSyncBatchMetadata(batch.batchId)) ?? batch;
    }),
  );
}

async function cleanupOrphanedDraftMetadataBatches(
  batches: WorkflowSyncBatchMetadata[],
  draftCacheEntries: Array<[IDBValidKey, unknown]>,
) {
  const draftCacheKeys = new Set(draftCacheEntries.map(([key]) => String(key)));
  const retainedBatches: WorkflowSyncBatchMetadata[] = [];
  for (const batch of batches) {
    if (batch.kind === "draft" && !draftCacheKeys.has(batch.draftCacheKey)) {
      await deleteWorkflowSyncBatchMetadata(batch.batchId).catch(() => undefined);
      continue;
    }
    retainedBatches.push(batch);
  }
  return retainedBatches;
}

function httpBlockStatus(blockReason: string | null | undefined) {
  const match = /^http_(\d+)$/.exec(blockReason ?? "");
  return match ? Number(match[1]) : null;
}

function isServerUnreachableDiagnostic(diagnostic: string) {
  return /\b(failed to fetch|network request failed|api server is running and reachable|server is running and reachable|server.*unreachable|could not connect|connection refused)\b/i.test(
    diagnostic,
  );
}

function isUnstableSyncDiagnostic(diagnostic: string) {
  return /\b(did not complete within|timed out|timeout|aborted|cancelled|canceled)\b/i.test(
    diagnostic,
  );
}

function isDependencyUnavailableDiagnostic(diagnostic: string) {
  return /\b(500|502|503|504|server error|service unavailable|dependency unavailable|database unavailable|workflow writes.*unavailable)\b/i.test(
    diagnostic,
  );
}

function resolution(
  kind: WorkflowBlockedSyncResolutionKind,
  message: string,
  options: { canDiscardLocalWork?: boolean; requiresConfirmation?: boolean } = {},
): WorkflowBlockedSyncResolution {
  return {
    kind,
    message,
    canDiscardLocalWork: options.canDiscardLocalWork ?? false,
    requiresConfirmation: options.requiresConfirmation ?? false,
  };
}

const WORKFLOW_SYNC_RESOLUTION_POLICIES: WorkflowSyncResolutionPolicy[] = [
  {
    matches: (_batch, context) =>
      context.blockReason === "missing_authenticated_user" || context.httpStatus === 401,
    resolve: () =>
      resolution(
        "retry_after_reauth",
        "Your session must be refreshed before this local work can sync.",
      ),
  },
  {
    matches: (_batch, context) => context.blockReason === "lease_conflict",
    resolve: () =>
      resolution(
        "lease_takeover_required",
        "The server edit lease changed before the local draft could replay. Take over editing or refresh before retrying.",
      ),
  },
  {
    matches: (_batch, context) => context.blockReason === "server_conflict",
    resolve: (batch, context) => {
      const localCopyLabel = batch.kind === "draft" ? "draft" : "workflow";
      return resolution(
        "refresh_server_wins",
        `This browser has older locally saved ${localCopyLabel} data than the server. Refresh workflow to review the server version. If submission is still blocked, clear the obsolete local browser record.${context.diagnostic}`,
        { canDiscardLocalWork: batch.kind === "draft", requiresConfirmation: true },
      );
    },
  },
  {
    matches: (_batch, context) => context.blockReason === "sync_timeout",
    resolve: (batch, context) =>
      resolution(
        "retry_after_reauth",
        `This local ${batch.kind} sync did not complete within ${WORKFLOW_SYNC_STALE_SECONDS} seconds. Retry sync. If it fails again, contact support.${context.diagnostic}`,
      ),
  },
  {
    matches: (_batch, context) => context.blockReason === "cleanup_timeout",
    resolve: (batch, context) =>
      resolution(
        "local_discard_confirmation",
        `The server accepted this local ${batch.kind} work, but local cleanup did not finish within ${WORKFLOW_SYNC_STALE_SECONDS} seconds. Discarding this local copy clears the stale browser record.${context.diagnostic}`,
        { canDiscardLocalWork: true, requiresConfirmation: true },
      ),
  },
  {
    matches: (_batch, context) =>
      context.blockReason === "session_mismatch" ||
      context.blockReason === "owner_mismatch" ||
      context.blockReason === "draft_cache_missing",
    resolve: () =>
      resolution(
        "local_discard_confirmation",
        "This local draft no longer matches the active server workflow artifact. Clear it only after confirming the server version is authoritative.",
        { canDiscardLocalWork: true, requiresConfirmation: true },
      ),
  },
  {
    matches: (batch, context) =>
      batch.kind === "timer" && context.blockReason === "missing_task",
    resolve: (_batch, context) =>
      resolution(
        "local_discard_confirmation",
        `This local timer activity belongs to a task that is no longer available on the server, so it cannot be replayed. Study App can clear this obsolete timer-only browser record automatically.${context.diagnostic}`,
        { canDiscardLocalWork: true, requiresConfirmation: false },
      ),
  },
  {
    matches: (_batch, context) => context.blockReason === "missing_task_work_artifact",
    resolve: (batch) =>
      resolution(
        "local_discard_confirmation",
        batch.kind === "timer"
          ? "This local timer activity is missing its workflow artifact and cannot be safely replayed. Discard it only after confirming the server timer record is authoritative."
          : "This local draft no longer matches the active server workflow artifact. Clear it only after confirming the server version is authoritative.",
        { canDiscardLocalWork: true, requiresConfirmation: true },
      ),
  },
  {
    matches: (batch, context) =>
      batch.kind === "timer" &&
      (context.blockReason === "obsolete_task_work_artifact" ||
        context.blockReason === "artifact_mismatch"),
    resolve: (_batch, context) =>
      resolution(
        "local_discard_confirmation",
        `This local timer activity belongs to an obsolete workflow artifact and cannot be safely replayed. Discard it only after confirming the server timer record should win.${context.diagnostic}`,
        { canDiscardLocalWork: true, requiresConfirmation: true },
      ),
  },
  {
    matches: (batch, context) =>
      batch.kind === "timer" &&
      context.httpStatus !== null &&
      context.httpStatus >= 400 &&
      context.httpStatus < 500,
    resolve: (_batch, context) =>
      resolution(
        "local_discard_confirmation",
        `The server rejected this timer activity as obsolete or invalid. Discard it only after confirming the server record should win.${context.diagnostic}`,
        { canDiscardLocalWork: true, requiresConfirmation: true },
      ),
  },
  {
    matches: (_batch, context) =>
      context.httpStatus === 0 || isServerUnreachableDiagnostic(context.diagnostic),
    resolve: (_batch, context) =>
      resolution(
        "retry_after_reauth",
        `Study App could not reach the API before this local work was accepted or rejected. Retry sync. If it fails again, contact support.${context.diagnostic}`,
      ),
  },
  {
    matches: (_batch, context) =>
      (context.httpStatus !== null && context.httpStatus >= 500) ||
      isDependencyUnavailableDiagnostic(context.diagnostic),
    resolve: (_batch, context) =>
      resolution(
        "retry_after_reauth",
        `The server could not complete this sync because a backend dependency was unavailable. Retry sync. If it fails again, contact support.${context.diagnostic}`,
      ),
  },
  {
    matches: (batch) => batch.status === "failed",
    resolve: () =>
      resolution(
        "retry_after_reauth",
        "This local sync attempt failed before the server accepted or rejected it. Retry sync. If it fails again, contact support.",
      ),
  },
];

export function classifyWorkflowSyncFailureCause(
  batch: WorkflowSyncBatchResolutionInput,
): WorkflowSyncFailureCause | null {
  if (batch.status !== "failed" && batch.status !== "blocked") {
    return null;
  }
  const blockReason = batch.blockReason ?? null;
  const httpStatus = httpBlockStatus(blockReason);
  const diagnostic = batch.lastError ?? "";
  if (httpStatus === 0 || blockReason === "http_0" || isServerUnreachableDiagnostic(diagnostic)) {
    return "server_unreachable";
  }
  if (
    (httpStatus !== null && httpStatus >= 500) ||
    isDependencyUnavailableDiagnostic(diagnostic)
  ) {
    return "dependency_unavailable";
  }
  if (blockReason === "missing_authenticated_user" || httpStatus === 401) {
    return "auth_session";
  }
  if (blockReason === "lease_conflict") {
    return "lease_changed";
  }
  if (blockReason === "server_conflict") {
    return "server_conflict";
  }
  if (
    blockReason === "session_mismatch" ||
    blockReason === "owner_mismatch" ||
    blockReason === "draft_cache_missing" ||
    (batch.kind === "timer" && blockReason === "missing_task") ||
    blockReason === "missing_task_work_artifact" ||
    blockReason === "obsolete_task_work_artifact" ||
    blockReason === "artifact_mismatch" ||
    blockReason === "cleanup_timeout" ||
    (batch.kind === "timer" &&
      httpStatus !== null &&
      httpStatus >= 400 &&
      httpStatus < 500)
  ) {
    return "obsolete_local_copy";
  }
  if (blockReason === "sync_timeout" || isUnstableSyncDiagnostic(diagnostic)) {
    return "unstable";
  }
  return "support_required";
}

export function classifyWorkflowSyncBatchResolution(
  batch: WorkflowSyncBatchResolutionInput,
): WorkflowBlockedSyncResolution {
  if (batch.status !== "failed" && batch.status !== "blocked") {
    return resolution(
      "support_required",
      "This local sync batch is not in a blocked resolution state.",
    );
  }
  const blockReason = batch.blockReason ?? null;
  const httpStatus = httpBlockStatus(blockReason);
  const diagnostic = batch.lastError ? ` Server response: ${batch.lastError}` : "";
  const context = { blockReason, diagnostic, httpStatus };
  const policy = WORKFLOW_SYNC_RESOLUTION_POLICIES.find((candidate) =>
    candidate.matches(batch, context),
  );
  if (policy) {
    return policy.resolve(batch, context);
  }
  return resolution(
    "support_required",
    `Study App could not safely classify this blocked local work. Contact support with the diagnostics below.${diagnostic}`,
  );
}

function assertCanDiscardBlockedBatch(
  batch: WorkflowSyncBatchMetadata,
  options: { confirmed?: boolean },
) {
  const resolutionState = classifyWorkflowSyncBatchResolution(batch);
  if (!resolutionState.canDiscardLocalWork) {
    throw new Error(
      `Blocked ${batch.kind} batch ${batch.batchId} cannot be discarded automatically; resolution ${resolutionState.kind} requires support or refresh.`,
    );
  }
  if (resolutionState.requiresConfirmation && !options.confirmed) {
    throw new Error(
      `Blocked ${batch.kind} batch ${batch.batchId} requires explicit confirmation before discarding local work.`,
    );
  }
  return resolutionState;
}

function isTaskEditLeaseConflict(error: unknown) {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    error.detail.toLowerCase().includes("task edit lease")
  );
}

function createDraftReplayTabInstanceId(batchId: string) {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `replay-${crypto.randomUUID()}`;
  }
  return `replay-${batchId}-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function errorToScanMessage(error: unknown) {
  return error instanceof Error && error.message ? error.message : "Unknown storage error.";
}

async function preflightDurableDraftReplay(
  batch: DraftSyncBatchMetadata,
  envelope: DraftSessionCacheEnvelope,
  clientIdentity: ClientIdentity | undefined,
): Promise<DraftReplayPreflightResult> {
  if (!draftCacheOwnerMatchesClientIdentity(envelope.owner, clientIdentity)) {
    return { ok: false, blockReason: "owner_mismatch" };
  }
  if (!draftCacheSessionMatchesBatch(envelope, batch)) {
    return { ok: false, blockReason: "session_mismatch" };
  }
  if (!clientIdentity?.authenticatedUserId) {
    return { ok: false, blockReason: "missing_authenticated_user" };
  }
  if (!batch.taskWorkArtifactId) {
    return { ok: false, blockReason: "missing_task_work_artifact" };
  }
  const context = await runWorkflowSyncRequestWithTimeout("Draft replay preflight", (signal) =>
    getTaskContext(batch.taskId, { signal }),
  );
  const currentWorkArtifact = context.current_work_artifact;
  if (
    context.task.id !== batch.taskId ||
    context.task.assignee_user_id !== clientIdentity.authenticatedUserId ||
    context.workflow.can_edit !== true ||
    currentWorkArtifact === null ||
    currentWorkArtifact.id !== batch.taskWorkArtifactId ||
    currentWorkArtifact.owner_user_id !== clientIdentity.authenticatedUserId ||
    currentWorkArtifact.status !== "active"
  ) {
    return { ok: false, blockReason: "missing_task_work_artifact" };
  }
  if (
    currentWorkArtifact.draft_version !== envelope.draft.draftVersion ||
    currentWorkArtifact.final_version !== envelope.draft.baseFinalVersion
  ) {
    const conflictClassification = classifyDraftContentConflict(
      envelope.draft,
      taskContextDraftToDraftState(context),
    );
    const canReplaySafely =
      conflictClassification.resolution === "rebase_local" ||
      conflictClassification.kind === "no_content_metadata_drift" ||
      conflictClassification.kind === "same_content_metadata_drift";
    if (!canReplaySafely) {
      return { ok: false, blockReason: "server_conflict" };
    }
    return { ok: true, ...rebaseDraftReplayMetadata(batch, envelope, context) };
  }
  return { ok: true, batch, envelope };
}

export function summarizeWorkflowPendingSyncWork(options: {
  batches: WorkflowSyncBatchMetadata[];
  clientIdentity?: ClientIdentity;
  draftCacheKeys?: string[];
  malformedOwnedTimerEventCount?: number;
  malformedTimerEventCount?: number;
  malformedUnknownOwnerTimerEventCount?: number;
  pendingRawTimerEventCount?: number;
  scanErrors?: string[];
}): WorkflowPendingWorkScan {
  const draftCacheKeys = options.draftCacheKeys ?? [];
  const malformedOwnedTimerEventCount = options.malformedOwnedTimerEventCount ?? 0;
  const malformedUnknownOwnerTimerEventCount =
    options.malformedUnknownOwnerTimerEventCount ?? 0;
  const malformedTimerEventCount =
    options.malformedTimerEventCount ??
    malformedOwnedTimerEventCount + malformedUnknownOwnerTimerEventCount;
  const pendingRawTimerEventCount = options.pendingRawTimerEventCount ?? 0;
  const scanErrors = options.scanErrors ?? [];
  const scanFailed = scanErrors.length > 0;
  const activeBatches = options.batches
    .map((batch) => {
      if (batch.status !== "failed" && batch.status !== "blocked") {
        return {
          ...batch,
          failureCause: null,
          resolutionKind: null,
          resolutionMessage: null,
        };
      }
      const resolutionState = classifyWorkflowSyncBatchResolution(batch);
      return {
        ...batch,
        failureCause: classifyWorkflowSyncFailureCause(batch),
        resolutionKind: resolutionState.kind,
        resolutionMessage: resolutionState.message,
      };
    });
  const failedBatchCount = activeBatches.filter((batch) => batch.status === "failed").length;
  const blockedBatchCount = activeBatches.filter((batch) => batch.status === "blocked").length;
  const pendingBatches = activeBatches.filter(
    (batch) =>
      batch.status === "pending" ||
      batch.status === "syncing" ||
      batch.status === "cleanup_pending",
  );
  const pendingCreatedAtValues = [...activeBatches, ...pendingBatches].map(
    (batch) => batch.createdAt,
  );
  const pendingBatchCount =
    activeBatches.length + draftCacheKeys.length + pendingRawTimerEventCount;
  const status: WorkflowPendingWorkStatus =
    scanFailed
      ? "scan_failed"
      : blockedBatchCount > 0
      ? "blocked"
      : failedBatchCount > 0
        ? "failed"
        : pendingBatchCount > 0
          ? "pending"
          : "idle";
  return {
    status,
    pendingBatchCount,
    pendingDraftBatchCount:
      activeBatches.filter((batch) => batch.kind === "draft").length + draftCacheKeys.length,
    pendingTimerBatchCount:
      activeBatches.filter((batch) => batch.kind === "timer").length +
      pendingRawTimerEventCount,
    pendingRawTimerEventCount,
    malformedOwnedTimerEventCount,
    malformedTimerEventCount,
    malformedUnknownOwnerTimerEventCount,
    failedBatchCount,
    blockedBatchCount,
    draftCacheEntryCount: draftCacheKeys.length,
    oldestPendingCreatedAt:
      pendingCreatedAtValues.length > 0 ? Math.min(...pendingCreatedAtValues) : null,
    batches: activeBatches,
    draftCacheKeys,
    scanErrors,
    scanFailed,
    clientIdentity: options.clientIdentity,
  };
}

export function createWorkflowPendingWorkScanFailure(options: {
  clientIdentity?: ClientIdentity;
  error: unknown;
}): WorkflowPendingWorkScan {
  return summarizeWorkflowPendingSyncWork({
    batches: [],
    clientIdentity: options.clientIdentity,
    draftCacheKeys: [],
    scanErrors: [`Workflow sync scan failed: ${errorToScanMessage(options.error)}`],
  });
}

export async function scanPendingWorkflowSyncWork(options: {
  clientIdentity?: ClientIdentity;
  includeDraftCaches?: boolean;
  scope?: WorkflowSyncScope;
  scanRawTimerEvents?: () => Promise<WorkflowRawTimerEventQueueScan>;
} = {}) {
  const [batchResult, draftCacheResult, rawTimerEventResult] = await Promise.allSettled([
    listWorkflowSyncBatchMetadata(),
    options.includeDraftCaches === false ? Promise.resolve([]) : listDraftCacheEntries(),
    options.scanRawTimerEvents
      ? options.scanRawTimerEvents()
      : Promise.resolve({
          eventIds: [],
          malformedOwnedTimerEventCount: 0,
          malformedTimerEventCount: 0,
          malformedUnknownOwnerTimerEventCount: 0,
          pendingTimerEventCount: 0,
          scanErrors: [],
          scanFailed: false,
          syncMetadataUpdated: false,
        } satisfies WorkflowRawTimerEventQueueScan),
  ]);
  const scanErrors: string[] = [];
  let batches =
    batchResult.status === "fulfilled"
      ? batchResult.value
      : (() => {
          scanErrors.push(
            `Workflow sync queue scan failed: ${errorToScanMessage(batchResult.reason)}`,
          );
          return [];
        })();
  const draftCacheEntries =
    draftCacheResult.status === "fulfilled"
      ? draftCacheResult.value
      : (() => {
          scanErrors.push(
            `Draft cache scan failed: ${errorToScanMessage(draftCacheResult.reason)}`,
          );
          return [];
        })();
  const rawTimerEventScan =
    rawTimerEventResult.status === "fulfilled"
      ? rawTimerEventResult.value
      : {
          eventIds: [],
          malformedOwnedTimerEventCount: 0,
          malformedTimerEventCount: 0,
          malformedUnknownOwnerTimerEventCount: 0,
          pendingTimerEventCount: 0,
          scanErrors: [
            `Timer event queue scan failed: ${errorToScanMessage(rawTimerEventResult.reason)}`,
          ],
          scanFailed: true,
          syncMetadataUpdated: false,
        };
  if (rawTimerEventScan.scanFailed || rawTimerEventScan.scanErrors?.length) {
    scanErrors.push(...(rawTimerEventScan.scanErrors ?? ["Timer event queue scan failed."]));
  }
  if (rawTimerEventScan.syncMetadataUpdated) {
    try {
      batches = await listWorkflowSyncBatchMetadata();
    } catch (error) {
      scanErrors.push(
        `Workflow sync queue scan failed after timer metadata normalization: ${errorToScanMessage(error)}`,
      );
      batches = [];
    }
  }
  const clientIdentity = options.clientIdentity;
  const scope = options.scope;
  const scopedBatchesBeforeStaleNormalization = clientIdentity
    ? batches.filter((batch) => isOwnedByClientIdentity(batch, clientIdentity))
    : batches;
  const taskArtifactScopedBatches = scopedBatchesBeforeStaleNormalization.filter((batch) =>
    workflowSyncScopeMatchesTaskArtifact(batch, scope),
  );
  const draftBackedBatches =
    options.includeDraftCaches === false || draftCacheResult.status !== "fulfilled"
      ? taskArtifactScopedBatches
      : await cleanupOrphanedDraftMetadataBatches(
          taskArtifactScopedBatches,
          draftCacheEntries,
        );
  const scopedBatches = await normalizeObsoleteTimerArtifactBatches(
    await normalizeStaleInProgressBatches(draftBackedBatches),
  );
  const representedTimerEventIds = new Set(
    scopedBatches.flatMap((batch) =>
      batch.kind === "timer" ? [batch.batchId, ...batch.activityIds] : [],
    ),
  );
  const rawTimerEventIds = rawTimerEventScan.eventIds ?? [];
  const pendingRawTimerEventCount = rawTimerEventIds.filter(
    (eventId) => !representedTimerEventIds.has(eventId),
  ).length;
  const scopedDraftCacheKeys = draftCacheEntries.flatMap(([key, value]) => {
    const envelope = unwrapDraftCacheEntry(value);
    if (!isDraftCacheEnvelope(envelope)) {
      return [];
    }
    if (clientIdentity && !draftCacheOwnerMatchesClientIdentity(envelope.owner, clientIdentity)) {
      return [];
    }
    if (!workflowSyncScopeMatchesTaskArtifact(envelope.session, scope)) {
      return [];
    }
    if (
      scopedBatches.some(
        (batch) => batch.kind === "draft" && batch.draftCacheKey === key,
      )
    ) {
      return [];
    }
    return [key];
  });
  return summarizeWorkflowPendingSyncWork({
    batches: scopedBatches,
    clientIdentity: options.clientIdentity,
    draftCacheKeys: scopedDraftCacheKeys,
    malformedOwnedTimerEventCount: rawTimerEventScan.malformedOwnedTimerEventCount,
    malformedTimerEventCount: rawTimerEventScan.malformedTimerEventCount,
    malformedUnknownOwnerTimerEventCount:
      rawTimerEventScan.malformedUnknownOwnerTimerEventCount,
    pendingRawTimerEventCount,
    scanErrors,
  });
}

function getWorkflowSyncBroadcastChannel() {
  if (workflowSyncBroadcastChannel !== undefined) {
    return workflowSyncBroadcastChannel;
  }
  if (typeof BroadcastChannel === "undefined") {
    workflowSyncBroadcastChannel = null;
    return workflowSyncBroadcastChannel;
  }
  workflowSyncBroadcastChannel = new BroadcastChannel(WORKFLOW_SYNC_BROADCAST_CHANNEL);
  return workflowSyncBroadcastChannel;
}

function broadcastWorkflowSyncMessage(message: WorkflowSyncBroadcastMessage) {
  getWorkflowSyncBroadcastChannel()?.postMessage(message);
}

function notifyWorkflowSyncQueueMutated() {
  workflowSyncMutationListeners.forEach((listener) => listener());
  broadcastWorkflowSyncMessage({ type: "workflow-sync-batch-mutated" });
}

export function subscribeWorkflowSyncQueue(listener: () => void) {
  workflowSyncMutationListeners.add(listener);
  const channel = getWorkflowSyncBroadcastChannel();
  const handleBroadcastMessage = (event: MessageEvent<WorkflowSyncBroadcastMessage>) => {
    if (
      event.data?.type === "workflow-sync-batch-mutated" ||
      event.data?.type === "workflow-sync-drain-completed"
    ) {
      listener();
    }
  };
  channel?.addEventListener("message", handleBroadcastMessage);
  return () => {
    workflowSyncMutationListeners.delete(listener);
    channel?.removeEventListener("message", handleBroadcastMessage);
  };
}

async function withWorkflowSyncDrainLock<T>(operation: () => Promise<T>): Promise<T> {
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
  return locks.locks.request(WORKFLOW_SYNC_DRAIN_LOCK_NAME, { mode: "exclusive" }, operation);
}

async function drainDurableDraftSyncBatches(
  clientIdentity?: ClientIdentity,
  activeLeaseIdentity?: TaskEditLeaseIdentityPayload | null,
  scope?: WorkflowSyncScope,
) {
  const existingBatches = await listWorkflowSyncBatchMetadata();
  const existingDraftBatchKeys = new Set(
    existingBatches.flatMap((batch) =>
      batch.kind === "draft" ? [batch.draftCacheKey, batch.batchId] : [],
    ),
  );
  for (const [draftCacheKey, rawValue] of await listDraftCacheEntries()) {
    const envelope = unwrapDraftCacheEntry(rawValue);
    if (!isDraftCacheEnvelope(envelope)) {
      continue;
    }
    if (
      clientIdentity &&
      !draftCacheOwnerMatchesClientIdentity(envelope.owner, clientIdentity)
    ) {
      continue;
    }
    if (!workflowSyncScopeMatchesTaskArtifact(envelope.session, scope)) {
      continue;
    }
    const batchId = buildDraftSyncBatchId(envelope.session);
    if (existingDraftBatchKeys.has(draftCacheKey) || existingDraftBatchKeys.has(batchId)) {
      continue;
    }
    const batchClientIdentity = clientIdentity ?? envelope.owner;
    await saveWorkflowSyncBatchMetadata(
      createDraftSyncBatchMetadata({
        clientIdentity: batchClientIdentity,
        draft: envelope.draft,
        draftCacheKey,
        identity: envelope.session,
      }),
    ).catch(() => undefined);
    existingDraftBatchKeys.add(draftCacheKey);
    existingDraftBatchKeys.add(batchId);
  }
  const pendingDraftBatches = (await listWorkflowSyncBatchMetadata())
    .filter(
      (batch): batch is DraftSyncBatchMetadata =>
        batch.kind === "draft" &&
        (!clientIdentity || isOwnedByClientIdentity(batch, clientIdentity)) &&
        workflowSyncScopeMatchesTaskArtifact(batch, scope),
    )
    .sort((left, right) => left.createdAt - right.createdAt);
  for (const batch of pendingDraftBatches) {
    if (batch.status === "cleanup_pending") {
      await cleanupAcceptedDraftSyncBatch(batch).catch(() => undefined);
      continue;
    }
    const cachedValue = await loadDraftCache<unknown>(batch.draftCacheKey);
    if (!isDraftCacheEnvelope(cachedValue)) {
      if (cachedValue === undefined) {
        await deleteWorkflowSyncBatchMetadata(batch.batchId).catch(() => undefined);
      } else {
        await markWorkflowSyncBatchStatus(batch.batchId, "blocked", {
          blockReason: "draft_cache_malformed",
        }).catch(() => undefined);
      }
      continue;
    }
    if (!batch.taskWorkArtifactId) {
      await markWorkflowSyncBatchStatus(batch.batchId, "blocked", {
        blockReason: "missing_task_work_artifact",
      }).catch(() => undefined);
      continue;
    }
    let preflightResult: DraftReplayPreflightResult;
    try {
      preflightResult = await preflightDurableDraftReplay(batch, cachedValue, clientIdentity);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        await markWorkflowSyncBatchStatus(batch.batchId, "failed", {
          lastError: errorToMessage(error),
        }).catch(() => undefined);
        continue;
      }
      await markWorkflowSyncBatchStatus(batch.batchId, "failed", {
        lastError: errorToMessage(error),
      }).catch(() => undefined);
      continue;
    }
    if (!preflightResult.ok) {
      await markWorkflowSyncBatchStatus(batch.batchId, "blocked", {
        blockReason: preflightResult.blockReason,
      }).catch(() => undefined);
      continue;
    }
    let replayBatch = preflightResult.batch;
    const replayCache = preflightResult.envelope;
    if (draftReplayMetadataChanged(batch, cachedValue, preflightResult)) {
      try {
        await saveDraftCache<DraftSessionCacheEnvelope>(batch.draftCacheKey, replayCache);
        await saveWorkflowSyncBatchMetadata(replayBatch);
      } catch (error) {
        await markWorkflowSyncBatchStatus(batch.batchId, "failed", {
          lastError: errorToMessage(error),
        }).catch(() => undefined);
        continue;
      }
    }
    await markWorkflowSyncBatchStatus(replayBatch.batchId, "syncing", {
      incrementAttempt: true,
    }).catch(() => undefined);
    const updatedReplayBatch = await loadWorkflowSyncBatchMetadata(replayBatch.batchId);
    if (updatedReplayBatch?.kind === "draft") {
      replayBatch = updatedReplayBatch;
    }
    if (!replayBatch.taskWorkArtifactId) {
      await markWorkflowSyncBatchStatus(replayBatch.batchId, "blocked", {
        blockReason: "missing_task_work_artifact",
      }).catch(() => undefined);
      continue;
    }
    try {
      const matchingActiveLeaseIdentity = draftReplayActiveLeaseIdentity(
        replayBatch,
        activeLeaseIdentity,
      );
      let leaseIdentity: TaskEditLeaseIdentityPayload = matchingActiveLeaseIdentity ?? {
        client_device_id: replayBatch.clientDeviceId,
        client_session_id: replayBatch.clientSessionId,
        tab_instance_id: createDraftReplayTabInstanceId(replayBatch.batchId),
        task_work_artifact_id: replayBatch.taskWorkArtifactId,
      };
      let leaseAcquired = false;
      let leaseAcquiredAt: string | null = null;
      try {
        if (!matchingActiveLeaseIdentity) {
          const leaseResponse = await runWorkflowSyncRequestWithTimeout(
            "Draft replay lease acquire",
            (signal) =>
              acquireTaskEditLease(replayBatch.taskId, leaseIdentity, { signal }),
          );
          leaseAcquiredAt = leaseResponse.lease?.acquired_at ?? null;
          const leaseGeneration = leaseResponse.lease?.lease_generation;
          if (typeof leaseGeneration !== "number") {
            throw new Error("Draft replay lease response did not include lease generation.");
          }
          leaseIdentity = {
            ...leaseIdentity,
            lease_generation: leaseGeneration,
          };
          leaseAcquired = true;
        }
        await runWorkflowSyncRequestWithTimeout("Draft replay save", (signal) =>
          saveTaskDraft(
            replayBatch.taskId,
            {
              lease_identity: leaseIdentity,
              draft_version: replayCache.draft.draftVersion,
              base_final_version: replayCache.draft.baseFinalVersion,
              plan_text: replayCache.draft.planText,
              form_json: replayCache.draft.formJson,
              questionnaire_json: replayCache.draft.questionnaireJson,
            },
            { signal },
          ),
        );
      } finally {
        const releaseLeaseAcquiredAt = leaseAcquiredAt;
        if (leaseAcquired && releaseLeaseAcquiredAt && !matchingActiveLeaseIdentity) {
          await runWorkflowSyncRequestWithTimeout("Draft replay lease release", (signal) =>
            releaseTaskEditLease(
              replayBatch.taskId,
              {
                ...leaseIdentity,
                lease_acquired_at: releaseLeaseAcquiredAt,
              },
              { signal },
            ),
          ).catch((releaseError) => {
            console.error("Workflow draft replay lease release failed.", releaseError);
          });
        }
      }
    } catch (error) {
      await markWorkflowSyncBatchStatus(
        replayBatch.batchId,
        error instanceof ApiError && error.status === 409 ? "blocked" : "failed",
        {
          blockReason:
            error instanceof ApiError && error.status === 409
              ? isTaskEditLeaseConflict(error)
                ? "lease_conflict"
                : "server_conflict"
              : error instanceof ApiError
                ? `http_${error.status}`
                : undefined,
          lastError: errorToMessage(error),
        },
      ).catch(() => undefined);
      continue;
    }
    try {
      await cleanupAcceptedDraftSyncBatch(replayBatch);
    } catch {
      continue;
    }
  }
}

async function cleanupAcceptedDraftSyncBatch(batch: DraftSyncBatchMetadata) {
  await markWorkflowSyncBatchStatus(batch.batchId, "cleanup_pending").catch((error) => {
    console.error("Workflow draft replay cleanup marker update failed.", error);
  });
  await clearDraftCache(batch.draftCacheKey);
  await deleteWorkflowSyncBatchMetadata(batch.batchId);
}

function draftReplayActiveLeaseIdentity(
  batch: DraftSyncBatchMetadata,
  activeLeaseIdentity?: TaskEditLeaseIdentityPayload | null,
) {
  if (!activeLeaseIdentity) {
    return null;
  }
  if (
    activeLeaseIdentity.client_device_id !== batch.clientDeviceId ||
    activeLeaseIdentity.client_session_id !== batch.clientSessionId ||
    activeLeaseIdentity.task_work_artifact_id !== batch.taskWorkArtifactId ||
    typeof activeLeaseIdentity.lease_generation !== "number"
  ) {
    return null;
  }
  return activeLeaseIdentity;
}

export async function drainDurableWorkflowSyncQueues(
  options: WorkflowSyncDrainOptions = {},
) {
  if (options.mode === "foreground" && !options.scope) {
    throw new Error("Foreground workflow sync drains require a workflow sync scope.");
  }
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    return scanPendingWorkflowSyncWork({
      clientIdentity: options.clientIdentity,
      includeDraftCaches: options.includeDraftCaches,
      scope: options.scope,
      scanRawTimerEvents: options.scanRawTimerEvents,
    });
  }
  const reason = options.reason ?? "manual";
  broadcastWorkflowSyncMessage({ type: "workflow-sync-drain-requested", reason });
  return withWorkflowSyncDrainLock(async () => {
    if (options.flushDraft) {
      await options.flushDraft();
    }
    await drainDurableDraftSyncBatches(
      options.clientIdentity,
      options.activeLeaseIdentity,
      options.scope,
    );
    if (options.flushTimerQueue) {
      await options.flushTimerQueue({
        cleanupObsoleteLocalWork: options.mode !== "foreground",
        clientIdentity: options.clientIdentity,
        scope: options.scope,
      });
    }
    const scan = await scanPendingWorkflowSyncWork({
      clientIdentity: options.clientIdentity,
      includeDraftCaches: options.includeDraftCaches,
      scope: options.scope,
      scanRawTimerEvents: options.scanRawTimerEvents,
    });
    broadcastWorkflowSyncMessage({ type: "workflow-sync-drain-completed", reason });
    return scan;
  });
}
