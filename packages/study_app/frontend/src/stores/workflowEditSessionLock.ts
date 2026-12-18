import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, ReliabilityCause } from "../api/client";
import {
  acquireTaskEditLease,
  releaseTaskEditLease,
  renewTaskEditLease,
  takeoverTaskEditLease,
} from "../api/workflows";
import { localBrowserStorage, sessionBrowserStorage } from "../browserStorage";
import { ensureClientIdentity } from "./clientIdentity";

const WORKFLOW_EDIT_SESSION_LOCK_SCHEMA_VERSION = 2;
const WORKFLOW_EDIT_SESSION_LOCK_KEY_PREFIX = "study-app:workflow-edit-session-lock:v2:";
const WORKFLOW_EDIT_SESSION_LOCK_CHANNEL = "study-app:workflow-edit-session-lock";
const WORKFLOW_EDIT_TAB_INSTANCE_ID_KEY = "study-app:workflow-edit-tab-instance-id:v1";
const WORKFLOW_EDIT_TAB_INSTANCE_HANDSHAKE_MS = 75;

export const WORKFLOW_EDIT_SESSION_LOCK_TTL_MS = 45_000;
const WORKFLOW_EDIT_SESSION_LOCK_HEARTBEAT_MS = 15_000;
const WORKFLOW_EDIT_SESSION_LOCK_STALE_POLL_MS = 1_000;
const WORKFLOW_EDIT_SERVER_LEASE_RENEW_MS = 15_000;
const WORKFLOW_EDIT_SERVER_LEASE_RELEASE_GRACE_MS = 750;

export type WorkflowEditSessionLockIdentity = {
  authenticatedUserId: string;
  clientDeviceId: string;
  clientSessionId: string;
  taskId: string;
  taskWorkArtifactId: string;
};

export type WorkflowEditSessionLockRecord = WorkflowEditSessionLockIdentity & {
  schemaVersion: typeof WORKFLOW_EDIT_SESSION_LOCK_SCHEMA_VERSION;
  acquiredAt: number;
  heartbeatAt: number;
  tabInstanceId: string;
  tabRuntimeId: string;
};

export type WorkflowEditSessionLockState =
  | {
      status: "disabled";
      canEdit: false;
      canTakeOver: false;
      lock: null;
      lockKey: null;
      tabInstanceId: string;
      tabRuntimeId: string;
    }
  | {
      status: "owned";
      canEdit: true;
      canTakeOver: false;
      lock: WorkflowEditSessionLockRecord;
      lockKey: string;
      tabInstanceId: string;
      tabRuntimeId: string;
    }
  | {
      status: "blocked" | "stale" | "available";
      canEdit: false;
      canTakeOver: boolean;
      lock: WorkflowEditSessionLockRecord | null;
      lockKey: string;
      tabInstanceId: string;
      tabRuntimeId: string;
    };

type WorkflowEditSessionLockBroadcastMessage =
  | {
      lockKey: string;
      type: "workflow-edit-session-lock-changed";
    }
  | {
      tabInstanceId: string;
      tabRuntimeId: string;
      type: "workflow-edit-tab-instance-probe";
    }
  | {
      tabInstanceId: string;
      tabRuntimeId: string;
      targetTabRuntimeId: string;
      type: "workflow-edit-tab-instance-peer";
    };

type WorkflowEditTabIdentity = {
  handshakeSettled: boolean;
  tabInstanceId: string;
  tabRuntimeId: string;
};

type WorkflowEditServerLeaseState = {
  error: string | null;
  leaseGeneration: number | null;
  status: "disabled" | "pending" | "owned" | "blocked" | "failed";
};

let workflowEditLockBroadcastChannel: BroadcastChannel | null | undefined;
const workflowEditLockMutationListeners = new Set<() => void>();
const workflowEditTabIdentityListeners = new Set<() => void>();
const pendingServerLeaseReleases = new Map<string, number>();
const workflowEditTabRuntimeId = createTabRuntimeId();
let workflowEditTabHandshakeStarted = false;
let workflowEditTabHandshakeSettled = false;
let workflowEditTabHandshakeTimer: number | null = null;
let workflowEditTabPeerListenerInstalled = false;
let workflowEditTabInstanceIdCreatedInRuntime = false;

