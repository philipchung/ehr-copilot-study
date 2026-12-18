import { describe, expect, it } from "vitest";

import type {
  AdminWorkspaceCaseDetail,
  AdminWorkspaceTaskDetail,
  SecondaryWorkflowReleaseAction,
} from "../../../api/admin";
import {
  buildLiveBrowseLifecycleReleaseAuthority,
  buildLiveBrowseLifecycleReleaseAuthorityKey,
  buildPlannerPreviewLiveLifecycleReleaseAuthorityKey,
} from "./taskWorkspaceReleaseAuthority";

function releaseAction(
  overrides: Partial<SecondaryWorkflowReleaseAction> = {},
): SecondaryWorkflowReleaseAction {
  return {
    kind: "enabled",
    task_id: "TASK-1",
    task_uuid: "task-uuid-1",
    role: "B",
    assignment_decision_id: "assignment-1",
    task_work_artifact_id: "artifact-1",
    assignee_user_id: "user-1",
    authority_key: "authority-1",
    reason_code: null,
    reason: null,
    restriction_effects: {
      will_ensure_restrictions: true,
      ensure_count: 1,
      create_new_count: 1,
      reuse_existing_count: 0,
      restricted_user_ids: ["user-1"],
    },
    ...overrides,
  };
}

function taskDetail(
  action: SecondaryWorkflowReleaseAction | null,
  role: "B" | "C" | "D" = "B",
): AdminWorkspaceTaskDetail {
  return {
    role,
    lifecycle: {
      release_action: action,
      findings: [],
      finding_summary: {
        status: "none",
        primary_code: null,
        categories: [],
      },
    },
  } as never;
}

function plannerTaskDetail(
  action: SecondaryWorkflowReleaseAction | null,
  role: "B" | "C" | "D" = "B",
): AdminWorkspaceTaskDetail {
  return {
    role,
    live_lifecycle: {
      release_action: action,
      findings: [],
      finding_summary: {
        status: "none",
        primary_code: null,
        categories: [],
      },
    },
  } as never;
}

function caseDetail(
  action: SecondaryWorkflowReleaseAction | null,
  role: "B" | "C" | "D" = "B",
): AdminWorkspaceCaseDetail {
  return {
    task_details: [taskDetail(action, role)],
  } as never;
}

function buildKey(
  overrides: Partial<
    Parameters<typeof buildLiveBrowseLifecycleReleaseAuthorityKey>[0]
  > = {},
) {
  return buildLiveBrowseLifecycleReleaseAuthorityKey({
    focusTaskId: null,
    mode: "live",
    selectedCaseDetail: caseDetail(releaseAction()),
    selectedCaseDetailErrorMessage: null,
    selectedCaseDetailIsLoading: false,
    selectedInspectorRole: "B",
    selectedTaskDetail: null,
    selectedTaskDetailErrorMessage: null,
    selectedTaskDetailIsLoading: false,
    workspaceKey: "browse",
    ...overrides,
  });
}

function buildAuthority(
  overrides: Partial<
    Parameters<typeof buildLiveBrowseLifecycleReleaseAuthority>[0]
  > = {},
) {
  return buildLiveBrowseLifecycleReleaseAuthority({
    focusTaskId: null,
    mode: "live",
    selectedCaseDetail: caseDetail(releaseAction()),
    selectedCaseDetailErrorMessage: null,
    selectedCaseDetailIsLoading: false,
    selectedInspectorRole: "B",
    selectedTaskDetail: null,
    selectedTaskDetailErrorMessage: null,
    selectedTaskDetailIsLoading: false,
    workspaceKey: "browse",
    ...overrides,
  });
}

function parsedKey(
  overrides: Partial<
    Parameters<typeof buildLiveBrowseLifecycleReleaseAuthorityKey>[0]
  > = {},
) {
  const key = buildKey(overrides);
  expect(key).not.toBeNull();
  return JSON.parse(key!);
}

