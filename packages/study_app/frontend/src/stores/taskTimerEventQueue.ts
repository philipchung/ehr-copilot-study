import { createStore, del, entries, set } from "idb-keyval";

import { ApiError } from "../api/client";
import type { RecordTaskActivityPayload } from "../api/requestTypes";
import { recordTaskActivity } from "../api/workflows";
import { localBrowserStorage } from "../browserStorage";
import { emitWorkflowSyncDiagnosticEvent } from "../pages/workflows/components/shared/workflowSyncDiagnostics";
import { ensureClientIdentity, type ClientIdentity } from "./clientIdentity";
import { markTaskTimerActivityClientSent } from "./taskTimerEventPayloads";
import {
  createTimerReplayTargetInspector,
  inspectTimerReplayTargetUncached,
  type TimerReplayBlockReason,
  type TimerReplayTargetInspector,
} from "./timerReplayInspection";
import {
  classifyWorkflowSyncBatchResolution,
  createTimerSyncBatchMetadata,
  deleteWorkflowSyncBatchMetadata,
  listWorkflowSyncBatchMetadata,
  loadWorkflowSyncBatchMetadata,
  markWorkflowSyncBatchStatus,
  saveWorkflowSyncBatchMetadata,
  type TimerSyncBatchMetadata,
} from "./workflowSyncQueue";
import {
  WORKFLOW_SYNC_STALE_MS,
  WORKFLOW_SYNC_STALE_SECONDS,
} from "./workflowSyncEscalation";

const CLIENT_SEQUENCE_KEY = "study-app:task-timer-client-sequence:v1";
const TIMER_EVENT_KEY_PREFIX = "task-timer-event:";
const TIMER_INTEGRITY_DIAGNOSTIC_KEY_PREFIX = "task-timer-integrity-diagnostic:";
const TIMER_EVENT_STORE = createStore("study-app-task-timer-events", "events");
const TIMER_EVENT_QUEUE_LOCK_NAME = "study-app:task-timer-event-queue:flush";
const TIMER_EVENT_QUEUE_BROADCAST_CHANNEL = "study-app:task-timer-event-queue";
const TIMER_EVENT_AUTO_FLUSH_DEBOUNCE_MS = 2_000;
const CLIENT_TIMESTAMP_MAX_FUTURE_SKEW_MS = 5 * 60 * 1000;
const CLIENT_TIMESTAMP_MAX_QUEUE_DELAY_MS = 7 * 24 * 60 * 60 * 1000;
const TIMER_EVENT_TIMESTAMP_INVALID_ISSUE = "timer_event_timestamp_invalid";

type TimerQueueMutationReason =
  | "accepted-cleaned"
  | "cleanup-failed"
  | "cleared"
  | "diagnostic-queued"
  | "failed"
  | "queued"
  | "removed";

type TimerQueueBroadcastMessage = {
  type: "timer-event-queue-mutated";
  eventId?: string;
  reason: TimerQueueMutationReason;
};

type QueuedTaskTimerEvent = {
  id: string;
  taskId: string;
  payload: RecordTaskActivityPayload;
  enqueuedAt: string;
  clientTimestamp: string;
  clientSequence: number;
} & ClientIdentity;

export type TaskTimerIntegrityDiagnosticReason =
  | "malformed_local_timer_event"
  | "terminal_timer_timestamp_invalid"
  | "terminal_timer_contract_violation";

export type TaskTimerIntegrityDiagnostic = ClientIdentity & {
  id: string;
  diagnosticVersion: 1;
  eventId: string;
  issues: string[];
  observedAt: string;
  reason: TaskTimerIntegrityDiagnosticReason;
  taskId: string | null;
  taskWorkArtifactId: string | null;
};

type TimerEventWriteResult = "sent" | "queued";
type BackgroundObsoleteTimerCleanupOutcome =
  | "attempted"
  | "succeeded"
  | "skipped_confirmation_required"
  | "failed";
type TimerReplayPreflightResult =
  | { ok: true }
  | {
      ok: false;
      blockReason: TimerReplayBlockReason;
      lastError: string;
    };

export type TaskTimerEventQueueScan = {
  eventIds: string[];
  malformedOwnedTimerEventCount?: number;
  malformedTimerEventCount?: number;
  malformedUnknownOwnerTimerEventCount?: number;
  pendingTimerEventCount: number;
  scanErrors: string[];
  scanFailed: boolean;
  syncMetadataUpdated?: boolean;
};

export type TaskTimerEventQueueScanScope = {
  taskId: string;
  taskWorkArtifactId: string | null;
};

export type QueuedTaskTimerEventSnapshot = {
  id: string;
  taskId: string;
  payload: RecordTaskActivityPayload;
  enqueuedAt: string;
  clientTimestamp: string;
  clientSequence: number;
};

export type TaskTimerTerminalBundle = {
  degraded: {
    diagnostics: TaskTimerIntegrityDiagnostic[];
    malformedTimerEventCount: number;
  };
  diagnosticIds: string[];
  malformedTimerEventIds: string[];
  timerEventIds: string[];
  timerEvents: QueuedTaskTimerEventSnapshot[];
};

let memoryQueue: QueuedTaskTimerEvent[] = [];
let queueOperation = Promise.resolve();
let flushOperation: Promise<void> | null = null;
let timerQueueBroadcastChannel: BroadcastChannel | null | undefined;
let broadcastListenerInstalled = false;
let autoFlushTimerId: ReturnType<typeof setTimeout> | null = null;
const timerQueueMutationListeners = new Set<() => void>();
const CLIENT_TIMER_TEXT_MAX_LENGTH = 128;

export function createTaskTimerActivityId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (char) =>
    (
      Number(char) ^
      (Math.floor(Math.random() * 256) & (15 >> (Number(char) / 4)))
    ).toString(16),
  );
}

function nextClientSequence() {
  const current = Number(localBrowserStorage.getString(CLIENT_SEQUENCE_KEY) ?? "0");
  const next = Number.isFinite(current) ? current + 1 : 1;
  localBrowserStorage.setString(CLIENT_SEQUENCE_KEY, String(next));
  return next;
}

async function readQueue() {
  try {
    const storedEntries = await entries<IDBValidKey, unknown>(TIMER_EVENT_STORE);
    const normalizedEntries = normalizeStoredTimerEventEntries(storedEntries);
    await persistRepairedTimerEventEntries(normalizedEntries);
    const storedQueue = normalizedEntries.map((entry) => entry.event);
    memoryQueue = sortTimerEvents(storedQueue);
    return memoryQueue;
  } catch {
    return memoryQueue;
  }
}

async function writeQueue(queue: QueuedTaskTimerEvent[]) {
  memoryQueue = queue;
  try {
    const existingEntries = await entries<IDBValidKey, unknown>(TIMER_EVENT_STORE);
    const nextIds = new Set(queue.map((event) => event.id));
    await Promise.all(
      existingEntries.map(([key]) => {
        if (typeof key !== "string" || !key.startsWith(TIMER_EVENT_KEY_PREFIX)) {
          return Promise.resolve();
        }
        const eventId = key.slice(TIMER_EVENT_KEY_PREFIX.length);
        return nextIds.has(eventId) ? Promise.resolve() : del(key, TIMER_EVENT_STORE);
      }),
    );
    await Promise.all(
      queue.map((event) => set(timerEventStorageKey(event.id), event, TIMER_EVENT_STORE)),
    );
  } catch {
    // Keep the in-memory queue for browsers/tests where IndexedDB is temporarily unavailable.
  }
}

async function persistTimerEvent(event: QueuedTaskTimerEvent) {
  memoryQueue = sortTimerEvents([
    ...memoryQueue.filter((queued) => queued.id !== event.id),
    event,
  ]);
  try {
    await set(timerEventStorageKey(event.id), event, TIMER_EVENT_STORE);
  } catch {
    // Keep the in-memory queue for browsers/tests where IndexedDB is temporarily unavailable.
  }
}

