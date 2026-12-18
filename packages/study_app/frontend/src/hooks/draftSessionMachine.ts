import { ApiError } from "../api/client";
import {
  rebaseDraftSessionAfterSave,
  type DraftSessionIdentity,
  type DraftServerSnapshot,
} from "../pages/workflows/components/shared/draftSession";
import type { DraftState } from "../pages/workflows/components/workflowTypes";
import {
  classifyDraftContentConflict,
  sameDraftContent,
} from "./draftContentComparison";

export {
  classifyDraftContentConflict,
  draftHasAuthoredContent,
  sameDraftContent,
} from "./draftContentComparison";

export type DraftSessionMode = "clean" | "dirty" | "syncing" | "invalidated" | "conflict";

export type DraftSyncToken = {
  epoch: number;
  generation: number;
};

export type DraftSessionState = {
  taskId: string | null;
  identity: DraftSessionIdentity | null;
  epoch: number;
  nextGeneration: number;
  snapshot: DraftServerSnapshot | null;
  serverDraft: DraftState | null;
  visibleDraft: DraftState | null;
  queuedDraft: DraftState | null;
  mode: DraftSessionMode;
  activeSyncStartedAtMs: number | null;
  inFlight: { epoch: number; generation: number; draft: DraftState } | null;
  conflict: { localDraft: DraftState; serverDraft: DraftState } | null;
};

export type DraftSessionEvent =
  | {
      type: "SESSION_SEEN";
      taskId: string | null;
      identity: DraftSessionIdentity | null;
      snapshot: DraftServerSnapshot | null;
      serverDraft: DraftState | null;
    }
  | { type: "CACHE_HYDRATED"; snapshotKey: string; draft: DraftState }
  | { type: "EDIT_APPLIED"; draft: DraftState }
  | { type: "SYNC_STARTED"; token: DraftSyncToken; draft: DraftState; startedAtMs: number }
  | {
      type: "SYNC_SUCCEEDED";
      token: DraftSyncToken;
      draft: DraftState;
      identity?: DraftSessionIdentity | null;
      snapshot?: DraftServerSnapshot | null;
    }
  | { type: "SYNC_FAILED"; token: DraftSyncToken; error: unknown }
  | { type: "SYNC_ABANDONED" }
  | { type: "RECONCILE_STARTED"; epoch: number; startedAtMs: number }
  | {
      type: "RECONCILE_SUCCEEDED";
      epoch: number;
      identity: DraftSessionIdentity;
      snapshot: DraftServerSnapshot;
      serverDraft: DraftState | null;
    }
  | { type: "RECONCILE_FAILED"; epoch: number; error: unknown }
  | { type: "CONFLICT_KEEP_MINE" }
  | { type: "CONFLICT_USE_SERVER" }
  | { type: "LOCAL_CLEARED" }
  | {
      type: "LOCAL_DRAFTS_DISABLED";
      taskId: string | null;
      identity: DraftSessionIdentity | null;
      snapshot: DraftServerSnapshot | null;
      serverDraft: DraftState | null;
    };

export function sameDraftState(left: DraftState | null, right: DraftState | null) {
  if (!left || !right) {
    return left === right;
  }
  return (
    left.draftVersion === right.draftVersion &&
    left.baseFinalVersion === right.baseFinalVersion &&
    sameDraftContent(left, right)
  );
}

export function shouldHydrateFromCachedDraft(
  currentDraft: DraftState | null,
  cachedDraft: DraftState,
) {
  if (!currentDraft) {
    return true;
  }
  if (cachedDraft.baseFinalVersion !== currentDraft.baseFinalVersion) {
    return cachedDraft.baseFinalVersion > currentDraft.baseFinalVersion;
  }
  if (cachedDraft.draftVersion !== currentDraft.draftVersion) {
    return cachedDraft.draftVersion > currentDraft.draftVersion;
  }
  return !sameDraftContent(currentDraft, cachedDraft);
}

function shouldAdoptServerDraft(currentDraft: DraftState | null, serverDraft: DraftState | null) {
  if (!serverDraft) {
    return false;
  }
  if (!currentDraft) {
    return true;
  }
  return (
    serverDraft.baseFinalVersion > currentDraft.baseFinalVersion ||
    serverDraft.draftVersion > currentDraft.draftVersion
  );
}

