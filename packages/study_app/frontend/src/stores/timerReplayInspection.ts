import { ApiError } from "../api/client";
import { getTaskContext } from "../api/workflows";

export type TimerReplayBlockReason =
  | "artifact_mismatch"
  | "missing_task"
  | "missing_task_work_artifact"
  | "obsolete_task_work_artifact";

export type TimerReplayTarget = {
  taskId: string;
  taskWorkArtifactId: string | null | undefined;
};

export type TimerReplayTargetInspection =
  | { kind: "current_active" }
  | { kind: "context_unavailable" }
  | {
      kind: "blocked";
      blockReason: TimerReplayBlockReason;
      lastError: string;
    };

export type TimerReplayTargetInspector = (
  target: TimerReplayTarget,
) => Promise<TimerReplayTargetInspection>;

type TaskContext = Awaited<ReturnType<typeof getTaskContext>>;
type TimerReplayContextResult =
  | { kind: "available"; context: TaskContext }
  | { kind: "missing_task"; lastError: string }
  | { kind: "unavailable" };

function contextUnavailableResult(error: unknown): TimerReplayContextResult {
  if (
    error instanceof ApiError &&
    (error.status === 403 || error.status === 404 || error.status === 410)
  ) {
    return {
      kind: "missing_task",
      lastError:
        error.detail ||
        "Timer event targets a task that is no longer available on the server.",
    };
  }
  return { kind: "unavailable" };
}

export function createTimerReplayTargetInspector(): TimerReplayTargetInspector {
  const contextByTaskId = new Map<string, Promise<TimerReplayContextResult>>();
  return async (target) => {
    if (!target.taskWorkArtifactId) {
      return missingTimerReplayArtifactInspection();
    }
    let contextPromise = contextByTaskId.get(target.taskId);
    if (!contextPromise) {
      contextPromise = getTaskContext(target.taskId).then(
        (context) => ({ kind: "available", context }) satisfies TimerReplayContextResult,
        contextUnavailableResult,
      );
      contextByTaskId.set(target.taskId, contextPromise);
    }
    return inspectTimerReplayTarget(target, contextPromise);
  };
}

export async function inspectTimerReplayTargetUncached(
  target: TimerReplayTarget,
): Promise<TimerReplayTargetInspection> {
  if (!target.taskWorkArtifactId) {
    return missingTimerReplayArtifactInspection();
  }
  return inspectTimerReplayTarget(
    target,
    getTaskContext(target.taskId).then(
      (context) => ({ kind: "available", context }) satisfies TimerReplayContextResult,
      contextUnavailableResult,
    ),
  );
}

async function inspectTimerReplayTarget(
  target: TimerReplayTarget,
  contextPromise: Promise<TimerReplayContextResult>,
): Promise<TimerReplayTargetInspection> {
  const taskWorkArtifactId = target.taskWorkArtifactId;
  if (!taskWorkArtifactId) {
    return missingTimerReplayArtifactInspection();
  }
  const contextResult = await contextPromise;
  if (contextResult.kind === "unavailable") {
    return { kind: "context_unavailable" };
  }
  if (contextResult.kind === "missing_task") {
    return {
      kind: "blocked",
      blockReason: "missing_task",
      lastError: contextResult.lastError,
    };
  }
  const context = contextResult.context;
  const currentWorkArtifact = context.current_work_artifact;
  if (context.task.id !== target.taskId || currentWorkArtifact === null) {
    return {
      kind: "blocked",
      blockReason: "obsolete_task_work_artifact",
      lastError:
        "Timer event targets a workflow artifact, but the server no longer has an active work artifact for this task.",
    };
  }
  if (currentWorkArtifact.id !== taskWorkArtifactId) {
    return {
      kind: "blocked",
      blockReason: "artifact_mismatch",
      lastError: `Timer event targets workflow artifact ${taskWorkArtifactId}, but the active server artifact is ${currentWorkArtifact.id}.`,
    };
  }
  if (currentWorkArtifact.status !== "active") {
    return {
      kind: "blocked",
      blockReason: "obsolete_task_work_artifact",
      lastError: `Timer event targets workflow artifact ${taskWorkArtifactId}, but that artifact is no longer active on the server.`,
    };
  }
  return { kind: "current_active" };
}

function missingTimerReplayArtifactInspection(): TimerReplayTargetInspection {
  return {
    kind: "blocked",
    blockReason: "missing_task_work_artifact",
    lastError: "Timer event is missing a task work artifact and cannot be safely replayed.",
  };
}