async function deleteTimerEventPayload(eventId: string) {
  await del(timerEventStorageKey(eventId), TIMER_EVENT_STORE);
  memoryQueue = memoryQueue.filter((queued) => queued.id !== eventId);
}

function timerEventStorageKey(eventId: string) {
  return `${TIMER_EVENT_KEY_PREFIX}${eventId}`;
}

function timerIntegrityDiagnosticStorageKey(diagnosticId: string) {
  return `${TIMER_INTEGRITY_DIAGNOSTIC_KEY_PREFIX}${diagnosticId}`;
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function isBoundedNonEmptyString(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.length > 0 &&
    value.length <= CLIENT_TIMER_TEXT_MAX_LENGTH
  );
}

function isNonNegativeFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function isNonNegativeInteger(value: unknown): value is number {
  return Number.isInteger(value) && Number(value) >= 0;
}

function isCanonicalClientTimestamp(value: unknown): value is string {
  if (
    typeof value !== "string" ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value)
  ) {
    return false;
  }
  const parsed = new Date(value);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString() === value;
}

function canonicalClientTimestampMs(value: unknown) {
  if (!isCanonicalClientTimestamp(value)) {
    return null;
  }
  const parsed = new Date(value).getTime();
  return Number.isFinite(parsed) ? parsed : null;
}

function isUuidString(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      value,
    )
  );
}

function timerEventIdFromStorageKey(key: string) {
  return key.slice(TIMER_EVENT_KEY_PREFIX.length);
}

function payloadTaskWorkArtifactId(payload: Record<string, unknown>) {
  if (isNonEmptyString(payload.task_work_artifact_id)) {
    return payload.task_work_artifact_id;
  }
  return null;
}

function payloadLeaseTaskWorkArtifactId(payload: Record<string, unknown> | undefined) {
  const leaseIdentity = payload?.lease_identity;
  if (
    leaseIdentity &&
    typeof leaseIdentity === "object" &&
    isNonEmptyString((leaseIdentity as Record<string, unknown>).task_work_artifact_id)
  ) {
    return (leaseIdentity as Record<string, unknown>).task_work_artifact_id as string;
  }
  return null;
}

function diagnosticScopeTaskWorkArtifactId(payload: Record<string, unknown> | undefined) {
  return payloadTaskWorkArtifactId(payload ?? {}) ?? payloadLeaseTaskWorkArtifactId(payload);
}

function timerIntegrityDiagnosticId(eventId: string, issues: string[]) {
  return `diagnostic:${eventId}:${issues.slice().sort().join("+")}`;
}

type NormalizedTimerEventEntry = {
  event: QueuedTaskTimerEvent;
  repaired: boolean;
};

type NormalizeTimerEventOptions = {
  requireTaskWorkArtifactId?: boolean;
  strictTerminalContract?: boolean;
};

function terminalTimerContractIssues(
  event: {
    clientDeviceId: unknown;
    clientSequence: unknown;
    clientSessionId: unknown;
    payload: Record<string, unknown>;
    taskId: unknown;
  },
  options: { allowDerivableEnvelopeBackfill?: boolean } = {},
) {
  const issues: string[] = [];
  const payload = event.payload as Record<string, unknown>;
  if (!isNonEmptyString(event.taskId)) {
    issues.push("missing_task_id");
  }
  if (typeof payload.event_type !== "string") {
    issues.push("missing_event_type");
  }
  if (!isNonEmptyString(payload.task_work_artifact_id)) {
    issues.push("missing_task_work_artifact_id");
  }
  const hasActivityId = isUuidString(payload.activity_id);
  const hasClientEventId =
    isBoundedNonEmptyString(payload.client_event_id) ||
    (isNonEmptyString(payload.activity_id) && !isUuidString(payload.activity_id));
  if (!hasActivityId && !hasClientEventId) {
    issues.push("missing_timer_event_identity");
  }
  if (!isCanonicalClientTimestamp(payload.client_occurred_at)) {
    issues.push("missing_client_occurred_at");
  }
  if (
    !(
      isBoundedNonEmptyString(payload.client_id) ||
      (options.allowDerivableEnvelopeBackfill &&
        isBoundedNonEmptyString(event.clientDeviceId))
    )
  ) {
    issues.push("missing_client_id");
  }
  if (
    !(
      isBoundedNonEmptyString(payload.client_session_id) ||
      (options.allowDerivableEnvelopeBackfill &&
        isBoundedNonEmptyString(event.clientSessionId))
    )
  ) {
    issues.push("missing_client_session_id");
  }
  if (
    !(
      isNonNegativeInteger(payload.client_sequence) ||
      (options.allowDerivableEnvelopeBackfill &&
        isNonNegativeInteger(event.clientSequence))
    )
  ) {
    issues.push("missing_client_sequence");
  }
  if (!isNonNegativeFiniteNumber(payload.raw_elapsed_seconds)) {
    issues.push("invalid_raw_elapsed_seconds");
  }
  if (!isNonNegativeFiniteNumber(payload.system_active_seconds)) {
    issues.push("invalid_system_active_seconds");
  }
  return issues;
}

