import type {
  AdminTaskWorkspaceTaskDetail,
  AdminAssignmentPlan,
  AdminWorkspaceTaskDetail,
  AdminWorkspaceTaskListItem,
  BulkReleasePreviewResponse,
  ReleasePreviewResponse,
  ReleaseCommandTarget,
  TaskWorkspacePublishIssue,
  TaskWorkspacePublishIssueRowRef,
} from "../../../api/admin";
export type { RaterCorrectionTarget } from "../raterCorrectionActions";

export const TASK_WORKSPACE_ROLES = ["A", "B", "C", "D"] as const;
export const MUTABLE_EVALUATOR_ROLES = ["B", "C", "D"] as const;

export type TaskWorkspaceRole = (typeof TASK_WORKSPACE_ROLES)[number];
export type MutableEvaluatorRole = (typeof MUTABLE_EVALUATOR_ROLES)[number];
export type SecondaryRole = MutableEvaluatorRole;

export function isTaskWorkspaceRole(value: unknown): value is TaskWorkspaceRole {
  return typeof value === "string" && TASK_WORKSPACE_ROLES.includes(value as TaskWorkspaceRole);
}

export function isMutableEvaluatorRole(value: unknown): value is MutableEvaluatorRole {
  return typeof value === "string" && MUTABLE_EVALUATOR_ROLES.includes(value as MutableEvaluatorRole);
}

export type FilterOption = { value: string; label: string };
export type PreviewState = AdminAssignmentPlan;
export type PreviewTaskRow = AdminAssignmentPlan["task_rows"][number];
export type LiveTaskQueueReason =
  | "auto_publish_unassigned"
  | "released_from_live"
  | "released_for_reviewer_exposure"
  | "insufficient_expertise_released"
  | "ineligible_reviewer"
  | "manual_exclusion_pending"
  | "started_task_override_required";
export type LiveTaskItem = AdminWorkspaceTaskListItem & {
  in_admin_queue?: boolean;
  queue_reason?: LiveTaskQueueReason | null;
  queue_entered_at?: string | null;
};

export type PreviewMatrixRow = {
  userId: string;
  label: string;
  B: number;
  C: number;
  D: number;
  warnings: number;
  unassignable: number;
};

export type PreviewRaterSummary = {
  userId: string;
  label: string;
  totalCount: number;
  byRole: { B: number; C: number; D: number };
  unassignableCount: number;
};

export type PreviewTaskSummary = {
  role: SecondaryRole;
  label: string;
  totalCount: number;
  changedCount: number;
  unassignableCount: number;
};

export type SelectedSliceItem = {
  rowKey: string;
  caseId: string;
  caseDisplayName: string;
  caseLabel: string;
  role: TaskWorkspaceRole;
  statusLabel: string;
  assigneeLabel: string;
  taskId: string;
  displayTaskId: string;
};

export type AssignmentControlsTarget = {
  caseId: string;
  caseLabel: string;
  blockId: string | null;
  initialRole?: SecondaryRole | null;
  surfaceKey?: string;
} | null;

export type ParticipantRemovalTarget = {
  userId: string;
  displayName: string;
} | null;

export type ConcernResolutionTarget = {
  taskId: string;
  reviewerDisplayName: string;
  blockId: string | null;
  caseId: string | null;
  role: SecondaryRole | null;
  decision: "release" | "override_keep";
} | null;

export type ConstraintTarget =
  | AdminWorkspaceTaskDetail
  | AdminTaskWorkspaceTaskDetail
  | PreviewTaskRow
  | null;

export type TaskWorkspaceReleaseTarget = {
  assigneeUserId: string;
  assignmentDecisionId: string;
  authorityKey: string;
  taskId: string;
  taskUuid: string;
  taskWorkArtifactId: string;
  role: TaskWorkspaceRole;
  caseId?: string | null;
  caseDisplayName?: string | null;
  willEnsureRestrictions: boolean;
};

export type ReleaseDialogState = {
  target: TaskWorkspaceReleaseTarget;
  reason: string;
  contextKey?: string;
  preview: ReleasePreviewResponse | null;
  loading: boolean;
  error: string | null;
} | null;

export type BulkReleaseDialogState = {
  taskIds: string[];
  targets: ReleaseCommandTarget[];
  reason: string;
  contextKey?: string;
  preview: BulkReleasePreviewResponse | null;
  loading: boolean;
  error: string | null;
} | null;

export type DraftIssueFocusState = {
  code: TaskWorkspacePublishIssue["code"];
  title: TaskWorkspacePublishIssue["title"];
  rowScoped: boolean;
  affectedRows: TaskWorkspacePublishIssueRowRef[];
};
