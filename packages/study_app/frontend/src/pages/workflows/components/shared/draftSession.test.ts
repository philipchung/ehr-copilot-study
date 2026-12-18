import { describe, expect, it } from "vitest";

import {
  buildDraftSessionIdentity,
  type DraftSessionContextInput,
} from "./draftSession";

function buildTaskContext(
  overrides: Partial<{
    taskId: string;
    taskDraftVersion: number;
    taskFinalVersion: number;
    draftPresent: boolean;
    taskWorkArtifactId: string | null;
    taskStep: NonNullable<DraftSessionContextInput["current_work_artifact"]>["task_step"];
    status: DraftSessionContextInput["task"]["status"];
    assigneeUserId: string | null;
  }> = {},
): DraftSessionContextInput {
  const draftPresent = overrides.draftPresent ?? true;
  const taskWorkArtifactId =
    overrides.taskWorkArtifactId === null
      ? null
      : (overrides.taskWorkArtifactId ?? "artifact-1");
  return {
    draft: draftPresent
      ? {
          draft_version: overrides.taskDraftVersion ?? 1,
        }
      : null,
    current_work_artifact:
      taskWorkArtifactId !== null
        ? {
            id: taskWorkArtifactId,
            draft_version: overrides.taskDraftVersion ?? 1,
            final_version: overrides.taskFinalVersion ?? 0,
            task_step: overrides.taskStep ?? "plan",
          }
        : null,
    task: {
      id: overrides.taskId ?? "task-1",
      status: overrides.status ?? "task_in_progress",
      assignee_user_id: overrides.assigneeUserId ?? "user-1",
    },
  } satisfies DraftSessionContextInput;
}

describe("buildDraftSessionIdentity", () => {
  it("changes the session key when any session-defining field changes", () => {
    const baseline = buildDraftSessionIdentity(buildTaskContext());

    const variants = [
      buildTaskContext({ taskId: "task-2" }),
      buildTaskContext({ taskDraftVersion: 2 }),
      buildTaskContext({ taskFinalVersion: 2 }),
      buildTaskContext({ draftPresent: false }),
      buildTaskContext({ taskWorkArtifactId: "artifact-2" }),
      buildTaskContext({ taskStep: "utility_questionnaire" }),
      buildTaskContext({ status: "task_assigned" }),
      buildTaskContext({ assigneeUserId: "user-2" }),
    ];

    for (const variant of variants) {
      expect(buildDraftSessionIdentity(variant).sessionKey).not.toBe(baseline.sessionKey);
    }
  });

  it("uses the current work artifact summary as the artifact identity", () => {
    const identity = buildDraftSessionIdentity({
      ...buildTaskContext({ taskWorkArtifactId: "artifact-summary-1" }),
      task: {
        ...buildTaskContext({ taskWorkArtifactId: "artifact-summary-1" }).task,
      },
    });

    expect(identity.taskWorkArtifactId).toBe("artifact-summary-1");
    expect(identity.sessionKey).toContain("artifact-summary-1");
  });

  it("rejects contexts without a current work artifact", () => {
    expect(() =>
      buildDraftSessionIdentity(buildTaskContext({ taskWorkArtifactId: null })),
    ).toThrow("missing current_work_artifact");
  });
});