function normalizeQueuedTaskTimerEvent(
  value: unknown,
  storageEventId?: string,
  options: NormalizeTimerEventOptions = {},
): NormalizedTimerEventEntry | null {
  if (!value || typeof value !== "object") {
    return null;
  }
  const candidate = value as Record<string, unknown>;
  const payload = candidate.payload as Record<string, unknown> | undefined;
  const id = isNonEmptyString(storageEventId) ? storageEventId : candidate.id;
  if (
    !isNonEmptyString(id) ||
    !isNonEmptyString(candidate.taskId) ||
    !isNonEmptyString(candidate.enqueuedAt) ||
    !isCanonicalClientTimestamp(candidate.clientTimestamp) ||
    !isNonNegativeInteger(candidate.clientSequence) ||
    !isBoundedNonEmptyString(candidate.clientDeviceId) ||
    !isBoundedNonEmptyString(candidate.clientSessionId) ||
    !(
      typeof candidate.authenticatedUserId === "string" ||
      candidate.authenticatedUserId === null ||
      candidate.authenticatedUserId === undefined
    ) ||
    !payload ||
    typeof payload !== "object" ||
    typeof payload.event_type !== "string" ||
    !isNonNegativeFiniteNumber(payload.raw_elapsed_seconds) ||
    !isNonNegativeFiniteNumber(payload.system_active_seconds)
  ) {
    return null;
  }
  const taskWorkArtifactId = payloadTaskWorkArtifactId(payload);
  if (!taskWorkArtifactId && options.requireTaskWorkArtifactId) {
    return null;
  }
  if (
    options.strictTerminalContract &&
    terminalTimerContractIssues(
      {
        clientDeviceId: candidate.clientDeviceId,
        clientSequence: Number(candidate.clientSequence),
        clientSessionId: candidate.clientSessionId,
        payload: payload as RecordTaskActivityPayload,
        taskId: candidate.taskId,
      },
      { allowDerivableEnvelopeBackfill: true },
    ).length > 0
  ) {
    return null;
  }
  const clientSequence = Number(candidate.clientSequence);
  const activityId = isUuidString(payload.activity_id)
    ? payload.activity_id
    : undefined;
  const clientEventId = isNonEmptyString(payload.client_event_id)
    ? payload.client_event_id
    : isNonEmptyString(payload.activity_id)
      ? payload.activity_id
      : undefined;
  const normalizedClientId = isBoundedNonEmptyString(payload.client_id)
    ? payload.client_id
    : candidate.clientDeviceId;
  const normalizedClientOccurredAt = isCanonicalClientTimestamp(payload.client_occurred_at)
    ? payload.client_occurred_at
    : candidate.clientTimestamp;
  const normalizedClientSequence = isNonNegativeInteger(payload.client_sequence)
    ? Number(payload.client_sequence)
    : clientSequence;
  const normalizedClientSessionId = isBoundedNonEmptyString(payload.client_session_id)
    ? payload.client_session_id
    : candidate.clientSessionId;
  if (
    !(activityId || isBoundedNonEmptyString(clientEventId)) ||
    !isBoundedNonEmptyString(normalizedClientId) ||
    !isCanonicalClientTimestamp(normalizedClientOccurredAt) ||
    !isNonNegativeInteger(normalizedClientSequence) ||
    !isBoundedNonEmptyString(normalizedClientSessionId)
  ) {
    return null;
  }
  const normalizedPayload = {
    ...payload,
    activity_id: activityId,
    client_event_id: clientEventId,
    client_id: normalizedClientId,
    client_occurred_at: normalizedClientOccurredAt,
    client_sequence: normalizedClientSequence,
    client_session_id: normalizedClientSessionId,
    task_work_artifact_id: taskWorkArtifactId ?? payload.task_work_artifact_id,
  } as RecordTaskActivityPayload;
  const normalizedEvent: QueuedTaskTimerEvent = {
    id,
    taskId: candidate.taskId,
    payload: normalizedPayload,
    enqueuedAt: candidate.enqueuedAt,
    clientTimestamp: candidate.clientTimestamp,
    clientSequence,
    clientDeviceId: candidate.clientDeviceId,
    clientSessionId: candidate.clientSessionId,
    authenticatedUserId:
      typeof candidate.authenticatedUserId === "string"
        ? candidate.authenticatedUserId
        : candidate.authenticatedUserId === null
          ? null
          : undefined,
  };
  return {
    event: normalizedEvent,
    repaired:
      candidate.id !== normalizedEvent.id ||
      candidate.taskId !== normalizedEvent.taskId ||
      candidate.enqueuedAt !== normalizedEvent.enqueuedAt ||
      candidate.clientTimestamp !== normalizedEvent.clientTimestamp ||
      candidate.clientSequence !== normalizedEvent.clientSequence ||
      candidate.clientDeviceId !== normalizedEvent.clientDeviceId ||
      candidate.clientSessionId !== normalizedEvent.clientSessionId ||
      candidate.authenticatedUserId !== normalizedEvent.authenticatedUserId ||
      payload.activity_id !== normalizedPayload.activity_id ||
      payload.client_event_id !== normalizedPayload.client_event_id ||
      payload.client_id !== normalizedPayload.client_id ||
      payload.client_occurred_at !== normalizedPayload.client_occurred_at ||
      payload.client_sequence !== normalizedPayload.client_sequence ||
      payload.client_session_id !== normalizedPayload.client_session_id ||
      payload.task_work_artifact_id !== normalizedPayload.task_work_artifact_id,
  };
}

function normalizeTimerIntegrityDiagnostic(
  value: unknown,
  storageDiagnosticId?: string,
): TaskTimerIntegrityDiagnostic | null {
  if (!value || typeof value !== "object") {
    return null;
  }
  const candidate = value as Record<string, unknown>;
  const id = isNonEmptyString(storageDiagnosticId) ? storageDiagnosticId : candidate.id;
  if (
    !isNonEmptyString(id) ||
    candidate.diagnosticVersion !== 1 ||
    !isNonEmptyString(candidate.eventId) ||
    !Array.isArray(candidate.issues) ||
    candidate.issues.some((issue) => !isNonEmptyString(issue)) ||
    !isCanonicalClientTimestamp(candidate.observedAt) ||
    (candidate.reason !== "malformed_local_timer_event" &&
      candidate.reason !== "terminal_timer_timestamp_invalid" &&
      candidate.reason !== "terminal_timer_contract_violation") ||
    !(typeof candidate.taskId === "string" || candidate.taskId === null) ||
    !(typeof candidate.taskWorkArtifactId === "string" || candidate.taskWorkArtifactId === null) ||
    !isBoundedNonEmptyString(candidate.clientDeviceId) ||
    !isBoundedNonEmptyString(candidate.clientSessionId) ||
    !(
      typeof candidate.authenticatedUserId === "string" ||
      candidate.authenticatedUserId === null ||
      candidate.authenticatedUserId === undefined
    )
  ) {
    return null;
  }
  return {
    id,
    diagnosticVersion: 1,
    eventId: candidate.eventId,
    issues: candidate.issues,
    observedAt: candidate.observedAt,
    reason: candidate.reason,
    taskId: candidate.taskId,
    taskWorkArtifactId: candidate.taskWorkArtifactId,
    clientDeviceId: candidate.clientDeviceId,
    clientSessionId: candidate.clientSessionId,
    authenticatedUserId:
      typeof candidate.authenticatedUserId === "string"
        ? candidate.authenticatedUserId
        : candidate.authenticatedUserId === null
          ? null
          : undefined,
  };
}

function normalizeStoredTimerEventEntries(
  storedEntries: Array<[IDBValidKey, unknown]>,
  options: NormalizeTimerEventOptions = {},
): NormalizedTimerEventEntry[] {
  return storedEntries.flatMap(([key, value]) => {
    if (typeof key !== "string" || !key.startsWith(TIMER_EVENT_KEY_PREFIX)) {
      return [];
    }
    const normalized = normalizeQueuedTaskTimerEvent(
      value,
      timerEventIdFromStorageKey(key),
      options,
    );
    return normalized ? [normalized] : [];
  });
}

async function persistRepairedTimerEventEntries(normalizedEntries: NormalizedTimerEventEntry[]) {
  await Promise.all(
    normalizedEntries
      .filter((entry) => entry.repaired)
      .map((entry) =>
        set(timerEventStorageKey(entry.event.id), entry.event, TIMER_EVENT_STORE).catch(
          () => undefined,
        ),
      ),
  );
}

type MalformedTimerEventScanClassification = "owned" | "unknown" | null;

function classifyMalformedTimerEventForScan(
  value: unknown,
  scope?: TaskTimerEventQueueScanScope,
  clientIdentity?: ClientIdentity,
): MalformedTimerEventScanClassification {
  if (!value || typeof value !== "object") {
    return "unknown";
  }
  const candidate = value as Record<string, unknown>;
  const payload = candidate.payload as Record<string, unknown> | undefined;
  if (
    clientIdentity &&
    typeof candidate.clientDeviceId === "string" &&
    candidate.clientDeviceId !== clientIdentity.clientDeviceId
  ) {
    return null;
  }
  if (
    clientIdentity &&
    typeof candidate.authenticatedUserId === "string" &&
    clientIdentity.authenticatedUserId &&
    candidate.authenticatedUserId !== clientIdentity.authenticatedUserId
  ) {
    return null;
  }
  if (scope && typeof candidate.taskId === "string" && candidate.taskId !== scope.taskId) {
    return null;
  }
  if (scope && payload && typeof payload === "object") {
    const artifactId = payload.task_work_artifact_id ?? null;
    if (artifactId !== null && artifactId !== scope.taskWorkArtifactId) {
      return null;
    }
  }
  if (
    clientIdentity &&
    typeof candidate.authenticatedUserId === "string" &&
    candidate.authenticatedUserId === clientIdentity.authenticatedUserId
  ) {
    return "owned";
  }
  return "unknown";
}

function malformedTimerEventAppearsInCommandScope(
  value: unknown,
  scope: TaskTimerEventQueueScanScope,
  clientIdentity: ClientIdentity,
) {
  return classifyMalformedTimerEventForScan(value, scope, clientIdentity) !== null;
}

function timerIntegrityDiagnosticAppearsInScope(
  diagnostic: TaskTimerIntegrityDiagnostic,
  scope?: TaskTimerEventQueueScanScope,
) {
  if (!scope) {
    return true;
  }
  if (diagnostic.taskId !== scope.taskId) {
    return false;
  }
  return (
    diagnostic.taskWorkArtifactId === scope.taskWorkArtifactId ||
    diagnostic.taskWorkArtifactId === null
  );
}