export function createDraftSessionState(args: {
  taskId: string | null;
  identity: DraftSessionIdentity | null;
  snapshot: DraftServerSnapshot | null;
  serverDraft: DraftState | null;
}): DraftSessionState {
  return {
    taskId: args.taskId,
    identity: args.identity,
    epoch: 0,
    nextGeneration: 0,
    snapshot: args.snapshot,
    serverDraft: args.serverDraft,
    visibleDraft: args.serverDraft,
    queuedDraft: null,
    mode: "clean",
    activeSyncStartedAtMs: null,
    inFlight: null,
    conflict: null,
  };
}

export function selectHasPendingSync(state: DraftSessionState) {
  return state.queuedDraft !== null || state.mode === "invalidated" || state.mode === "syncing";
}

export function selectHasQueuedLocalChanges(state: DraftSessionState) {
  return state.queuedDraft !== null;
}

export function selectIsSyncing(state: DraftSessionState) {
  return state.mode === "syncing";
}

export function hasLocalWork(state: DraftSessionState) {
  return state.mode !== "clean" || state.queuedDraft !== null || state.inFlight !== null;
}

export function getNextSyncToken(state: DraftSessionState): DraftSyncToken | null {
  if (state.mode !== "dirty" || !state.queuedDraft) {
    return null;
  }
  return {
    epoch: state.epoch,
    generation: state.nextGeneration + 1,
  };
}

function adoptServerState(
  state: DraftSessionState,
  args: {
    taskId: string | null;
    identity: DraftSessionIdentity | null;
    snapshot: DraftServerSnapshot | null;
    serverDraft: DraftState | null;
    incrementEpoch: boolean;
  },
): DraftSessionState {
  return {
    taskId: args.taskId,
    identity: args.identity,
    epoch: args.incrementEpoch ? state.epoch + 1 : state.epoch,
    nextGeneration: args.incrementEpoch ? 0 : state.nextGeneration,
    snapshot: args.snapshot,
    serverDraft: args.serverDraft,
    visibleDraft: args.serverDraft,
    queuedDraft: null,
    mode: "clean",
    activeSyncStartedAtMs: null,
    inFlight: null,
    conflict: null,
  };
}

function tokenMatches(state: DraftSessionState, token: DraftSyncToken) {
  return (
    state.inFlight !== null &&
    state.inFlight.epoch === token.epoch &&
    state.inFlight.generation === token.generation &&
    state.epoch === token.epoch
  );
}