function nowMs() {
  return Date.now();
}

function isTransientServerLeaseError(error: unknown) {
  if (!navigator.onLine) {
    return true;
  }
  if (!(error instanceof ApiError)) {
    return false;
  }
  if (error.retryable || error.timedOut) {
    return true;
  }
  if (
    error.causeCode === ReliabilityCause.NetworkFailure ||
    error.causeCode === ReliabilityCause.Timeout ||
    error.causeCode === ReliabilityCause.RateLimited ||
    error.causeCode === ReliabilityCause.ServerError
  ) {
    return true;
  }
  return (
    error.status === 0 ||
    error.status === 408 ||
    error.status === 429 ||
    error.status >= 500
  );
}

function serverLeaseErrorMessage(error: unknown) {
  if (isTransientServerLeaseError(error)) {
    return "Study App could not reach the server to verify edit ownership. The task is read-only until ownership can be confirmed.";
  }
  return error instanceof ApiError
    ? error.detail
    : "Unable to verify the server edit lease.";
}

function serverLeaseReleaseKey(
  taskId: string,
  payload: {
    client_device_id: string;
    client_session_id: string;
    tab_instance_id: string;
    task_work_artifact_id: string;
  },
) {
  return [
    taskId,
    payload.client_device_id,
    payload.client_session_id,
    payload.tab_instance_id,
    payload.task_work_artifact_id,
  ].join(":");
}

function cancelPendingServerLeaseRelease(
  taskId: string,
  payload: {
    client_device_id: string;
    client_session_id: string;
    tab_instance_id: string;
    task_work_artifact_id: string;
  },
) {
  const key = serverLeaseReleaseKey(taskId, payload);
  const timeoutId = pendingServerLeaseReleases.get(key);
  if (timeoutId === undefined) {
    return;
  }
  window.clearTimeout(timeoutId);
  pendingServerLeaseReleases.delete(key);
}

function scheduleServerLeaseRelease(
  taskId: string,
  payload: {
    client_device_id: string;
    client_session_id: string;
    lease_acquired_at: string;
    lease_generation: number;
    tab_instance_id: string;
    task_work_artifact_id: string;
  },
) {
  const key = serverLeaseReleaseKey(taskId, payload);
  cancelPendingServerLeaseRelease(taskId, payload);
  const timeoutId = window.setTimeout(() => {
    pendingServerLeaseReleases.delete(key);
    void releaseTaskEditLease(taskId, payload).catch(() => undefined);
  }, WORKFLOW_EDIT_SERVER_LEASE_RELEASE_GRACE_MS);
  pendingServerLeaseReleases.set(key, timeoutId);
}

function createTabInstanceId() {
  const randomId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `tab-${randomId}`;
}

function createTabRuntimeId() {
  const randomId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `runtime-${randomId}`;
}

export function getWorkflowEditTabInstanceId() {
  const existing = sessionBrowserStorage.getString(WORKFLOW_EDIT_TAB_INSTANCE_ID_KEY);
  if (existing?.startsWith("tab-")) {
    return existing;
  }
  const tabInstanceId = createTabInstanceId();
  workflowEditTabInstanceIdCreatedInRuntime = true;
  sessionBrowserStorage.setString(WORKFLOW_EDIT_TAB_INSTANCE_ID_KEY, tabInstanceId);
  return tabInstanceId;
}

export function getWorkflowEditTabRuntimeId() {
  return workflowEditTabRuntimeId;
}

function getWorkflowEditTabIdentity(): WorkflowEditTabIdentity {
  return {
    handshakeSettled: workflowEditTabHandshakeSettled,
    tabInstanceId: getWorkflowEditTabInstanceId(),
    tabRuntimeId: workflowEditTabRuntimeId,
  };
}

function notifyWorkflowEditTabIdentityMutated() {
  workflowEditTabIdentityListeners.forEach((listener) => listener());
}