function timerIntegrityDiagnosticOwnedByClientIdentity(
  diagnostic: TaskTimerIntegrityDiagnostic,
  clientIdentity?: ClientIdentity,
) {
  if (!clientIdentity) {
    return true;
  }
  if (diagnostic.clientDeviceId !== clientIdentity.clientDeviceId) {
    return false;
  }
  if (!diagnostic.authenticatedUserId || !clientIdentity.authenticatedUserId) {
    return false;
  }
  return diagnostic.authenticatedUserId === clientIdentity.authenticatedUserId;
}

function taskTimerIntegrityDiagnosticsFromStoredEntries(
  storedEntries: Array<[IDBValidKey, unknown]>,
) {
  return storedEntries.flatMap(([key, value]) => {
    if (
      typeof key !== "string" ||
      !key.startsWith(TIMER_INTEGRITY_DIAGNOSTIC_KEY_PREFIX)
    ) {
      return [];
    }
    const diagnostic = normalizeTimerIntegrityDiagnostic(
      value,
      key.slice(TIMER_INTEGRITY_DIAGNOSTIC_KEY_PREFIX.length),
    );
    return diagnostic ? [diagnostic] : [];
  });
}

function taskTimerIntegrityDiagnosticsForScope(options: {
  clientIdentity?: ClientIdentity;
  diagnostics: TaskTimerIntegrityDiagnostic[];
  scope?: TaskTimerEventQueueScanScope;
}) {
  return options.diagnostics.filter(
    (diagnostic) =>
      timerIntegrityDiagnosticOwnedByClientIdentity(diagnostic, options.clientIdentity) &&
      timerIntegrityDiagnosticAppearsInScope(diagnostic, options.scope),
  );
}

async function persistTaskTimerIntegrityDiagnostic(
  diagnostic: TaskTimerIntegrityDiagnostic,
) {
  await set(
    timerIntegrityDiagnosticStorageKey(diagnostic.id),
    diagnostic,
    TIMER_EVENT_STORE,
  );
}

function taskTimerIntegrityDiagnosticForEvent(
  event: QueuedTaskTimerEvent,
  issues: string[],
  reason: TaskTimerIntegrityDiagnosticReason,
) {
  return {
    id: timerIntegrityDiagnosticId(event.id, issues),
    diagnosticVersion: 1,
    eventId: event.id,
    issues: issues.slice().sort(),
    observedAt: new Date().toISOString(),
    reason,
    taskId: event.taskId,
    taskWorkArtifactId: diagnosticScopeTaskWorkArtifactId(
      event.payload as Record<string, unknown>,
    ),
    clientDeviceId: event.clientDeviceId,
    clientSessionId: event.clientSessionId,
    authenticatedUserId: event.authenticatedUserId,
  } satisfies TaskTimerIntegrityDiagnostic;
}

async function persistTaskTimerIntegrityDiagnosticForEvent(
  event: QueuedTaskTimerEvent,
  issues: string[],
  reason: TaskTimerIntegrityDiagnosticReason,
) {
  const diagnostic = taskTimerIntegrityDiagnosticForEvent(event, issues, reason);
  await persistTaskTimerIntegrityDiagnostic(diagnostic).catch(() => undefined);
  notifyTimerQueueMutated("diagnostic-queued", diagnostic.id);
}

function sortTimerEvents(queue: QueuedTaskTimerEvent[]) {
  return [...queue].sort((left, right) => {
    if (left.clientSequence !== right.clientSequence) {
      return left.clientSequence - right.clientSequence;
    }
    return left.enqueuedAt.localeCompare(right.enqueuedAt);
  });
}

function errorToScanMessage(error: unknown) {
  return error instanceof Error && error.message ? error.message : "Unknown storage error.";
}

function dedupeTimerEvents(queue: QueuedTaskTimerEvent[]) {
  const eventsById = new Map<string, QueuedTaskTimerEvent>();
  for (const event of queue) {
    eventsById.set(event.id, event);
  }
  return sortTimerEvents([...eventsById.values()]);
}

function isOwnedByClientIdentity(event: QueuedTaskTimerEvent, clientIdentity: ClientIdentity) {
  if (event.clientDeviceId !== clientIdentity.clientDeviceId) {
    return false;
  }
  if (!event.authenticatedUserId || !clientIdentity.authenticatedUserId) {
    return false;
  }
  return event.authenticatedUserId === clientIdentity.authenticatedUserId;
}

