import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  createTaskTimerActivityId,
  flushTaskTimerEventQueue,
  sendOrQueueTaskTimerEvent,
} from "../stores/taskTimerEventQueue";
import { sessionBrowserStorage } from "../browserStorage";
import type { TaskTimingEvidence } from "../timingEvidence";
import type { RecordTaskActivityPayload, TaskEditLeaseIdentityPayload } from "../api/requestTypes";
import {
  TASK_TIMER_AUTO_RESUME_REASONS,
  TASK_TIMER_HEARTBEAT_INTERVAL_MS,
  TASK_TIMER_IDLE_TIMEOUT_MS,
  TASK_TIMER_MOUSEMOVE_THROTTLE_MS,
  TASK_TIMER_MOUNT_POLICIES,
  type TaskTimerMountPolicy,
  type TaskTimerState,
  shouldStartTimerOnMount,
} from "./taskTimerPolicy";

type ActivityEvent =
  | "TASK_HEARTBEAT"
  | "TASK_STARTED"
  | "TASK_PAUSED"
  | "TASK_RESUMED"
  | "QUESTIONNAIRE_STARTED";

type TaskTimerOptions = {
  trackingEnabled?: boolean;
  interactionEnabled?: boolean;
  elapsedTimerAnchorAt?: string | null;
  openedAt?: string | null;
  startedAt?: string | null;
  questionnaireStartedAt?: string | null;
  taskWorkArtifactId?: string | null;
  leaseIdentity?: TaskEditLeaseIdentityPayload | null;
  wallClockEnabled?: boolean;
  mountPolicy?: TaskTimerMountPolicy;
  timingEvidence?: TaskTimingEvidence | null;
  timingStepKey?: string | null;
  timerState?: TaskTimerState | null;
};

type TimerSnapshot = {
  rawElapsedSeconds: number;
  systemActiveSeconds: number;
};

type TaskTimerActivityPayload = RecordTaskActivityPayload & {
  lease_identity: TaskEditLeaseIdentityPayload;
};

const TIMING_STEP_KEY_MAX_LENGTH = 80;

const SERVER_OPENED_AT_FUTURE_SKEW_MS = 5_000;
const CLIENT_AUTHORED_TASK_START_PREFIX =
  "study-app:task-timer:client-authored-start:v1";
const SERVER_START_TIMING_EVIDENCE_CONTRACTS = new Set([
  "legacy_exported_server_start_v1",
  "legacy_server_start_accepted_v1",
]);

function usableServerWallClockAnchor(parsedOpenedAt: number) {
  return Number.isFinite(parsedOpenedAt) && parsedOpenedAt <= Date.now() + SERVER_OPENED_AT_FUTURE_SKEW_MS;
}

function fallbackWallClockAnchor(rawSeconds: number, activeSeconds: number) {
  return Date.now() - Math.max(rawSeconds, activeSeconds, 0) * 1000;
}

function clientAuthoredTaskStartStorageKey(
  taskId: string | undefined,
  taskWorkArtifactId: string | null,
) {
  if (!taskId || !taskWorkArtifactId) {
    return null;
  }
  return `${CLIENT_AUTHORED_TASK_START_PREFIX}:${taskId}:${taskWorkArtifactId}`;
}

function readClientAuthoredTaskStartedLocally(
  taskId: string | undefined,
  taskWorkArtifactId: string | null,
) {
  const key = clientAuthoredTaskStartStorageKey(taskId, taskWorkArtifactId);
  if (!key) {
    return false;
  }
  return sessionBrowserStorage.getString(key) === "1";
}

function markClientAuthoredTaskStartedLocally(
  taskId: string | undefined,
  taskWorkArtifactId: string | null,
) {
  const key = clientAuthoredTaskStartStorageKey(taskId, taskWorkArtifactId);
  if (!key) {
    return;
  }
  sessionBrowserStorage.setString(key, "1");
}