export function reduceDraftSession(
  state: DraftSessionState,
  event: DraftSessionEvent,
): DraftSessionState {
  switch (event.type) {
    case "SESSION_SEEN": {
      const sessionChanged =
        (state.identity?.sessionKey ?? null) !== (event.identity?.sessionKey ?? null);
      const taskChanged = state.taskId !== event.taskId;
      if (!sessionChanged && !taskChanged) {
        if (!hasLocalWork(state) && shouldAdoptServerDraft(state.visibleDraft, event.serverDraft)) {
          return {
            ...state,
            identity: event.identity,
            snapshot: event.snapshot,
            serverDraft: event.serverDraft,
            visibleDraft: event.serverDraft,
          };
        }
        if (hasLocalWork(state) || sameDraftState(state.serverDraft, event.serverDraft)) {
          return state;
        }
        return {
          ...state,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          visibleDraft: event.serverDraft,
        };
      }
      if (taskChanged) {
        return adoptServerState(state, {
          taskId: event.taskId,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          incrementEpoch: true,
        });
      }
      if (!hasLocalWork(state)) {
        return adoptServerState(state, {
          taskId: event.taskId,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          incrementEpoch: true,
        });
      }
      const localDraft = state.queuedDraft ?? state.visibleDraft;
      if (!localDraft) {
        return adoptServerState(state, {
          taskId: event.taskId,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          incrementEpoch: true,
        });
      }
      return {
        ...state,
        taskId: event.taskId,
        identity: event.identity,
        epoch: state.epoch + 1,
        nextGeneration: 0,
        snapshot: event.snapshot,
        serverDraft: event.serverDraft,
        visibleDraft: localDraft,
        queuedDraft: state.queuedDraft ?? localDraft,
        mode: "invalidated",
        activeSyncStartedAtMs: null,
        inFlight: null,
        conflict: null,
      };
    }
    case "CACHE_HYDRATED": {
      if (event.snapshotKey !== state.snapshot?.sessionKey || hasLocalWork(state)) {
        return state;
      }
      if (!shouldHydrateFromCachedDraft(state.visibleDraft, event.draft)) {
        return state;
      }
      return {
        ...state,
        visibleDraft: event.draft,
        queuedDraft: event.draft,
        mode: "dirty",
      };
    }
    case "EDIT_APPLIED": {
      if (state.mode === "conflict") {
        return state;
      }
      return {
        ...state,
        visibleDraft: event.draft,
        queuedDraft: event.draft,
        mode: state.mode === "syncing" || state.mode === "invalidated" ? state.mode : "dirty",
      };
    }
    case "SYNC_STARTED": {
      const nextToken = getNextSyncToken(state);
      if (
        !nextToken ||
        nextToken.epoch !== event.token.epoch ||
        nextToken.generation !== event.token.generation ||
        !state.queuedDraft
      ) {
        return state;
      }
      return {
        ...state,
        mode: "syncing",
        nextGeneration: event.token.generation,
        activeSyncStartedAtMs: state.activeSyncStartedAtMs ?? event.startedAtMs,
        inFlight: {
          epoch: event.token.epoch,
          generation: event.token.generation,
          draft: event.draft,
        },
        visibleDraft: event.draft,
        queuedDraft: null,
      };
    }
    case "SYNC_SUCCEEDED": {
      if (!tokenMatches(state, event.token) || !state.inFlight) {
        return state;
      }
      const committedDraft = event.draft;
      const rebasedSession =
        event.identity && event.snapshot
          ? { identity: event.identity, snapshot: event.snapshot }
          : rebaseDraftSessionAfterSave(state.identity, state.snapshot, event.draft.draftVersion);
      if (!state.queuedDraft) {
        return {
          ...state,
          identity: rebasedSession.identity,
          snapshot: rebasedSession.snapshot,
          mode: "clean",
          serverDraft: committedDraft,
          visibleDraft: committedDraft,
          activeSyncStartedAtMs: null,
          inFlight: null,
          conflict: null,
        };
      }
      const rebasedQueuedDraft =
        {
          ...state.queuedDraft,
          draftVersion: event.draft.draftVersion,
          baseFinalVersion: event.draft.baseFinalVersion,
        };
      return {
        ...state,
        identity: rebasedSession.identity,
        snapshot: rebasedSession.snapshot,
        mode: "dirty",
        serverDraft: committedDraft,
        visibleDraft: rebasedQueuedDraft,
        queuedDraft: rebasedQueuedDraft,
        activeSyncStartedAtMs: null,
        inFlight: null,
        conflict: null,
      };
    }
    case "SYNC_FAILED": {
      if (!tokenMatches(state, event.token)) {
        return state;
      }
      const queuedDraft = state.queuedDraft ?? state.visibleDraft ?? state.inFlight?.draft ?? null;
      const shouldInvalidate = event.error instanceof ApiError && event.error.status === 409;
      return {
        ...state,
        mode: shouldInvalidate ? "invalidated" : "dirty",
        visibleDraft: state.visibleDraft ?? queuedDraft,
        queuedDraft,
        activeSyncStartedAtMs: shouldInvalidate ? null : state.activeSyncStartedAtMs,
        inFlight: null,
      };
    }
    case "SYNC_ABANDONED": {
      if (state.mode !== "syncing" || !state.inFlight) {
        if (state.activeSyncStartedAtMs === null) {
          return state;
        }
        return {
          ...state,
          activeSyncStartedAtMs: null,
        };
      }
      const queuedDraft = state.queuedDraft ?? state.visibleDraft ?? state.inFlight.draft;
      return {
        ...state,
        epoch: state.epoch + 1,
        nextGeneration: 0,
        mode: "dirty",
        visibleDraft: queuedDraft,
        queuedDraft,
        activeSyncStartedAtMs: state.activeSyncStartedAtMs,
        inFlight: null,
      };
    }
    case "RECONCILE_STARTED": {
      if (event.epoch !== state.epoch || state.mode !== "invalidated") {
        return state;
      }
      return {
        ...state,
        activeSyncStartedAtMs: event.startedAtMs,
      };
    }
    case "RECONCILE_SUCCEEDED": {
      if (event.epoch !== state.epoch || state.mode !== "invalidated") {
        return state;
      }
      const localDraft = state.queuedDraft ?? state.visibleDraft;
      if (!localDraft) {
        return adoptServerState(state, {
          taskId: state.taskId,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          incrementEpoch: false,
        });
      }
      const conflictClassification = classifyDraftContentConflict(localDraft, event.serverDraft);
      if (conflictClassification.resolution === "adopt_server") {
        return {
          ...state,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          visibleDraft: event.serverDraft,
          queuedDraft: null,
          mode: "clean",
          activeSyncStartedAtMs: null,
          inFlight: null,
          conflict: null,
        };
      }
      if (conflictClassification.resolution === "rebase_local") {
        const rebasedDraft = {
          ...localDraft,
          draftVersion: event.serverDraft?.draftVersion ?? event.snapshot.taskDraftVersion,
          baseFinalVersion:
            event.serverDraft?.baseFinalVersion ?? event.snapshot.taskFinalVersion,
        };
        return {
          ...state,
          identity: event.identity,
          snapshot: event.snapshot,
          serverDraft: event.serverDraft,
          visibleDraft: rebasedDraft,
          queuedDraft: rebasedDraft,
          mode: "dirty",
          activeSyncStartedAtMs: null,
          inFlight: null,
          conflict: null,
        };
      }
      if (!event.serverDraft) {
        return state;
      }
      return {
        ...state,
        identity: event.identity,
        snapshot: event.snapshot,
        serverDraft: event.serverDraft,
        visibleDraft: localDraft,
        queuedDraft: null,
        mode: "conflict",
        activeSyncStartedAtMs: null,
        inFlight: null,
        conflict: {
          localDraft,
          serverDraft: event.serverDraft,
        },
      };
    }
    case "RECONCILE_FAILED": {
      if (event.epoch !== state.epoch || state.mode !== "invalidated") {
        return state;
      }
      return {
        ...state,
        activeSyncStartedAtMs: null,
        inFlight: null,
      };
    }
    case "CONFLICT_KEEP_MINE": {
      if (state.mode !== "conflict" || !state.conflict) {
        return state;
      }
      const rebasedDraft = {
        ...state.conflict.localDraft,
        draftVersion: state.conflict.serverDraft.draftVersion,
        baseFinalVersion: state.conflict.serverDraft.baseFinalVersion,
      };
      return {
        ...state,
        visibleDraft: rebasedDraft,
        queuedDraft: rebasedDraft,
        mode: "dirty",
        activeSyncStartedAtMs: null,
        conflict: null,
      };
    }
    case "CONFLICT_USE_SERVER": {
      if (state.mode !== "conflict" || !state.conflict) {
        return state;
      }
      return {
        ...state,
        visibleDraft: state.conflict.serverDraft,
        serverDraft: state.conflict.serverDraft,
        queuedDraft: null,
        mode: "clean",
        activeSyncStartedAtMs: null,
        conflict: null,
      };
    }
    case "LOCAL_CLEARED":
      return adoptServerState(state, {
        taskId: state.taskId,
        identity: state.identity,
        snapshot: state.snapshot,
        serverDraft: state.serverDraft,
        incrementEpoch: true,
      });
    case "LOCAL_DRAFTS_DISABLED":
      return adoptServerState(state, {
        taskId: event.taskId,
        identity: event.identity,
        snapshot: event.snapshot,
        serverDraft: event.serverDraft,
        incrementEpoch:
          state.taskId !== event.taskId ||
          (state.identity?.sessionKey ?? null) !== (event.identity?.sessionKey ?? null) ||
          hasLocalWork(state),
      });
    default:
      return state;
  }
}
