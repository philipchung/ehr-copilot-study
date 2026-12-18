import {
  startTransition,
  useCallback,
  useEffect,
  useReducer,
  useRef,
  useState,
} from "react";

import { ApiError, ReliabilityCause, ReliabilityClass } from "../api/client";
import type { TaskEditLeaseIdentityPayload } from "../api/requestTypes";
import { getTaskContext, saveTaskDraft } from "../api/workflows";
import {
  createDraftSessionState,
  getNextSyncToken,
  reduceDraftSession,
  selectHasQueuedLocalChanges,
  selectHasPendingSync,
  selectIsSyncing,
  sameDraftContent,
  type DraftSessionState,
} from "./draftSessionMachine";
import {
  DRAFT_SESSION_CACHE_KEY_PREFIX,
  clearDraftCache,
  loadDraftCache,
  saveDraftCache,
} from "../stores/draftCache";
import { ensureClientIdentity } from "../stores/clientIdentity";
import {
  buildDraftSyncBatchId,
  createDraftSyncBatchMetadata,
  deleteWorkflowSyncBatchMetadata,
  markWorkflowSyncBatchStatus,
  saveWorkflowSyncBatchMetadata,
  type DraftSyncBatchMetadata,
} from "../stores/workflowSyncQueue";
import {
  isWorkflowSyncStale,
  WORKFLOW_SYNC_STALE_MS,
  WORKFLOW_SYNC_STALE_SECONDS,
} from "../stores/workflowSyncEscalation";
import {
  buildDraftServerSnapshot,
  buildDraftSessionIdentity,
  draftSessionStorageKey,
  sameDraftSessionIdentity,
  type DraftServerSnapshot,
  type DraftSessionCacheEnvelope,
  type DraftSessionIdentity,
} from "../pages/workflows/components/shared/draftSession";
import type { WorkflowDraftFlushResult } from "../pages/workflows/components/shared/workflowCoordinatorShared";
import type { DraftState } from "../pages/workflows/components/workflowTypes";

const SYNC_DEBOUNCE_MS = 500;
const DRAFT_CACHE_SCHEMA_VERSION = 4;

type UseDraftSyncArgs = {
  localDraftsEnabled?: boolean;
  syncEnabled?: boolean;
  serverDraft: DraftState | null;
  serverIdentity: DraftSessionIdentity | null;
  serverSnapshot: DraftServerSnapshot | null;
  taskId: string | undefined;
  leaseIdentity?: TaskEditLeaseIdentityPayload | null;
};

type PersistOperation =
  | {
      kind: "save";
      key: string;
      staleKeys?: string[];
      envelope: DraftSessionCacheEnvelope;
      batchMetadata?: DraftSyncBatchMetadata;
      syncedBatchIds?: string[];
    }
  | {
      kind: "clear";
      key: string | null;
      staleKeys?: string[];
      syncedBatchIds?: string[];
    };

function getPersistableDraftSession(
  currentState: DraftSessionState,
): { identity: DraftSessionIdentity; visibleDraft: DraftState } | null {
  if (!currentState.identity || !currentState.visibleDraft) {
    return null;
  }
  return {
    identity: currentState.identity,
    visibleDraft: currentState.visibleDraft,
  };
}

function draftSyncBatchIdFromStorageKey(key: string) {
  if (!key.startsWith(DRAFT_SESSION_CACHE_KEY_PREFIX)) {
    return null;
  }
  return `draft:${key.slice(DRAFT_SESSION_CACHE_KEY_PREFIX.length)}`;
}

function compactBatchIds(batchIds: Array<string | null | undefined>) {
  return Array.from(new Set(batchIds.filter((batchId): batchId is string => Boolean(batchId))));
}

function compactPersistenceKeys(keys: Array<string | null | undefined>) {
  return Array.from(new Set(keys.filter((key): key is string => Boolean(key))));
}

function coalescePersistOperation(
  currentOperation: PersistOperation | null,
  nextOperation: PersistOperation,
): PersistOperation {
  if (!currentOperation) {
    return nextOperation;
  }
  const currentClearKey =
    currentOperation.kind === "clear" &&
    (nextOperation.kind === "clear" || currentOperation.key !== nextOperation.key)
      ? currentOperation.key
      : null;
  const staleKeys = compactPersistenceKeys([
    currentClearKey,
    ...(currentOperation.staleKeys ?? []),
    ...(nextOperation.staleKeys ?? []),
  ]);
  const syncedBatchIds = compactBatchIds([
    ...(currentOperation.syncedBatchIds ?? []),
    ...(nextOperation.syncedBatchIds ?? []),
  ]);
  return {
    ...nextOperation,
    staleKeys: staleKeys.length > 0 ? staleKeys : undefined,
    syncedBatchIds: syncedBatchIds.length > 0 ? syncedBatchIds : undefined,
  };
}

