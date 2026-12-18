import { describe, expect, it } from "vitest";

import type {
  BulkReleasePreviewResponse,
  ReleasePreviewResponse,
  SecondaryWorkflowReleaseAction,
} from "../../../api/admin";
import {
  buildTaskWorkspaceCapabilities,
  bulkReleasePreviewCommandTargets,
  bulkReleasePreviewMatchesSubmittedTargets,
  canConfirmTaskWorkspaceReleaseDialog,
  classifyReleaseAffordanceFromLifecycleAction,
  isLiveTaskReleaseEligible,
  liveTaskAdminActionStatus,
  liveTaskReleaseAffordanceClassification,
  liveTaskNeedsAdminAction,
  releaseAffordanceFromLifecycleAction,
  releasePreviewCommandTarget,
  releasePreviewMatchesSubmittedTarget,
  releaseTargetFromLifecycleAction,
  releaseTaskTargetFromLifecycleAction,
} from "./taskWorkspaceCapabilities";
import type { LiveTaskItem } from "./taskWorkspaceTypes";

const selectedCase = {
  case_id: "CASE001",
  case_display_name: "CASE001 · Example",
} as never;

const releasableLiveTaskFixture = {
  active_assignment_concern_status: null,
  current: {
    status: "task_assigned",
    task_id: "TASK-1",
  },
  lifecycle: {
    release_action: {
      kind: "enabled",
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      authority_key: "authority-1",
      task_id: "TASK-1",
      task_uuid: "11111111-1111-4111-8111-111111111111",
      task_work_artifact_id: "artifact-1",
      role: "B",
      reason_code: null,
      reason: null,
      restriction_effects: {
        will_ensure_restrictions: true,
        ensure_count: 1,
        create_new_count: 1,
        reuse_existing_count: 0,
        restricted_user_ids: ["user-1"],
      },
    },
    findings: [],
    finding_summary: {
      status: "none",
      primary_code: null,
      categories: [],
    },
  },
  role: "B",
};

function buildLiveTask(
  overrides: Partial<Omit<LiveTaskItem, "current">> & {
    current?: Partial<LiveTaskItem["current"]>;
  } = {},
): LiveTaskItem {
  return {
    ...releasableLiveTaskFixture,
    ...overrides,
    current: {
      ...releasableLiveTaskFixture.current,
      ...overrides.current,
    },
  } as LiveTaskItem;
}

const releasableLiveTask = buildLiveTask();