function settleWorkflowEditTabHandshake() {
  if (workflowEditTabHandshakeTimer !== null) {
    window.clearTimeout(workflowEditTabHandshakeTimer);
    workflowEditTabHandshakeTimer = null;
  }
  if (!workflowEditTabHandshakeSettled) {
    workflowEditTabHandshakeSettled = true;
    notifyWorkflowEditTabIdentityMutated();
  }
}

function rotateWorkflowEditTabInstanceId() {
  const current = getWorkflowEditTabInstanceId();
  let next = createTabInstanceId();
  while (next === current) {
    next = createTabInstanceId();
  }
  sessionBrowserStorage.setString(WORKFLOW_EDIT_TAB_INSTANCE_ID_KEY, next);
  workflowEditTabInstanceIdCreatedInRuntime = true;
  settleWorkflowEditTabHandshake();
  notifyWorkflowEditTabIdentityMutated();
  notifyWorkflowEditSessionLockMutated("");
}

function installWorkflowEditTabPeerListener() {
  if (workflowEditTabPeerListenerInstalled) {
    return;
  }
  workflowEditTabPeerListenerInstalled = true;
  const channel = getWorkflowEditSessionLockBroadcastChannel();
  channel?.addEventListener(
    "message",
    (event: MessageEvent<WorkflowEditSessionLockBroadcastMessage>) => {
      const message = event.data;
      if (!message) {
        return;
      }
      if (
        message.type === "workflow-edit-tab-instance-probe" &&
        message.tabInstanceId === getWorkflowEditTabInstanceId() &&
        message.tabRuntimeId !== workflowEditTabRuntimeId
      ) {
        broadcastWorkflowEditSessionLockMessage({
          type: "workflow-edit-tab-instance-peer",
          tabInstanceId: message.tabInstanceId,
          tabRuntimeId: workflowEditTabRuntimeId,
          targetTabRuntimeId: message.tabRuntimeId,
        });
        return;
      }
      if (
        message.type === "workflow-edit-tab-instance-peer" &&
        message.tabInstanceId === getWorkflowEditTabInstanceId() &&
        message.targetTabRuntimeId === workflowEditTabRuntimeId
      ) {
        rotateWorkflowEditTabInstanceId();
      }
    },
  );
}

export function beginWorkflowEditTabInstanceHandshake() {
  installWorkflowEditTabPeerListener();
  if (workflowEditTabHandshakeStarted) {
    return getWorkflowEditTabIdentity();
  }
  workflowEditTabHandshakeStarted = true;
  const existingTabInstanceId = sessionBrowserStorage.getString(
    WORKFLOW_EDIT_TAB_INSTANCE_ID_KEY,
  );
  const hadExistingTabInstanceId = Boolean(
    existingTabInstanceId?.startsWith("tab-") &&
      !workflowEditTabInstanceIdCreatedInRuntime,
  );
  const tabInstanceId = getWorkflowEditTabInstanceId();
  const channel = getWorkflowEditSessionLockBroadcastChannel();
  if (!channel || !hadExistingTabInstanceId) {
    settleWorkflowEditTabHandshake();
    return getWorkflowEditTabIdentity();
  }
  broadcastWorkflowEditSessionLockMessage({
    type: "workflow-edit-tab-instance-probe",
    tabInstanceId,
    tabRuntimeId: workflowEditTabRuntimeId,
  });
  workflowEditTabHandshakeTimer = window.setTimeout(
    settleWorkflowEditTabHandshake,
    WORKFLOW_EDIT_TAB_INSTANCE_HANDSHAKE_MS,
  );
  return getWorkflowEditTabIdentity();
}

function subscribeWorkflowEditTabIdentity(listener: () => void) {
  workflowEditTabIdentityListeners.add(listener);
  return () => {
    workflowEditTabIdentityListeners.delete(listener);
  };
}

export function buildWorkflowEditSessionLockKey(identity: WorkflowEditSessionLockIdentity) {
  return [
    WORKFLOW_EDIT_SESSION_LOCK_KEY_PREFIX,
    encodeURIComponent(identity.authenticatedUserId),
    ":",
    encodeURIComponent(identity.clientDeviceId),
    ":",
    encodeURIComponent(identity.taskId),
    ":",
    encodeURIComponent(identity.taskWorkArtifactId ?? "no-work-artifact"),
  ].join("");
}