function isBatchOwnedByClientIdentity(
  batch: Pick<TimerSyncBatchMetadata, "authenticatedUserId" | "clientDeviceId">,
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

function isInTaskTimerEventQueueScanScope(
  event: QueuedTaskTimerEvent,
  scope: TaskTimerEventQueueScanScope,
) {
  return (
    event.taskId === scope.taskId &&
    (event.payload.task_work_artifact_id ?? null) === scope.taskWorkArtifactId
  );
}

function timerQueueScanScopeForEvent(
  event: Pick<QueuedTaskTimerEvent, "payload" | "taskId">,
): TaskTimerEventQueueScanScope {
  return {
    taskId: event.taskId,
    taskWorkArtifactId: event.payload.task_work_artifact_id ?? null,
  };
}

function terminalTimerTimestampIssues(
  event: QueuedTaskTimerEvent,
  nowMs = Date.now(),
) {
  const occurredAtMs = canonicalClientTimestampMs(event.payload.client_occurred_at);
  if (occurredAtMs === null) {
    return [];
  }
  if (occurredAtMs > nowMs + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW_MS) {
    return [TIMER_EVENT_TIMESTAMP_INVALID_ISSUE];
  }
  if (nowMs - occurredAtMs > CLIENT_TIMESTAMP_MAX_QUEUE_DELAY_MS) {
    return [TIMER_EVENT_TIMESTAMP_INVALID_ISSUE];
  }
  return [];
}

function timestampInvalidTimerIntegrityDiagnosticForCommand(
  event: QueuedTaskTimerEvent,
) {
  const issues = terminalTimerTimestampIssues(event);
  return issues.length > 0
    ? taskTimerIntegrityDiagnosticForEvent(
        event,
        issues,
        "terminal_timer_timestamp_invalid",
      )
    : null;
}

export async function scanPendingTaskTimerEventQueue(options: {
  clientIdentity?: ClientIdentity;
  scope?: TaskTimerEventQueueScanScope;
} = {}): Promise<TaskTimerEventQueueScan> {
  const scanErrors: string[] = [];
  let syncMetadataUpdated = false;
  let queuedEvents: QueuedTaskTimerEvent[] = [];
  let malformedOwnedTimerEventCount = 0;
  let malformedUnknownOwnerTimerEventCount = 0;
  try {
    const storedEntries = await entries<IDBValidKey, unknown>(TIMER_EVENT_STORE);
    const normalizedEntries = normalizeStoredTimerEventEntries(storedEntries, {
      requireTaskWorkArtifactId: Boolean(options.scope),
    });
    await persistRepairedTimerEventEntries(normalizedEntries);
    queuedEvents = normalizedEntries.map((entry) => entry.event);
    malformedOwnedTimerEventCount += taskTimerIntegrityDiagnosticsForScope({
      clientIdentity: options.clientIdentity,
      diagnostics: taskTimerIntegrityDiagnosticsFromStoredEntries(storedEntries),
      scope: options.scope,
    }).length;
    for (const [key, value] of storedEntries) {
      if (
        typeof key !== "string" ||
        !key.startsWith(TIMER_EVENT_KEY_PREFIX) ||
        normalizeQueuedTaskTimerEvent(value, timerEventIdFromStorageKey(key), {
          requireTaskWorkArtifactId: Boolean(options.scope),
        })
      ) {
        continue;
      }
      const classification = classifyMalformedTimerEventForScan(
        value,
        options.scope,
        options.clientIdentity,
      );
      if (classification === "owned") {
        malformedOwnedTimerEventCount += 1;
      } else if (classification === "unknown") {
        malformedUnknownOwnerTimerEventCount += 1;
      }
    }
  } catch (error) {
    scanErrors.push(`Timer event queue scan failed: ${errorToScanMessage(error)}`);
  }
  queuedEvents = dedupeTimerEvents(queuedEvents);
  const clientScopedEvents = options.clientIdentity
    ? queuedEvents.filter((event) => isOwnedByClientIdentity(event, options.clientIdentity!))
    : queuedEvents;
  const scopedEvents = options.scope
    ? clientScopedEvents.filter((event) =>
        isInTaskTimerEventQueueScanScope(event, options.scope!),
      )
    : clientScopedEvents;
  if (options.clientIdentity && scanErrors.length === 0) {
    try {
      syncMetadataUpdated = await promoteOrphanTaskTimerEventBatches(
        scopedEvents,
        options.clientIdentity,
      );
    } catch (error) {
      scanErrors.push(
        `Timer event metadata normalization failed: ${errorToScanMessage(error)}`,
      );
    }
  }
  return {
    eventIds: scopedEvents.map((event) => event.id),
    malformedOwnedTimerEventCount,
    malformedTimerEventCount:
      malformedOwnedTimerEventCount + malformedUnknownOwnerTimerEventCount,
    malformedUnknownOwnerTimerEventCount,
    pendingTimerEventCount: scopedEvents.length,
    scanErrors,
    scanFailed: scanErrors.length > 0,
    syncMetadataUpdated,
  };
}

function malformedTimerIntegrityDiagnosticForCommand(options: {
  clientIdentity: ClientIdentity;
  key: IDBValidKey;
  scope: TaskTimerEventQueueScanScope;
  value: unknown;
}) {
  const eventId =
    typeof options.key === "string"
      ? timerEventIdFromStorageKey(options.key)
      : createTaskTimerActivityId();
  const candidate = options.value && typeof options.value === "object"
    ? (options.value as Record<string, unknown>)
    : {};
  const payload = candidate.payload && typeof candidate.payload === "object"
    ? (candidate.payload as Record<string, unknown>)
    : undefined;
  const issues = terminalTimerContractIssues(
    {
      clientDeviceId: candidate.clientDeviceId,
      clientSequence: Number(candidate.clientSequence),
      clientSessionId: candidate.clientSessionId,
      payload: (payload ?? {}) as RecordTaskActivityPayload,
      taskId: typeof candidate.taskId === "string" ? candidate.taskId : options.scope.taskId,
    },
    { allowDerivableEnvelopeBackfill: true },
  );
  const normalizedIssues =
    issues.length > 0 ? issues.slice().sort() : ["malformed_timer_event_record"];
  const diagnostic: TaskTimerIntegrityDiagnostic = {
    id: timerIntegrityDiagnosticId(eventId, normalizedIssues),
    diagnosticVersion: 1,
    eventId,
    issues: normalizedIssues,
    observedAt: new Date().toISOString(),
    reason: "malformed_local_timer_event",
    taskId: typeof candidate.taskId === "string" ? candidate.taskId : options.scope.taskId,
    taskWorkArtifactId: diagnosticScopeTaskWorkArtifactId(payload),
    clientDeviceId: isBoundedNonEmptyString(candidate.clientDeviceId)
      ? candidate.clientDeviceId
      : options.clientIdentity.clientDeviceId,
    clientSessionId: isBoundedNonEmptyString(candidate.clientSessionId)
      ? candidate.clientSessionId
      : options.clientIdentity.clientSessionId,
    authenticatedUserId:
      typeof candidate.authenticatedUserId === "string"
        ? candidate.authenticatedUserId
        : options.clientIdentity.authenticatedUserId,
  };
  return diagnostic;
}

export async function readTaskTimerTerminalBundleForCommand(options: {
  clientIdentity?: ClientIdentity;
  taskWorkArtifactId: string;
  taskId: string;
}): Promise<TaskTimerTerminalBundle> {
  const clientIdentity = options.clientIdentity ?? ensureClientIdentity();
  const scope = {
    taskId: options.taskId,
    taskWorkArtifactId: options.taskWorkArtifactId,
  };
  await cleanupAcceptedTimerEventBatches(clientIdentity).catch(() => undefined);
  const cleanupPendingTimerEventIds = await cleanupPendingAcceptedTimerEventIdsForScope(
    clientIdentity,
    scope,
  );
  let storedEntries: Array<[IDBValidKey, unknown]>;
  try {
    storedEntries = await entries<IDBValidKey, unknown>(TIMER_EVENT_STORE);
  } catch (error) {
    throw new Error(`Timer event queue read failed: ${errorToScanMessage(error)}`);
  }
  const normalizedEntries = normalizeStoredTimerEventEntries(storedEntries, {
    requireTaskWorkArtifactId: true,
    strictTerminalContract: true,
  }).filter((entry) => !cleanupPendingTimerEventIds.has(entry.event.id));
  await persistRepairedTimerEventEntries(normalizedEntries);
  const malformedSameScopeEvents = storedEntries.filter(([key, value]) => {
    if (typeof key !== "string" || !key.startsWith(TIMER_EVENT_KEY_PREFIX)) {
      return false;
    }
    if (cleanupPendingTimerEventIds.has(timerEventIdFromStorageKey(key))) {
      return false;
    }
    if (
      normalizeQueuedTaskTimerEvent(value, timerEventIdFromStorageKey(key), {
        requireTaskWorkArtifactId: true,
        strictTerminalContract: true,
      })
    ) {
      return false;
    }
    return malformedTimerEventAppearsInCommandScope(value, scope, clientIdentity);
  });
  const malformedDiagnostics = malformedSameScopeEvents
    .map(([key, value]) =>
      malformedTimerIntegrityDiagnosticForCommand({
        clientIdentity,
        key,
        scope,
        value,
      }),
    )
    .filter((diagnostic) =>
      timerIntegrityDiagnosticOwnedByClientIdentity(diagnostic, clientIdentity),
    );
  await Promise.all(malformedDiagnostics.map(persistTaskTimerIntegrityDiagnostic));
  const storedDiagnostics = taskTimerIntegrityDiagnosticsForScope({
    clientIdentity,
    diagnostics: taskTimerIntegrityDiagnosticsFromStoredEntries(storedEntries),
    scope,
  }).filter((diagnostic) => !cleanupPendingTimerEventIds.has(diagnostic.eventId));
  const queue = dedupeTimerEvents(normalizedEntries.map((entry) => entry.event));
  memoryQueue = queue;
  const scopedQueue = queue.filter(
      (event) =>
        event.taskId === options.taskId &&
        isOwnedByClientIdentity(event, clientIdentity) &&
        event.payload.task_work_artifact_id === options.taskWorkArtifactId,
    );
  const timestampInvalidDiagnostics = scopedQueue
    .map(timestampInvalidTimerIntegrityDiagnosticForCommand)
    .filter((diagnostic) => diagnostic !== null);
  await Promise.all(
    timestampInvalidDiagnostics.map(persistTaskTimerIntegrityDiagnostic),
  );
  const timestampInvalidEventIds = new Set(
    timestampInvalidDiagnostics.map((diagnostic) => diagnostic.eventId),
  );
  const diagnosticsById = new Map(
    [...storedDiagnostics, ...malformedDiagnostics, ...timestampInvalidDiagnostics].map(
      (diagnostic) => [diagnostic.id, diagnostic],
    ),
  );
  const timerEvents = scopedQueue
    .filter((event) => !timestampInvalidEventIds.has(event.id))
    .map((event) => ({
      id: event.id,
      taskId: event.taskId,
      payload: event.payload,
      enqueuedAt: event.enqueuedAt,
      clientTimestamp: event.clientTimestamp,
      clientSequence: event.clientSequence,
    }));
  const diagnostics = [...diagnosticsById.values()].sort((left, right) =>
    left.id.localeCompare(right.id),
  );
  return {
    degraded: {
      diagnostics,
      malformedTimerEventCount: diagnostics.length,
    },
    diagnosticIds: diagnostics.map((diagnostic) => diagnostic.id),
    malformedTimerEventIds: [
      ...malformedDiagnostics.map((diagnostic) => diagnostic.eventId),
      ...timestampInvalidDiagnostics.map((diagnostic) => diagnostic.eventId),
    ],
    timerEventIds: timerEvents.map((event) => event.id),
    timerEvents,
  };
}

async function cleanupPendingAcceptedTimerEventIdsForScope(
  clientIdentity: ClientIdentity,
  scope: TaskTimerEventQueueScanScope,
) {
  const batches = await listWorkflowSyncBatchMetadata().catch(() => []);
  return new Set(
    batches.flatMap((batch) => {
      if (
        batch.kind !== "timer" ||
        batch.status !== "cleanup_pending" ||
        !isBatchOwnedByClientIdentity(batch, clientIdentity) ||
        batch.taskId !== scope.taskId ||
        batch.taskWorkArtifactId !== scope.taskWorkArtifactId
      ) {
        return [];
      }
      return [batch.batchId, ...batch.activityIds];
    }),
  );
}

export async function readQueuedTaskTimerEventsForCommand(options: {
  clientIdentity?: ClientIdentity;
  taskWorkArtifactId: string;
  taskId: string;
}): Promise<QueuedTaskTimerEventSnapshot[]> {
  const bundle = await readTaskTimerTerminalBundleForCommand(options);
  if (bundle.degraded.malformedTimerEventCount > 0) {
    throw new Error("Timer event queue contains malformed same-task timer activity.");
  }
  return bundle.timerEvents;
}

function getTimerQueueBroadcastChannel() {
  if (timerQueueBroadcastChannel !== undefined) {
    return timerQueueBroadcastChannel;
  }
  if (typeof BroadcastChannel === "undefined") {
    timerQueueBroadcastChannel = null;
    return timerQueueBroadcastChannel;
  }
  timerQueueBroadcastChannel = new BroadcastChannel(TIMER_EVENT_QUEUE_BROADCAST_CHANNEL);
  return timerQueueBroadcastChannel;
}

function broadcastTimerQueueMessage(message: TimerQueueBroadcastMessage) {
  getTimerQueueBroadcastChannel()?.postMessage(message);
}

function notifyTimerQueueMutated(reason: TimerQueueMutationReason, eventId?: string) {
  timerQueueMutationListeners.forEach((listener) => listener());
  broadcastTimerQueueMessage({ type: "timer-event-queue-mutated", reason, eventId });
}

export function subscribeTaskTimerEventQueue(listener: () => void) {
  timerQueueMutationListeners.add(listener);
  const channel = getTimerQueueBroadcastChannel();
  const handleBroadcastMessage = (event: MessageEvent<TimerQueueBroadcastMessage>) => {
    if (event.data?.type === "timer-event-queue-mutated") {
      listener();
    }
  };
  channel?.addEventListener("message", handleBroadcastMessage);
  return () => {
    timerQueueMutationListeners.delete(listener);
    channel?.removeEventListener("message", handleBroadcastMessage);
  };
}

function installBroadcastFlushListener() {
  if (broadcastListenerInstalled) {
    return;
  }
  broadcastListenerInstalled = true;
  const channel = getTimerQueueBroadcastChannel();
  if (!channel) {
    return;
  }
  const scheduleAutoFlush = () => {
    if (autoFlushTimerId !== null) {
      return;
    }
    autoFlushTimerId = setTimeout(() => {
      autoFlushTimerId = null;
      if (navigator.onLine) {
        void flushTaskTimerEventQueue().catch(() => undefined);
      }
    }, TIMER_EVENT_AUTO_FLUSH_DEBOUNCE_MS);
  };
  channel.addEventListener("message", (event: MessageEvent<TimerQueueBroadcastMessage>) => {
    if (
      event.data?.type !== "timer-event-queue-mutated" ||
      event.data.reason !== "queued" ||
      !navigator.onLine
    ) {
      return;
    }
    scheduleAutoFlush();
  });
}

async function withTimerQueueFlushLock<T>(operation: () => Promise<T>): Promise<T> {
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
  return locks.locks.request(TIMER_EVENT_QUEUE_LOCK_NAME, { mode: "exclusive" }, operation);
}

function withQueueOperation<T>(operation: () => Promise<T>) {
  const nextOperation = queueOperation
    .catch(() => undefined)
    .then(operation);
  queueOperation = nextOperation.then(
    () => undefined,
    () => undefined,
  );
  return nextOperation;
}

function buildTimerEvent(
  taskId: string,
  payload: RecordTaskActivityPayload,
): QueuedTaskTimerEvent {
  const clientTimestamp = new Date().toISOString();
  const clientSequence = nextClientSequence();
  const clientIdentity = ensureClientIdentity();
  const eventId = payload.client_event_id ?? payload.activity_id ?? createTaskTimerActivityId();
  const activityId = isUuidString(payload.activity_id)
    ? payload.activity_id
    : undefined;
  const clientEventId = isNonEmptyString(payload.client_event_id)
    ? payload.client_event_id
    : isNonEmptyString(payload.activity_id)
      ? payload.activity_id
      : undefined;
  return {
    id: eventId,
    taskId,
    payload: {
      ...payload,
      activity_id: activityId,
      client_event_id: clientEventId,
      client_id: clientIdentity.clientDeviceId,
      client_occurred_at: clientTimestamp,
      client_sequence: clientSequence,
      client_session_id: clientIdentity.clientSessionId,
    },
    enqueuedAt: clientTimestamp,
    clientTimestamp,
    clientSequence,
    ...clientIdentity,
  };
}

function validatePreparedTaskTimerEvent(event: QueuedTaskTimerEvent) {
  return terminalTimerContractIssues({
    ...event,
    payload: event.payload as Record<string, unknown>,
  });
}

async function enqueuePreparedTaskTimerEvent(event: QueuedTaskTimerEvent) {
  installBroadcastFlushListener();
  await withQueueOperation(async () => {
    const queue = await readQueue();
    if (queue.some((queued) => queued.id === event.id)) {
      return;
    }
    await persistTimerEvent(event);
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: [event.id],
        batchId: event.id,
        clientIdentity: event,
        eventCount: 1,
        rawElapsedSeconds: event.payload.raw_elapsed_seconds,
        systemActiveSeconds: event.payload.system_active_seconds,
        taskId: event.taskId,
        taskWorkArtifactId: event.payload.task_work_artifact_id ?? null,
      }),
    ).catch(() => undefined);
  });
  notifyTimerQueueMutated("queued", event.id);
}

