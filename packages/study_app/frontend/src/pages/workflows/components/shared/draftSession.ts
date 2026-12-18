import type { TaskContextResponse } from "../../../../api/workflows";
import type { DraftState } from "../workflowTypes";
import { requireCurrentWorkArtifact } from "./currentWorkArtifact";

export type DraftSessionContextInput = {
  draft: {
    draft_version: number;
  } | null;
  current_work_artifact: Pick<
    NonNullable<TaskContextResponse["current_work_artifact"]>,
    "id" | "draft_version" | "final_version" | "task_step"
  > | null;
  task: Pick<
    TaskContextResponse["task"],
    | "id"
    | "status"
    | "assignee_user_id"
  >;
};

export type DraftSessionIdentity = {
  taskId: string;
  draftVersion: number;
  finalVersion: number;
  draftPresent: boolean;
  taskWorkArtifactId: string | null;
  taskStep: string;
  status: string;
  assigneeUserId: string | null;
  sessionKey: string;
};

export type DraftServerSnapshot = {
  taskId: string;
  taskDraftVersion: number;
  taskFinalVersion: number;
  draftPresent: boolean;
  taskWorkArtifactId: string | null;
  sessionKey: string;
};

export type DraftCacheOwner = {
  authenticatedUserId: string | null;
  clientDeviceId: string;
  clientSessionId: string;
};

export type DraftSessionCacheEnvelope = {
  schemaVersion: 4;
  savedAt: number;
  owner: DraftCacheOwner;
  session: DraftSessionIdentity;
  draft: DraftState;
};

export function buildDraftSessionKey(identity: Omit<DraftSessionIdentity, "sessionKey">) {
  return [
    identity.taskId,
    identity.draftVersion,
    identity.finalVersion,
    identity.draftPresent ? "draft" : "no-draft",
    identity.taskWorkArtifactId ?? "no-work-artifact",
    identity.taskStep,
    identity.status,
    identity.assigneeUserId ?? "unassigned",
  ].join(":");
}

export function buildDraftSessionIdentity(
  taskContext: DraftSessionContextInput,
): DraftSessionIdentity {
  const { task } = taskContext;
  const currentWorkArtifact = requireCurrentWorkArtifact(taskContext);
  const identity = {
    taskId: task.id,
    draftVersion: currentWorkArtifact.draft_version,
    finalVersion: currentWorkArtifact.final_version,
    draftPresent: Boolean(taskContext.draft),
    taskWorkArtifactId: currentWorkArtifact.id,
    taskStep: currentWorkArtifact.task_step,
    status: task.status,
    assigneeUserId: task.assignee_user_id ?? null,
  };
  return {
    ...identity,
    sessionKey: buildDraftSessionKey(identity),
  };
}

export function buildDraftServerSnapshot(
  taskContext: DraftSessionContextInput,
): DraftServerSnapshot {
  const identity = buildDraftSessionIdentity(taskContext);
  return {
    taskId: identity.taskId,
    taskDraftVersion: identity.draftVersion,
    taskFinalVersion: identity.finalVersion,
    draftPresent: identity.draftPresent,
    taskWorkArtifactId: identity.taskWorkArtifactId,
    sessionKey: identity.sessionKey,
  };
}

export function rebaseDraftSessionAfterSave(
  identity: DraftSessionIdentity | null,
  snapshot: DraftServerSnapshot | null,
  draftVersion: number,
): {
  identity: DraftSessionIdentity | null;
  snapshot: DraftServerSnapshot | null;
} {
  const nextIdentity = identity
    ? {
        ...identity,
        draftVersion,
        draftPresent: true,
      }
    : null;
  const identityWithKey = nextIdentity
    ? {
        ...nextIdentity,
        sessionKey: buildDraftSessionKey(nextIdentity),
      }
    : null;
  const nextSnapshot = snapshot
    ? {
        ...snapshot,
        taskDraftVersion: draftVersion,
        draftPresent: true,
        taskWorkArtifactId: identityWithKey?.taskWorkArtifactId ?? snapshot.taskWorkArtifactId,
        sessionKey: identityWithKey?.sessionKey ?? snapshot.sessionKey,
      }
    : null;
  return {
    identity: identityWithKey,
    snapshot: nextSnapshot,
  };
}

export function sameDraftSessionIdentity(
  left: DraftSessionIdentity | null,
  right: DraftSessionIdentity | null,
) {
  if (!left || !right) {
    return left === right;
  }
  return (
    left.taskId === right.taskId &&
    left.draftVersion === right.draftVersion &&
    left.finalVersion === right.finalVersion &&
    left.draftPresent === right.draftPresent &&
    left.taskWorkArtifactId === right.taskWorkArtifactId &&
    left.taskStep === right.taskStep &&
    left.status === right.status &&
    left.assigneeUserId === right.assigneeUserId &&
    left.sessionKey === right.sessionKey
  );
}

export function draftSessionStorageKey(identity: DraftSessionIdentity) {
  return `study_app:draft-session:${identity.sessionKey}`;
}
