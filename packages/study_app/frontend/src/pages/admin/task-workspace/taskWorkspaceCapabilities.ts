import type {
  AdminWorkspaceCaseListItem,
  AdminWorkspaceTaskDetail,
  BulkReleasePreviewResponse,
  ReleasePreviewResponse,
  ReleasePreviewTarget,
  ReleaseCommandTarget,
  SecondaryWorkflowFindingCode,
  SecondaryWorkflowReleaseAction,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import type {
  LiveTaskItem,
  PreviewTaskRow,
  TaskWorkspaceReleaseTarget,
  TaskWorkspaceRole,
} from "./taskWorkspaceTypes";
import { isMutableEvaluatorRole } from "./taskWorkspaceTypes";

export type ExecutableSecondaryReleaseTarget = {
  assigneeUserId: string;
  assignmentDecisionId: string;
  authorityKey: string;
  taskId: string;
  taskUuid: string;
  taskWorkArtifactId: string;
  role: "B" | "C" | "D";
  willEnsureRestrictions: boolean;
};

export type TaskWorkspaceReleaseAffordance = {
  commandTarget: ReleaseCommandTarget;
  previewTarget: ReleasePreviewTarget;
  target: ExecutableSecondaryReleaseTarget;
};

export type TaskWorkspaceReleaseAffordanceUnavailableReason =
  | "missing_lifecycle_action"
  | "not_enabled"
  | "missing_task_id"
  | "missing_task_uuid"
  | "missing_assignment_decision_id"
  | "missing_task_work_artifact_id"
  | "missing_assignee_user_id"
  | "missing_authority_key"
  | "invalid_role"
  | "role_mismatch"
  | "missing_restriction_effects";

export type TaskWorkspaceReleaseAffordanceClassification =
  | {
      status: "available";
      affordance: TaskWorkspaceReleaseAffordance;
    }
  | {
      status: "unavailable";
      reasonCode: TaskWorkspaceReleaseAffordanceUnavailableReason;
    };

type ReleasePreviewWithCommandTarget = ReleasePreviewResponse & {
  command_target?: ReleaseCommandTarget | null;
};

type BulkReleasePreviewWithCommandTargets = BulkReleasePreviewResponse & {
  command_targets?: ReleaseCommandTarget[] | null;
};

export type TaskWorkspaceCapabilities = {
  canEditPlannerRestrictions: boolean;
  canOpenDraftIssues: boolean;
  canRecomputePlannerDraft: boolean;
  canPublishPlannerDraft: boolean;
  canReleaseLiveTask: boolean;
  canReleaseTaskCards: boolean;
  canManageCaseParticipants: boolean;
  canResolveAssignmentConcern: boolean;
};

export function canConfirmTaskWorkspaceReleaseDialog(args: {
  capabilities: Pick<TaskWorkspaceCapabilities, "canReleaseTaskCards">;
  mode: NonNullable<AdminCasesSearch["mode"]>;
}): boolean {
  return args.mode === "preview" ? args.capabilities.canReleaseTaskCards : true;
}

export function isLiveTaskReleaseEligible(task: LiveTaskItem): boolean {
  return liveTaskReleaseTarget(task) !== null;
}

export function liveTaskLifecycleReleaseAction(task: LiveTaskItem) {
  return task.lifecycle?.release_action ?? null;
}

export function liveTaskReleaseAffordanceClassification(
  task: LiveTaskItem,
): TaskWorkspaceReleaseAffordanceClassification {
  return classifyReleaseAffordanceFromLifecycleAction(
    liveTaskLifecycleReleaseAction(task),
    task.role,
  );
}

export function releaseAffordanceFromLifecycleAction(
  action: SecondaryWorkflowReleaseAction | null | undefined,
  expectedRole?: TaskWorkspaceRole | null,
  options: { requireRestrictionEffects?: boolean } = {},
): TaskWorkspaceReleaseAffordance | null {
  const classification = classifyReleaseAffordanceFromLifecycleAction(
    action,
    expectedRole,
    options,
  );
  return classification.status === "available"
    ? classification.affordance
    : null;
}

export function classifyReleaseAffordanceFromLifecycleAction(
  action: SecondaryWorkflowReleaseAction | null | undefined,
  expectedRole?: TaskWorkspaceRole | null,
  options: { requireRestrictionEffects?: boolean } = {},
): TaskWorkspaceReleaseAffordanceClassification {
  if (!action) {
    return {
      status: "unavailable",
      reasonCode: "missing_lifecycle_action",
    };
  }
  if (action.kind !== "enabled") {
    return {
      status: "unavailable",
      reasonCode: "not_enabled",
    };
  }
  if (!action.task_id) {
    return {
      status: "unavailable",
      reasonCode: "missing_task_id",
    };
  }
  if (!action.task_uuid) {
    return {
      status: "unavailable",
      reasonCode: "missing_task_uuid",
    };
  }
  if (!action.assignment_decision_id) {
    return {
      status: "unavailable",
      reasonCode: "missing_assignment_decision_id",
    };
  }
  if (!action.task_work_artifact_id) {
    return {
      status: "unavailable",
      reasonCode: "missing_task_work_artifact_id",
    };
  }
  if (!action.assignee_user_id) {
    return {
      status: "unavailable",
      reasonCode: "missing_assignee_user_id",
    };
  }
  if (!action.authority_key) {
    return {
      status: "unavailable",
      reasonCode: "missing_authority_key",
    };
  }
  if (!isMutableEvaluatorRole(action.role)) {
    return {
      status: "unavailable",
      reasonCode: "invalid_role",
    };
  }
  if (
    expectedRole !== undefined &&
    expectedRole !== null &&
    action.role !== expectedRole
  ) {
    return {
      status: "unavailable",
      reasonCode: "role_mismatch",
    };
  }
  const restrictionEffects = action?.restriction_effects;
  if (
    options.requireRestrictionEffects === true &&
    (!restrictionEffects ||
      restrictionEffects.will_ensure_restrictions !== true ||
      restrictionEffects.ensure_count < 1)
  ) {
    return {
      status: "unavailable",
      reasonCode: "missing_restriction_effects",
    };
  }
  const commandTarget = {
    assignee_user_id: action.assignee_user_id,
    assignment_decision_id: action.assignment_decision_id,
    authority_key: action.authority_key,
    task_id: action.task_id,
    task_uuid: action.task_uuid,
    task_work_artifact_id: action.task_work_artifact_id,
    role: action.role,
  };
  const previewTarget = releaseCommandTargetToPreviewTarget(commandTarget);
  const affordance = {
    commandTarget,
    previewTarget,
    target: {
      assigneeUserId: action.assignee_user_id,
      assignmentDecisionId: action.assignment_decision_id,
      authorityKey: action.authority_key,
      taskId: action.task_id,
      taskUuid: action.task_uuid,
      taskWorkArtifactId: action.task_work_artifact_id,
      role: action.role,
      willEnsureRestrictions:
        restrictionEffects?.will_ensure_restrictions === true,
    },
  };
  return {
    status: "available",
    affordance,
  };
}

export function releaseTargetFromLifecycleAction(
  action: SecondaryWorkflowReleaseAction | null | undefined,
  expectedRole?: TaskWorkspaceRole | null,
  options: { requireRestrictionEffects?: boolean } = {},
): ExecutableSecondaryReleaseTarget | null {
  return releaseAffordanceFromLifecycleAction(action, expectedRole, options)?.target ?? null;
}

function executableTargetKey(target: {
  assigneeUserId: string;
  assignmentDecisionId: string;
  authorityKey: string;
  role: TaskWorkspaceRole;
  taskId: string;
  taskUuid: string;
  taskWorkArtifactId: string;
}): string {
  return [
    target.role,
    target.taskId,
    target.taskUuid,
    target.assignmentDecisionId,
    target.authorityKey ?? "",
    target.taskWorkArtifactId,
    target.assigneeUserId,
  ].join("\u0000");
}

function executableTargetIdentityKey(target: {
  assigneeUserId: string;
  assignmentDecisionId: string;
  role: TaskWorkspaceRole;
  taskId: string;
  taskUuid: string;
  taskWorkArtifactId: string;
}): string {
  return [
    target.role,
    target.taskId,
    target.taskUuid,
    target.assignmentDecisionId,
    target.taskWorkArtifactId,
    target.assigneeUserId,
  ].join("\u0000");
}

function bulkReleaseTargetKey(target: ReleaseCommandTarget): string | null {
  if (
    !target.task_id ||
    !target.task_uuid ||
    !target.assignment_decision_id ||
    !target.authority_key ||
    !target.task_work_artifact_id ||
    !target.assignee_user_id ||
    !isMutableEvaluatorRole(target.role)
  ) {
    return null;
  }
  return executableTargetKey({
    assigneeUserId: target.assignee_user_id,
    assignmentDecisionId: target.assignment_decision_id,
    authorityKey: target.authority_key,
    role: target.role,
    taskId: target.task_id,
    taskUuid: target.task_uuid,
    taskWorkArtifactId: target.task_work_artifact_id,
  });
}

function bulkReleaseTargetIdentityKey(target: ReleaseCommandTarget): string | null {
  if (
    !target.task_id ||
    !target.task_uuid ||
    !target.assignment_decision_id ||
    !target.task_work_artifact_id ||
    !target.assignee_user_id ||
    !isMutableEvaluatorRole(target.role)
  ) {
    return null;
  }
  return executableTargetIdentityKey({
    assigneeUserId: target.assignee_user_id,
    assignmentDecisionId: target.assignment_decision_id,
    role: target.role,
    taskId: target.task_id,
    taskUuid: target.task_uuid,
    taskWorkArtifactId: target.task_work_artifact_id,
  });
}

export function releaseTaskTargetsMatch(
  left: ReleaseCommandTarget | null | undefined,
  right: ReleaseCommandTarget | null | undefined,
): left is ReleaseCommandTarget {
  const leftKey = left ? bulkReleaseTargetKey(left) : null;
  const rightKey = right ? bulkReleaseTargetKey(right) : null;
  return Boolean(leftKey && rightKey && leftKey === rightKey);
}

export function releaseTargetToApiTarget(
  target: TaskWorkspaceReleaseTarget | null | undefined,
): ReleaseCommandTarget | null {
  if (!target || !target.authorityKey || !isMutableEvaluatorRole(target.role)) {
    return null;
  }
  return {
    assignee_user_id: target.assigneeUserId,
    assignment_decision_id: target.assignmentDecisionId,
    authority_key: target.authorityKey,
    task_id: target.taskId,
    task_uuid: target.taskUuid,
    task_work_artifact_id: target.taskWorkArtifactId,
    role: target.role,
  };
}

export function releaseCommandTargetToPreviewTarget(
  target: ReleaseCommandTarget,
): ReleasePreviewTarget {
  return {
    assignee_user_id: target.assignee_user_id,
    assignment_decision_id: target.assignment_decision_id,
    task_id: target.task_id,
    task_uuid: target.task_uuid,
    task_work_artifact_id: target.task_work_artifact_id,
    role: target.role,
  };
}

export function releaseTargetToPreviewTarget(
  target: TaskWorkspaceReleaseTarget | null | undefined,
): ReleasePreviewTarget | null {
  const commandTarget = releaseTargetToApiTarget(target);
  return commandTarget ? releaseCommandTargetToPreviewTarget(commandTarget) : null;
}

export function releaseTaskTargetFromLifecycleAction(
  action: SecondaryWorkflowReleaseAction | null | undefined,
  expectedRole?: TaskWorkspaceRole | null,
  options: { requireRestrictionEffects?: boolean } = {},
): ReleaseCommandTarget | null {
  return (
    releaseAffordanceFromLifecycleAction(action, expectedRole, options)
      ?.commandTarget ?? null
  );
}

export function releaseTaskTargetFromReleasePreview(
  preview: ReleasePreviewResponse | null | undefined,
  expectedRole?: TaskWorkspaceRole | null,
  options: { requireRestrictionEffects?: boolean } = {},
): ReleaseCommandTarget | null {
  if (!preview) {
    return null;
  }
  const actionTarget = releaseTaskTargetFromLifecycleAction(
    preview.release_action,
    expectedRole,
    options,
  );
  if (!actionTarget) {
    return null;
  }
  const previewCommandTarget = (preview as ReleasePreviewWithCommandTarget)
    .command_target;
  return previewCommandTarget &&
    releaseTaskTargetsMatch(previewCommandTarget, actionTarget)
    ? previewCommandTarget
    : null;
}

export function releasePreviewMatchesSubmittedTarget(
  preview: ReleasePreviewResponse | null | undefined,
  target: TaskWorkspaceReleaseTarget | null | undefined,
): boolean {
  if (!preview || !target) {
    return false;
  }
  const submittedTarget = releaseTargetToApiTarget(target);
  const previewTarget = releaseTaskTargetFromReleasePreview(
    preview,
    target.role,
    { requireRestrictionEffects: true },
  );
  const previewIdentityKey = previewTarget
    ? bulkReleaseTargetIdentityKey(previewTarget)
    : null;
  const submittedIdentityKey = submittedTarget
    ? bulkReleaseTargetIdentityKey(submittedTarget)
    : null;
  return Boolean(
    previewIdentityKey &&
      submittedIdentityKey &&
      previewIdentityKey === submittedIdentityKey,
  );
}

export function releasePreviewCommandTarget(
  preview: ReleasePreviewResponse | null | undefined,
  target: TaskWorkspaceReleaseTarget | null | undefined,
): ReleaseCommandTarget | null {
  if (!releasePreviewMatchesSubmittedTarget(preview, target)) {
    return null;
  }
  const previewTarget = releaseTaskTargetFromReleasePreview(
    preview,
    target?.role,
    { requireRestrictionEffects: true },
  );
  return previewTarget;
}

export function bulkReleasePreviewMatchesSubmittedTargets(
  preview: BulkReleasePreviewResponse | null | undefined,
  targets: ReleaseCommandTarget[],
): boolean {
  if (!preview || preview.release_actions.length !== targets.length) {
    return false;
  }
  const previewCommandTargets = (preview as BulkReleasePreviewWithCommandTargets)
    .command_targets;
  if (!previewCommandTargets || previewCommandTargets.length !== preview.release_actions.length) {
    return false;
  }
  const expectedKeys = new Set<string>();
  for (const target of targets) {
    const key = bulkReleaseTargetIdentityKey(target);
    if (!key || expectedKeys.has(key)) {
      return false;
    }
    expectedKeys.add(key);
  }
  const previewKeys = new Set<string>();
  for (const [index, action] of preview.release_actions.entries()) {
    const actionTarget = releaseTaskTargetFromLifecycleAction(action, action.role, {
      requireRestrictionEffects: true,
    });
    if (!actionTarget) {
      return false;
    }
    const previewCommandTarget = previewCommandTargets[index];
    if (!releaseTaskTargetsMatch(previewCommandTarget, actionTarget)) {
      return false;
    }
    const key = bulkReleaseTargetIdentityKey(previewCommandTarget);
    if (!key) {
      return false;
    }
    if (previewKeys.has(key)) {
      return false;
    }
    previewKeys.add(key);
  }
  if (previewKeys.size !== expectedKeys.size) {
    return false;
  }
  for (const key of expectedKeys) {
    if (!previewKeys.has(key)) {
      return false;
    }
  }
  return true;
}

export function bulkReleasePreviewCommandTargets(
  preview: BulkReleasePreviewResponse | null | undefined,
  targets: ReleaseCommandTarget[],
): ReleaseCommandTarget[] | null {
  if (!preview || !bulkReleasePreviewMatchesSubmittedTargets(preview, targets)) {
    return null;
  }
  const commandTargets: ReleaseCommandTarget[] = [];
  const previewCommandTargets = (preview as BulkReleasePreviewWithCommandTargets)
    .command_targets;
  if (!previewCommandTargets) {
    return null;
  }
  for (const [index, action] of preview.release_actions.entries()) {
    const actionTarget = releaseTaskTargetFromLifecycleAction(action, action.role, {
      requireRestrictionEffects: true,
    });
    if (!actionTarget) {
      return null;
    }
    const commandTarget = previewCommandTargets[index];
    if (!releaseTaskTargetsMatch(commandTarget, actionTarget)) {
      return null;
    }
    commandTargets.push(commandTarget);
  }
  return commandTargets;
}

export function liveTaskReleaseTarget(
  task: LiveTaskItem,
): ExecutableSecondaryReleaseTarget | null {
  return liveTaskReleaseAffordance(task)?.target ?? null;
}

export function liveTaskReleaseAffordance(
  task: LiveTaskItem,
): TaskWorkspaceReleaseAffordance | null {
  return releaseAffordanceFromLifecycleAction(
    liveTaskLifecycleReleaseAction(task),
    task.role,
  );
}

export function liveTaskReleaseTaskId(task: LiveTaskItem): string | null {
  return liveTaskReleaseTarget(task)?.taskId ?? null;
}

export function liveTaskWillEnsureRestriction(task: LiveTaskItem): boolean {
  return liveTaskReleaseTarget(task)?.willEnsureRestrictions === true;
}

export function liveTaskAdminActionStatus(task: LiveTaskItem): string {
  const summary = task.lifecycle?.finding_summary;
  if (!summary || summary.status === "none") {
    return "none";
  }
  switch (summary.primary_code as SecondaryWorkflowFindingCode | null) {
    case "needs_reassignment":
      return "needs_reassignment";
    case "assignment_concern_escalated":
      return "assignment_concern_escalated";
    case "protocol_deviation_recorded":
      return "protocol_deviation";
    default:
      return "action_required";
  }
}

export function liveTaskNeedsAdminAction(task: LiveTaskItem): boolean {
  return liveTaskAdminActionStatus(task) !== "none";
}

export function buildTaskWorkspaceCapabilities(args: {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  previewActionsEnabled: boolean;
  previewPlanIsMutable?: boolean;
  selectedCase: AdminWorkspaceCaseListItem | null;
  selectedInspectorRole: TaskWorkspaceRole | undefined;
  selectedLiveTask: LiveTaskItem | null;
  selectedPreviewRow: PreviewTaskRow | null;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
}): TaskWorkspaceCapabilities {
  const isPlannerPreview =
    args.workspaceKey === "planner" && args.mode === "preview";
  const plannerPreviewActionable = isPlannerPreview && args.previewActionsEnabled;
  const freshMutablePlannerPreview =
    plannerPreviewActionable && args.previewPlanIsMutable !== false;
  const isBrowseLive = args.workspaceKey === "browse" && args.mode === "live";
  const selectedLiveTaskCanRelease = Boolean(
    isBrowseLive &&
      args.selectedLiveTask &&
      isLiveTaskReleaseEligible(args.selectedLiveTask),
  );

  return {
    canEditPlannerRestrictions: freshMutablePlannerPreview && Boolean(args.selectedCase),
    canOpenDraftIssues: plannerPreviewActionable,
    canRecomputePlannerDraft: freshMutablePlannerPreview,
    canPublishPlannerDraft: plannerPreviewActionable,
    canReleaseLiveTask: selectedLiveTaskCanRelease,
    canReleaseTaskCards: freshMutablePlannerPreview && Boolean(args.selectedCase),
    canManageCaseParticipants:
      (isBrowseLive || freshMutablePlannerPreview) &&
      Boolean(args.selectedCase),
    canResolveAssignmentConcern: isBrowseLive,
  };
}