export async function enqueueTaskTimerEvent(
  taskId: string,
  payload: RecordTaskActivityPayload,
) {
  const event = buildTimerEvent(taskId, payload);
  const issues = validatePreparedTaskTimerEvent(event);
  if (issues.length > 0) {
    await persistTaskTimerIntegrityDiagnosticForEvent(
      event,
      issues,
      "terminal_timer_contract_violation",
    );
    return;
  }
  await enqueuePreparedTaskTimerEvent(event);
}

async function preflightTaskTimerEventReplay(
  event: QueuedTaskTimerEvent,
  inspectReplayTarget: TimerReplayTargetInspector = inspectTimerReplayTargetUncached,
): Promise<TimerReplayPreflightResult> {
  const inspection = await inspectReplayTarget({
    taskId: event.taskId,
    taskWorkArtifactId: event.payload.task_work_artifact_id,
  });
  if (inspection.kind === "blocked") {
    return {
      ok: false,
      blockReason: inspection.blockReason,
      lastError: inspection.lastError,
    };
  }
  return { ok: true };
}

async function promoteOrphanTaskTimerEventBatches(
  events: QueuedTaskTimerEvent[],
  clientIdentity: ClientIdentity,
) {
  if (events.length === 0) {
    return false;
  }
  const existingBatches = await listWorkflowSyncBatchMetadata();
  const representedTimerEventIds = new Set(
    existingBatches.flatMap((batch) =>
      batch.kind === "timer" &&
      isBatchOwnedByClientIdentity(batch, clientIdentity)
        ? [batch.batchId, ...batch.activityIds]
        : [],
    ),
  );
  let changed = false;
  const inspectReplayTarget = createTimerReplayTargetInspector();
  for (const event of events) {
    if (representedTimerEventIds.has(event.id)) {
      continue;
    }
    const inspection = await inspectReplayTarget({
      taskId: event.taskId,
      taskWorkArtifactId: event.payload.task_work_artifact_id,
    });
    if (inspection.kind === "context_unavailable") {
      continue;
    }
    await saveWorkflowSyncBatchMetadata(
      createTimerSyncBatchMetadata({
        activityIds: [event.id],
        batchId: event.id,
        clientIdentity: event,
        eventCount: 1,
        rawElapsedSeconds: event.payload.raw_elapsed_seconds,
        systemActiveSeconds: event.payload.system_active_seconds,
        taskId: event.taskId,
        taskWorkArtifactId: event.payload.task_work_artifact_id ?? null,
      }),
    );
    representedTimerEventIds.add(event.id);
    changed = true;
    if (inspection.kind === "blocked") {
      await markWorkflowSyncBatchStatus(event.id, "blocked", {
        blockReason: inspection.blockReason,
        lastError: inspection.lastError,
      });
    }
  }
  return changed;
}