describe("buildTaskWorkspaceCapabilities", () => {
  it("derives live admin-action authority from lifecycle findings", () => {
    const task = buildLiveTask({
      lifecycle: {
        ...(releasableLiveTaskFixture.lifecycle as NonNullable<LiveTaskItem["lifecycle"]>),
        finding_summary: {
          status: "action_required",
          primary_code: "needs_reassignment",
          categories: ["reassignment"],
        },
      } as LiveTaskItem["lifecycle"],
    });

    expect(liveTaskAdminActionStatus(task)).toBe("needs_reassignment");
    expect(liveTaskNeedsAdminAction(task)).toBe(true);
  });

  it("enables planner preview assignment controls when the preview is actionable", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: releasableLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "planner",
      }),
    ).toEqual({
      canEditPlannerRestrictions: true,
      canOpenDraftIssues: true,
      canRecomputePlannerDraft: true,
      canPublishPlannerDraft: true,
      canReleaseLiveTask: false,
      canReleaseTaskCards: true,
      canManageCaseParticipants: true,
      canResolveAssignmentConcern: false,
    });
  });

  it("keeps stale planner preview mutations disabled", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: false,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "planner",
      }),
    ).toMatchObject({
      canEditPlannerRestrictions: false,
      canOpenDraftIssues: false,
      canRecomputePlannerDraft: false,
      canPublishPlannerDraft: false,
      canReleaseTaskCards: false,
      canManageCaseParticipants: false,
    });
  });

  it("keeps unsupported participant edit modes disabled", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: releasableLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "planner",
      }).canManageCaseParticipants,
    ).toBe(false);

    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canManageCaseParticipants,
    ).toBe(false);
  });

  it("keeps saved planner previews read-only but publishable when loaded successfully", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: true,
        previewPlanIsMutable: false,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "planner",
      }),
    ).toMatchObject({
      canEditPlannerRestrictions: false,
      canOpenDraftIssues: true,
      canRecomputePlannerDraft: false,
      canPublishPlannerDraft: true,
      canReleaseTaskCards: false,
      canManageCaseParticipants: false,
    });
  });

  it("keeps Browse live participant tools but moves task-card release to Planner Studio", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: releasableLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }),
    ).toEqual({
      canEditPlannerRestrictions: false,
      canOpenDraftIssues: false,
      canRecomputePlannerDraft: false,
      canPublishPlannerDraft: false,
      canReleaseLiveTask: true,
      canReleaseTaskCards: false,
      canManageCaseParticipants: true,
      canResolveAssignmentConcern: true,
    });
  });

  it("uses lifecycle release action for live release capability", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: buildLiveTask({
          current: {
            status: "task_assigned",
          },
          lifecycle: {
            release_action: {
              kind: "disabled",
              assignee_user_id: "user-1",
              assignment_decision_id: "assignment-1",
              authority_key: "authority-1",
              task_id: "TASK-1",
              task_uuid: "11111111-1111-4111-8111-111111111111",
              task_work_artifact_id: "artifact-1",
              role: "B",
              reason_code: "task_terminal",
              reason: "Completed or submitted tasks cannot be released for reassignment.",
            },
            findings: [],
            finding_summary: {
              status: "none",
              primary_code: null,
              categories: [],
            },
          },
        }),
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canReleaseLiveTask,
    ).toBe(false);
  });

  it("treats enabled lifecycle actions without authority keys as non-executable", () => {
    const selectedLiveTask = buildLiveTask({
      lifecycle: {
        ...(releasableLiveTaskFixture.lifecycle as NonNullable<LiveTaskItem["lifecycle"]>),
        release_action: {
          ...(releasableLiveTaskFixture.lifecycle as NonNullable<LiveTaskItem["lifecycle"]>)
            .release_action!,
          authority_key: null,
        },
      },
    });

    expect(isLiveTaskReleaseEligible(selectedLiveTask)).toBe(false);
    expect(liveTaskReleaseAffordanceClassification(selectedLiveTask)).toEqual({
      status: "unavailable",
      reasonCode: "missing_authority_key",
    });
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canReleaseLiveTask,
    ).toBe(false);
  });

  it("allows live release dialogs to confirm from their opened release action", () => {
    expect(
      canConfirmTaskWorkspaceReleaseDialog({
        capabilities: {
          canReleaseTaskCards: false,
        },
        mode: "live",
      }),
    ).toBe(true);
  });

  it("keeps preview release dialog confirmation tied to actionable task cards", () => {
    expect(
      canConfirmTaskWorkspaceReleaseDialog({
        capabilities: {
          canReleaseTaskCards: true,
        },
        mode: "preview",
      }),
    ).toBe(true);
    expect(
      canConfirmTaskWorkspaceReleaseDialog({
        capabilities: {
          canReleaseTaskCards: false,
        },
        mode: "preview",
      }),
    ).toBe(false);
  });

  it("uses lifecycle release action as the live release authority", () => {
    const selectedLiveTask = buildLiveTask({
      current: {
        status: "task_locked",
      },
      lifecycle: {
        ...(releasableLiveTaskFixture.lifecycle as NonNullable<LiveTaskItem["lifecycle"]>),
            release_action: {
              kind: "enabled",
              assignee_user_id: "user-1",
              assignment_decision_id: "assignment-1",
              authority_key: "authority-1",
              task_id: "TASK-1",
              task_uuid: "11111111-1111-4111-8111-111111111111",
              task_work_artifact_id: "artifact-1",
              role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: {
            will_ensure_restrictions: true,
            ensure_count: 1,
            create_new_count: 1,
            reuse_existing_count: 0,
            restricted_user_ids: ["user-1"],
          },
        },
      },
    });

    expect(isLiveTaskReleaseEligible(selectedLiveTask)).toBe(true);
  });

  it("keeps live release eligible when launch authority has no restriction effects", () => {
    const selectedLiveTask = buildLiveTask({
      lifecycle: {
        ...(releasableLiveTaskFixture.lifecycle as NonNullable<LiveTaskItem["lifecycle"]>),
        release_action: {
          kind: "enabled",
          assignee_user_id: "user-1",
          assignment_decision_id: "assignment-1",
          authority_key: "authority-1",
          task_id: "TASK-1",
          task_uuid: "11111111-1111-4111-8111-111111111111",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: undefined,
        },
      },
    });

    expect(isLiveTaskReleaseEligible(selectedLiveTask)).toBe(true);
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canReleaseLiveTask,
    ).toBe(true);
  });

  it("allows enabled lifecycle actions with a complete executable target to launch previews", () => {
    const baseAction = releasableLiveTask.lifecycle!.release_action;

    expect(releaseTargetFromLifecycleAction(baseAction, "B")).toEqual({
      role: "B",
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      taskId: "TASK-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
      taskWorkArtifactId: "artifact-1",
      willEnsureRestrictions: true,
    });
    expect(
      releaseTargetFromLifecycleAction({ ...baseAction, task_id: null }, "B"),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction({ ...baseAction, task_uuid: null }, "B"),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction({ ...baseAction, authority_key: null }, "B"),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction(
        { ...baseAction, restriction_effects: undefined },
        "B",
      ),
    ).toEqual({
      role: "B",
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      taskId: "TASK-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
      taskWorkArtifactId: "artifact-1",
      willEnsureRestrictions: false,
    });
    expect(
      releaseTargetFromLifecycleAction(
        { ...baseAction, restriction_effects: null } as never,
        "B",
      ),
    ).toEqual({
      role: "B",
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      taskId: "TASK-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
      taskWorkArtifactId: "artifact-1",
      willEnsureRestrictions: false,
    });
    expect(
      releaseTargetFromLifecycleAction(
        { ...baseAction, restriction_effects: undefined },
        "B",
        { requireRestrictionEffects: true },
      ),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction(
        { ...baseAction, restriction_effects: null } as never,
        "B",
        { requireRestrictionEffects: true },
      ),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction(
        {
          ...baseAction,
          restriction_effects: {
            ...baseAction.restriction_effects!,
            will_ensure_restrictions: false,
          },
        },
        "B",
        { requireRestrictionEffects: true },
      ),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction(
        {
          ...baseAction,
          restriction_effects: {
            ...baseAction.restriction_effects!,
            ensure_count: 0,
          },
        },
        "B",
        { requireRestrictionEffects: true },
      ),
    ).toBeNull();
    expect(
      releaseTargetFromLifecycleAction({ ...baseAction, role: "A" }, "A"),
    ).toBeNull();
    expect(releaseTargetFromLifecycleAction(baseAction, "C")).toBeNull();
    expect(
      releaseTargetFromLifecycleAction(
        {
          ...baseAction,
          kind: "disabled",
          reason_code: "task_terminal",
        },
        "B",
      ),
    ).toBeNull();
  });

  it("builds release affordances only from enabled complete lifecycle actions", () => {
    const baseAction =
      releasableLiveTask.lifecycle!.release_action as SecondaryWorkflowReleaseAction;
    const expectedTarget = {
      role: "B",
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      taskId: "TASK-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
      taskWorkArtifactId: "artifact-1",
      willEnsureRestrictions: true,
    };
    const expectedCommandTarget = {
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      authority_key: "authority-1",
      task_id: "TASK-1",
      task_uuid: "11111111-1111-4111-8111-111111111111",
      task_work_artifact_id: "artifact-1",
      role: "B",
    };
    const expectedPreviewTarget = {
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      task_id: "TASK-1",
      task_uuid: "11111111-1111-4111-8111-111111111111",
      task_work_artifact_id: "artifact-1",
      role: "B",
    };
    const expectedAffordance = {
      commandTarget: expectedCommandTarget,
      previewTarget: expectedPreviewTarget,
      target: expectedTarget,
    };

    expect(classifyReleaseAffordanceFromLifecycleAction(baseAction, "B")).toEqual({
      status: "available",
      affordance: expectedAffordance,
    });
    expect(releaseAffordanceFromLifecycleAction(baseAction, "B")).toEqual(
      expectedAffordance,
    );
    expect(releaseTargetFromLifecycleAction(baseAction, "B")).toEqual(
      expectedTarget,
    );
    expect(releaseTaskTargetFromLifecycleAction(baseAction, "B")).toEqual(
      expectedCommandTarget,
    );
  });

  it.each([
    {
      label: "missing lifecycle action",
      action: null,
      expectedRole: "B",
      reasonCode: "missing_lifecycle_action",
    },
    {
      label: "disabled",
      overrides: {
        kind: "disabled",
        reason_code: "task_terminal",
        reason: "Completed or submitted tasks cannot be released for reassignment.",
      },
      expectedRole: "B",
      reasonCode: "not_enabled",
    },
    {
      label: "no_target",
      overrides: {
        kind: "no_target",
        task_id: null,
        task_uuid: null,
        assignment_decision_id: null,
        authority_key: null,
        task_work_artifact_id: null,
        assignee_user_id: null,
        reason_code: "task_missing",
        reason: "No task target is available.",
      },
      expectedRole: "B",
      reasonCode: "not_enabled",
    },
    {
      label: "not_applicable",
      overrides: {
        kind: "not_applicable",
        role: "A",
        task_id: null,
        task_uuid: null,
        assignment_decision_id: null,
        authority_key: null,
        task_work_artifact_id: null,
        assignee_user_id: null,
        reason_code: "unsupported_role",
        reason: "This role cannot be released.",
      },
      expectedRole: "A",
      reasonCode: "not_enabled",
    },
    {
      label: "missing task id",
      overrides: { task_id: null },
      expectedRole: "B",
      reasonCode: "missing_task_id",
    },
    {
      label: "missing task uuid",
      overrides: { task_uuid: null },
      expectedRole: "B",
      reasonCode: "missing_task_uuid",
    },
    {
      label: "missing assignment decision",
      overrides: { assignment_decision_id: null },
      expectedRole: "B",
      reasonCode: "missing_assignment_decision_id",
    },
    {
      label: "missing task work artifact",
      overrides: { task_work_artifact_id: null },
      expectedRole: "B",
      reasonCode: "missing_task_work_artifact_id",
    },
    {
      label: "missing assignee",
      overrides: { assignee_user_id: null },
      expectedRole: "B",
      reasonCode: "missing_assignee_user_id",
    },
    {
      label: "missing authority",
      overrides: { authority_key: null },
      expectedRole: "B",
      reasonCode: "missing_authority_key",
    },
    {
      label: "invalid role",
      overrides: { role: "A" },
      expectedRole: "A",
      reasonCode: "invalid_role",
    },
    {
      label: "wrong role",
      overrides: {},
      expectedRole: "C",
      reasonCode: "role_mismatch",
    },
    {
      label: "missing restriction effects when required",
      overrides: { restriction_effects: undefined },
      expectedRole: "B",
      options: { requireRestrictionEffects: true },
      reasonCode: "missing_restriction_effects",
    },
    {
      label: "restriction effects that do not ensure restrictions",
      overrides: {
        restriction_effects: {
          will_ensure_restrictions: false,
          ensure_count: 1,
          create_new_count: 0,
          reuse_existing_count: 0,
          restricted_user_ids: [],
        },
      },
      expectedRole: "B",
      options: { requireRestrictionEffects: true },
      reasonCode: "missing_restriction_effects",
    },
    {
      label: "restriction effects with no ensured restrictions",
      overrides: {
        restriction_effects: {
          will_ensure_restrictions: true,
          ensure_count: 0,
          create_new_count: 0,
          reuse_existing_count: 0,
          restricted_user_ids: [],
        },
      },
      expectedRole: "B",
      options: { requireRestrictionEffects: true },
      reasonCode: "missing_restriction_effects",
    },
  ] as const)(
    "classifies unavailable release affordances for $label",
    (scenario) => {
      const baseAction =
        releasableLiveTask.lifecycle!.release_action as SecondaryWorkflowReleaseAction;
      const action =
        "overrides" in scenario
          ? ({
              ...baseAction,
              ...scenario.overrides,
            } as SecondaryWorkflowReleaseAction)
          : scenario.action;
      const options =
        "options" in scenario ? scenario.options : {};

      expect(
        classifyReleaseAffordanceFromLifecycleAction(
          action,
          scenario.expectedRole,
          options,
        ),
      ).toEqual({
        status: "unavailable",
        reasonCode: scenario.reasonCode,
      });

      expect(
        releaseAffordanceFromLifecycleAction(action, scenario.expectedRole, options),
      ).toBeNull();
      expect(
        releaseTargetFromLifecycleAction(action, scenario.expectedRole, options),
      ).toBeNull();
      expect(
        releaseTaskTargetFromLifecycleAction(action, scenario.expectedRole, options),
      ).toBeNull();
    },
  );

  it("requires single release previews to match the submitted target tuple", () => {
    const baseAction = releasableLiveTask.lifecycle!.release_action;
    const target = {
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      taskId: "TASK-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
      taskWorkArtifactId: "artifact-1",
      role: "B" as const,
      willEnsureRestrictions: true,
    };
    const commandTarget = {
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      authority_key: "authority-1",
      task_id: "TASK-1",
      task_uuid: "11111111-1111-4111-8111-111111111111",
      task_work_artifact_id: "artifact-1",
      role: "B" as const,
    };
    const preview = {
      release_action: baseAction,
      command_target: commandTarget,
    } as unknown as ReleasePreviewResponse;

    expect(releasePreviewMatchesSubmittedTarget(preview, target)).toBe(true);
    expect(releasePreviewCommandTarget(preview, target)).toEqual(commandTarget);
    expect(
      releasePreviewMatchesSubmittedTarget(
        {
          release_action: baseAction,
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBe(false);
    expect(
      releasePreviewCommandTarget(
        {
          release_action: baseAction,
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBeNull();
    expect(
      releasePreviewMatchesSubmittedTarget(
        {
          release_action: {
            ...baseAction,
            task_uuid: "22222222-2222-4222-8222-222222222222",
          },
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBe(false);
    expect(
      releasePreviewCommandTarget(
        {
          release_action: {
            ...baseAction,
            task_uuid: "22222222-2222-4222-8222-222222222222",
          },
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBeNull();
    expect(
      releasePreviewMatchesSubmittedTarget(
        {
          release_action: {
            ...baseAction,
            kind: "disabled",
            reason_code: "task_terminal",
          },
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBe(false);
    expect(
      releasePreviewMatchesSubmittedTarget(
        {
          release_action: {
            ...baseAction,
            restriction_effects: undefined,
          },
        } as unknown as ReleasePreviewResponse,
        target,
      ),
    ).toBe(false);
    expect(
      releasePreviewCommandTarget(
        {
          release_action: {
            ...baseAction,
            restriction_effects: {
              ...baseAction.restriction_effects!,
              will_ensure_restrictions: false,
            },
          },
        } as never,
        target,
      ),
    ).toBeNull();
    expect(
      releasePreviewCommandTarget(
        {
          release_action: {
            ...baseAction,
            restriction_effects: {
              ...baseAction.restriction_effects!,
              ensure_count: 0,
            },
          },
        } as never,
        target,
      ),
    ).toBeNull();
    expect(
      releasePreviewCommandTarget(
        {
          release_action: baseAction,
          command_target: {
            ...commandTarget,
          },
        } as never,
        target,
      ),
    ).toEqual(commandTarget);
    expect(
      releasePreviewCommandTarget(
        {
          release_action: baseAction,
          command_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "assignment-1",
            authority_key: "authority-1",
            task_id: "TASK-1",
            task_uuid: "wrong-task-uuid",
            task_work_artifact_id: "artifact-1",
            role: "B",
          },
        } as never,
        target,
      ),
    ).toBeNull();
  });

  it("requires bulk release previews to match every submitted target tuple", () => {
    const baseAction = releasableLiveTask.lifecycle!.release_action;
    const targets = [
      {
        assignee_user_id: "user-1",
        assignment_decision_id: "assignment-1",
        authority_key: "live-authority-1",
        task_id: "TASK-1",
        task_uuid: "11111111-1111-4111-8111-111111111111",
        task_work_artifact_id: "artifact-1",
        role: "B" as const,
      },
      {
        assignee_user_id: "user-2",
        assignment_decision_id: "assignment-2",
        authority_key: "live-authority-2",
        task_id: "TASK-2",
        task_uuid: "22222222-2222-4222-8222-222222222222",
        task_work_artifact_id: "artifact-2",
        role: "C" as const,
      },
    ];
    const commandTargets = [
      {
        ...targets[0],
        authority_key: "authority-1",
      },
      {
        ...targets[1],
        authority_key: "authority-2",
      },
    ];
    const preview = {
      release_actions: [
        baseAction,
        {
          ...baseAction,
          assignee_user_id: "user-2",
          assignment_decision_id: "assignment-2",
          authority_key: "authority-2",
          task_id: "TASK-2",
          task_uuid: "22222222-2222-4222-8222-222222222222",
          task_work_artifact_id: "artifact-2",
          role: "C",
        },
      ],
      command_targets: commandTargets,
    } as unknown as BulkReleasePreviewResponse;

    expect(bulkReleasePreviewMatchesSubmittedTargets(preview, targets)).toBe(true);
    expect(bulkReleasePreviewCommandTargets(preview, targets)).toEqual(commandTargets);
    expect(
      bulkReleasePreviewMatchesSubmittedTargets(
        {
          release_actions: preview.release_actions,
        } as unknown as BulkReleasePreviewResponse,
        targets,
      ),
    ).toBe(false);
    expect(
      bulkReleasePreviewCommandTargets(
        {
          release_actions: preview.release_actions,
        } as unknown as BulkReleasePreviewResponse,
        targets,
      ),
    ).toBeNull();
    expect(
      bulkReleasePreviewCommandTargets(
        {
          ...preview,
          command_targets: commandTargets,
        } as never,
        targets,
      ),
    ).toEqual(commandTargets);
    expect(
      bulkReleasePreviewMatchesSubmittedTargets(
        {
          ...preview,
          command_targets: [
            commandTargets[0],
            {
              ...commandTargets[1],
              task_uuid: "wrong-task-uuid",
            },
          ],
        } as never,
        targets,
      ),
    ).toBe(false);
    expect(
      bulkReleasePreviewMatchesSubmittedTargets(
        {
          release_actions: [
            baseAction,
            {
              ...baseAction,
              task_id: "TASK-2",
              task_uuid: "wrong-task-uuid",
              role: "C",
            },
          ],
        } as never,
        targets,
      ),
    ).toBe(false);
    expect(
      bulkReleasePreviewMatchesSubmittedTargets(preview, [
        targets[0],
        targets[0],
      ]),
    ).toBe(false);
  });

  it("treats an explicit null lifecycle as no release affordance", () => {
    const selectedLiveTask = buildLiveTask({
      current: {
        status: "task_assigned",
      },
      lifecycle: null,
    });

    expect(isLiveTaskReleaseEligible(selectedLiveTask)).toBe(false);
    expect(liveTaskReleaseAffordanceClassification(selectedLiveTask)).toEqual({
      status: "unavailable",
      reasonCode: "missing_lifecycle_action",
    });
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canReleaseLiveTask,
    ).toBe(false);
  });

  it("treats a missing lifecycle as no release affordance", () => {
    const selectedLiveTask = buildLiveTask({
      current: {
        status: "task_assigned",
      },
    });
    delete (selectedLiveTask as Partial<LiveTaskItem>).lifecycle;

    expect(isLiveTaskReleaseEligible(selectedLiveTask)).toBe(false);
    expect(liveTaskReleaseAffordanceClassification(selectedLiveTask)).toEqual({
      status: "unavailable",
      reasonCode: "missing_lifecycle_action",
    });
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "live",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "browse",
      }).canReleaseLiveTask,
    ).toBe(false);
  });

  it("uses authoritative task detail role for planner restriction capability without row or inspector role context", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: true,
        selectedCase,
        selectedInspectorRole: undefined,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          role: "B",
        } as never,
        workspaceKey: "planner",
      }).canEditPlannerRestrictions,
    ).toBe(true);
  });

  it("keeps planner draft issue, recompute, publish, and release actions tied to actionable previews", () => {
    expect(
      buildTaskWorkspaceCapabilities({
        mode: "preview",
        previewActionsEnabled: false,
        selectedCase,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: null,
        workspaceKey: "planner",
      }),
    ).toMatchObject({
      canEditPlannerRestrictions: false,
      canOpenDraftIssues: false,
      canRecomputePlannerDraft: false,
      canPublishPlannerDraft: false,
      canReleaseTaskCards: false,
    });
  });
});