describe("buildLiveBrowseLifecycleReleaseAuthorityKey", () => {
  it("returns null outside live Browse mutable-role lifecycle surfaces", () => {
    expect(buildKey({ mode: "preview" })).toBeNull();
    expect(buildKey({ workspaceKey: "planner" })).toBeNull();
    expect(buildKey({ selectedInspectorRole: "A" })).toBeNull();
    expect(
      buildKey({ focusTaskId: null, selectedInspectorRole: undefined }),
    ).toBeNull();
  });

  it("uses focused task-detail lifecycle action when a task is focused", () => {
    expect(
      buildAuthority({
        focusTaskId: "TASK-1",
        selectedTaskDetail: taskDetail(
          releaseAction({
            task_id: "FOCUSED-TASK",
            task_uuid: "focused-task-uuid",
          }),
        ),
      }),
    ).toMatchObject({
      action: {
        task_id: "FOCUSED-TASK",
      },
      role: "B",
      source: "task_detail",
      state: "ready",
    });
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedCaseDetail: caseDetail(
          releaseAction({
            task_id: "CASE-DETAIL-TASK",
            task_uuid: "case-detail-task-uuid",
          }),
        ),
        selectedTaskDetail: taskDetail(
          releaseAction({
            task_id: "FOCUSED-TASK",
            task_uuid: "focused-task-uuid",
          }),
        ),
      }),
    ).toMatchObject({
      state: "ready",
      source: "task_detail",
      kind: "enabled",
      role: "B",
      task_id: "FOCUSED-TASK",
      task_uuid: "focused-task-uuid",
      authority_key: "authority-1",
      reason_code: null,
    });
  });

  it("uses focused task-detail role when route role is absent", () => {
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedInspectorRole: undefined,
        selectedTaskDetail: taskDetail(
          releaseAction({
            task_id: "FOCUSED-TASK",
            task_uuid: "focused-task-uuid",
          }),
        ),
      }),
    ).toMatchObject({
      state: "ready",
      source: "task_detail",
      kind: "enabled",
      role: "B",
      task_id: "FOCUSED-TASK",
    });
  });

  it("uses case-detail lifecycle action by role when no task is focused", () => {
    expect(
      parsedKey({
        focusTaskId: null,
        selectedCaseDetail: {
          task_details: [
            taskDetail(
              releaseAction({
                task_id: "TASK-C",
                task_uuid: "task-c-uuid",
                role: "C",
              }),
              "C",
            ),
            taskDetail(
              releaseAction({
                task_id: "TASK-B",
                task_uuid: "task-b-uuid",
              }),
            ),
          ],
        } as never,
      }),
    ).toMatchObject({
      state: "ready",
      source: "case_detail",
      task_id: "TASK-B",
      task_uuid: "task-b-uuid",
    });
  });

  it("changes when ready authority source changes", () => {
    const caseAuthorityKey = buildKey({
      focusTaskId: null,
      selectedCaseDetail: caseDetail(releaseAction()),
      selectedTaskDetail: null,
    });

    const taskAuthorityKey = buildKey({
      focusTaskId: "TASK-1",
      selectedTaskDetail: taskDetail(releaseAction()),
    });

    expect(taskAuthorityKey).not.toEqual(caseAuthorityKey);
  });

  it("produces explicit error sentinel keys", () => {
    expect(
      parsedKey({ selectedCaseDetailErrorMessage: "Unable to load case." }),
    ).toEqual({ source: "case_detail", state: "error", role: "B" });
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedTaskDetailErrorMessage: "Unable to load task.",
      }),
    ).toEqual({ source: "task_detail", state: "error", role: "B" });
  });

  it("produces explicit loading sentinel keys", () => {
    expect(parsedKey({ selectedCaseDetailIsLoading: true })).toEqual({
      source: "case_detail",
      state: "loading",
      role: "B",
    });
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedInspectorRole: undefined,
        selectedTaskDetailErrorMessage: "Unable to load task.",
      }),
    ).toEqual({ source: "task_detail", state: "error", role: null });
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedInspectorRole: undefined,
        selectedTaskDetail: taskDetail(releaseAction()),
        selectedTaskDetailIsLoading: true,
      }),
    ).toEqual({ source: "task_detail", state: "loading", role: "B" });
  });

  it("keeps cached focused task authority ready during background refresh", () => {
    expect(
      parsedKey({
        focusTaskId: "TASK-1",
        selectedTaskDetail: taskDetail(
          releaseAction({
            task_id: "FOCUSED-TASK",
          }),
        ),
        selectedTaskDetailIsLoading: false,
      }),
    ).toMatchObject({
      state: "ready",
      task_id: "FOCUSED-TASK",
    });
  });

  it("changes when restriction effect authority changes", () => {
    const baseEffects = {
      will_ensure_restrictions: true,
      ensure_count: 1,
      create_new_count: 1,
      reuse_existing_count: 0,
      restricted_user_ids: ["user-1"],
    };

    const baseKey = buildKey({
      selectedCaseDetail: caseDetail(
        releaseAction({ restriction_effects: baseEffects }),
      ),
    });
    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            restriction_effects: {
              ...baseEffects,
              will_ensure_restrictions: false,
            },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            restriction_effects: { ...baseEffects, ensure_count: 2 },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            restriction_effects: { ...baseEffects, create_new_count: 2 },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            restriction_effects: { ...baseEffects, reuse_existing_count: 1 },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            restriction_effects: {
              ...baseEffects,
              restricted_user_ids: ["user-2"],
            },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
  });

  it("changes focused task-detail authority when restriction support changes", () => {
    const baseEffects = {
      will_ensure_restrictions: true,
      ensure_count: 1,
      create_new_count: 1,
      reuse_existing_count: 0,
      restricted_user_ids: ["user-1"],
    };

    const baseKey = buildKey({
      focusTaskId: "TASK-1",
      selectedTaskDetail: taskDetail(
        releaseAction({ restriction_effects: baseEffects }),
      ),
    });

    expect(
      buildKey({
        focusTaskId: "TASK-1",
        selectedTaskDetail: taskDetail(
          releaseAction({
            restriction_effects: {
              ...baseEffects,
              will_ensure_restrictions: false,
            },
          }),
        ),
      }),
    ).not.toEqual(baseKey);
  });

  it("normalizes restriction user order and includes display reason text", () => {
    const effects = {
      will_ensure_restrictions: true,
      ensure_count: 2,
      create_new_count: 1,
      reuse_existing_count: 1,
      restricted_user_ids: ["user-2", "user-1"],
    };
    const firstKey = buildKey({
      selectedCaseDetail: caseDetail(
        releaseAction({
          reason: "Initial display text.",
          restriction_effects: effects,
        }),
      ),
    });

    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            reason: "Changed display text.",
            restriction_effects: {
              ...effects,
              restricted_user_ids: ["user-1", "user-2"],
            },
          }),
        ),
      }),
    ).not.toEqual(firstKey);

    expect(
      buildKey({
        selectedCaseDetail: caseDetail(
          releaseAction({
            reason: "Initial display text.",
            restriction_effects: {
              ...effects,
              restricted_user_ids: ["user-1", "user-2"],
            },
          }),
        ),
      }),
    ).toEqual(firstKey);
  });
});