function normalizeTimingStepKey(value: string | null | undefined) {
  if (typeof value !== "string") {
    return null;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 && trimmed.length <= TIMING_STEP_KEY_MAX_LENGTH
    ? trimmed
    : null;
}

function hasClientAuthoredTaskStartEvidence(options: {
  initialActiveSeconds: number;
  startedAt: string | null;
  taskId: string | undefined;
  taskWorkArtifactId: string | null;
  timingEvidence: TaskTimingEvidence | null | undefined;
}) {
  if (options.timingEvidence?.has_client_authored_task_started === true) {
    return true;
  }
  if (
    options.timingEvidence?.contract
    && SERVER_START_TIMING_EVIDENCE_CONTRACTS.has(options.timingEvidence.contract)
  ) {
    return true;
  }
  if (readClientAuthoredTaskStartedLocally(options.taskId, options.taskWorkArtifactId)) {
    return true;
  }
  if (options.timingEvidence !== undefined) {
    return false;
  }
  return Boolean(options.startedAt) || options.initialActiveSeconds > 0;
}

export function useTaskTimer(
  taskId: string | undefined,
  initialRawSeconds = 0,
  initialActiveSeconds = 0,
  options: TaskTimerOptions = {},
) {
  const {
    trackingEnabled = true,
    interactionEnabled = trackingEnabled,
    elapsedTimerAnchorAt = null,
    openedAt = null,
    startedAt = null,
    questionnaireStartedAt = null,
    taskWorkArtifactId = null,
    leaseIdentity = null,
    wallClockEnabled = trackingEnabled,
    mountPolicy = TASK_TIMER_MOUNT_POLICIES.MANUAL,
    timingEvidence,
    timingStepKey = null,
    timerState = "not_started",
  } = options;
  const normalizedTimingStepKey = normalizeTimingStepKey(timingStepKey);
  const [rawElapsedSeconds, setRawElapsedSeconds] = useState(initialRawSeconds);
  const [systemActiveSeconds, setSystemActiveSeconds] = useState(initialActiveSeconds);
  const [isRunning, setIsRunning] = useState(false);
  const [isSuspended, setIsSuspended] = useState(false);
  const lastActiveTickRef = useRef<number | null>(null);
  const scheduledPauseTimerRef = useRef<number | null>(null);
  const visibleIdleTimerRef = useRef<number | null>(null);
  const lastMouseMoveTouchRef = useRef<number | null>(null);
  const questionnaireStartedRef = useRef(false);
  const hasStartedRef = useRef(false);
  const totalAnchorRef = useRef<number | null>(null);
  const currentTaskIdRef = useRef<string | undefined>(taskId);
  const currentTaskWorkArtifactIdRef = useRef<string | null>(taskWorkArtifactId);
  const rawElapsedRef = useRef(initialRawSeconds);
  const activeSecondsRef = useRef(initialActiveSeconds);
  const isRunningRef = useRef(false);
  const isSuspendedRef = useRef(false);
  const autoResumeEligibleRef = useRef(false);
  const pauseInFlightRef = useRef(false);
  const resumeInFlightRef = useRef(false);
  const autoStartAttemptedRef = useRef(false);
  const serverSessionOpenRef = useRef(false);
  const manualPauseActiveRef = useRef(false);
  const suspendedResumePendingRef = useRef(false);
  const blockedInteractionPendingRef = useRef(false);
  const terminalExitCommittedRef = useRef(false);
  const terminalActionSuspendedRef = useRef(false);
  const isWindowBlurredRef = useRef(false);
  const openedAtSourceRef = useRef<"server" | "fallback">("fallback");
  const openedAtRebasedRef = useRef(false);
  const timingStepKeyRef = useRef<string | null>(normalizedTimingStepKey);
  const pauseRef = useRef<(metadata?: Record<string, unknown>) => Promise<void>>(async () => undefined);
  const resumeRef = useRef<(metadata?: Record<string, unknown>) => Promise<void>>(async () => undefined);
  const enqueueActivityWriteRef = useRef<(
    eventType: ActivityEvent,
    metadata?: Record<string, unknown>,
    snapshot?: TimerSnapshot,
  ) => Promise<void>>(async () => undefined);
  const activityQueueRef = useRef<Promise<void>>(Promise.resolve());
  const activityGenerationRef = useRef(0);

  const commitTimerMutation = useCallback((mutation: {
    rawElapsedSeconds?: number;
    systemActiveSeconds?: number;
    isRunning?: boolean;
    isSuspended?: boolean;
    lastActiveTick?: number | null;
    autoResumeEligible?: boolean;
    pauseInFlight?: boolean;
    resumeInFlight?: boolean;
    suspendedResumePending?: boolean;
    blockedInteractionPending?: boolean;
    terminalExitCommitted?: boolean;
  }) => {
    if (mutation.rawElapsedSeconds !== undefined) {
      rawElapsedRef.current = mutation.rawElapsedSeconds;
      setRawElapsedSeconds(mutation.rawElapsedSeconds);
    }
    if (mutation.systemActiveSeconds !== undefined) {
      activeSecondsRef.current = mutation.systemActiveSeconds;
      setSystemActiveSeconds(mutation.systemActiveSeconds);
    }
    if (mutation.isRunning !== undefined) {
      isRunningRef.current = mutation.isRunning;
      setIsRunning(mutation.isRunning);
      if (!mutation.isRunning && mutation.lastActiveTick === undefined) {
        lastActiveTickRef.current = null;
      }
    }
    if (mutation.isSuspended !== undefined) {
      isSuspendedRef.current = mutation.isSuspended;
      setIsSuspended(mutation.isSuspended);
    }
    if (mutation.lastActiveTick !== undefined) {
      lastActiveTickRef.current = mutation.lastActiveTick;
    }
    if (mutation.autoResumeEligible !== undefined) {
      autoResumeEligibleRef.current = mutation.autoResumeEligible;
    }
    if (mutation.pauseInFlight !== undefined) {
      pauseInFlightRef.current = mutation.pauseInFlight;
    }
    if (mutation.resumeInFlight !== undefined) {
      resumeInFlightRef.current = mutation.resumeInFlight;
    }
    if (mutation.suspendedResumePending !== undefined) {
      suspendedResumePendingRef.current = mutation.suspendedResumePending;
    }
    if (mutation.blockedInteractionPending !== undefined) {
      blockedInteractionPendingRef.current = mutation.blockedInteractionPending;
    }
    if (mutation.terminalExitCommitted !== undefined) {
      terminalExitCommittedRef.current = mutation.terminalExitCommitted;
    }
  }, []);

  const currentSnapshot = useCallback((): TimerSnapshot => {
    const systemActiveSeconds = activeSecondsRef.current;
    return {
      rawElapsedSeconds: Math.max(rawElapsedRef.current, systemActiveSeconds),
      systemActiveSeconds,
    };
  }, []);

  const advanceActivityGeneration = useCallback(() => {
    activityGenerationRef.current += 1;
    activityQueueRef.current = Promise.resolve();
  }, []);

  const metadataWithTimingStep = useCallback(
    (metadata: Record<string, unknown>) => {
      const stepKey = timingStepKeyRef.current;
      if (!stepKey || metadata.timing_step_key !== undefined) {
        return metadata;
      }
      return {
        ...metadata,
        timing_step_key: stepKey,
      };
    },
    [],
  );

  const clearScheduledPause = useCallback(() => {
    if (scheduledPauseTimerRef.current) {
      window.clearTimeout(scheduledPauseTimerRef.current);
      scheduledPauseTimerRef.current = null;
    }
  }, []);

  const clearVisibleIdlePause = useCallback(() => {
    if (visibleIdleTimerRef.current) {
      window.clearTimeout(visibleIdleTimerRef.current);
      visibleIdleTimerRef.current = null;
    }
  }, []);

  const clearAllPauseTimers = useCallback(() => {
    clearScheduledPause();
    clearVisibleIdlePause();
  }, [clearScheduledPause, clearVisibleIdlePause]);

  const hardStopLocalTracking = useCallback((clearServerSession = false) => {
    clearAllPauseTimers();
    commitTimerMutation({
      isRunning: false,
      isSuspended: false,
      autoResumeEligible: false,
      pauseInFlight: false,
      resumeInFlight: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
    });
    if (clearServerSession) {
      serverSessionOpenRef.current = false;
    }
    terminalActionSuspendedRef.current = false;
    manualPauseActiveRef.current = false;
    advanceActivityGeneration();
  }, [advanceActivityGeneration, clearAllPauseTimers, commitTimerMutation]);

  const enqueueActivityWrite = useCallback(async (
    eventType: ActivityEvent,
    metadata: Record<string, unknown> = {},
    snapshot = currentSnapshot(),
  ) => {
    if (!taskId || !taskWorkArtifactId || !leaseIdentity || terminalExitCommittedRef.current) {
      return;
    }
    const generation = activityGenerationRef.current;
    const queued = activityQueueRef.current
      .catch(() => undefined)
      .then(async () => {
        if (
          generation !== activityGenerationRef.current ||
          !taskId ||
          !taskWorkArtifactId ||
          !leaseIdentity
        ) {
          return;
        }
        const payload: TaskTimerActivityPayload = {
          event_type: eventType,
          task_work_artifact_id: taskWorkArtifactId,
          raw_elapsed_seconds: snapshot.rawElapsedSeconds,
          system_active_seconds: snapshot.systemActiveSeconds,
          metadata: metadataWithTimingStep(metadata),
          activity_id: createTaskTimerActivityId(),
          lease_identity: leaseIdentity,
        };
        await sendOrQueueTaskTimerEvent(taskId, payload);
      });
    activityQueueRef.current = queued.catch((error) => {
      console.error(`Active timer ${eventType.toLowerCase()} write failed.`, error);
    });
    await activityQueueRef.current;
  }, [currentSnapshot, leaseIdentity, metadataWithTimingStep, taskId, taskWorkArtifactId]);

  useEffect(() => {
    enqueueActivityWriteRef.current = enqueueActivityWrite;
  }, [enqueueActivityWrite]);

  useEffect(() => {
    const previousStepKey = timingStepKeyRef.current;
    if (previousStepKey === normalizedTimingStepKey) {
      return;
    }
    if (
      trackingEnabled &&
      taskId &&
      taskWorkArtifactId &&
      isRunningRef.current &&
      previousStepKey
    ) {
      void enqueueActivityWriteRef.current("TASK_HEARTBEAT", {
        next_timing_step_key: normalizedTimingStepKey,
        reason: "timing_step_boundary",
        timer_event: "step_boundary",
        timing_step_key: previousStepKey,
      });
    }
    timingStepKeyRef.current = normalizedTimingStepKey;
  }, [normalizedTimingStepKey, taskId, taskWorkArtifactId, trackingEnabled]);

  useEffect(() => {
    const parsedElapsedTimerAnchorAt = elapsedTimerAnchorAt
      ? Date.parse(elapsedTimerAnchorAt)
      : Number.NaN;
    const parsedOpenedAt = openedAt ? Date.parse(openedAt) : Number.NaN;
    const preferredServerAnchor = Number.isFinite(parsedElapsedTimerAnchorAt)
      ? parsedElapsedTimerAnchorAt
      : parsedOpenedAt;
    const nextAnchor = usableServerWallClockAnchor(preferredServerAnchor)
      ? preferredServerAnchor
      : fallbackWallClockAnchor(initialRawSeconds, initialActiveSeconds);
    const taskChanged =
      currentTaskIdRef.current !== taskId ||
      currentTaskWorkArtifactIdRef.current !== taskWorkArtifactId ||
      totalAnchorRef.current === null;
    if (taskChanged) {
      currentTaskIdRef.current = taskId;
      currentTaskWorkArtifactIdRef.current = taskWorkArtifactId;
      advanceActivityGeneration();
      commitTimerMutation({
        rawElapsedSeconds: Math.max(initialRawSeconds, initialActiveSeconds),
        systemActiveSeconds: initialActiveSeconds,
        isRunning: false,
        isSuspended: false,
        autoResumeEligible: false,
        pauseInFlight: false,
        resumeInFlight: false,
        suspendedResumePending: false,
        blockedInteractionPending: false,
        terminalExitCommitted: false,
      });
      totalAnchorRef.current = nextAnchor;
      openedAtSourceRef.current = usableServerWallClockAnchor(preferredServerAnchor)
        ? "server"
        : "fallback";
      openedAtRebasedRef.current = false;
      hasStartedRef.current = hasClientAuthoredTaskStartEvidence({
        initialActiveSeconds,
        startedAt,
        taskId,
        taskWorkArtifactId,
        timingEvidence,
      });
      questionnaireStartedRef.current = Boolean(questionnaireStartedAt);
      autoStartAttemptedRef.current = false;
      serverSessionOpenRef.current = false;
      manualPauseActiveRef.current = false;
      return;
    }
    const nextRawElapsed = Math.max(rawElapsedRef.current, initialRawSeconds, activeSecondsRef.current);
    if (nextRawElapsed !== rawElapsedRef.current) {
      commitTimerMutation({ rawElapsedSeconds: nextRawElapsed });
    }
    const nextActiveSeconds = Math.max(activeSecondsRef.current, initialActiveSeconds);
    if (nextActiveSeconds !== activeSecondsRef.current) {
      commitTimerMutation({ systemActiveSeconds: nextActiveSeconds });
    }
    if (totalAnchorRef.current === null) {
      totalAnchorRef.current = nextAnchor;
      openedAtSourceRef.current = Number.isFinite(parsedOpenedAt) ? "server" : "fallback";
    }
    if (!hasStartedRef.current && hasClientAuthoredTaskStartEvidence({
      initialActiveSeconds,
      startedAt,
      taskId,
      taskWorkArtifactId,
      timingEvidence,
    })) {
      hasStartedRef.current = true;
    }
    if (!questionnaireStartedRef.current && questionnaireStartedAt) {
      questionnaireStartedRef.current = true;
    }
    if (
      openedAtSourceRef.current === "fallback" &&
      !openedAtRebasedRef.current &&
      usableServerWallClockAnchor(preferredServerAnchor)
    ) {
      totalAnchorRef.current = preferredServerAnchor;
      openedAtSourceRef.current = "server";
      openedAtRebasedRef.current = true;
      const rebasedElapsed = Math.max(
        rawElapsedRef.current,
        initialRawSeconds,
        activeSecondsRef.current,
        Math.floor((Date.now() - preferredServerAnchor) / 1000),
      );
      if (rebasedElapsed !== rawElapsedRef.current) {
        commitTimerMutation({ rawElapsedSeconds: rebasedElapsed });
      }
    }
  }, [
    advanceActivityGeneration,
    commitTimerMutation,
    elapsedTimerAnchorAt,
    initialActiveSeconds,
    initialRawSeconds,
    openedAt,
    questionnaireStartedAt,
    startedAt,
    taskId,
    taskWorkArtifactId,
    timingEvidence,
  ]);

  useEffect(() => {
    if (!wallClockEnabled) {
      return undefined;
    }
    const interval = window.setInterval(() => {
      const anchor = totalAnchorRef.current ?? Date.now();
      const elapsed = Math.max(
        Math.floor((Date.now() - anchor) / 1000),
        initialRawSeconds,
        activeSecondsRef.current,
      );
      if (elapsed !== rawElapsedRef.current) {
        commitTimerMutation({ rawElapsedSeconds: elapsed });
      }
    }, 1000);
    return () => window.clearInterval(interval);
  }, [commitTimerMutation, initialRawSeconds, taskId, wallClockEnabled]);

  useEffect(() => {
    if (!isRunning) {
      lastActiveTickRef.current = null;
      return;
    }
    const interval = window.setInterval(() => {
      const now = Date.now();
      const lastTick = lastActiveTickRef.current ?? now;
      const deltaSeconds = Math.max(Math.round((now - lastTick) / 1000), 1);
      const nextActiveSeconds = activeSecondsRef.current + deltaSeconds;
      commitTimerMutation({
        rawElapsedSeconds: Math.max(rawElapsedRef.current, nextActiveSeconds),
        systemActiveSeconds: nextActiveSeconds,
        lastActiveTick: now,
      });
    }, 1000);
    return () => window.clearInterval(interval);
  }, [commitTimerMutation, isRunning]);

  const armScheduledPause = useCallback((onPause: () => void) => {
    clearScheduledPause();
    scheduledPauseTimerRef.current = window.setTimeout(onPause, TASK_TIMER_IDLE_TIMEOUT_MS);
  }, [clearScheduledPause]);

  const armVisibleIdlePause = useCallback(() => {
    clearVisibleIdlePause();
    if (terminalExitCommittedRef.current || document.hidden || isWindowBlurredRef.current) {
      return;
    }
    visibleIdleTimerRef.current = window.setTimeout(() => {
      void pauseRef.current({ reason: "idle_timeout" });
    }, TASK_TIMER_IDLE_TIMEOUT_MS);
  }, [clearVisibleIdlePause]);

  const scheduleDocumentHiddenPause = useCallback(() => {
    armScheduledPause(() => {
      void pauseRef.current({ reason: "document_hidden_timeout" });
    });
  }, [armScheduledPause]);

  const scheduleWindowBlurPause = useCallback(() => {
    armScheduledPause(() => {
      void pauseRef.current({ reason: "window_blur_timeout" });
    });
  }, [armScheduledPause]);

  const silentResumeLocal = useCallback(() => {
    if (!trackingEnabled || !interactionEnabled || isRunningRef.current || terminalExitCommittedRef.current) {
      return;
    }
    commitTimerMutation({
      isRunning: true,
      isSuspended: false,
      autoResumeEligible: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
      terminalExitCommitted: false,
      lastActiveTick: Date.now(),
    });
    manualPauseActiveRef.current = false;
    armVisibleIdlePause();
  }, [armVisibleIdlePause, commitTimerMutation, interactionEnabled, trackingEnabled]);

  const pause = useCallback(async (metadata: Record<string, unknown> = {}) => {
    if (!trackingEnabled || !isRunningRef.current || pauseInFlightRef.current || terminalExitCommittedRef.current) {
      return;
    }
    clearAllPauseTimers();
    const reason = typeof metadata.reason === "string" ? metadata.reason : null;
    const snapshot = currentSnapshot();
    commitTimerMutation({
      isRunning: false,
      isSuspended: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
      autoResumeEligible: reason ? TASK_TIMER_AUTO_RESUME_REASONS.has(reason) : false,
      pauseInFlight: true,
    });
    serverSessionOpenRef.current = false;
    manualPauseActiveRef.current = reason === "manual_pause";
    try {
      await enqueueActivityWrite("TASK_PAUSED", metadata, snapshot);
    } finally {
      commitTimerMutation({ pauseInFlight: false });
    }
  }, [clearAllPauseTimers, commitTimerMutation, currentSnapshot, enqueueActivityWrite, trackingEnabled]);

  const start = useCallback(async (metadata: Record<string, unknown> = {}) => {
    if (
      !trackingEnabled ||
      !interactionEnabled ||
      !taskId ||
      !taskWorkArtifactId ||
      terminalExitCommittedRef.current ||
      terminalActionSuspendedRef.current
    ) {
      return;
    }
    if (suspendedResumePendingRef.current) {
      silentResumeLocal();
      return;
    }
    if (resumeInFlightRef.current) {
      return;
    }
    if (isRunningRef.current) {
      return;
    }
    const eventType: ActivityEvent = hasStartedRef.current ? "TASK_RESUMED" : "TASK_STARTED";
    commitTimerMutation({
      isRunning: true,
      isSuspended: false,
      autoResumeEligible: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
      terminalExitCommitted: false,
      resumeInFlight: true,
      lastActiveTick: Date.now(),
    });
    serverSessionOpenRef.current = true;
    manualPauseActiveRef.current = false;
    hasStartedRef.current = true;
    armVisibleIdlePause();
    try {
      await enqueueActivityWrite(eventType, metadata);
      if (eventType === "TASK_STARTED" && leaseIdentity) {
        markClientAuthoredTaskStartedLocally(taskId, taskWorkArtifactId);
      }
    } finally {
      commitTimerMutation({ resumeInFlight: false });
    }
  }, [
    commitTimerMutation,
    enqueueActivityWrite,
    armVisibleIdlePause,
    interactionEnabled,
    leaseIdentity,
    silentResumeLocal,
    taskId,
    taskWorkArtifactId,
    trackingEnabled,
  ]);

  const resume = useCallback(async (metadata: Record<string, unknown> = {}) => {
    await start(metadata);
  }, [start]);

  const touch = useCallback((metadata: Record<string, unknown> = { reason: "user_activity" }) => {
    if (
      !trackingEnabled ||
      terminalExitCommittedRef.current ||
      terminalActionSuspendedRef.current
    ) {
      return;
    }
    if (!interactionEnabled) {
      if (isSuspendedRef.current || suspendedResumePendingRef.current) {
        blockedInteractionPendingRef.current = true;
      }
      return;
    }
    if (!isRunningRef.current && suspendedResumePendingRef.current) {
      silentResumeLocal();
      return;
    }
    if (!isRunningRef.current && manualPauseActiveRef.current) {
      return;
    }
    if (!isRunningRef.current && (hasStartedRef.current || autoResumeEligibleRef.current)) {
      void resumeRef.current(metadata);
      return;
    }
    if (!isRunningRef.current) {
      void resumeRef.current(metadata);
      return;
    }
    clearScheduledPause();
    armVisibleIdlePause();
  }, [armVisibleIdlePause, clearScheduledPause, interactionEnabled, silentResumeLocal, trackingEnabled]);

  const markQuestionnaireStarted = useCallback(async () => {
    if (
      !trackingEnabled ||
      !taskId ||
      !taskWorkArtifactId ||
      questionnaireStartedRef.current ||
      terminalExitCommittedRef.current
    ) {
      return;
    }
    questionnaireStartedRef.current = true;
    await enqueueActivityWrite("QUESTIONNAIRE_STARTED");
  }, [enqueueActivityWrite, taskId, taskWorkArtifactId, trackingEnabled]);

  const markCurrentTimingStep = useCallback(async () => {
    if (
      !trackingEnabled ||
      !taskId ||
      !taskWorkArtifactId ||
      !isRunningRef.current ||
      terminalExitCommittedRef.current
    ) {
      return;
    }
    await enqueueActivityWrite("TASK_HEARTBEAT", {
      reason: "timing_step_checkpoint",
      timer_event: "step_checkpoint",
    });
  }, [enqueueActivityWrite, taskId, taskWorkArtifactId, trackingEnabled]);

  const flushPendingEvents = useCallback(async () => {
    await activityQueueRef.current.catch(() => undefined);
    await flushTaskTimerEventQueue({
      scope:
        taskId && taskWorkArtifactId
          ? { taskId, taskWorkArtifactId }
          : undefined,
    });
  }, [taskId, taskWorkArtifactId]);

  const stopTracking = useCallback(() => {
    clearAllPauseTimers();
    terminalActionSuspendedRef.current = false;
    commitTimerMutation({
      isRunning: false,
      isSuspended: false,
      autoResumeEligible: false,
      pauseInFlight: false,
      resumeInFlight: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
      terminalExitCommitted: true,
    });
    serverSessionOpenRef.current = false;
    manualPauseActiveRef.current = false;
  }, [clearAllPauseTimers, commitTimerMutation]);

  const suspendTrackingForTerminalSubmit = useCallback(
    (options: { finalizesWorkflow?: boolean } = {}) => {
      clearAllPauseTimers();
      terminalActionSuspendedRef.current = Boolean(options.finalizesWorkflow);
      commitTimerMutation({
        isRunning: false,
        isSuspended: false,
        autoResumeEligible: false,
        pauseInFlight: false,
        resumeInFlight: false,
        suspendedResumePending: false,
        blockedInteractionPending: false,
      });
      serverSessionOpenRef.current = false;
      manualPauseActiveRef.current = false;
    },
    [clearAllPauseTimers, commitTimerMutation],
  );

  const resumeTrackingAfterTerminalSubmitFailure = useCallback(() => {
    terminalActionSuspendedRef.current = false;
    const shouldResume = Boolean(
      trackingEnabled && interactionEnabled && taskId && taskWorkArtifactId,
    );
    commitTimerMutation({
      isRunning: shouldResume,
      isSuspended: false,
      autoResumeEligible: false,
      pauseInFlight: false,
      resumeInFlight: false,
      suspendedResumePending: false,
      blockedInteractionPending: false,
      terminalExitCommitted: false,
      lastActiveTick: shouldResume ? Date.now() : null,
    });
    serverSessionOpenRef.current = shouldResume;
    manualPauseActiveRef.current = false;
    if (shouldResume) {
      armVisibleIdlePause();
    } else {
      clearAllPauseTimers();
    }
  }, [armVisibleIdlePause, clearAllPauseTimers, commitTimerMutation, interactionEnabled, taskId, taskWorkArtifactId, trackingEnabled]);

  useEffect(() => {
    pauseRef.current = pause;
  }, [pause]);

  useEffect(() => {
    resumeRef.current = resume;
  }, [resume]);

  useEffect(() => {
    if (
      !trackingEnabled ||
      !interactionEnabled ||
      !taskId ||
      !taskWorkArtifactId ||
      autoStartAttemptedRef.current ||
      terminalActionSuspendedRef.current
    ) {
      return;
    }
    if (
      timerState === "running" &&
      (mountPolicy === TASK_TIMER_MOUNT_POLICIES.RESUME_SERVER_STARTED_TASK ||
        mountPolicy === TASK_TIMER_MOUNT_POLICIES.START_OR_RESUME)
    ) {
      autoStartAttemptedRef.current = true;
      silentResumeLocal();
      serverSessionOpenRef.current = true;
      return;
    }
    if (
      !shouldStartTimerOnMount(mountPolicy, {
        hasLocalStart: hasStartedRef.current,
        isRunning: isRunningRef.current,
        systemActiveSeconds: activeSecondsRef.current,
        timerState: timerState ?? "not_started",
      })
    ) {
      return;
    }
    autoStartAttemptedRef.current = true;
    void start().catch(() => undefined);
  }, [
    interactionEnabled,
    mountPolicy,
    silentResumeLocal,
    start,
    taskId,
    taskWorkArtifactId,
    timerState,
    trackingEnabled,
  ]);

  useEffect(() => {
    if (trackingEnabled) {
      return;
    }
    autoStartAttemptedRef.current = false;
    if (terminalExitCommittedRef.current) {
      hardStopLocalTracking(false);
      return;
    }
    hardStopLocalTracking(true);
  }, [hardStopLocalTracking, trackingEnabled]);

  useEffect(() => {
    if (!trackingEnabled || interactionEnabled || terminalExitCommittedRef.current) {
      return;
    }
    clearAllPauseTimers();
    if (!isRunningRef.current) {
      return;
    }
    commitTimerMutation({
      isRunning: false,
      isSuspended: true,
      pauseInFlight: false,
      resumeInFlight: false,
      suspendedResumePending: true,
      blockedInteractionPending: false,
    });
  }, [clearAllPauseTimers, commitTimerMutation, interactionEnabled, trackingEnabled]);

  useEffect(() => {
    if (!trackingEnabled || !interactionEnabled || !isSuspendedRef.current || terminalExitCommittedRef.current) {
      return;
    }
    commitTimerMutation({ isSuspended: false });
    if (suspendedResumePendingRef.current && blockedInteractionPendingRef.current) {
      silentResumeLocal();
      return;
    }
    blockedInteractionPendingRef.current = false;
  }, [commitTimerMutation, interactionEnabled, silentResumeLocal, trackingEnabled]);

  useEffect(() => {
    if (!trackingEnabled) {
      return undefined;
    }
    const isTimerControlEvent = (target: EventTarget | null) =>
      target instanceof Element && target.closest(".timer-icon-button") !== null;
    const scheduleHiddenPauseIfRunning = () => {
      if (!isRunningRef.current) {
        return;
      }
      scheduleDocumentHiddenPause();
    };
    const scheduleBlurPauseIfRunning = () => {
      if (!isRunningRef.current) {
        return;
      }
      scheduleWindowBlurPause();
    };
    const onVisibilityChange = () => {
      if (document.hidden) {
        clearVisibleIdlePause();
        scheduleHiddenPauseIfRunning();
        return;
      }
      clearScheduledPause();
      touch({ reason: "document_visible" });
    };
    const onFocus = () => {
      isWindowBlurredRef.current = false;
      clearScheduledPause();
      touch({ reason: "window_focus" });
    };
    const onBlur = () => {
      isWindowBlurredRef.current = true;
      clearVisibleIdlePause();
      scheduleBlurPauseIfRunning();
    };
    const onPageShow = () => {
      isWindowBlurredRef.current = false;
      clearScheduledPause();
      touch({ reason: "pageshow" });
    };
    const onPageHide = () => {
      if (!isRunningRef.current) {
        return;
      }
      void pauseRef.current({ reason: "pagehide" });
    };
    const onActivity = (event: Event) => {
      if (isTimerControlEvent(event.target)) {
        return;
      }
      touch();
    };
    const onPointerMove = (event: PointerEvent) => {
      if (event.buttons === 0 || isTimerControlEvent(event.target)) {
        return;
      }
      touch();
    };
    const onMouseMove = (event: MouseEvent) => {
      if (isTimerControlEvent(event.target)) {
        return;
      }
      const now = Date.now();
      if (
        lastMouseMoveTouchRef.current !== null &&
        now - lastMouseMoveTouchRef.current < TASK_TIMER_MOUSEMOVE_THROTTLE_MS
      ) {
        return;
      }
      lastMouseMoveTouchRef.current = now;
      touch();
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener("blur", onBlur);
    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pointerdown", onActivity, { passive: true, capture: true });
    window.addEventListener("pointermove", onPointerMove, { passive: true });
    window.addEventListener("mousedown", onActivity, { passive: true, capture: true });
    window.addEventListener("mouseup", onActivity, { passive: true });
    window.addEventListener("mousemove", onMouseMove, { passive: true });
    window.addEventListener("touchstart", onActivity, { passive: true, capture: true });
    window.addEventListener("touchmove", onActivity, { passive: true });
    document.addEventListener("click", onActivity, true);
    window.addEventListener("keydown", onActivity);
    window.addEventListener("beforeinput", onActivity);
    window.addEventListener("input", onActivity);
    window.addEventListener("change", onActivity);
    window.addEventListener("wheel", onActivity, { passive: true });
    window.addEventListener("scroll", onActivity, { passive: true });
    document.addEventListener("scroll", onActivity, { passive: true, capture: true });
    document.addEventListener("wheel", onActivity, { passive: true, capture: true });
    document.addEventListener("focusin", onActivity);
    document.addEventListener("compositionstart", onActivity);
    document.addEventListener("compositionupdate", onActivity);
    document.addEventListener("compositionend", onActivity);
    document.addEventListener("paste", onActivity, true);
    document.addEventListener("cut", onActivity, true);
    document.addEventListener("drop", onActivity, true);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("pagehide", onPageHide);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pointerdown", onActivity, true);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("mousedown", onActivity, true);
      window.removeEventListener("mouseup", onActivity);
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("touchstart", onActivity, true);
      window.removeEventListener("touchmove", onActivity);
      document.removeEventListener("click", onActivity, true);
      window.removeEventListener("keydown", onActivity);
      window.removeEventListener("beforeinput", onActivity);
      window.removeEventListener("input", onActivity);
      window.removeEventListener("change", onActivity);
      window.removeEventListener("wheel", onActivity);
      window.removeEventListener("scroll", onActivity);
      document.removeEventListener("scroll", onActivity, true);
      document.removeEventListener("wheel", onActivity, true);
      document.removeEventListener("focusin", onActivity);
      document.removeEventListener("compositionstart", onActivity);
      document.removeEventListener("compositionupdate", onActivity);
      document.removeEventListener("compositionend", onActivity);
      document.removeEventListener("paste", onActivity, true);
      document.removeEventListener("cut", onActivity, true);
      document.removeEventListener("drop", onActivity, true);
      clearAllPauseTimers();
    };
  }, [
    armVisibleIdlePause,
    clearAllPauseTimers,
    clearScheduledPause,
    clearVisibleIdlePause,
    scheduleDocumentHiddenPause,
    scheduleWindowBlurPause,
    touch,
    trackingEnabled,
  ]);

  useEffect(() => {
    if (!trackingEnabled || !taskId || !taskWorkArtifactId || !isRunning) {
      return undefined;
    }
    const interval = window.setInterval(() => {
      if (!isRunningRef.current || terminalExitCommittedRef.current) {
        return;
      }
      void enqueueActivityWrite("TASK_HEARTBEAT", {
        reason: "timer_heartbeat",
        timer_event: "heartbeat",
      });
    }, TASK_TIMER_HEARTBEAT_INTERVAL_MS);
    return () => window.clearInterval(interval);
  }, [enqueueActivityWrite, isRunning, taskId, taskWorkArtifactId, trackingEnabled]);

  useEffect(() => {
    if (!trackingEnabled || !taskId || !taskWorkArtifactId) {
      return undefined;
    }
    const flushIfReady = () => {
      if (!navigator.onLine) {
        return;
      }
      void flushTaskTimerEventQueue({
        scope: { taskId, taskWorkArtifactId },
      }).catch((error) => {
        console.error("Task timer event queue flush failed.", error);
      });
    };
    const handleVisibilityChange = () => {
      if (!document.hidden) {
        flushIfReady();
      }
    };
    window.addEventListener("online", flushIfReady);
    window.addEventListener("focus", flushIfReady);
    document.addEventListener("visibilitychange", handleVisibilityChange);
    flushIfReady();
    return () => {
      window.removeEventListener("online", flushIfReady);
      window.removeEventListener("focus", flushIfReady);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [taskId, taskWorkArtifactId, trackingEnabled]);

  useEffect(() => {
    return () => {
      if (
        !taskId ||
        !taskWorkArtifactId ||
        terminalExitCommittedRef.current ||
        !serverSessionOpenRef.current
      ) {
        return;
      }
      void enqueueActivityWriteRef.current("TASK_PAUSED", {
        reason: "view_unmounted",
      }, {
        rawElapsedSeconds: rawElapsedRef.current,
        systemActiveSeconds: activeSecondsRef.current,
      }).catch(() => undefined);
    };
  }, [taskId, taskWorkArtifactId]);

  return useMemo(
    () => ({
      rawElapsedSeconds,
      systemActiveSeconds,
      isRunning,
      isSuspended,
      start,
      pause,
      resume,
      stopTracking,
      suspendTrackingForTerminalSubmit,
      resumeTrackingAfterTerminalSubmitFailure,
      markQuestionnaireStarted,
      markCurrentTimingStep,
      flushPendingEvents,
      touch,
    }),
    [
      flushPendingEvents,
      isRunning,
      isSuspended,
      markCurrentTimingStep,
      markQuestionnaireStarted,
      pause,
      rawElapsedSeconds,
      resumeTrackingAfterTerminalSubmitFailure,
      resume,
      start,
      stopTracking,
      suspendTrackingForTerminalSubmit,
      systemActiveSeconds,
      touch,
    ],
  );
}