function isWorkflowEditSessionLockRecord(
  value: unknown,
): value is WorkflowEditSessionLockRecord {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    candidate.schemaVersion === WORKFLOW_EDIT_SESSION_LOCK_SCHEMA_VERSION &&
    typeof candidate.authenticatedUserId === "string" &&
    typeof candidate.clientDeviceId === "string" &&
    typeof candidate.clientSessionId === "string" &&
    typeof candidate.taskId === "string" &&
    typeof candidate.taskWorkArtifactId === "string" &&
    typeof candidate.tabInstanceId === "string" &&
    typeof candidate.tabRuntimeId === "string" &&
    typeof candidate.acquiredAt === "number" &&
    typeof candidate.heartbeatAt === "number"
  );
}

function lockIsStale(lock: WorkflowEditSessionLockRecord, now = nowMs()) {
  return now - lock.heartbeatAt > WORKFLOW_EDIT_SESSION_LOCK_TTL_MS;
}

export function readWorkflowEditSessionLock(identity: WorkflowEditSessionLockIdentity) {
  const lockKey = buildWorkflowEditSessionLockKey(identity);
  const value = localBrowserStorage.getJson<unknown>(lockKey);
  return isWorkflowEditSessionLockRecord(value) ? value : null;
}

function writeWorkflowEditSessionLock(
  identity: WorkflowEditSessionLockIdentity,
  tabInstanceId: string,
  tabRuntimeId: string,
  acquiredAt: number,
  heartbeatAt = acquiredAt,
) {
  const lockKey = buildWorkflowEditSessionLockKey(identity);
  const lock: WorkflowEditSessionLockRecord = {
    schemaVersion: WORKFLOW_EDIT_SESSION_LOCK_SCHEMA_VERSION,
    ...identity,
    tabInstanceId,
    tabRuntimeId,
    acquiredAt,
    heartbeatAt,
  };
  localBrowserStorage.setJson(lockKey, lock);
  notifyWorkflowEditSessionLockMutated(lockKey);
  return lock;
}

export function getWorkflowEditSessionLockState(options: {
  allowSameTabInstanceLockRecovery?: boolean;
  identity: WorkflowEditSessionLockIdentity | null;
  now?: number;
  tabInstanceId?: string;
  tabRuntimeId?: string;
}): WorkflowEditSessionLockState {
  const tabInstanceId = options.tabInstanceId ?? getWorkflowEditTabInstanceId();
  const tabRuntimeId = options.tabRuntimeId ?? getWorkflowEditTabRuntimeId();
  if (!options.identity) {
    return {
      status: "disabled",
      canEdit: false,
      canTakeOver: false,
      lock: null,
      lockKey: null,
      tabInstanceId,
      tabRuntimeId,
    };
  }
  const lockKey = buildWorkflowEditSessionLockKey(options.identity);
  const lock = readWorkflowEditSessionLock(options.identity);
  if (!lock) {
    return {
      status: "available",
      canEdit: false,
      canTakeOver: false,
      lock: null,
      lockKey,
      tabInstanceId,
      tabRuntimeId,
    };
  }
  if (
    lock.tabInstanceId === tabInstanceId &&
    (lock.tabRuntimeId === tabRuntimeId || options.allowSameTabInstanceLockRecovery)
  ) {
    return {
      status: "owned",
      canEdit: true,
      canTakeOver: false,
      lock,
      lockKey,
      tabInstanceId,
      tabRuntimeId,
    };
  }
  if (lockIsStale(lock, options.now)) {
    return {
      status: "stale",
      canEdit: false,
      canTakeOver: true,
      lock,
      lockKey,
      tabInstanceId,
      tabRuntimeId,
    };
  }
  return {
    status: "blocked",
    canEdit: false,
    canTakeOver: true,
    lock,
    lockKey,
    tabInstanceId,
    tabRuntimeId,
  };
}

