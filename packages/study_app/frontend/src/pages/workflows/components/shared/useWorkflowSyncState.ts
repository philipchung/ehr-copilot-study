import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useUnsavedChangesGuard } from "../../../../hooks/useUnsavedChangesGuard";
import type { LocalSyncStatusHint } from "../../../../pageUtils";
import { ensureClientIdentity } from "../../../../stores/clientIdentity";
import {
  discardBlockedTaskTimerEventBatch,
  flushTaskTimerEventQueue,
  scanPendingTaskTimerEventQueue,
  subscribeTaskTimerEventQueue,
} from "../../../../stores/taskTimerEventQueue";
import {
  scanTerminalWorkflowCommandJournalForTask,
  subscribeTerminalWorkflowCommandJournal,
  type TerminalWorkflowCommandJournalScan,
} from "../../../../stores/terminalWorkflowCommandJournal";
import {
  createWorkflowPendingWorkScanFailure,
  drainDurableWorkflowSyncQueues,
  retryWorkflowSyncBatch,
  scanPendingWorkflowSyncWork,
  subscribeWorkflowSyncQueue,
  type WorkflowSyncFailureCause,
  type WorkflowPendingWorkScan,
  type WorkflowPendingWorkStatus,
  type WorkflowSyncScope,
} from "../../../../stores/workflowSyncQueue";
import {
  isRecoverableWorkflowSyncStatus,
  isWorkflowSyncStale,
  nextWorkflowSyncStaleAt,
  shouldNotifyLocalSyncRecovered,
  WORKFLOW_SYNC_ACTIVE_NOTICE_GRACE_MS,
  WORKFLOW_SYNC_STALE_MS,
} from "../../../../stores/workflowSyncEscalation";
import type {
  WorkflowDraftSyncLike,
  WorkflowSyncStateResult,
} from "./workflowCoordinatorShared";
import {
  workflowLocalSyncStatusNoticeMessage,
  type ConnectivityQualityState,
  type WorkflowLocalSyncStatusNotice,
} from "./WorkflowSyncNotices";
import { emitWorkflowSyncDiagnosticEvent } from "./workflowSyncDiagnostics";
import { workflowReliabilityFromSyncFailureCause } from "./workflowReliabilityPolicy";
import type { TaskEditLeaseIdentityPayload } from "../../../../api/requestTypes";

const PENDING_WORK_REFRESH_DEBOUNCE_MS = 250;
const SERVER_UNAVAILABLE_BACKGROUND_RETRY_MS = 60_000;
const AUTO_RETRY_EVENT_DEDUP_MS = 1_000;
const WORKFLOW_SYNC_STATUS_REFRESH_EVENT = "workflow-sync-status-refresh";

function pendingDurableSyncStaleAt(
  pendingWork: WorkflowPendingWorkScan | null,
) {
  if (!pendingWork?.batches.length) {
    return null;
  }
  const staleTimes = pendingWork.batches.flatMap((batch) => {
    if (
      batch.status !== "pending" &&
      batch.status !== "syncing" &&
      batch.status !== "cleanup_pending"
    ) {
      return [];
    }
    const startedAt =
      batch.status === "pending"
        ? batch.createdAt
        : (batch.lastAttemptAt ?? batch.updatedAt ?? batch.createdAt);
    return [nextWorkflowSyncStaleAt(startedAt)];
  });
  if (!staleTimes.length) {
    return null;
  }
  return Math.min(...staleTimes);
}

function latestDurableLocalSyncAttemptAt(
  pendingWork: WorkflowPendingWorkScan | null,
) {
  if (!pendingWork?.batches.length) {
    return null;
  }
  const attempts = pendingWork.batches.flatMap((batch) =>
    typeof batch.lastAttemptAt === "number" ? [batch.lastAttemptAt] : [],
  );
  if (!attempts.length) {
    return null;
  }
  return Math.max(...attempts);
}

