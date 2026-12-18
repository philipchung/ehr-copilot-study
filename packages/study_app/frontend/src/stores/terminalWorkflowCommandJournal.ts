import { createStore, del, entries, get, set } from "idb-keyval";

import type { WorkflowCommandPayload, WorkflowCommandType } from "../api/requestTypes";
import type { ClientIdentity } from "./clientIdentity";

export const TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION = 1;

const TERMINAL_COMMAND_JOURNAL_STORE = createStore(
  "study-app-terminal-workflow-command-journal",
  "commands",
);
const TERMINAL_COMMAND_JOURNAL_KEY_PREFIX = "terminal-workflow-command:";

export type TerminalWorkflowCommandJournalStatus =
  | "pending"
  | "not_found"
  | "completed"
  | "failed"
  | "abandoned";

export type TerminalWorkflowCommandJournalProjectionStatus =
  | "received"
  | "running"
  | "completed"
  | "failed"
  | "rejected"
  | "abandoned"
  | "not_found"
  | "unreachable";

export type TerminalWorkflowCommandJournalProjection = {
  checkedAt: string;
  status: TerminalWorkflowCommandJournalProjectionStatus;
};

export type TerminalWorkflowCommandJournalCleanup = {
  completedAt?: string | null;
  includedTimerEventsClearedAt?: string | null;
  localDraftClearedAt?: string | null;
  pendingReason?: "included_timer_events" | "local_draft" | "mixed" | null;
  updatedAt?: string | null;
};

export type TerminalWorkflowCommandJournalRecord = ClientIdentity & {
  schemaVersion: typeof TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION;
  absenceConfirmedAt?: string | null;
  checkedAt?: string | null;
  cleanup: TerminalWorkflowCommandJournalCleanup;
  commandId: string;
  commandPayload?: WorkflowCommandPayload | null;
  commandType: WorkflowCommandType;
  contentFingerprint?: string | null;
  decision?: string | null;
  includedTimerEventIds: string[];
  includedTimerDiagnosticIds?: string[];
  lastProjection?: TerminalWorkflowCommandJournalProjection | null;
  materialFingerprint: string | null;
  reason?: string | null;
  sentAt: string;
  status: TerminalWorkflowCommandJournalStatus;
  taskId: string;
  taskWorkArtifactId: string | null;
  updatedAt: string;
};

export type TerminalWorkflowCommandJournalScope = {
  authenticatedUserId?: string | null;
  commandType?: WorkflowCommandType;
  taskId: string;
  taskWorkArtifactId?: string | null;
};

export type TerminalWorkflowCommandJournalScanStatus =
  | "idle"
  | "pending"
  | "unreachable"
  | "not_found"
  | "scan_failed";

export type TerminalWorkflowCommandJournalScan = {
  activeRecords: TerminalWorkflowCommandJournalRecord[];
  notFoundCount: number;
  pendingCount: number;
  scanErrors: string[];
  scanFailed: boolean;
  status: TerminalWorkflowCommandJournalScanStatus;
  unreachableCount: number;
};

const terminalCommandJournalMutationListeners = new Set<() => void>();

function terminalCommandJournalStorageKey(commandId: string) {
  return `${TERMINAL_COMMAND_JOURNAL_KEY_PREFIX}${commandId}`;
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function isNullableString(value: unknown): value is string | null | undefined {
  return typeof value === "string" || value === null || value === undefined;
}

function isProjectionStatus(
  value: unknown,
): value is TerminalWorkflowCommandJournalProjectionStatus {
  return (
    value === "received" ||
    value === "running" ||
    value === "completed" ||
    value === "failed" ||
    value === "rejected" ||
    value === "abandoned" ||
    value === "not_found" ||
    value === "unreachable"
  );
}

function isJournalStatus(
  value: unknown,
): value is TerminalWorkflowCommandJournalStatus {
  return (
    value === "pending" ||
    value === "not_found" ||
    value === "completed" ||
    value === "failed" ||
    value === "abandoned"
  );
}

function isTerminalWorkflowCommandJournalCleanup(
  value: unknown,
): value is TerminalWorkflowCommandJournalCleanup {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    isNullableString(candidate.completedAt) &&
    isNullableString(candidate.includedTimerEventsClearedAt) &&
    isNullableString(candidate.localDraftClearedAt) &&
    isNullableString(candidate.updatedAt) &&
    (candidate.pendingReason === undefined ||
      candidate.pendingReason === null ||
      candidate.pendingReason === "included_timer_events" ||
      candidate.pendingReason === "local_draft" ||
      candidate.pendingReason === "mixed")
  );
}

function isTerminalWorkflowCommandJournalProjection(
  value: unknown,
): value is TerminalWorkflowCommandJournalProjection {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return isNonEmptyString(candidate.checkedAt) && isProjectionStatus(candidate.status);
}