export function acquireWorkflowEditSessionLock(options: {
  allowSameTabInstanceLockRecovery?: boolean;
  force?: boolean;
  identity: WorkflowEditSessionLockIdentity;
  now?: number;
  tabInstanceId?: string;
  tabRuntimeId?: string;
}) {
  const tabInstanceId = options.tabInstanceId ?? getWorkflowEditTabInstanceId();
  const tabRuntimeId = options.tabRuntimeId ?? getWorkflowEditTabRuntimeId();
  const now = options.now ?? nowMs();
  const state = getWorkflowEditSessionLockState({
    allowSameTabInstanceLockRecovery: options.allowSameTabInstanceLockRecovery,
    identity: options.identity,
    now,
    tabInstanceId,
    tabRuntimeId,
  });
  if (
    state.status === "owned" ||
    state.status === "available" ||
    state.status === "stale" ||
    options.force
  ) {
    const acquiredAt = state.status === "owned" ? state.lock.acquiredAt : now;
    writeWorkflowEditSessionLock(
      options.identity,
      tabInstanceId,
      tabRuntimeId,
      acquiredAt,
      now,
    );
  }
  return getWorkflowEditSessionLockState({
    identity: options.identity,
    now,
    tabInstanceId,
    tabRuntimeId,
  });
}

export function heartbeatWorkflowEditSessionLock(options: {
  allowSameTabInstanceLockRecovery?: boolean;
  identity: WorkflowEditSessionLockIdentity;
  now?: number;
  tabInstanceId?: string;
  tabRuntimeId?: string;
}) {
  const tabInstanceId = options.tabInstanceId ?? getWorkflowEditTabInstanceId();
  const tabRuntimeId = options.tabRuntimeId ?? getWorkflowEditTabRuntimeId();
  const now = options.now ?? nowMs();
  const state = getWorkflowEditSessionLockState({
    allowSameTabInstanceLockRecovery: options.allowSameTabInstanceLockRecovery,
    identity: options.identity,
    now,
    tabInstanceId,
    tabRuntimeId,
  });
  if (state.status !== "owned") {
    return state;
  }
  writeWorkflowEditSessionLock(
    options.identity,
    tabInstanceId,
    tabRuntimeId,
    state.lock.acquiredAt,
    now,
  );
  return getWorkflowEditSessionLockState({
    identity: options.identity,
    now,
    tabInstanceId,
    tabRuntimeId,
  });
}

export function releaseWorkflowEditSessionLock(options: {
  allowSameTabInstanceLockRecovery?: boolean;
  identity: WorkflowEditSessionLockIdentity;
  tabInstanceId?: string;
  tabRuntimeId?: string;
}) {
  const tabInstanceId = options.tabInstanceId ?? getWorkflowEditTabInstanceId();
  const tabRuntimeId = options.tabRuntimeId ?? getWorkflowEditTabRuntimeId();
  const state = getWorkflowEditSessionLockState({
    allowSameTabInstanceLockRecovery: options.allowSameTabInstanceLockRecovery,
    identity: options.identity,
    tabInstanceId,
    tabRuntimeId,
  });
  if (state.status !== "owned") {
    return;
  }
  localBrowserStorage.remove(state.lockKey);
  notifyWorkflowEditSessionLockMutated(state.lockKey);
}

function getWorkflowEditSessionLockBroadcastChannel() {
  if (workflowEditLockBroadcastChannel !== undefined) {
    return workflowEditLockBroadcastChannel;
  }
  if (typeof BroadcastChannel === "undefined") {
    workflowEditLockBroadcastChannel = null;
    return workflowEditLockBroadcastChannel;
  }
  workflowEditLockBroadcastChannel = new BroadcastChannel(WORKFLOW_EDIT_SESSION_LOCK_CHANNEL);
  return workflowEditLockBroadcastChannel;
}

function broadcastWorkflowEditSessionLockMessage(
  message: WorkflowEditSessionLockBroadcastMessage,
) {
  getWorkflowEditSessionLockBroadcastChannel()?.postMessage(message);
}