async function blockObsoleteTaskTimerEvent(
  event: QueuedTaskTimerEvent,
  preflight: Exclude<TimerReplayPreflightResult, { ok: true }>,
) {
  await markWorkflowSyncBatchStatus(event.id, "blocked", {
    blockReason: preflight.blockReason,
    lastError: preflight.lastError,
  }).catch(() => undefined);
  notifyTimerQueueMutated("failed", event.id);
}

async function cleanupBlockedTaskTimerEventIfSafe(event: QueuedTaskTimerEvent) {
  const batch = await loadWorkflowSyncBatchMetadata(event.id).catch(() => null);
  if (!batch || batch.kind !== "timer") {
    return false;
  }
  const resolution = classifyWorkflowSyncBatchResolution(batch);
  if (resolution.requiresConfirmation) {
    emitBackgroundObsoleteTimerCleanupDiagnostic(
      batch,
      "skipped_confirmation_required",
      resolution.kind,
    );
    return false;
  }
  if (!resolution.canDiscardLocalWork) {
    return false;
  }
  emitBackgroundObsoleteTimerCleanupDiagnostic(batch, "attempted", resolution.kind);
  try {
    await cleanupAcceptedTimerEventBatch(batch);
  } catch (error) {
    emitBackgroundObsoleteTimerCleanupDiagnostic(batch, "failed", resolution.kind);
    throw error;
  }
  emitBackgroundObsoleteTimerCleanupDiagnostic(batch, "succeeded", resolution.kind);
  notifyTimerQueueMutated("accepted-cleaned", event.id);
  return true;
}

function emitBackgroundObsoleteTimerCleanupDiagnostic(
  batch: TimerSyncBatchMetadata,
  outcome: BackgroundObsoleteTimerCleanupOutcome,
  resolutionKind: string,
) {
  emitWorkflowSyncDiagnosticEvent({
    activityCount: batch.activityIds.length,
    batchCount: 1,
    blockReasonCounts: {
      [batch.blockReason ?? "unknown"]: 1,
    },
    event: "background_obsolete_timer_cleanup",
    outcome,
    resolutionKind,
  });
}

async function queuedEventBlocksDirectSend(event: QueuedTaskTimerEvent) {
  const preflight = await preflightTaskTimerEventReplay(event);
  if (!preflight.ok) {
    return false;
  }
  const batch = await loadWorkflowSyncBatchMetadata(event.id).catch(() => null);
  return batch?.kind !== "timer" || batch.status !== "blocked";
}

export async function sendOrQueueTaskTimerEvent(
  taskId: string,
  payload: RecordTaskActivityPayload,
): Promise<TimerEventWriteResult> {
  const event = buildTimerEvent(taskId, payload);
  const issues = validatePreparedTaskTimerEvent(event);
  if (issues.length > 0) {
    await persistTaskTimerIntegrityDiagnosticForEvent(
      event,
      issues,
      "terminal_timer_contract_violation",
    );
    return "queued";
  }
  const scope = timerQueueScanScopeForEvent(event);
  if (!navigator.onLine) {
    await enqueuePreparedTaskTimerEvent(event);
    return "queued";
  }
  await flushTaskTimerEventQueue({ clientIdentity: event, scope });
  const pendingQueue = [];
  for (const queued of await readQueue()) {
    if (
      isOwnedByClientIdentity(queued, event) &&
      isInTaskTimerEventQueueScanScope(queued, scope) &&
      (await queuedEventBlocksDirectSend(queued))
    ) {
      pendingQueue.push(queued);
    }
  }
  if (pendingQueue.length > 0) {
    await enqueuePreparedTaskTimerEvent(event);
    return "queued";
  }
  const preflight = await preflightTaskTimerEventReplay(event);
  if (!preflight.ok) {
    await enqueuePreparedTaskTimerEvent(event);
    await blockObsoleteTaskTimerEvent(event, preflight);
    return "queued";
  }
  try {
    await runTimerSyncRequestWithTimeout("Timer activity sync", (signal) =>
      recordTaskActivity(
        taskId,
        markTaskTimerActivityClientSent(event.payload),
        { signal },
      ),
    );
    return "sent";
  } catch (error) {
    const failure = timerFlushFailureStatus(error);
    if (failure.status === "blocked") {
      await enqueuePreparedTaskTimerEvent(event);
      await markWorkflowSyncBatchStatus(event.id, "blocked", {
        blockReason: failure.blockReason,
        lastError: failure.lastError,
      }).catch(() => undefined);
      notifyTimerQueueMutated("failed", event.id);
      return "queued";
    }
    await enqueuePreparedTaskTimerEvent(event);
    return "queued";
  }
}

function timerFlushFailureStatus(error: unknown): {
  blockReason?: string;
  lastError: string;
  status: "blocked" | "failed";
} {
  if (error instanceof ApiError) {
    const lastError = error.detail || error.message || `Request failed with status ${error.status}`;
    if (
      error.status === 0 ||
      error.status === 401 ||
      error.status === 408 ||
      error.status === 429 ||
      error.status >= 500
    ) {
      return { blockReason: `http_${error.status}`, lastError, status: "failed" };
    }
    return {
      blockReason: `http_${error.status}`,
      lastError,
      status: "blocked",
    };
  }
  return {
    lastError: error instanceof Error ? error.message : "Unknown error.",
    status: "failed",
  };
}