function elapsedNowMs() {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

function localSyncStatusHintFromText(
  value: string | null | undefined,
): LocalSyncStatusHint | null {
  const normalized = value?.toLowerCase() ?? "";
  if (!normalized) {
    return null;
  }
  if (
    normalized.includes("failed to fetch") ||
    normalized.includes("network") ||
    normalized.includes("request failed with status 0") ||
    normalized.includes("http_0") ||
    normalized.includes("api server is running and reachable") ||
    normalized.includes("server is running and reachable") ||
    normalized.includes("server unavailable") ||
    normalized.includes("server unreachable")
  ) {
    return "server_unreachable";
  }
  if (
    normalized.includes("timeout") ||
    normalized.includes("timed out") ||
    normalized.includes("did not complete within") ||
    normalized.includes("taking longer")
  ) {
    return "sync_slow";
  }
  return null;
}

function localSyncStatusHintFromFailureCause(
  cause: WorkflowSyncFailureCause | null | undefined,
): LocalSyncStatusHint | null {
  const reliabilityState = workflowReliabilityFromSyncFailureCause(cause);
  if (
    reliabilityState === "server_unavailable" ||
    reliabilityState === "server_error" ||
    reliabilityState === "unknown_transport"
  ) {
    return "server_unreachable";
  }
  if (
    reliabilityState === "request_timeout" ||
    reliabilityState === "server_degraded" ||
    reliabilityState === "server_busy"
  ) {
    return "sync_slow";
  }
  return null;
}

function pendingWorkLocalSyncStatusHint(
  pendingWork: WorkflowPendingWorkScan | null,
): LocalSyncStatusHint | null {
  if (!pendingWork) {
    return null;
  }
  for (const batch of pendingWork.batches) {
    if (batch.status !== "failed" && batch.status !== "blocked") {
      continue;
    }
    if (batch.failureCause) {
      const hint = localSyncStatusHintFromFailureCause(batch.failureCause);
      if (hint) {
        return hint;
      }
      continue;
    }
    const hint =
      localSyncStatusHintFromText(batch.blockReason) ??
      localSyncStatusHintFromText(batch.lastError) ??
      localSyncStatusHintFromText(batch.resolutionMessage);
    if (hint) {
      return hint;
    }
  }
  if (
    pendingWork.scanErrors.some(
      (error) => localSyncStatusHintFromText(error) === "server_unreachable",
    )
  ) {
    return "server_unreachable";
  }
  return null;
}

function isAutoRetryableDurableSyncBatch(
  batch: WorkflowPendingWorkScan["batches"][number],
) {
  if (batch.status === "blocked") {
    return batch.resolutionKind === "retry_after_reauth";
  }
  if (batch.status !== "failed") {
    return false;
  }
  if (batch.resolutionKind && batch.resolutionKind !== "retry_after_reauth") {
    return false;
  }
  return (
    batch.failureCause !== "lease_changed" &&
    batch.failureCause !== "obsolete_local_copy" &&
    batch.failureCause !== "server_conflict" &&
    batch.failureCause !== "support_required"
  );
}

function pendingWorkHasAutoRetryableDurableSyncWork(
  pendingWork: WorkflowPendingWorkScan | null,
) {
  if (!pendingWork) {
    return false;
  }
  if (pendingWork.batches.length) {
    return pendingWork.batches.some(isAutoRetryableDurableSyncBatch);
  }
  return pendingWork.status === "failed";
}

function pendingWorkAutoRetryKey(pendingWork: WorkflowPendingWorkScan | null) {
  if (!pendingWork) {
    return "";
  }
  const retryableBatchKeys = pendingWork.batches
    .filter(isAutoRetryableDurableSyncBatch)
    .map((batch) =>
      [
        batch.batchId,
        batch.status,
        batch.updatedAt,
        batch.failureCause ?? "",
        batch.resolutionKind ?? "",
      ].join(":"),
    );
  if (retryableBatchKeys.length) {
    return retryableBatchKeys.sort().join("|");
  }
  if (pendingWork.status === "failed") {
    return [
      "summary",
      pendingWork.status,
      pendingWork.failedBatchCount,
      pendingWork.pendingBatchCount,
    ].join(":");
  }
  return "";
}

function isAutoDiscardableMissingTaskTimerBatch(
  batch: WorkflowPendingWorkScan["batches"][number],
) {
  return (
    batch.kind === "timer" &&
    batch.status === "blocked" &&
    batch.blockReason === "missing_task"
  );
}

function pendingWorkWithVisibleBatches(
  pendingWork: WorkflowPendingWorkScan,
  batches: WorkflowPendingWorkScan["batches"],
): WorkflowPendingWorkScan {
  const failedBatchCount = batches.filter(
    (batch) => batch.status === "failed",
  ).length;
  const blockedBatchCount = batches.filter(
    (batch) => batch.status === "blocked",
  ).length;
  const pendingBatchCount =
    batches.length +
    pendingWork.draftCacheEntryCount +
    pendingWork.pendingRawTimerEventCount;
  const status: WorkflowPendingWorkStatus = pendingWork.scanFailed
    ? "scan_failed"
    : blockedBatchCount > 0
      ? "blocked"
      : failedBatchCount > 0
        ? "failed"
        : pendingBatchCount > 0
          ? "pending"
          : "idle";

  return {
    ...pendingWork,
    batches,
    blockedBatchCount,
    failedBatchCount,
    oldestPendingCreatedAt:
      batches.length > 0
        ? Math.min(...batches.map((batch) => batch.createdAt))
        : null,
    pendingBatchCount,
    pendingDraftBatchCount:
      batches.filter((batch) => batch.kind === "draft").length +
      pendingWork.draftCacheEntryCount,
    pendingTimerBatchCount:
      batches.filter((batch) => batch.kind === "timer").length +
      pendingWork.pendingRawTimerEventCount,
    status,
  };
}

function visiblePendingWorkForAutoDiscard(options: {
  autoDiscardFailedTimerBatchIds: ReadonlySet<string>;
  enabled: boolean;
  pendingWork: WorkflowPendingWorkScan | null;
}) {
  const { autoDiscardFailedTimerBatchIds, enabled, pendingWork } = options;
  if (!enabled || !pendingWork?.batches.length) {
    return pendingWork;
  }
  const visibleBatches = pendingWork.batches.filter(
    (batch) =>
      !isAutoDiscardableMissingTaskTimerBatch(batch) ||
      autoDiscardFailedTimerBatchIds.has(batch.batchId),
  );
  if (visibleBatches.length === pendingWork.batches.length) {
    return pendingWork;
  }
  return pendingWorkWithVisibleBatches(pendingWork, visibleBatches);
}

type WorkflowSyncStateWithLocalStatusNotice = WorkflowSyncStateResult & {
  lastLocalSyncAttemptAt: number | null;
  localSyncStatusNotice: WorkflowLocalSyncStatusNotice | null;
  terminalCommandJournal: TerminalWorkflowCommandJournalScan | null;
};

type WorkflowSyncDisplayState = {
  isVerifiedClean: boolean;
  label: string;
  tone?: "danger";
};

function hasUnresolvedTerminalCommandJournal(
  terminalCommandJournal: TerminalWorkflowCommandJournalScan | null,
) {
  return Boolean(
    terminalCommandJournal &&
    terminalCommandJournal.status !== "idle" &&
    terminalCommandJournal.status !== "scan_failed",
  );
}

function deriveWorkflowSyncDisplayState(options: {
  activeDraftSyncNoticeReady: boolean;
  activeDraftSyncStale: boolean;
  canEdit: boolean;
  hasDraftConflict: boolean;
  hasPendingDraftSync: boolean;
  hasServerUnavailableLocalSyncState: boolean;
  isAdminView: boolean;
  isDraftSyncing: boolean;
  isOnline: boolean;
  localSyncStatusHint: LocalSyncStatusHint | null;
  pendingWork: WorkflowPendingWorkScan | null;
  pendingWorkScanComplete: boolean;
  terminalCommandJournal: TerminalWorkflowCommandJournalScan | null;
  terminalCommandJournalScanComplete: boolean;
}): WorkflowSyncDisplayState {
  const canUseLocalSyncDisplay = options.canEdit && !options.isAdminView;

  if (options.hasDraftConflict) {
    return {
      isVerifiedClean: false,
      label: "Conflict: local and server drafts differ",
      tone: "danger",
    };
  }
  if (!canUseLocalSyncDisplay) {
    if (options.hasServerUnavailableLocalSyncState) {
      return {
        isVerifiedClean: false,
        label: "Server unavailable",
        tone: "danger",
      };
    }
    if (!options.isOnline) {
      return {
        isVerifiedClean: false,
        label: "Offline; last synced copy loaded",
      };
    }
    return { isVerifiedClean: true, label: "Server Synced" };
  }
  if (
    options.hasServerUnavailableLocalSyncState ||
    options.terminalCommandJournal?.status === "unreachable"
  ) {
    return {
      isVerifiedClean: false,
      label: "Server unavailable; sync unconfirmed",
      tone: "danger",
    };
  }
  if (
    options.pendingWork?.status === "scan_failed" ||
    options.terminalCommandJournal?.status === "scan_failed"
  ) {
    return {
      isVerifiedClean: false,
      label: "Local sync check failed",
      tone: "danger",
    };
  }
  if (
    options.hasPendingDraftSync &&
    (options.pendingWork?.status === "failed" ||
      options.pendingWork?.status === "blocked") &&
    options.pendingWork.batches.length > 0 &&
    options.pendingWork.batches.every(
      (batch) =>
        batch.kind === "draft" && isAutoRetryableDurableSyncBatch(batch),
    )
  ) {
    return {
      isVerifiedClean: false,
      label: "Sync delayed; server unconfirmed",
    };
  }
  if (
    options.pendingWork?.status === "failed" ||
    options.pendingWork?.status === "blocked"
  ) {
    return {
      isVerifiedClean: false,
      label: "Local sync needs attention",
      tone: "danger",
    };
  }
  if (options.activeDraftSyncNoticeReady) {
    return {
      isVerifiedClean: false,
      label: "Sync delayed; server unconfirmed",
    };
  }
  if (!options.isOnline && options.hasPendingDraftSync) {
    return {
      isVerifiedClean: false,
      label: "Sync pending; waiting for connection",
    };
  }
  if (!options.isOnline) {
    return {
      isVerifiedClean: false,
      label: "Offline; last synced copy loaded",
    };
  }
  if (options.isDraftSyncing && !options.activeDraftSyncStale) {
    return { isVerifiedClean: false, label: "Syncing to server" };
  }
  if (
    options.hasPendingDraftSync ||
    options.activeDraftSyncStale ||
    !options.pendingWorkScanComplete ||
    !options.terminalCommandJournalScanComplete ||
    (options.pendingWork && options.pendingWork.status !== "idle") ||
    hasUnresolvedTerminalCommandJournal(options.terminalCommandJournal)
  ) {
    return { isVerifiedClean: false, label: "Sync pending" };
  }
  return { isVerifiedClean: true, label: "Server Synced" };
}

export function useWorkflowSyncState(options: {
  canEdit: boolean;
  isAdminView: boolean;
  isOnline: boolean;
  draftSync: WorkflowDraftSyncLike;
  leaseIdentity?: TaskEditLeaseIdentityPayload | null;
  syncScope?: WorkflowSyncScope;
  connectivityQuality?: ConnectivityQualityState | null;
  onLocalSyncRecovered?: () => void;
}): WorkflowSyncStateWithLocalStatusNotice {
  const syncScopeTaskId = options.syncScope?.taskId ?? null;
  const syncScopeTaskWorkArtifactId =
    options.syncScope?.taskWorkArtifactId ?? null;
  const stableSyncScope = useMemo<WorkflowSyncScope | undefined>(
    () =>
      syncScopeTaskId
        ? {
            taskId: syncScopeTaskId,
            taskWorkArtifactId: syncScopeTaskWorkArtifactId,
          }
        : undefined,
    [syncScopeTaskId, syncScopeTaskWorkArtifactId],
  );
  const connectivityQuality = options.connectivityQuality?.quality ?? null;
  const [pendingWork, setPendingWork] =
    useState<WorkflowPendingWorkScan | null>(null);
  const [pendingWorkScanComplete, setPendingWorkScanComplete] = useState(false);
  const [terminalCommandJournal, setTerminalCommandJournal] =
    useState<TerminalWorkflowCommandJournalScan | null>(null);
  const [
    terminalCommandJournalScanComplete,
    setTerminalCommandJournalScanComplete,
  ] = useState(!stableSyncScope);
  const [autoDiscardFailedTimerBatchIds, setAutoDiscardFailedTimerBatchIds] =
    useState<ReadonlySet<string>>(() => new Set());
  const [, setActiveDraftSyncAgeTick] = useState(0);
  const refreshSequenceRef = useRef(0);
  const terminalCommandJournalRefreshSequenceRef = useRef(0);
  const refreshDebounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );
  const localSyncProblemSeenRef = useRef(false);
  const offlineLocalEditsNoticeEmittedRef = useRef(false);
  const autoRetryInFlightRef = useRef(false);
  const lastAutoRetryRef = useRef<{ key: string; at: number } | null>(null);
  const previousOnlineRef = useRef(options.isOnline);
  const previousConnectivityQualityRef = useRef(connectivityQuality);
  const hasDraftConflict = Boolean(options.draftSync.conflict);
  const activeSyncStartedAtMs =
    typeof options.draftSync.activeSyncStartedAtMs === "number"
      ? options.draftSync.activeSyncStartedAtMs
      : null;
  const hasActiveDraftSyncWork =
    !hasDraftConflict &&
    options.isOnline &&
    options.draftSync.isSyncing &&
    activeSyncStartedAtMs !== null;
  const nowElapsedMs = elapsedNowMs();
  const syncElapsedMs =
    activeSyncStartedAtMs === null || nowElapsedMs < activeSyncStartedAtMs
      ? 0
      : nowElapsedMs - activeSyncStartedAtMs;
  const activeDraftSyncStale =
    hasActiveDraftSyncWork &&
    activeSyncStartedAtMs !== null &&
    isWorkflowSyncStale(activeSyncStartedAtMs, nowElapsedMs);
  const activeDraftSyncNoticeReady =
    activeDraftSyncStale &&
    activeSyncStartedAtMs !== null &&
    nowElapsedMs >=
      nextWorkflowSyncStaleAt(activeSyncStartedAtMs) +
        WORKFLOW_SYNC_ACTIVE_NOTICE_GRACE_MS;
  const visiblePendingWork = useMemo(
    () =>
      visiblePendingWorkForAutoDiscard({
        autoDiscardFailedTimerBatchIds,
        enabled: options.canEdit && !options.isAdminView,
        pendingWork,
      }),
    [
      autoDiscardFailedTimerBatchIds,
      options.canEdit,
      options.isAdminView,
      pendingWork,
    ],
  );
  const localSyncStatusHint = activeDraftSyncStale
    ? activeDraftSyncNoticeReady
      ? "sync_slow"
      : null
    : pendingWorkLocalSyncStatusHint(visiblePendingWork);
  const hasServerUnavailableLocalSyncState =
    connectivityQuality === "server_unreachable" ||
    localSyncStatusHint === "server_unreachable";
  const hasDurableSyncWork = Boolean(
    visiblePendingWork && visiblePendingWork.status !== "idle",
  );
  const hasDurableRecoverableLocalSyncProblem = isRecoverableWorkflowSyncStatus(
    visiblePendingWork?.status,
  );
  const hasRecoverableLocalSyncProblem =
    activeDraftSyncStale || hasDurableRecoverableLocalSyncProblem;
  const shouldShowLocalSyncStatusNotice =
    hasDurableRecoverableLocalSyncProblem || activeDraftSyncNoticeReady;
  const lastLocalSyncAttemptAt =
    activeDraftSyncStale && activeSyncStartedAtMs !== null
      ? Date.now() - Math.max(0, syncElapsedMs)
      : latestDurableLocalSyncAttemptAt(visiblePendingWork);
  const syncDisplay = deriveWorkflowSyncDisplayState({
    activeDraftSyncNoticeReady,
    activeDraftSyncStale,
    canEdit: options.canEdit,
    hasDraftConflict,
    hasPendingDraftSync: options.draftSync.hasPendingSync,
    hasServerUnavailableLocalSyncState,
    isAdminView: options.isAdminView,
    isDraftSyncing: options.draftSync.isSyncing,
    isOnline: options.isOnline,
    localSyncStatusHint,
    pendingWork: visiblePendingWork,
    pendingWorkScanComplete,
    terminalCommandJournal,
    terminalCommandJournalScanComplete,
  });
  const syncStatus = syncDisplay.label;
  const localSyncStatusNotice =
    options.canEdit && !options.isAdminView && shouldShowLocalSyncStatusNotice
      ? {
          lastAttemptAt: lastLocalSyncAttemptAt,
          message: workflowLocalSyncStatusNoticeMessage({
            connectivityQuality: options.connectivityQuality,
            syncStatus,
          }),
        }
      : null;
  const canRetrySync =
    options.isOnline &&
    !hasDraftConflict &&
    (options.draftSync.hasPendingSync || hasDurableSyncWork);
  const hasAutoRetryableSyncWork =
    options.draftSync.hasPendingSync ||
    activeDraftSyncStale ||
    pendingWorkHasAutoRetryableDurableSyncWork(visiblePendingWork);
  const canAutoRetrySync =
    Boolean(stableSyncScope) && canRetrySync && hasAutoRetryableSyncWork;
  const refreshPendingWork = useCallback(async () => {
    const sequence = refreshSequenceRef.current + 1;
    refreshSequenceRef.current = sequence;
    setPendingWorkScanComplete(false);
    const clientIdentity = ensureClientIdentity();
    const syncScope = stableSyncScope;
    const scopeOptions = syncScope ? { scope: syncScope } : {};
    try {
      const scan = await scanPendingWorkflowSyncWork({
        clientIdentity,
        ...scopeOptions,
        scanRawTimerEvents: () =>
          scanPendingTaskTimerEventQueue({ clientIdentity, ...scopeOptions }),
      });
      if (sequence === refreshSequenceRef.current) {
        setPendingWork(scan);
        setPendingWorkScanComplete(true);
      }
    } catch (error) {
      if (sequence === refreshSequenceRef.current) {
        setPendingWork(
          createWorkflowPendingWorkScanFailure({
            clientIdentity,
            error,
          }),
        );
        setPendingWorkScanComplete(true);
      }
    }
  }, [stableSyncScope]);
  const refreshTerminalCommandJournal = useCallback(async () => {
    const sequence = terminalCommandJournalRefreshSequenceRef.current + 1;
    terminalCommandJournalRefreshSequenceRef.current = sequence;
    if (!stableSyncScope) {
      setTerminalCommandJournal(null);
      setTerminalCommandJournalScanComplete(true);
      return;
    }
    setTerminalCommandJournalScanComplete(false);
    const clientIdentity = ensureClientIdentity();
    try {
      const scan = await scanTerminalWorkflowCommandJournalForTask({
        ...stableSyncScope,
        authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
      });
      if (sequence === terminalCommandJournalRefreshSequenceRef.current) {
        setTerminalCommandJournal(scan);
        setTerminalCommandJournalScanComplete(true);
      }
    } catch (error) {
      if (sequence === terminalCommandJournalRefreshSequenceRef.current) {
        setTerminalCommandJournal({
          activeRecords: [],
          notFoundCount: 0,
          pendingCount: 0,
          scanErrors: [
            error instanceof Error
              ? error.message
              : "Terminal command journal scan failed.",
          ],
          scanFailed: true,
          status: "scan_failed",
          unreachableCount: 0,
        });
        setTerminalCommandJournalScanComplete(true);
      }
    }
  }, [stableSyncScope]);
  const scheduleRefreshPendingWork = useCallback(() => {
    if (refreshDebounceTimerRef.current !== null) {
      return;
    }
    refreshDebounceTimerRef.current = window.setTimeout(() => {
      refreshDebounceTimerRef.current = null;
      void refreshPendingWork();
    }, PENDING_WORK_REFRESH_DEBOUNCE_MS);
  }, [refreshPendingWork]);
  const retrySync = useCallback(async () => {
    const clientIdentity = ensureClientIdentity();
    const syncScope = stableSyncScope;
    if (!syncScope) {
      throw new Error(
        "Cannot retry workflow sync without a workflow sync scope.",
      );
    }
    const scopeOptions = { scope: syncScope };
    await drainDurableWorkflowSyncQueues({
      activeLeaseIdentity: options.leaseIdentity ?? null,
      clientIdentity,
      flushDraft: options.draftSync.flushDraft,
      flushTimerQueue: flushTaskTimerEventQueue,
      mode: "foreground",
      reason: "manual",
      scope: syncScope,
      scanRawTimerEvents: () =>
        scanPendingTaskTimerEventQueue({ clientIdentity, ...scopeOptions }),
    });
    await refreshPendingWork();
  }, [
    options.draftSync.flushDraft,
    options.leaseIdentity,
    stableSyncScope,
    refreshPendingWork,
  ]);
  const retryBlockedLocalWork = useCallback(
    async (retryOptions?: { automatic?: boolean }) => {
      const batches = visiblePendingWork?.batches ?? [];
      await Promise.all(
        batches
          .filter((batch) =>
            retryOptions?.automatic
              ? isAutoRetryableDurableSyncBatch(batch)
              : batch.status === "failed" ||
                (batch.status === "blocked" &&
                  batch.resolutionKind === "retry_after_reauth"),
          )
          .map((batch) => retryWorkflowSyncBatch(batch.batchId)),
      );
      await retrySync();
    },
    [visiblePendingWork?.batches, retrySync],
  );
  const manualRetrySync = useCallback(
    () => retryBlockedLocalWork(),
    [retryBlockedLocalWork],
  );
  const automaticRetrySync = useCallback(
    () => retryBlockedLocalWork({ automatic: true }),
    [retryBlockedLocalWork],
  );
  const exposedRetrySync = canRetrySync ? manualRetrySync : undefined;
  const exposedAutoRetrySync = canAutoRetrySync
    ? automaticRetrySync
    : undefined;

  const autoRetryKeyParts = [
    options.draftSync.hasPendingSync || activeDraftSyncStale
      ? [
          "draft",
          options.draftSync.hasPendingSync,
          activeDraftSyncStale,
          activeSyncStartedAtMs ?? "",
        ].join(":")
      : null,
    pendingWorkAutoRetryKey(visiblePendingWork),
  ].filter((part): part is string => Boolean(part));
  const autoRetryKey =
    options.isOnline && exposedAutoRetrySync && autoRetryKeyParts.length
      ? autoRetryKeyParts.join("|")
      : null;
  const runAutoRetry = useCallback(() => {
    if (
      !autoRetryKey ||
      !exposedAutoRetrySync ||
      autoRetryInFlightRef.current
    ) {
      return;
    }
    const now = Date.now();
    if (
      lastAutoRetryRef.current?.key === autoRetryKey &&
      now - lastAutoRetryRef.current.at < AUTO_RETRY_EVENT_DEDUP_MS
    ) {
      return;
    }
    lastAutoRetryRef.current = { key: autoRetryKey, at: now };
    autoRetryInFlightRef.current = true;
    void Promise.resolve(exposedAutoRetrySync())
      .catch(() => undefined)
      .finally(() => {
        autoRetryInFlightRef.current = false;
      });
  }, [autoRetryKey, exposedAutoRetrySync]);
  const autoDiscardMissingTaskTimerBatchKey =
    options.canEdit && !options.isAdminView && pendingWork?.batches.length
      ? pendingWork.batches
          .filter(
            (batch) =>
              isAutoDiscardableMissingTaskTimerBatch(batch) &&
              !autoDiscardFailedTimerBatchIds.has(batch.batchId),
          )
          .map((batch) => batch.batchId)
          .sort()
          .join("|")
      : "";

  const unsavedChangesGuard = useUnsavedChangesGuard({
    enabled: options.canEdit && !options.isAdminView,
    hasPendingSync: options.draftSync.hasPendingSync,
    hasConflict: hasDraftConflict,
  });

  useEffect(() => {
    if (!autoDiscardMissingTaskTimerBatchKey) {
      return;
    }
    const batchIds = autoDiscardMissingTaskTimerBatchKey
      .split("|")
      .filter(Boolean);
    if (!batchIds.length) {
      return;
    }
    void (async () => {
      const failedBatchIds: string[] = [];
      try {
        await Promise.all(
          batchIds.map(async (batchId) => {
            try {
              await discardBlockedTaskTimerEventBatch(batchId);
            } catch {
              failedBatchIds.push(batchId);
            }
          }),
        );
        if (failedBatchIds.length) {
          setAutoDiscardFailedTimerBatchIds((current) => {
            const next = new Set(current);
            failedBatchIds.forEach((batchId) => next.add(batchId));
            return next;
          });
        }
      } finally {
        await refreshPendingWork();
      }
    })();
  }, [autoDiscardMissingTaskTimerBatchKey, refreshPendingWork]);

  useEffect(() => {
    if (!hasActiveDraftSyncWork) {
      return undefined;
    }
    const nextRefreshMs = activeDraftSyncStale
      ? WORKFLOW_SYNC_STALE_MS + WORKFLOW_SYNC_ACTIVE_NOTICE_GRACE_MS
      : WORKFLOW_SYNC_STALE_MS;
    const remainingMs = Math.max(0, nextRefreshMs - syncElapsedMs);
    const timeoutId = window.setTimeout(() => {
      setActiveDraftSyncAgeTick((current) => current + 1);
    }, remainingMs + 25);
    const intervalId = window.setInterval(() => {
      setActiveDraftSyncAgeTick((current) => current + 1);
    }, 1_000);
    return () => {
      window.clearTimeout(timeoutId);
      window.clearInterval(intervalId);
    };
  }, [activeDraftSyncStale, hasActiveDraftSyncWork, syncElapsedMs]);

  useEffect(() => {
    const wasOnline = previousOnlineRef.current;
    previousOnlineRef.current = options.isOnline;
    if (options.isOnline && !wasOnline) {
      runAutoRetry();
    }
  }, [options.isOnline, runAutoRetry]);

  useEffect(() => {
    const previousQuality = previousConnectivityQualityRef.current;
    previousConnectivityQualityRef.current = connectivityQuality;
    if (
      options.isOnline &&
      previousQuality === "server_unreachable" &&
      connectivityQuality !== "server_unreachable"
    ) {
      runAutoRetry();
    }
  }, [connectivityQuality, options.isOnline, runAutoRetry]);

  useEffect(() => {
    if (!options.isOnline) {
      return undefined;
    }
    const retryOnUserReturn = (event: Event) => {
      if (
        event.type === "visibilitychange" &&
        document.visibilityState === "hidden"
      ) {
        return;
      }
      runAutoRetry();
    };
    window.addEventListener("focus", retryOnUserReturn);
    window.addEventListener("online", retryOnUserReturn);
    window.addEventListener("pageshow", retryOnUserReturn);
    document.addEventListener("visibilitychange", retryOnUserReturn);
    return () => {
      window.removeEventListener("focus", retryOnUserReturn);
      window.removeEventListener("online", retryOnUserReturn);
      window.removeEventListener("pageshow", retryOnUserReturn);
      document.removeEventListener("visibilitychange", retryOnUserReturn);
    };
  }, [options.isOnline, runAutoRetry]);

  useEffect(() => {
    if (
      !options.isOnline ||
      !hasServerUnavailableLocalSyncState ||
      !autoRetryKey ||
      !exposedAutoRetrySync
    ) {
      return undefined;
    }
    const intervalId = window.setInterval(() => {
      runAutoRetry();
    }, SERVER_UNAVAILABLE_BACKGROUND_RETRY_MS);
    return () => window.clearInterval(intervalId);
  }, [
    autoRetryKey,
    exposedAutoRetrySync,
    hasServerUnavailableLocalSyncState,
    options.isOnline,
    runAutoRetry,
  ]);

  useEffect(() => {
    const hasOfflineLocalWork =
      options.canEdit &&
      !options.isAdminView &&
      !options.isOnline &&
      (options.draftSync.hasPendingSync || hasDurableSyncWork);
    if (!hasOfflineLocalWork) {
      offlineLocalEditsNoticeEmittedRef.current = false;
      return;
    }
    if (offlineLocalEditsNoticeEmittedRef.current) {
      return;
    }
    offlineLocalEditsNoticeEmittedRef.current = true;
    emitWorkflowSyncDiagnosticEvent({
      event: "offline_local_edits_notice_visible",
    });
  }, [
    hasDurableSyncWork,
    options.canEdit,
    options.draftSync.hasPendingSync,
    options.isAdminView,
    options.isOnline,
  ]);

  useEffect(() => {
    if (!hasActiveDraftSyncWork) {
      return undefined;
    }
    const forceAgeRefresh = () => {
      setActiveDraftSyncAgeTick((current) => current + 1);
    };
    window.addEventListener("focus", forceAgeRefresh);
    window.addEventListener("pageshow", forceAgeRefresh);
    document.addEventListener("visibilitychange", forceAgeRefresh);
    return () => {
      window.removeEventListener("focus", forceAgeRefresh);
      window.removeEventListener("pageshow", forceAgeRefresh);
      document.removeEventListener("visibilitychange", forceAgeRefresh);
    };
  }, [hasActiveDraftSyncWork]);

  useEffect(() => {
    const staleAt = pendingDurableSyncStaleAt(visiblePendingWork);
    if (!staleAt || !options.canEdit || options.isAdminView) {
      return undefined;
    }
    const delayMs = Math.max(0, staleAt - Date.now());
    const timeoutId = window.setTimeout(() => {
      void refreshPendingWork();
    }, delayMs + 25);
    return () => window.clearTimeout(timeoutId);
  }, [
    options.canEdit,
    options.isAdminView,
    visiblePendingWork,
    refreshPendingWork,
  ]);

  useEffect(() => {
    if (!options.canEdit || options.isAdminView) {
      setPendingWork(null);
      setTerminalCommandJournal(null);
      setTerminalCommandJournalScanComplete(true);
      setPendingWorkScanComplete(true);
      return undefined;
    }
    let cancelled = false;
    const refreshIfActive = () => {
      if (!cancelled) {
        scheduleRefreshPendingWork();
        void refreshTerminalCommandJournal();
      }
    };
    void refreshPendingWork();
    void refreshTerminalCommandJournal();
    const unsubscribeWorkflowSyncQueue =
      subscribeWorkflowSyncQueue(refreshIfActive);
    const unsubscribeTaskTimerEventQueue =
      subscribeTaskTimerEventQueue(refreshIfActive);
    const unsubscribeTerminalCommandJournal =
      subscribeTerminalWorkflowCommandJournal(refreshIfActive);
    window.addEventListener("focus", refreshIfActive);
    window.addEventListener("online", refreshIfActive);
    window.addEventListener(
      WORKFLOW_SYNC_STATUS_REFRESH_EVENT,
      refreshIfActive,
    );
    document.addEventListener("visibilitychange", refreshIfActive);
    return () => {
      cancelled = true;
      refreshSequenceRef.current += 1;
      terminalCommandJournalRefreshSequenceRef.current += 1;
      if (refreshDebounceTimerRef.current !== null) {
        window.clearTimeout(refreshDebounceTimerRef.current);
        refreshDebounceTimerRef.current = null;
      }
      window.removeEventListener("focus", refreshIfActive);
      window.removeEventListener("online", refreshIfActive);
      window.removeEventListener(
        WORKFLOW_SYNC_STATUS_REFRESH_EVENT,
        refreshIfActive,
      );
      document.removeEventListener("visibilitychange", refreshIfActive);
      unsubscribeWorkflowSyncQueue();
      unsubscribeTaskTimerEventQueue();
      unsubscribeTerminalCommandJournal();
    };
  }, [
    options.canEdit,
    options.draftSync.conflict,
    options.draftSync.hasPendingSync,
    options.draftSync.isSyncing,
    options.draftSync.activeSyncStartedAtMs,
    options.isAdminView,
    options.isOnline,
    refreshPendingWork,
    refreshTerminalCommandJournal,
    scheduleRefreshPendingWork,
  ]);

  useEffect(() => {
    if (!options.canEdit || options.isAdminView) {
      localSyncProblemSeenRef.current = false;
      return;
    }
    if (shouldShowLocalSyncStatusNotice) {
      localSyncProblemSeenRef.current = true;
      return;
    }
    if (
      shouldNotifyLocalSyncRecovered({
        canNotify: true,
        hasRecoverableProblem: hasRecoverableLocalSyncProblem,
        recoverableProblemSeen: localSyncProblemSeenRef.current,
        serverSynced: syncDisplay.isVerifiedClean,
      })
    ) {
      localSyncProblemSeenRef.current = false;
      options.onLocalSyncRecovered?.();
    }
  }, [
    hasRecoverableLocalSyncProblem,
    options.canEdit,
    options.isAdminView,
    options.onLocalSyncRecovered,
    shouldShowLocalSyncStatusNotice,
    syncDisplay.isVerifiedClean,
  ]);

  return {
    activeDraftSyncStale,
    hasDraftConflict,
    lastLocalSyncAttemptAt,
    localSyncStatusNotice,
    pendingWork: visiblePendingWork,
    pendingWorkScanComplete,
    retrySync: exposedRetrySync,
    syncStatus,
    terminalCommandJournal,
    syncBadge: {
      label: syncStatus,
      title: exposedRetrySync
        ? "Click to retry local workflow sync now."
        : undefined,
      testId: "sync-status-badge",
      tone: syncDisplay.tone,
      onClick: exposedRetrySync,
    },
    unsavedChangesGuard,
  };
}