describe("buildPlannerPreviewLiveLifecycleReleaseAuthorityKey", () => {
  function buildPlannerKey(
    overrides: Partial<
      Parameters<typeof buildPlannerPreviewLiveLifecycleReleaseAuthorityKey>[0]
    > = {},
  ) {
    return buildPlannerPreviewLiveLifecycleReleaseAuthorityKey({
      mode: "preview",
      selectedCaseDetail: {
        task_details: [
          plannerTaskDetail(releaseAction(), "B"),
          plannerTaskDetail(
            releaseAction({
              task_id: "TASK-C",
              task_uuid: "task-c-uuid",
              role: "C",
            }),
            "C",
          ),
        ],
      } as never,
      selectedCaseDetailErrorMessage: null,
      selectedCaseDetailIsLoading: false,
      selectedTaskDetail: null,
      selectedTaskDetailErrorMessage: null,
      selectedTaskDetailIsLoading: false,
      workspaceKey: "planner",
      ...overrides,
    });
  }

  it("returns null outside planner preview", () => {
    expect(buildPlannerKey({ mode: "live" })).toBeNull();
    expect(buildPlannerKey({ workspaceKey: "browse" })).toBeNull();
  });

  it("snapshots planner live_lifecycle release actions for dialog invalidation", () => {
    const key = buildPlannerKey();
    expect(key).not.toBeNull();
    expect(JSON.parse(key!)).toMatchObject({
      state: "ready",
      surface: "planner_preview_live_lifecycle",
      entries: [
        {
          kind: "enabled",
          role: "B",
          task_id: "TASK-1",
          task_uuid: "task-uuid-1",
        },
        {
          kind: "enabled",
          role: "C",
          task_id: "TASK-C",
          task_uuid: "task-c-uuid",
        },
        {
          kind: "missing",
          role: "D",
          task_id: null,
          task_uuid: null,
        },
      ],
    });
  });

  it("prefers focused task-detail live_lifecycle over case detail", () => {
    const key = buildPlannerKey({
      selectedTaskDetail: plannerTaskDetail(
        releaseAction({
          task_id: "FOCUSED-TASK",
          task_uuid: "focused-task-uuid",
        }),
      ),
    });

    expect(JSON.parse(key!).entries[0]).toMatchObject({
      source: "task_detail",
      task_id: "FOCUSED-TASK",
      task_uuid: "focused-task-uuid",
    });
  });

  it("does not fall back to case detail when focused task-detail live_lifecycle is missing", () => {
    const key = buildPlannerKey({
      selectedCaseDetail: {
        task_details: [
          plannerTaskDetail(
            releaseAction({
              task_id: "CASE-DETAIL-TASK",
              task_uuid: "case-detail-task-uuid",
            }),
          ),
        ],
      } as never,
      selectedTaskDetail: {
        role: "B",
      } as never,
    });

    expect(JSON.parse(key!).entries[0]).toMatchObject({
      source: "task_detail",
      kind: "missing",
      role: "B",
      task_id: null,
      task_uuid: null,
    });
  });

  it("changes when planner live_lifecycle authority changes", () => {
    const firstKey = buildPlannerKey();
    const nextKey = buildPlannerKey({
      selectedCaseDetail: {
        task_details: [
          plannerTaskDetail(
            releaseAction({
              kind: "disabled",
              task_id: "TASK-1",
              task_uuid: "task-uuid-1",
              reason_code: "task_terminal",
              reason: "Task is terminal.",
            }),
          ),
        ],
      } as never,
    });

    expect(nextKey).not.toEqual(firstKey);
  });

  it("produces fail-closed sentinels for planner detail errors and loading states", () => {
    expect(
      JSON.parse(
        buildPlannerKey({ selectedCaseDetailErrorMessage: "Unable to load case." })!,
      ),
    ).toEqual({
      source: "case_detail",
      state: "error",
      roles: ["B", "C", "D"],
    });
    expect(
      JSON.parse(
        buildPlannerKey({
          selectedTaskDetail: plannerTaskDetail(releaseAction()),
          selectedTaskDetailIsLoading: true,
        })!,
      ),
    ).toEqual({
      state: "ready",
      surface: "planner_preview_live_lifecycle",
      entries: [
        {
          source: "task_detail",
          state: "loading",
          role: "B",
        },
        expect.objectContaining({
          source: "case_detail",
          role: "C",
          task_id: "TASK-C",
        }),
        expect.objectContaining({
          source: "case_detail",
          role: "D",
        }),
      ],
    });
    expect(
      JSON.parse(
        buildPlannerKey({
          selectedTaskDetailErrorMessage: "Unable to load task.",
        })!,
      ),
    ).toEqual({
      source: "task_detail",
      state: "error",
      role: null,
    });
  });

  it("keeps non-focused case-detail release authority while focused planner detail is loading", () => {
    const baseKey = buildPlannerKey({
      selectedTaskDetail: plannerTaskDetail(releaseAction(), "B"),
      selectedTaskDetailIsLoading: true,
    });
    const nextKey = buildPlannerKey({
      selectedCaseDetail: {
        task_details: [
          plannerTaskDetail(releaseAction(), "B"),
          plannerTaskDetail(
            releaseAction({
              task_id: "TASK-C-CHANGED",
              task_uuid: "task-c-changed-uuid",
              role: "C",
              authority_key: "authority-c-changed",
            }),
            "C",
          ),
        ],
      } as never,
      selectedTaskDetail: plannerTaskDetail(releaseAction(), "B"),
      selectedTaskDetailIsLoading: true,
    });

    expect(nextKey).not.toEqual(baseKey);
    const parsed = JSON.parse(nextKey!);
    expect(parsed.entries[0]).toEqual({
      source: "task_detail",
      state: "loading",
      role: "B",
    });
    expect(parsed.entries[1]).toMatchObject({
      source: "case_detail",
      role: "C",
      task_id: "TASK-C-CHANGED",
      task_uuid: "task-c-changed-uuid",
      authority_key: "authority-c-changed",
    });
  });

  it("keeps non-focused case-detail release authority while focused planner detail is errored", () => {
    const baseKey = buildPlannerKey({
      selectedTaskDetail: plannerTaskDetail(releaseAction(), "B"),
      selectedTaskDetailErrorMessage: "Unable to load task.",
    });
    const nextKey = buildPlannerKey({
      selectedCaseDetail: {
        task_details: [
          plannerTaskDetail(releaseAction(), "B"),
          plannerTaskDetail(
            releaseAction({
              task_id: "TASK-C-CHANGED",
              task_uuid: "task-c-changed-uuid",
              role: "C",
              authority_key: "authority-c-changed",
            }),
            "C",
          ),
        ],
      } as never,
      selectedTaskDetail: plannerTaskDetail(releaseAction(), "B"),
      selectedTaskDetailErrorMessage: "Unable to load task.",
    });

    expect(nextKey).not.toEqual(baseKey);
    const parsed = JSON.parse(nextKey!);
    expect(parsed.entries[0]).toEqual({
      source: "task_detail",
      state: "error",
      role: "B",
    });
    expect(parsed.entries[1]).toMatchObject({
      source: "case_detail",
      role: "C",
      task_id: "TASK-C-CHANGED",
      task_uuid: "task-c-changed-uuid",
      authority_key: "authority-c-changed",
    });
  });
});