async function runTimerSyncRequestWithTimeout<T>(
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

export async function flushTaskTimerEventQueue(options: {
  cleanupObsoleteLocalWork?: boolean;
  clientIdentity?: ClientIdentity;
  scope?: TaskTimerEventQueueScanScope;
} = {}) {
  installBroadcastFlushListener();
  if (!navigator.onLine) {
    return;
  }
  if (flushOperation) {
    return flushOperation;
  }
  const clientIdentity = options.clientIdentity ?? ensureClientIdentity();
  flushOperation = withTimerQueueFlushLock(() => withQueueOperation(async () => {
    await cleanupAcceptedTimerEventBatches(clientIdentity).catch(() => undefined);
    let queue = sortTimerEvents(await readQueue());
    let scopedQueue = queue.filter(
      (event) =>
        isOwnedByClientIdentity(event, clientIdentity) &&
        (!options.scope || isInTaskTimerEventQueueScanScope(event, options.scope)),
    );
    const inspectReplayTarget = createTimerReplayTargetInspector();
    while (scopedQueue.length > 0 && navigator.onLine) {
      const [event, ...remainingScoped] = scopedQueue;
      const existingBatch = await loadWorkflowSyncBatchMetadata(event.id).catch(() => null);
      if (existingBatch?.kind === "timer" && existingBatch.status === "cleanup_pending") {
        try {
          await cleanupAcceptedTimerEventBatch(existingBatch);
        } catch {
          notifyTimerQueueMutated("cleanup-failed", event.id);
          break;
        }
        queue = queue.filter((queued) => queued.id !== event.id);
        scopedQueue = remainingScoped;
        notifyTimerQueueMutated("accepted-cleaned", event.id);
        continue;
      }
      if (existingBatch?.kind === "timer" && existingBatch.status === "blocked") {
        scopedQueue = remainingScoped;
        continue;
      }
      try {
        const preflight = await preflightTaskTimerEventReplay(event, inspectReplayTarget);
        if (!preflight.ok) {
          await blockObsoleteTaskTimerEvent(event, preflight);
          if (options.cleanupObsoleteLocalWork) {
            try {
              const cleaned = await cleanupBlockedTaskTimerEventIfSafe(event);
              if (cleaned) {
                queue = queue.filter((queued) => queued.id !== event.id);
              }
            } catch {
              notifyTimerQueueMutated("cleanup-failed", event.id);
            }
          }
          scopedQueue = remainingScoped;
          continue;
        }
        await markWorkflowSyncBatchStatus(event.id, "syncing", {
          incrementAttempt: true,
        }).catch(() => undefined);
        await runTimerSyncRequestWithTimeout("Timer replay", (signal) =>
          recordTaskActivity(
            event.taskId,
            markTaskTimerActivityClientSent(event.payload),
            { signal },
          ),
        );
      } catch (error) {
        const failure = timerFlushFailureStatus(error);
        await markWorkflowSyncBatchStatus(event.id, failure.status, {
          blockReason: failure.blockReason,
          lastError: failure.lastError,
        }).catch(() => undefined);
        notifyTimerQueueMutated("failed", event.id);
        break;
      }
      try {
        await cleanupAcceptedTimerEventBatch({
          activityIds: [event.id],
          batchId: event.id,
        });
      } catch {
        notifyTimerQueueMutated("cleanup-failed", event.id);
        break;
      }
      queue = queue.filter((queued) => queued.id !== event.id);
      scopedQueue = remainingScoped;
      notifyTimerQueueMutated("accepted-cleaned", event.id);
    }
  })).finally(() => {
    flushOperation = null;
  });
  return flushOperation;
}

async function cleanupAcceptedTimerEventBatches(
  clientIdentity: ClientIdentity,
  scope?: TaskTimerEventQueueScanScope,
) {
  const batches = await listWorkflowSyncBatchMetadata();
  for (const batch of batches) {
    if (
      batch.kind !== "timer" ||
      batch.status !== "cleanup_pending" ||
      !isBatchOwnedByClientIdentity(batch, clientIdentity) ||
      (scope &&
        (batch.taskId !== scope.taskId ||
          batch.taskWorkArtifactId !== scope.taskWorkArtifactId))
    ) {
      continue;
    }
    try {
      await cleanupAcceptedTimerEventBatch(batch);
      notifyTimerQueueMutated("accepted-cleaned", batch.batchId);
    } catch {
      notifyTimerQueueMutated("cleanup-failed", batch.batchId);
    }
  }
}

export async function cleanupAcceptedTaskTimerEventBatchesForScope(options: {
  clientIdentity?: ClientIdentity;
  scope: TaskTimerEventQueueScanScope;
}) {
  await cleanupAcceptedTimerEventBatches(
    options.clientIdentity ?? ensureClientIdentity(),
    options.scope,
  );
}

async function cleanupAcceptedTimerEventBatch(
  batch: Pick<TimerSyncBatchMetadata, "activityIds" | "batchId">,
) {
  await markWorkflowSyncBatchStatus(batch.batchId, "cleanup_pending").catch((error) => {
    console.error("Timer event cleanup marker update failed.", error);
  });
  const removableIds = new Set([batch.batchId, ...batch.activityIds]);
  for (const eventId of removableIds) {
    await deleteTimerEventPayload(eventId);
  }
  await deleteWorkflowSyncBatchMetadata(batch.batchId);
}

export async function clearTaskTimerEventQueue() {
  await withQueueOperation(async () => {
    await writeQueue([]);
  });
  try {
    const storedEntries = await entries<IDBValidKey, unknown>(TIMER_EVENT_STORE);
    await Promise.all(
      storedEntries.map(([key]) =>
        typeof key === "string" &&
        key.startsWith(TIMER_INTEGRITY_DIAGNOSTIC_KEY_PREFIX)
          ? del(key, TIMER_EVENT_STORE)
          : Promise.resolve(),
      ),
    );
  } catch {
    // Keep test/browser cleanup best-effort; queue writes above remain authoritative.
  }
  notifyTimerQueueMutated("cleared");
}

export async function clearQueuedTaskTimerEventsById(eventIds: string[]) {
  if (eventIds.length === 0) {
    return;
  }
  const removableIds = new Set(eventIds);
  await withQueueOperation(async () => {
    const queue = await readQueue();
    memoryQueue = queue.filter((event) => !removableIds.has(event.id));
    await Promise.all(eventIds.map((eventId) => deleteTimerEventPayload(eventId)));
  });
  await Promise.all(
    eventIds.map((eventId) =>
      deleteWorkflowSyncBatchMetadata(eventId).catch(() => undefined),
    ),
  );
  eventIds.forEach((eventId) => notifyTimerQueueMutated("removed", eventId));
}

export async function clearTaskTimerIntegrityDiagnosticsById(diagnosticIds: string[]) {
  if (diagnosticIds.length === 0) {
    return;
  }
  await Promise.all(
    diagnosticIds.map((diagnosticId) =>
      del(timerIntegrityDiagnosticStorageKey(diagnosticId), TIMER_EVENT_STORE),
    ),
  );
  diagnosticIds.forEach((diagnosticId) =>
    notifyTimerQueueMutated("removed", diagnosticId),
  );
}

export async function discardBlockedTaskTimerEventBatch(
  batchId: string,
  options: { confirmed?: boolean } = {},
) {
  const batch = await loadWorkflowSyncBatchMetadata(batchId);
  if (!batch) {
    return;
  }
  if (batch.kind !== "timer") {
    throw new Error(`Workflow sync batch ${batchId} is not a timer batch.`);
  }
  const resolution = classifyWorkflowSyncBatchResolution(batch);
  if (!resolution.canDiscardLocalWork) {
    throw new Error(
      `Blocked timer batch ${batchId} cannot be discarded automatically; resolution ${resolution.kind} requires support or refresh.`,
    );
  }
  if (resolution.requiresConfirmation && !options.confirmed) {
    throw new Error(
      `Blocked timer batch ${batchId} requires explicit confirmation before discarding local work.`,
    );
  }
  const removableIds = new Set([batch.batchId, ...batch.activityIds]);
  await withQueueOperation(async () => {
    const queue = await readQueue();
    await writeQueue(queue.filter((event) => !removableIds.has(event.id)));
  });
  await deleteWorkflowSyncBatchMetadata(batch.batchId);
  notifyTimerQueueMutated("removed", batch.batchId);
}