function isTerminalWorkflowCommandJournalRecord(
  value: unknown,
): value is TerminalWorkflowCommandJournalRecord {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    candidate.schemaVersion === TERMINAL_WORKFLOW_COMMAND_JOURNAL_SCHEMA_VERSION &&
    isJournalStatus(candidate.status) &&
    isNonEmptyString(candidate.commandId) &&
    (candidate.commandPayload === undefined ||
      candidate.commandPayload === null ||
      typeof candidate.commandPayload === "object") &&
    isNonEmptyString(candidate.commandType) &&
    isNonEmptyString(candidate.taskId) &&
    (typeof candidate.taskWorkArtifactId === "string" ||
      candidate.taskWorkArtifactId === null) &&
    (typeof candidate.materialFingerprint === "string" ||
      candidate.materialFingerprint === null) &&
    (typeof candidate.contentFingerprint === "string" ||
      candidate.contentFingerprint === null ||
      candidate.contentFingerprint === undefined) &&
    (typeof candidate.decision === "string" ||
      candidate.decision === null ||
      candidate.decision === undefined) &&
    (typeof candidate.reason === "string" ||
      candidate.reason === null ||
      candidate.reason === undefined) &&
    isNonEmptyString(candidate.clientDeviceId) &&
    isNonEmptyString(candidate.clientSessionId) &&
    (typeof candidate.authenticatedUserId === "string" ||
      candidate.authenticatedUserId === null ||
      candidate.authenticatedUserId === undefined) &&
    isNonEmptyString(candidate.sentAt) &&
    isNonEmptyString(candidate.updatedAt) &&
    isNullableString(candidate.checkedAt) &&
    isNullableString(candidate.absenceConfirmedAt) &&
    Array.isArray(candidate.includedTimerEventIds) &&
    candidate.includedTimerEventIds.every((eventId) => typeof eventId === "string") &&
    (candidate.includedTimerDiagnosticIds === undefined ||
      (Array.isArray(candidate.includedTimerDiagnosticIds) &&
        candidate.includedTimerDiagnosticIds.every(
          (diagnosticId) => typeof diagnosticId === "string",
        ))) &&
    isTerminalWorkflowCommandJournalCleanup(candidate.cleanup) &&
    (candidate.lastProjection === undefined ||
      candidate.lastProjection === null ||
      isTerminalWorkflowCommandJournalProjection(candidate.lastProjection))
  );
}

function notifyTerminalCommandJournalMutated() {
  terminalCommandJournalMutationListeners.forEach((listener) => listener());
}

function sortTerminalCommandJournalRecords(
  records: TerminalWorkflowCommandJournalRecord[],
) {
  return [...records].sort((left, right) => left.sentAt.localeCompare(right.sentAt));
}

export function terminalWorkflowCommandJournalRecordIsActive(
  record: TerminalWorkflowCommandJournalRecord,
) {
  if (record.status === "pending" || record.status === "not_found") {
    return true;
  }
  return record.status === "completed" && !record.cleanup.completedAt;
}

export async function saveTerminalWorkflowCommandJournalRecord(
  record: TerminalWorkflowCommandJournalRecord,
) {
  await set(
    terminalCommandJournalStorageKey(record.commandId),
    record,
    TERMINAL_COMMAND_JOURNAL_STORE,
  );
  notifyTerminalCommandJournalMutated();
}

export async function loadTerminalWorkflowCommandJournalRecord(commandId: string) {
  const stored = await get<unknown>(
    terminalCommandJournalStorageKey(commandId),
    TERMINAL_COMMAND_JOURNAL_STORE,
  );
  if (!stored) {
    return null;
  }
  if (isTerminalWorkflowCommandJournalRecord(stored)) {
    return stored;
  }
  await del(terminalCommandJournalStorageKey(commandId), TERMINAL_COMMAND_JOURNAL_STORE);
  notifyTerminalCommandJournalMutated();
  return null;
}

export async function deleteTerminalWorkflowCommandJournalRecord(commandId: string) {
  await del(terminalCommandJournalStorageKey(commandId), TERMINAL_COMMAND_JOURNAL_STORE);
  notifyTerminalCommandJournalMutated();
}

export async function updateTerminalWorkflowCommandJournalRecord(
  commandId: string,
  updater: (
    record: TerminalWorkflowCommandJournalRecord,
  ) => TerminalWorkflowCommandJournalRecord | null,
) {
  const existing = await loadTerminalWorkflowCommandJournalRecord(commandId);
  if (!existing) {
    return null;
  }
  const next = updater(existing);
  if (!next) {
    await deleteTerminalWorkflowCommandJournalRecord(commandId);
    return null;
  }
  await saveTerminalWorkflowCommandJournalRecord(next);
  return next;
}