async function cleanupAcceptedDraftPersistence(options: {
  batchId: string | null;
  cacheKey: string | null;
}) {
  if (options.batchId) {
    await markWorkflowSyncBatchStatus(options.batchId, "cleanup_pending").catch((error) => {
      console.error("Draft sync cleanup marker update failed.", error);
    });
  }
  if (!options.cacheKey) {
    if (options.batchId) {
      await deleteWorkflowSyncBatchMetadata(options.batchId);
    }
    return;
  }
  await clearDraftCache(options.cacheKey);
  if (options.batchId) {
    await deleteWorkflowSyncBatchMetadata(options.batchId);
  }
}

function taskContextToDraftState(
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

function taskDraftSummaryToDraftState(
  draft: NonNullable<Awaited<ReturnType<typeof saveTaskDraft>>["draft"]>,
): DraftState {
  return {
    draftVersion: draft.draft_version,
    baseFinalVersion: draft.base_final_version,
    planText: draft.plan_text,
    formJson: draft.form_json,
    questionnaireJson: draft.questionnaire_json,
  };
}

function draftSyncTimeoutError() {
  return new ApiError(
    0,
    `Draft save did not complete within ${WORKFLOW_SYNC_STALE_SECONDS} seconds. The request was cancelled so it can be retried safely.`,
    null,
    {
      causeCode: ReliabilityCause.Timeout,
      classCode: ReliabilityClass.Timeout,
      retryable: true,
      timedOut: true,
    },
  );
}

function draftSyncErrorMessage(error: unknown) {
  if (error instanceof ApiError) {
    return error.detail || error.message || `Request failed with status ${error.status}`;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Unknown draft sync error.";
}

function isTaskEditLeaseConflict(error: unknown) {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    error.detail.toLowerCase().includes("task edit lease")
  );
}

function getMonotonicNowMs() {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

function isServerUnreachableDraftSyncError(error: unknown) {
  if (error instanceof ApiError) {
    return (
      error.status === 0 ||
      error.causeCode === ReliabilityCause.NetworkFailure ||
      error.causeCode === ReliabilityCause.Timeout ||
      error.causeCode === ReliabilityCause.ServerError ||
      error.causeCode === ReliabilityCause.RateLimited
    );
  }
  const message = draftSyncErrorMessage(error);
  return /\b(failed to fetch|network request failed|api server is running and reachable|server is running and reachable|server.*unreachable|could not connect|connection refused)\b/i.test(
    message,
  );
}

function isDraftStateRecord(value: unknown): value is DraftState {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.draftVersion === "number" &&
    typeof candidate.baseFinalVersion === "number" &&
    typeof candidate.planText === "string" &&
    typeof candidate.formJson === "object" &&
    candidate.formJson !== null &&
    typeof candidate.questionnaireJson === "object" &&
    candidate.questionnaireJson !== null
  );
}

function isDraftSessionCacheEnvelope(value: unknown): value is DraftSessionCacheEnvelope {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  const owner = candidate.owner as Record<string, unknown> | undefined;
  if (
    candidate.schemaVersion !== DRAFT_CACHE_SCHEMA_VERSION ||
    typeof candidate.savedAt !== "number" ||
    typeof owner !== "object" ||
    owner === null ||
    (typeof owner.authenticatedUserId !== "string" && owner.authenticatedUserId !== null) ||
    typeof owner.clientDeviceId !== "string" ||
    typeof owner.clientSessionId !== "string" ||
    typeof candidate.session !== "object" ||
    candidate.session === null
  ) {
    return false;
  }
  const session = candidate.session as Record<string, unknown>;
  return (
    typeof session.taskId === "string" &&
    typeof session.draftVersion === "number" &&
    typeof session.finalVersion === "number" &&
    typeof session.draftPresent === "boolean" &&
    (typeof session.taskWorkArtifactId === "string" || session.taskWorkArtifactId === null) &&
    typeof session.taskStep === "string" &&
    typeof session.status === "string" &&
    (typeof session.assigneeUserId === "string" || session.assigneeUserId === null) &&
    typeof session.sessionKey === "string" &&
    isDraftStateRecord(candidate.draft)
  );
}

function draftCacheOwnerMatchesCurrentClient(envelope: DraftSessionCacheEnvelope) {
  const clientIdentity = ensureClientIdentity();
  return (
    Boolean(clientIdentity.authenticatedUserId) &&
    envelope.owner.clientDeviceId === clientIdentity.clientDeviceId &&
    envelope.owner.authenticatedUserId === clientIdentity.authenticatedUserId
  );
}

export function useDraftSync(args: UseDraftSyncArgs) {
  const {
    localDraftsEnabled = true,
    syncEnabled = localDraftsEnabled,
    serverDraft,
    serverIdentity,
    serverSnapshot,
    taskId,
    leaseIdentity = null,
  } = args;
  const canSync = localDraftsEnabled && syncEnabled && Boolean(leaseIdentity);
  const [state, baseDispatch] = useReducer(
    reduceDraftSession,
    undefined,
    () =>
      createDraftSessionState({
        taskId: taskId ?? null,
        identity: serverIdentity,
        snapshot: serverSnapshot,
        serverDraft,
      }),
  );
  const [urgentQueuedEditCount, setUrgentQueuedEditCount] = useState(0);
  const urgentQueuedDraftRef = useRef<DraftState | null>(null);
  const debounceRef = useRef<number | null>(null);
  const stateRef = useRef<DraftSessionState>(state);
  const activeSyncLoopRef = useRef<Promise<DraftState | null> | null>(null);
  const activeSyncLoopStartedAtRef = useRef<number | null>(null);
  const activeSyncAbortControllerRef = useRef<AbortController | null>(null);
  const activePersistenceFlushRef = useRef<Promise<void> | null>(null);
  const pendingPersistenceRef = useRef<PersistOperation | null>(null);
  const persistenceRunningRef = useRef(false);
  const previousCanonicalKeyRef = useRef<string | null>(
    serverIdentity ? draftSessionStorageKey(serverIdentity) : null,
  );
  const hydrationStateRef = useRef<{ sessionKey: string | null; complete: boolean }>({
    sessionKey: serverIdentity?.sessionKey ?? null,
    complete: serverIdentity === null,
  });
  const previousSyncStateRef = useRef<{
    canSync: boolean;
    mode: DraftSessionState["mode"];
    queuedDraft: DraftState | null;
  }>({
    canSync,
    mode: state.mode,
    queuedDraft: state.queuedDraft,
  });

  useEffect(() => {
    stateRef.current = state;
  }, [state]);
  const reducerHasPendingSync =
    localDraftsEnabled && syncEnabled ? selectHasPendingSync(state) : false;
  const urgentQueuedOfflineEdit =
    urgentQueuedEditCount > 0 &&
    typeof navigator !== "undefined" &&
    !navigator.onLine;
  const hasPendingSync =
    localDraftsEnabled && syncEnabled
      ? reducerHasPendingSync || urgentQueuedOfflineEdit
      : false;

  useEffect(() => {
    if (urgentQueuedEditCount === 0) {
      return;
    }
    const urgentDraftVisible =
      urgentQueuedDraftRef.current !== null &&
      state.visibleDraft !== null &&
      sameDraftContent(state.visibleDraft, urgentQueuedDraftRef.current);
    if (
      reducerHasPendingSync ||
      urgentDraftVisible ||
      !localDraftsEnabled ||
      !syncEnabled
    ) {
      urgentQueuedDraftRef.current = null;
      setUrgentQueuedEditCount(0);
    }
  }, [
    localDraftsEnabled,
    reducerHasPendingSync,
    syncEnabled,
    state.visibleDraft,
    urgentQueuedEditCount,
  ]);

  const dispatch = useCallback(
    (event: Parameters<typeof reduceDraftSession>[1]) => {
      const nextState = reduceDraftSession(stateRef.current, event);
      stateRef.current = nextState;
      baseDispatch(event);
      return nextState;
    },
    [baseDispatch],
  );

  const clearScheduledSync = useCallback(() => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
  }, []);

  const abandonActiveSyncLoop = useCallback(() => {
    activeSyncAbortControllerRef.current?.abort();
    activeSyncAbortControllerRef.current = null;
    activeSyncLoopRef.current = null;
    activeSyncLoopStartedAtRef.current = null;
  }, []);

  const runAbortableDraftSave = useCallback(
    async (
      taskId: string,
      payload: Parameters<typeof saveTaskDraft>[1],
    ): ReturnType<typeof saveTaskDraft> => {
      const controller = new AbortController();
      activeSyncAbortControllerRef.current = controller;
      const timeoutId = window.setTimeout(() => {
        controller.abort();
      }, WORKFLOW_SYNC_STALE_MS);
      try {
        return await saveTaskDraft(taskId, payload, { signal: controller.signal });
      } catch (error) {
        if (controller.signal.aborted) {
          throw draftSyncTimeoutError();
        }
        throw error;
      } finally {
        window.clearTimeout(timeoutId);
        if (activeSyncAbortControllerRef.current === controller) {
          activeSyncAbortControllerRef.current = null;
        }
      }
    },
    [],
  );

  const flushPersistenceQueue = useCallback(() => {
    if (persistenceRunningRef.current) {
      return activePersistenceFlushRef.current ?? Promise.resolve();
    }

    const activeFlush = (async () => {
      persistenceRunningRef.current = true;
      try {
        while (pendingPersistenceRef.current) {
          const nextOperation = pendingPersistenceRef.current;
          pendingPersistenceRef.current = null;
          if (nextOperation.kind === "save") {
            await saveDraftCache<DraftSessionCacheEnvelope>(
              nextOperation.key,
              nextOperation.envelope,
            );
            if (nextOperation.batchMetadata) {
              await saveWorkflowSyncBatchMetadata(nextOperation.batchMetadata).catch((error) => {
                console.error("Draft sync metadata persistence failed.", error);
              });
            }
            const cleanedBatchIds = new Set<string>();
            for (const staleKey of nextOperation.staleKeys ?? []) {
              const batchId = draftSyncBatchIdFromStorageKey(staleKey);
              await cleanupAcceptedDraftPersistence({ batchId, cacheKey: staleKey });
              if (batchId) {
                cleanedBatchIds.add(batchId);
              }
            }
            for (const syncedBatchId of nextOperation.syncedBatchIds ?? []) {
              if (cleanedBatchIds.has(syncedBatchId)) {
                continue;
              }
              await cleanupAcceptedDraftPersistence({ batchId: syncedBatchId, cacheKey: null });
            }
            continue;
          }
          const cleanedBatchIds = new Set<string>();
          if (nextOperation.key) {
            const batchId = draftSyncBatchIdFromStorageKey(nextOperation.key);
            await cleanupAcceptedDraftPersistence({
              batchId,
              cacheKey: nextOperation.key,
            });
            if (batchId) {
              cleanedBatchIds.add(batchId);
            }
          }
          for (const staleKey of nextOperation.staleKeys ?? []) {
            const batchId = draftSyncBatchIdFromStorageKey(staleKey);
            await cleanupAcceptedDraftPersistence({ batchId, cacheKey: staleKey });
            if (batchId) {
              cleanedBatchIds.add(batchId);
            }
          }
          for (const syncedBatchId of nextOperation.syncedBatchIds ?? []) {
            if (cleanedBatchIds.has(syncedBatchId)) {
              continue;
            }
            await cleanupAcceptedDraftPersistence({ batchId: syncedBatchId, cacheKey: null });
          }
        }
      } finally {
        persistenceRunningRef.current = false;
      }
    })();
    const trackedFlush = activeFlush.finally(() => {
      if (activePersistenceFlushRef.current === trackedFlush) {
        activePersistenceFlushRef.current = null;
      }
    });
    activePersistenceFlushRef.current = trackedFlush;
    return trackedFlush;
  }, []);

  const queuePersistence = useCallback(
    (nextOperation: PersistOperation) => {
      pendingPersistenceRef.current = coalescePersistOperation(
        pendingPersistenceRef.current,
        nextOperation,
      );
      return flushPersistenceQueue();
    },
    [flushPersistenceQueue],
  );

  const persistCurrentState = useCallback(
    (currentState: DraftSessionState, options: { force?: boolean } = {}) => {
      if (!localDraftsEnabled) {
        return Promise.resolve();
      }
      if (
        !options.force &&
        currentState.identity &&
        hydrationStateRef.current.sessionKey === currentState.identity.sessionKey &&
        !hydrationStateRef.current.complete
      ) {
        return Promise.resolve();
      }
      const canonicalKey = currentState.identity
        ? draftSessionStorageKey(currentState.identity)
        : null;
      const previousCanonicalKey = previousCanonicalKeyRef.current;
      previousCanonicalKeyRef.current = canonicalKey;

      const staleKeys =
        previousCanonicalKey && previousCanonicalKey !== canonicalKey
          ? [previousCanonicalKey]
          : undefined;
      const persistableSession =
        currentState.mode !== "clean" ? getPersistableDraftSession(currentState) : null;
      if (persistableSession && canonicalKey) {
        const clientIdentity = ensureClientIdentity();
        return queuePersistence({
          kind: "save",
          key: canonicalKey,
          staleKeys,
          envelope: {
            schemaVersion: DRAFT_CACHE_SCHEMA_VERSION,
            savedAt: Date.now(),
            owner: {
              authenticatedUserId: clientIdentity.authenticatedUserId ?? null,
              clientDeviceId: clientIdentity.clientDeviceId,
              clientSessionId: clientIdentity.clientSessionId,
            },
            session: persistableSession.identity,
            draft: persistableSession.visibleDraft,
          },
          batchMetadata: createDraftSyncBatchMetadata({
            clientIdentity,
            draft: persistableSession.visibleDraft,
            draftCacheKey: canonicalKey,
            identity: persistableSession.identity,
            status: currentState.mode === "syncing" ? "syncing" : "pending",
          }),
          syncedBatchIds: compactBatchIds(
            (staleKeys ?? []).map((staleKey) => draftSyncBatchIdFromStorageKey(staleKey)),
          ),
        });
      }
      return queuePersistence({
        kind: "clear",
        key: canonicalKey,
        staleKeys,
        syncedBatchIds: compactBatchIds([
          currentState.identity ? buildDraftSyncBatchId(currentState.identity) : null,
          ...(staleKeys ?? []).map((staleKey) => draftSyncBatchIdFromStorageKey(staleKey)),
        ]),
      });
    },
    [localDraftsEnabled, queuePersistence],
  );

  const reconcileActiveSession = useCallback(async (expectedEpoch: number, activeTaskId: string) => {
    const context = await getTaskContext(activeTaskId);
    dispatch({
      type: "RECONCILE_SUCCEEDED",
      epoch: expectedEpoch,
      identity: buildDraftSessionIdentity(context),
      snapshot: buildDraftServerSnapshot(context),
      serverDraft: taskContextToDraftState(context),
    });
  }, [dispatch]);

  const executeSyncLoop = useCallback(async (): Promise<DraftState | null> => {
    if (!localDraftsEnabled) {
      return stateRef.current.serverDraft;
    }
    if (!syncEnabled) {
      return stateRef.current.visibleDraft;
    }
    if (!leaseIdentity) {
      return stateRef.current.visibleDraft;
    }
    while (navigator.onLine) {
      const current = stateRef.current;
      if (!current.taskId || current.mode === "conflict") {
        return current.visibleDraft;
      }
      if (current.mode === "invalidated") {
        const activeEpoch = current.epoch;
        const activeTaskId = current.taskId;
        dispatch({
          type: "RECONCILE_STARTED",
          epoch: activeEpoch,
          startedAtMs: getMonotonicNowMs(),
        });
        try {
          await reconcileActiveSession(activeEpoch, activeTaskId);
        } catch (error) {
          dispatch({ type: "RECONCILE_FAILED", epoch: activeEpoch, error });
          if (
            stateRef.current.epoch === activeEpoch &&
            stateRef.current.taskId === activeTaskId
          ) {
            throw error;
          }
          return stateRef.current.visibleDraft;
        }
        const next = stateRef.current;
        if (
          next.epoch !== activeEpoch ||
          next.taskId !== activeTaskId ||
          next.mode === "conflict" ||
          next.mode === "invalidated"
        ) {
          return next.visibleDraft;
        }
        continue;
      }
      const token = getNextSyncToken(current);
      if (!token || !current.queuedDraft) {
        return current.visibleDraft;
      }
      if (!current.identity?.taskWorkArtifactId) {
        return current.visibleDraft;
      }
      const nextDraft = current.queuedDraft;
      dispatch({
        type: "SYNC_STARTED",
        token,
        draft: nextDraft,
        startedAtMs: getMonotonicNowMs(),
      });
      try {
        const response = await runAbortableDraftSave(
          current.taskId,
          {
            lease_identity: leaseIdentity,
            draft_version: nextDraft.draftVersion,
            base_final_version: nextDraft.baseFinalVersion,
            plan_text: nextDraft.planText,
            form_json: nextDraft.formJson,
            questionnaire_json: nextDraft.questionnaireJson,
          },
        );
        if (!response.draft) {
          throw new Error("Draft save response did not include a draft.");
        }
        const savedDraft = taskDraftSummaryToDraftState(response.draft);
        dispatch({
          type: "SYNC_SUCCEEDED",
          token,
          draft: savedDraft,
          identity: buildDraftSessionIdentity(response),
          snapshot: buildDraftServerSnapshot(response),
        });
      } catch (error) {
        dispatch({
          type: "SYNC_FAILED",
          token,
          error,
        });
        const next = stateRef.current;
        if (next.epoch !== token.epoch || next.taskId !== current.taskId) {
          return next.visibleDraft;
        }
        if (isTaskEditLeaseConflict(error) && next.identity) {
          const failedBatchId = buildDraftSyncBatchId(next.identity);
          await persistCurrentState(next, { force: true });
          await markWorkflowSyncBatchStatus(failedBatchId, "blocked", {
            blockReason: "lease_conflict",
            lastError: draftSyncErrorMessage(error),
          }).catch((metadataError) => {
            console.error("Draft sync lease conflict marker update failed.", metadataError);
          });
          throw error;
        }
        if (error instanceof ApiError && error.status === 409) {
          continue;
        }
        if (navigator.onLine && isServerUnreachableDraftSyncError(error) && next.identity) {
          const failedBatchId = buildDraftSyncBatchId(next.identity);
          await persistCurrentState(next, { force: true });
          await markWorkflowSyncBatchStatus(failedBatchId, "failed", {
            blockReason: error instanceof ApiError ? `http_${error.status}` : undefined,
            lastError: draftSyncErrorMessage(error),
          }).catch((metadataError) => {
            console.error("Draft sync failure marker update failed.", metadataError);
          });
        }
        throw error;
      }
      const next = stateRef.current;
      if (next.epoch !== token.epoch || next.taskId !== current.taskId) {
        return next.visibleDraft;
      }
      if (next.mode === "dirty" && next.queuedDraft) {
        continue;
      }
      return next.visibleDraft;
    }
    return stateRef.current.visibleDraft;
  }, [
    dispatch,
    leaseIdentity,
    localDraftsEnabled,
    persistCurrentState,
    reconcileActiveSession,
    runAbortableDraftSave,
    syncEnabled,
  ]);

  const runSyncLoop = useCallback(() => {
    if (activeSyncLoopRef.current) {
      const activeSyncLoopStartedAt = activeSyncLoopStartedAtRef.current;
      if (
        activeSyncLoopStartedAt === null ||
        !isWorkflowSyncStale(activeSyncLoopStartedAt, Date.now())
      ) {
        return activeSyncLoopRef.current;
      }
      abandonActiveSyncLoop();
      dispatch({ type: "SYNC_ABANDONED" });
    }
    const activeLoop = executeSyncLoop().finally(() => {
      if (activeSyncLoopRef.current === activeLoop) {
        activeSyncLoopRef.current = null;
        activeSyncLoopStartedAtRef.current = null;
        activeSyncAbortControllerRef.current = null;
      }
    });
    activeSyncLoopRef.current = activeLoop;
    activeSyncLoopStartedAtRef.current = Date.now();
    return activeLoop;
  }, [abandonActiveSyncLoop, dispatch, executeSyncLoop]);

  const scheduleSync = useCallback(
    (delayMs = SYNC_DEBOUNCE_MS) => {
      if (
        !canSync ||
        !navigator.onLine ||
        !stateRef.current.taskId ||
        stateRef.current.mode === "conflict"
      ) {
        return;
      }
      clearScheduledSync();
      debounceRef.current = window.setTimeout(() => {
        debounceRef.current = null;
        void runSyncLoop().catch(() => undefined);
      }, delayMs);
    },
    [canSync, clearScheduledSync, runSyncLoop],
  );

  useEffect(() => {
    if (!localDraftsEnabled) {
      clearScheduledSync();
      abandonActiveSyncLoop();
      dispatch({
        type: "LOCAL_DRAFTS_DISABLED",
        taskId: taskId ?? null,
        identity: serverIdentity,
        snapshot: serverSnapshot,
        serverDraft,
      });
      hydrationStateRef.current = {
        sessionKey: serverIdentity?.sessionKey ?? null,
        complete: true,
      };
      previousSyncStateRef.current = {
        canSync: false,
        mode: "clean",
        queuedDraft: null,
      };
      return;
    }
    const currentState = stateRef.current;
    if (
      currentState.taskId !== (taskId ?? null) ||
      (currentState.identity?.sessionKey ?? null) !== (serverIdentity?.sessionKey ?? null)
    ) {
      abandonActiveSyncLoop();
    }
    dispatch({
      type: "SESSION_SEEN",
      taskId: taskId ?? null,
      identity: serverIdentity,
      snapshot: serverSnapshot,
      serverDraft,
    });
  }, [
    abandonActiveSyncLoop,
    clearScheduledSync,
    dispatch,
    localDraftsEnabled,
    serverDraft,
    serverIdentity,
    serverSnapshot,
    taskId,
  ]);

  useEffect(() => {
    if (!localDraftsEnabled) {
      hydrationStateRef.current = {
        sessionKey: serverIdentity?.sessionKey ?? null,
        complete: true,
      };
      return;
    }
    if (!serverIdentity || !serverSnapshot?.sessionKey) {
      hydrationStateRef.current = {
        sessionKey: null,
        complete: true,
      };
      return;
    }
    let cancelled = false;
    const activeEpoch = stateRef.current.epoch;
    const activeTaskId = taskId ?? null;
    const activeIdentity = serverIdentity;
    const activeSnapshotKey = serverSnapshot.sessionKey;
    const canonicalKey = draftSessionStorageKey(activeIdentity);
    hydrationStateRef.current = {
      sessionKey: activeSnapshotKey,
      complete: false,
    };

    async function hydrateFromCache() {
      const canonicalValue = await loadDraftCache<unknown>(canonicalKey);
      if (
        cancelled ||
        stateRef.current.epoch !== activeEpoch ||
        stateRef.current.taskId !== activeTaskId ||
        stateRef.current.identity?.sessionKey !== activeSnapshotKey
      ) {
        return false;
      }
      if (isDraftSessionCacheEnvelope(canonicalValue)) {
        const ownerMatchesCurrentClient = draftCacheOwnerMatchesCurrentClient(canonicalValue);
        if (
          sameDraftSessionIdentity(canonicalValue.session, activeIdentity) &&
          ownerMatchesCurrentClient
        ) {
          dispatch({
            type: "CACHE_HYDRATED",
            snapshotKey: activeSnapshotKey,
            draft: canonicalValue.draft,
          });
          return false;
        }
        return !ownerMatchesCurrentClient;
      }
      return canonicalValue !== undefined;
    }

    void hydrateFromCache()
      .catch(() => undefined)
      .then((preserveCache) => {
        if (hydrationStateRef.current.sessionKey === activeSnapshotKey) {
          hydrationStateRef.current = {
            sessionKey: activeSnapshotKey,
            complete: true,
          };
          if (!preserveCache) {
            void persistCurrentState(stateRef.current);
          }
        }
      });
    return () => {
      cancelled = true;
    };
  }, [dispatch, localDraftsEnabled, persistCurrentState, serverIdentity, serverSnapshot, taskId]);

  useEffect(() => {
    void persistCurrentState(state);
  }, [persistCurrentState, state]);

  useEffect(() => {
    const previous = previousSyncStateRef.current;
    previousSyncStateRef.current = {
      canSync,
      mode: state.mode,
      queuedDraft: state.queuedDraft,
    };
    if (!canSync || !navigator.onLine || !state.taskId || state.mode === "conflict") {
      clearScheduledSync();
      return;
    }
    if (state.mode === "invalidated" && previous.mode !== "invalidated") {
      scheduleSync(0);
      return;
    }
    if (
      state.mode === "dirty" &&
      state.queuedDraft &&
      (!previous.canSync || previous.mode !== "dirty" || previous.queuedDraft !== state.queuedDraft)
    ) {
      scheduleSync();
      return;
    }
    if (
      state.mode !== "dirty" &&
      state.mode !== "invalidated" &&
      state.mode !== "syncing"
    ) {
      clearScheduledSync();
    }
  }, [canSync, clearScheduledSync, scheduleSync, state.mode, state.queuedDraft, state.taskId]);

  useEffect(() => {
    function flushActiveDraftWhenReady() {
      if (!canSync) {
        return;
      }
      if (!selectHasPendingSync(stateRef.current) || stateRef.current.mode === "conflict") {
        return;
      }
      scheduleSync(0);
    }

    function handleVisible() {
      if (document.visibilityState === "visible") {
        flushActiveDraftWhenReady();
      }
    }

    window.addEventListener("online", flushActiveDraftWhenReady);
    window.addEventListener("focus", flushActiveDraftWhenReady);
    window.addEventListener("pageshow", flushActiveDraftWhenReady);
    document.addEventListener("visibilitychange", handleVisible);
    return () => {
      window.removeEventListener("online", flushActiveDraftWhenReady);
      window.removeEventListener("focus", flushActiveDraftWhenReady);
      window.removeEventListener("pageshow", flushActiveDraftWhenReady);
      document.removeEventListener("visibilitychange", handleVisible);
    };
  }, [canSync, scheduleSync]);

  useEffect(
    () => () => {
      clearScheduledSync();
    },
    [clearScheduledSync],
  );

  async function queueDraft(nextDraft: DraftState) {
    if (!localDraftsEnabled) {
      return;
    }
    if (
      syncEnabled &&
      typeof navigator !== "undefined" &&
      !navigator.onLine
    ) {
      urgentQueuedDraftRef.current = nextDraft;
      setUrgentQueuedEditCount((current) => current + 1);
    }
    startTransition(() => {
      dispatch({
        type: "EDIT_APPLIED",
        draft: nextDraft,
      });
    });
    if (canSync && navigator.onLine) {
      scheduleSync();
    }
  }

  async function flushDraft(): Promise<WorkflowDraftFlushResult> {
    clearScheduledSync();
    const currentState = stateRef.current;
    if (!localDraftsEnabled) {
      return { status: "clean", draft: serverDraft };
    }
    if (!syncEnabled) {
      return { status: "clean", draft: currentState.visibleDraft };
    }
    if (!leaseIdentity) {
      return {
        status: "failed",
        draft: currentState.visibleDraft,
        error: new Error("Draft sync is waiting for edit authority."),
      };
    }
    if (currentState.mode === "conflict") {
      return { status: "conflict", draft: currentState.visibleDraft };
    }
    if (!navigator.onLine) {
      return { status: "offline", draft: currentState.visibleDraft };
    }
    if (!selectHasPendingSync(currentState)) {
      await persistCurrentState(currentState);
      return { status: "clean", draft: currentState.visibleDraft };
    }
    try {
      const draft = await runSyncLoop();
      const nextState = stateRef.current;
      if (nextState.mode === "conflict") {
        return { status: "conflict", draft: nextState.visibleDraft };
      }
      if (!navigator.onLine) {
        return { status: "offline", draft: nextState.visibleDraft };
      }
      if (selectHasPendingSync(nextState)) {
        return {
          status: "failed",
          draft: nextState.visibleDraft,
          error: new Error("Draft still has pending changes after flush."),
        };
      }
      await persistCurrentState(nextState);
      return { status: "saved", draft };
    } catch (error) {
      const nextState = stateRef.current;
      if (nextState.mode === "conflict") {
        return { status: "conflict", draft: nextState.visibleDraft };
      }
      if (!navigator.onLine) {
        return { status: "offline", draft: nextState.visibleDraft };
      }
      return { status: "failed", draft: nextState.visibleDraft, error };
    }
  }

  async function syncPendingDraft() {
    return flushDraft();
  }

  async function resolveConflictKeepMine() {
    if (!localDraftsEnabled) {
      return;
    }
    dispatch({ type: "CONFLICT_KEEP_MINE" });
    if (canSync && navigator.onLine) {
      scheduleSync(0);
    }
  }

  async function resolveConflictUseServer() {
    if (!localDraftsEnabled) {
      return;
    }
    clearScheduledSync();
    abandonActiveSyncLoop();
    dispatch({ type: "CONFLICT_USE_SERVER" });
  }

  async function clearLocalDraft() {
    clearScheduledSync();
    abandonActiveSyncLoop();
    if (!localDraftsEnabled) {
      return;
    }
    const nextState = dispatch({ type: "LOCAL_CLEARED" });
    await persistCurrentState(nextState, { force: true });
    if (!syncEnabled || !navigator.onLine || !taskId) {
      return;
    }
    try {
      const context = await getTaskContext(taskId);
      const refreshedState = dispatch({
        type: "SESSION_SEEN",
        taskId: context.task.id,
        identity: buildDraftSessionIdentity(context),
        snapshot: buildDraftServerSnapshot(context),
        serverDraft: taskContextToDraftState(context),
      });
      await persistCurrentState(refreshedState, { force: true });
    } catch {
      // Clearing local work should still recover the browser from a stale local cache
      // even if the follow-up server refresh is unavailable.
    }
  }

  async function setDraftState(nextDraft: DraftState | null) {
    if (!nextDraft) {
      await clearLocalDraft();
      return;
    }
    await queueDraft(nextDraft);
  }

  return {
    clearLocalDraft,
    conflict: localDraftsEnabled ? state.conflict : null,
    draftState: localDraftsEnabled ? state.visibleDraft : serverDraft,
    flushDraft,
    activeSyncStartedAtMs:
      localDraftsEnabled && syncEnabled ? state.activeSyncStartedAtMs : null,
    hasQueuedLocalChanges:
      localDraftsEnabled ? selectHasQueuedLocalChanges(state) : false,
    hasPendingSync,
    isSyncing: canSync ? selectIsSyncing(state) || state.activeSyncStartedAtMs !== null : false,
    queueDraft,
    resolveConflictKeepMine,
    resolveConflictUseServer,
    setDraftState,
    syncPendingDraft,
  };
}