function notifyWorkflowEditSessionLockMutated(lockKey: string) {
  workflowEditLockMutationListeners.forEach((listener) => listener());
  broadcastWorkflowEditSessionLockMessage({
    type: "workflow-edit-session-lock-changed",
    lockKey,
  });
}

export function subscribeWorkflowEditSessionLock(listener: () => void) {
  workflowEditLockMutationListeners.add(listener);
  const channel = getWorkflowEditSessionLockBroadcastChannel();
  const handleBroadcastMessage = (
    event: MessageEvent<WorkflowEditSessionLockBroadcastMessage>,
  ) => {
    if (event.data?.type === "workflow-edit-session-lock-changed") {
      listener();
    }
  };
  const handleStorage = (event: StorageEvent) => {
    if (event.key?.startsWith(WORKFLOW_EDIT_SESSION_LOCK_KEY_PREFIX)) {
      listener();
    }
  };
  channel?.addEventListener("message", handleBroadcastMessage);
  window.addEventListener("storage", handleStorage);
  return () => {
    workflowEditLockMutationListeners.delete(listener);
    channel?.removeEventListener("message", handleBroadcastMessage);
    window.removeEventListener("storage", handleStorage);
  };
}

export function useWorkflowEditSessionLock(options: {
  enabled: boolean;
  fallbackAuthenticatedUserId?: string | null;
  taskId: string;
  taskWorkArtifactId: string | null;
}) {
  const [tabIdentity, setTabIdentity] = useState<WorkflowEditTabIdentity>(() =>
    getWorkflowEditTabIdentity(),
  );
  useEffect(() => {
    setTabIdentity(beginWorkflowEditTabInstanceHandshake());
    const unsubscribe = subscribeWorkflowEditTabIdentity(() => {
      setTabIdentity(getWorkflowEditTabIdentity());
    });
    return unsubscribe;
  }, []);
  const tabInstanceId = tabIdentity.tabInstanceId;
  const tabRuntimeId = tabIdentity.tabRuntimeId;
  const serverLeaseAcquiredAtRef = useRef<string | null>(null);
  const serverLeaseGenerationRef = useRef<number | null>(null);
  const identity = useMemo<WorkflowEditSessionLockIdentity | null>(() => {
    if (!options.enabled || !tabIdentity.handshakeSettled) {
      return null;
    }
    const clientIdentity = ensureClientIdentity();
    const authenticatedUserId =
      clientIdentity.authenticatedUserId ?? options.fallbackAuthenticatedUserId ?? null;
    if (!authenticatedUserId || !options.taskWorkArtifactId) {
      return null;
    }
    return {
      authenticatedUserId,
      clientDeviceId: clientIdentity.clientDeviceId,
      clientSessionId: clientIdentity.clientSessionId,
      taskId: options.taskId,
      taskWorkArtifactId: options.taskWorkArtifactId,
    };
  }, [
    options.enabled,
    options.fallbackAuthenticatedUserId,
    options.taskId,
    options.taskWorkArtifactId,
    tabIdentity.handshakeSettled,
  ]);
  const readState = useCallback(
    () =>
      getWorkflowEditSessionLockState({
        allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
        identity,
        tabInstanceId,
        tabRuntimeId,
      }),
    [identity, tabIdentity.handshakeSettled, tabInstanceId, tabRuntimeId],
  );
  const [state, setState] = useState<WorkflowEditSessionLockState>(() => readState());
  const [serverLeaseState, setServerLeaseState] = useState<WorkflowEditServerLeaseState>({
    error: null,
    leaseGeneration: null,
    status: identity ? "pending" : "disabled",
  });
  const refresh = useCallback(() => {
    if (!identity) {
      setState(readState());
      return;
    }
    const nextState = readState();
    if (nextState.status === "available" || nextState.status === "stale") {
      setState(
        acquireWorkflowEditSessionLock({
          allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
          identity,
          tabInstanceId,
          tabRuntimeId,
        }),
      );
      return;
    }
    setState(nextState);
  }, [
    identity,
    readState,
    tabIdentity.handshakeSettled,
    tabInstanceId,
    tabRuntimeId,
  ]);

  useEffect(() => {
    setState(readState());
  }, [readState]);

  useEffect(() => {
    serverLeaseAcquiredAtRef.current = null;
    serverLeaseGenerationRef.current = null;
    setServerLeaseState({
      error: null,
      leaseGeneration: null,
      status: identity ? "pending" : "disabled",
    });
  }, [identity]);

  useEffect(() => {
    if (!identity) {
      return;
    }
    setState(
      acquireWorkflowEditSessionLock({
        allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
        identity,
        tabInstanceId,
        tabRuntimeId,
      }),
    );
    const heartbeatInterval = window.setInterval(() => {
      setState(
        heartbeatWorkflowEditSessionLock({
          allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
          identity,
          tabInstanceId,
          tabRuntimeId,
        }),
      );
    }, WORKFLOW_EDIT_SESSION_LOCK_HEARTBEAT_MS);
    const stalePollInterval = window.setInterval(refresh, WORKFLOW_EDIT_SESSION_LOCK_STALE_POLL_MS);
    const unsubscribe = subscribeWorkflowEditSessionLock(refresh);
    return () => {
      window.clearInterval(heartbeatInterval);
      window.clearInterval(stalePollInterval);
      unsubscribe();
      releaseWorkflowEditSessionLock({
        allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
        identity,
        tabInstanceId,
        tabRuntimeId,
      });
    };
  }, [identity, refresh, tabIdentity.handshakeSettled, tabInstanceId, tabRuntimeId]);

  const serverLeasePayload = useMemo(() => {
    if (!identity) {
      return null;
    }
    return {
      client_device_id: identity.clientDeviceId,
      client_session_id: identity.clientSessionId,
      tab_instance_id: tabInstanceId,
      task_work_artifact_id: identity.taskWorkArtifactId,
    };
  }, [identity, tabInstanceId]);

  const applyServerLeaseResponse = useCallback(
    (response: {
      lease: {
        acquired_at?: string | null;
        is_current_owner: boolean;
        is_expired: boolean;
        lease_generation?: number | null;
      } | null;
      task_work_artifact_id: string;
    }) => {
      const leaseGeneration =
        typeof response.lease?.lease_generation === "number"
          ? response.lease.lease_generation
          : null;
      if (
        response.task_work_artifact_id === identity?.taskWorkArtifactId &&
        response.lease?.is_current_owner &&
        !response.lease.is_expired &&
        leaseGeneration !== null
      ) {
        serverLeaseAcquiredAtRef.current = response.lease.acquired_at ?? null;
        serverLeaseGenerationRef.current = leaseGeneration;
        setServerLeaseState({
          error: null,
          leaseGeneration,
          status: "owned",
        });
        return true;
      }
      serverLeaseAcquiredAtRef.current = null;
      serverLeaseGenerationRef.current = null;
      setServerLeaseState({
        error:
          response.lease?.is_current_owner && leaseGeneration === null
            ? "Study App could not verify the edit lease generation. The task is read-only until ownership can be confirmed."
            : "This task is currently being edited in another active tab, browser, or device.",
        leaseGeneration: null,
        status: response.lease?.is_current_owner ? "failed" : "blocked",
      });
      return false;
    },
    [identity?.taskWorkArtifactId],
  );

  const applyServerLeaseError = useCallback((error: unknown) => {
    const blocked = error instanceof ApiError && error.status === 409;
    const errorMessage = serverLeaseErrorMessage(error);
    setServerLeaseState((current) => {
      if (current.status === "owned" && !blocked && isTransientServerLeaseError(error)) {
        return {
          error: errorMessage,
          leaseGeneration: current.leaseGeneration,
          status: "owned",
        };
      }
      serverLeaseGenerationRef.current = null;
      return {
        error: errorMessage,
        leaseGeneration: null,
        status: blocked ? "blocked" : "failed",
      };
    });
  }, []);

  useEffect(() => {
    if (!identity || !serverLeasePayload || state.status !== "owned") {
      serverLeaseAcquiredAtRef.current = null;
      serverLeaseGenerationRef.current = null;
      return;
    }
    cancelPendingServerLeaseRelease(identity.taskId, serverLeasePayload);
    let cancelled = false;
    let renewInterval: number | null = null;
    const syncServerLease = async (mode: "acquire" | "renew") => {
      try {
        const leaseGeneration = serverLeaseGenerationRef.current;
        const response =
          mode === "renew" && leaseGeneration !== null
            ? await renewTaskEditLease(identity.taskId, {
                ...serverLeasePayload,
                lease_generation: leaseGeneration,
              })
            : await acquireTaskEditLease(identity.taskId, serverLeasePayload);
        if (!cancelled) {
          applyServerLeaseResponse(response);
        }
        return;
      } catch (error) {
        if (mode === "renew") {
          try {
            const response = await acquireTaskEditLease(identity.taskId, serverLeasePayload);
            if (!cancelled) {
              applyServerLeaseResponse(response);
            }
            return;
          } catch (acquireError) {
            if (!cancelled) {
              applyServerLeaseError(acquireError);
            }
            return;
          }
        }
        if (!cancelled) {
          applyServerLeaseError(error);
        }
      }
    };
    const acquireAndRenew = async () => {
      setServerLeaseState({
        error: null,
        leaseGeneration: null,
        status: "pending",
      });
      await syncServerLease("acquire");
      renewInterval = window.setInterval(() => {
        void syncServerLease("renew");
      }, WORKFLOW_EDIT_SERVER_LEASE_RENEW_MS);
    };
    void acquireAndRenew();
    return () => {
      cancelled = true;
      if (renewInterval !== null) {
        window.clearInterval(renewInterval);
      }
      if (serverLeaseAcquiredAtRef.current) {
        const leaseGeneration = serverLeaseGenerationRef.current;
        if (leaseGeneration === null) {
          return;
        }
        scheduleServerLeaseRelease(identity.taskId, {
          ...serverLeasePayload,
          lease_acquired_at: serverLeaseAcquiredAtRef.current,
          lease_generation: leaseGeneration,
        });
      }
    };
  }, [
    applyServerLeaseError,
    applyServerLeaseResponse,
    identity,
    serverLeasePayload,
    state.status,
  ]);

  const takeOver = useCallback(() => {
    if (!identity) {
      return;
    }
    const nextState = acquireWorkflowEditSessionLock({
      allowSameTabInstanceLockRecovery: tabIdentity.handshakeSettled,
      force: true,
      identity,
      tabInstanceId,
      tabRuntimeId,
    });
    setState(nextState);
    if (!serverLeasePayload || nextState.status !== "owned") {
      return;
    }
    setServerLeaseState({
      error: null,
      leaseGeneration: null,
      status: "pending",
    });
    void takeoverTaskEditLease(identity.taskId, {
      ...serverLeasePayload,
      takeover_reason: "User explicitly took over editing from the workflow UI.",
    })
      .then(applyServerLeaseResponse)
      .catch(applyServerLeaseError);
  }, [
    applyServerLeaseError,
    applyServerLeaseResponse,
    identity,
    serverLeasePayload,
    tabInstanceId,
    tabRuntimeId,
    tabIdentity.handshakeSettled,
  ]);

  const serverCanEdit =
    serverLeaseState.status === "disabled" || serverLeaseState.status === "owned";
  const canEdit = state.status === "owned" && state.canEdit && serverCanEdit;
  const canTakeOver =
    state.canTakeOver ||
    (state.status === "owned" && serverLeaseState.status === "blocked");

  const leaseIdentity =
    serverLeasePayload &&
    serverLeaseState.status === "owned" &&
    serverLeaseState.leaseGeneration !== null
      ? {
          ...serverLeasePayload,
          lease_generation: serverLeaseState.leaseGeneration,
        }
      : null;

  return {
    ...state,
    canEdit,
    canTakeOver,
    serverLeaseError: serverLeaseState.error,
    leaseIdentity,
    serverLeaseStatus: serverLeaseState.status,
    takeOver,
  };
}