export async function listTerminalWorkflowCommandJournalRecords() {
  const storedEntries = await entries<IDBValidKey, unknown>(
    TERMINAL_COMMAND_JOURNAL_STORE,
  );
  const records: TerminalWorkflowCommandJournalRecord[] = [];
  await Promise.all(
    storedEntries.map(async ([key, value]) => {
      if (
        typeof key !== "string" ||
        !key.startsWith(TERMINAL_COMMAND_JOURNAL_KEY_PREFIX)
      ) {
        return;
      }
      if (isTerminalWorkflowCommandJournalRecord(value)) {
        records.push(value);
        return;
      }
      await del(key, TERMINAL_COMMAND_JOURNAL_STORE);
    }),
  );
  return sortTerminalCommandJournalRecords(records);
}

export async function listTerminalWorkflowCommandJournalRecordsForTask(
  scope: TerminalWorkflowCommandJournalScope,
) {
  return (await listTerminalWorkflowCommandJournalRecords()).filter(
    (record) =>
      record.taskId === scope.taskId &&
      (scope.authenticatedUserId === undefined ||
        (record.authenticatedUserId ?? null) === scope.authenticatedUserId) &&
      (scope.taskWorkArtifactId === undefined ||
        record.taskWorkArtifactId === scope.taskWorkArtifactId) &&
      (scope.commandType === undefined || record.commandType === scope.commandType),
  );
}

export async function findReusableTerminalWorkflowCommandJournalRecord(options: {
  authenticatedUserId?: string | null;
  commandType: WorkflowCommandType;
  materialFingerprint: string | null;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const records = await listTerminalWorkflowCommandJournalRecordsForTask({
    authenticatedUserId: options.authenticatedUserId,
    commandType: options.commandType,
    taskId: options.taskId,
    taskWorkArtifactId: options.taskWorkArtifactId,
  });
  return (
    sortTerminalCommandJournalRecords(records)
      .reverse()
      .find(
        (record) =>
          terminalWorkflowCommandJournalRecordIsActive(record) &&
          record.materialFingerprint === options.materialFingerprint,
      ) ?? null
  );
}

export async function findActiveTerminalWorkflowCommandJournalRecord(options: {
  authenticatedUserId?: string | null;
  commandId?: string;
  commandType: WorkflowCommandType;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  if (options.commandId) {
    const record = await loadTerminalWorkflowCommandJournalRecord(options.commandId);
    if (
      record?.taskId === options.taskId &&
      record.commandType === options.commandType &&
      record.taskWorkArtifactId === options.taskWorkArtifactId &&
      (options.authenticatedUserId === undefined ||
        (record.authenticatedUserId ?? null) === options.authenticatedUserId) &&
      terminalWorkflowCommandJournalRecordIsActive(record)
    ) {
      return record;
    }
    return null;
  }
  const records = await listTerminalWorkflowCommandJournalRecordsForTask(options);
  return (
    sortTerminalCommandJournalRecords(records).find(
      (record) => terminalWorkflowCommandJournalRecordIsActive(record),
    ) ?? null
  );
}

export async function scanTerminalWorkflowCommandJournalForTask(
  scope: Omit<TerminalWorkflowCommandJournalScope, "commandType">,
): Promise<TerminalWorkflowCommandJournalScan> {
  try {
    const activeRecords = (
      await listTerminalWorkflowCommandJournalRecordsForTask(scope)
    ).filter(terminalWorkflowCommandJournalRecordIsActive);
    const unreachableCount = activeRecords.filter(
      (record) => record.lastProjection?.status === "unreachable",
    ).length;
    const notFoundCount = activeRecords.filter(
      (record) => record.status === "not_found",
    ).length;
    const pendingCount = activeRecords.filter(
      (record) =>
        record.status === "pending" &&
        record.lastProjection?.status !== "unreachable",
    ).length;
    const status: TerminalWorkflowCommandJournalScanStatus =
      activeRecords.length === 0
        ? "idle"
        : unreachableCount > 0
          ? "unreachable"
          : notFoundCount > 0
            ? "not_found"
            : "pending";
    return {
      activeRecords,
      notFoundCount,
      pendingCount,
      scanErrors: [],
      scanFailed: false,
      status,
      unreachableCount,
    };
  } catch (error) {
    return {
      activeRecords: [],
      notFoundCount: 0,
      pendingCount: 0,
      scanErrors: [error instanceof Error ? error.message : String(error)],
      scanFailed: true,
      status: "scan_failed",
      unreachableCount: 0,
    };
  }
}

export function subscribeTerminalWorkflowCommandJournal(listener: () => void) {
  terminalCommandJournalMutationListeners.add(listener);
  return () => {
    terminalCommandJournalMutationListeners.delete(listener);
  };
}
