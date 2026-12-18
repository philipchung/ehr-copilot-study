import type { AdminAssignmentPlan, AdminWorkspaceTaskListItem } from "../../../api/admin";
import { stableJsonEqual } from "../../../stableJson";
import {
  adminCasesExplorerSearch,
  adminTaskWorkspaceModeSearch,
  mergeAdminWorkspaceSearchSlices,
  sharedAdminWorkspaceSearch,
  type AdminCasesSearch,
} from "../workspace";
import {
  adminAssignmentAttentionTone,
  adminTaskTone,
} from "../adminPageHelpers";
import { blockModeForPhase } from "../workspaceResolver";
import {
  humanizeCaseStatus,
  NEEDS_ASSIGNMENT_LABEL,
  humanizeTaskStatus,
  yesNoPendingLabel,
} from "../../../pageUtils";

export type NavigateToWorkspace = (
  next: AdminCasesSearch | ((current: AdminCasesSearch) => AdminCasesSearch),
  replace?: boolean,
) => void | Promise<void>;

export type MutablePreviewTaskKey =
  | "anes_b_evaluation"
  | "anes_c_evaluation"
  | "anes_d_evaluation";

const MUTABLE_TASK_KEYS = new Set<MutablePreviewTaskKey>([
  "anes_b_evaluation",
  "anes_c_evaluation",
  "anes_d_evaluation",
]);

export const UNASSIGNED_PREVIEW_RATER_FILTER = "__unassigned__";
export const NEEDS_ASSIGNMENT_PREVIEW_LABEL = NEEDS_ASSIGNMENT_LABEL;

export type AssignmentFilterEntry = {
  key: string;
  display: string;
  clear: Partial<AdminCasesSearch>;
};

export type PreviewChangeValue =
  | "unchanged"
  | "will_assign"
  | "will_release"
  | "will_reassign"
  | "no_evaluator_available";

export function humanizePreviewStatus(status: string) {
  return ["awaiting_assignment", "task_needs_assignment", "unassigned"].includes(status)
    ? NEEDS_ASSIGNMENT_PREVIEW_LABEL
    : status === "not_applicable"
      ? "Not applicable"
      : humanizeTaskStatus(status);
}

export function isNotApplicablePreviewTask(
  row: AdminAssignmentPlan["task_rows"][number],
) {
  return row.status === "not_applicable";
}

export function previewAssigneeDisplayLabel(
  row: AdminAssignmentPlan["task_rows"][number],
  config: { planned: boolean },
) {
  const userId = config.planned ? row.planned_assignee_user_id : row.current_assignee_user_id;
  const displayName = config.planned
    ? row.planned_assignee_display_name
    : row.current_assignee_display_name;
  if (displayName) {
    return displayName;
  }
  if (userId) {
    return userId;
  }
  return isNotApplicablePreviewTask(row) ? "--" : NEEDS_ASSIGNMENT_PREVIEW_LABEL;
}

export function previewAssigneeBucketUserId(
  row: AdminAssignmentPlan["task_rows"][number],
  config: { planned: boolean },
) {
  const userId = config.planned ? row.planned_assignee_user_id : row.current_assignee_user_id;
  if (userId) {
    return userId;
  }
  return isNotApplicablePreviewTask(row) ? null : UNASSIGNED_PREVIEW_RATER_FILTER;
}

export function previewAssigneeBucketLabel(
  row: AdminAssignmentPlan["task_rows"][number],
  config: { planned: boolean },
) {
  const bucketUserId = previewAssigneeBucketUserId(row, config);
  if (!bucketUserId) {
    return null;
  }
  const displayName = config.planned
    ? row.planned_assignee_display_name
    : row.current_assignee_display_name;
  if (displayName) {
    return displayName;
  }
  return bucketUserId === UNASSIGNED_PREVIEW_RATER_FILTER
    ? NEEDS_ASSIGNMENT_PREVIEW_LABEL
    : bucketUserId;
}

export function previewAssigneeNeedsAssignment(
  row: AdminAssignmentPlan["task_rows"][number],
  config: { planned: boolean },
) {
  const userId = config.planned ? row.planned_assignee_user_id : row.current_assignee_user_id;
  const displayName = config.planned
    ? row.planned_assignee_display_name
    : row.current_assignee_display_name;
  return !userId && !displayName && !isNotApplicablePreviewTask(row);
}

export function previewCandidateCountLabel(row: AdminAssignmentPlan["task_rows"][number]) {
  if (isNotApplicablePreviewTask(row)) {
    return "--";
  }
  const candidates = row.candidate_users ?? [];
  if (!candidates.length || candidates.length !== row.candidate_count) {
    return String(row.candidate_count);
  }
  const eligibleCount = candidates.filter((candidate) => !candidate.excluded).length;
  return eligibleCount === row.candidate_count
    ? String(row.candidate_count)
    : `${eligibleCount} eligible / ${row.candidate_count} total`;
}

export function previewCandidateCountTitle(row: AdminAssignmentPlan["task_rows"][number]) {
  if (isNotApplicablePreviewTask(row)) {
    return "This task is not applicable for the case.";
  }
  const candidates = row.candidate_users ?? [];
  if (!candidates.length || candidates.length !== row.candidate_count) {
    return `${row.candidate_count} candidate(s) in the role pool after hard case-exposure exclusions.`;
  }
  const eligibleCount = candidates.filter((candidate) => !candidate.excluded).length;
  const excludedCount = row.candidate_count - eligibleCount;
  return `${eligibleCount} eligible candidate(s); ${excludedCount} excluded by task restrictions, manual exclusions, or another B/C/D assignment on this case; ${row.candidate_count} total after hard case-exposure exclusions.`;
}

export function previewCandidateCountFilterValue(
  row: AdminAssignmentPlan["task_rows"][number],
) {
  return isNotApplicablePreviewTask(row) ? null : String(row.candidate_count);
}

const LIVE_ONLY_TASK_WORKSPACE_KEYS = [
  "admin_queue",
  "assignment_attention_state",
  "task_stage",
  "due_state",
  "submitted_state",
] as const;

const PREVIEW_ONLY_TASK_WORKSPACE_KEYS = [
  "current_rater_user_id",
  "procedure_query",
  "procedure_date",
  "candidate_count",
  "change",
  "changed_only",
  "unassignable_only",
] as const;

function withoutKeys<TSearch extends Record<string, unknown>>(
  search: TSearch,
  keys: readonly (keyof TSearch)[],
): Partial<TSearch> {
  const next = { ...search };
  for (const key of keys) {
    delete next[key];
  }
  return next;
}

export function isMutablePreviewTask(
  row: AdminAssignmentPlan["task_rows"][number],
): row is AdminAssignmentPlan["task_rows"][number] & { task_key: MutablePreviewTaskKey } {
  return MUTABLE_TASK_KEYS.has(row.task_key as MutablePreviewTaskKey) && !row.immutable;
}

export function previewDraftMatchesAcceptedVersion(
  draft: AdminAssignmentPlan["working_draft"] | null | undefined,
  acceptedVersion:
    | AdminAssignmentPlan["selected_accepted_version"]
    | AdminAssignmentPlan["accepted_versions"][number]
    | null
    | undefined,
) {
  if (!draft || !acceptedVersion) {
    return false;
  }
  return (
    stableJsonEqual(draft.planner_inputs_json, acceptedVersion.planner_inputs_json) &&
    stableJsonEqual(
      draft.planned_assignments_json,
      acceptedVersion.planned_assignments_json,
    )
  );
}

type AcceptedVersionWithOptionalScoringMetadata =
  | (NonNullable<AdminAssignmentPlan["selected_accepted_version"]> & {
      has_current_scoring_weights?: boolean | null;
    })
  | (AdminAssignmentPlan["accepted_versions"][number] & {
      has_current_scoring_weights?: boolean | null;
    });

export function acceptedPreviewVersionMetadataIsFresh(
  acceptedVersion: AcceptedVersionWithOptionalScoringMetadata | null | undefined,
) {
  return (
    Boolean(acceptedVersion) &&
    acceptedVersion?.is_stale !== true &&
    acceptedVersion?.has_current_scoring_weights !== false
  );
}

export function previewDraftMatchesMetadataFreshAcceptedVersion(
  draft: AdminAssignmentPlan["working_draft"] | null | undefined,
  acceptedVersion: AcceptedVersionWithOptionalScoringMetadata | null | undefined,
) {
  return (
    acceptedPreviewVersionMetadataIsFresh(acceptedVersion) &&
    previewDraftMatchesAcceptedVersion(draft, acceptedVersion)
  );
}

export function previewRowRestrictionUserIds(
  row: AdminAssignmentPlan["task_rows"][number],
) {
  if (!isMutablePreviewTask(row)) {
    return [];
  }
  const restrictions = (
    row as AdminAssignmentPlan["task_rows"][number] & {
      active_restrictions?: Array<{ restricted_user_id: string }>;
    }
  ).active_restrictions ?? [];
  return restrictions.map((restriction) => restriction.restricted_user_id);
}

export function previewRowRestrictionCount(
  row: AdminAssignmentPlan["task_rows"][number],
) {
  return (
    (
      row as AdminAssignmentPlan["task_rows"][number] & {
        active_restriction_count?: number;
      }
    ).active_restriction_count ?? previewRowRestrictionUserIds(row).length
  );
}

export function previewRowRestrictionTitle(row: AdminAssignmentPlan["task_rows"][number]) {
  if (isNotApplicablePreviewTask(row)) {
    return "This task is not applicable for the case.";
  }
  const count = previewRowRestrictionCount(row);
  return count
    ? `${count} active evaluator restriction(s) block reassignment to this task.`
    : "No active evaluator restrictions block reassignment to this task.";
}

export function nextTaskWorkspaceStateForMode(
  current: AdminCasesSearch,
  nextMode: NonNullable<AdminCasesSearch["mode"]>,
): AdminCasesSearch {
  const shared = sharedAdminWorkspaceSearch(current);
  const casesExplorer = adminCasesExplorerSearch(current);
  const taskWorkspace = adminTaskWorkspaceModeSearch(current);
  return mergeAdminWorkspaceSearchSlices({
    shared: {
      ...shared,
      mode: nextMode,
    },
    casesExplorer: {
      ...withoutKeys(
        casesExplorer,
        nextMode === "preview" ? ["admin_action"] : [],
      ),
      admin_action: nextMode === "preview" ? undefined : current.admin_action,
      specialty: nextMode === "live" ? undefined : current.specialty,
    },
    taskWorkspace: {
      ...withoutKeys(
        taskWorkspace,
        nextMode === "preview"
          ? LIVE_ONLY_TASK_WORKSPACE_KEYS
          : PREVIEW_ONLY_TASK_WORKSPACE_KEYS,
      ),
      rater_user_id:
        nextMode === "live" && current.rater_user_id === UNASSIGNED_PREVIEW_RATER_FILTER
          ? undefined
          : current.rater_user_id,
    },
  });
}

export function nextTaskWorkspaceStateForView(
  current: AdminCasesSearch,
  nextView: NonNullable<AdminCasesSearch["view"]>,
): AdminCasesSearch {
  const shared = sharedAdminWorkspaceSearch(current);
  const casesExplorer = adminCasesExplorerSearch(current);
  const taskWorkspace = adminTaskWorkspaceModeSearch(current);
  if (nextView === "task" || nextView === "cases") {
    return mergeAdminWorkspaceSearchSlices({
      shared: {
        ...shared,
        view: nextView,
        focus_rater_user_id: undefined,
        page: 1,
      },
      casesExplorer,
      taskWorkspace,
    });
  }
  return mergeAdminWorkspaceSearchSlices({
    shared: {
      ...shared,
      view: nextView,
      focus_case_id: undefined,
      focus_role: undefined,
      focus_task_id: undefined,
      focus_rater_user_id: undefined,
      page: 1,
    },
    casesExplorer: {
      ...casesExplorer,
      specialty: undefined,
    },
    taskWorkspace: withoutKeys(taskWorkspace, [
      "rater_user_id",
      "current_rater_user_id",
      "role",
      "status",
      "assignment_attention_state",
      "procedure_query",
      "procedure_date",
      "candidate_count",
      "change",
      "task_stage",
      "due_state",
      "submitted_state",
      "changed_only",
      "unassignable_only",
    ]),
  });
}

export function currentCountLabel(count: number, label: string) {
  if (!count) {
    return "0";
  }
  const singularLabel = count === 1 && label.endsWith("s") ? label.slice(0, -1) : label;
  return `${count} ${singularLabel}`;
}

export function humanizeAssignmentAttentionState(state: string | null | undefined) {
  if (!state) {
    return "Clear";
  }
  return humanizeCaseStatus(state);
}

export function assignmentAttentionBadgeTone(state: string | null | undefined) {
  return adminAssignmentAttentionTone(state);
}

export function humanizePreviewChange(
  row: AdminAssignmentPlan["task_rows"][number],
) {
  return humanizePreviewChangeValue(previewChangeValue(row));
}

export function previewChangeTone(row: AdminAssignmentPlan["task_rows"][number]) {
  switch (previewChangeValue(row)) {
    case "will_assign":
      return "assigned" as const;
    case "will_release":
    case "will_reassign":
      return "unassigned" as const;
    case "no_evaluator_available":
      return "danger" as const;
    default:
      return "not-applicable" as const;
  }
}

export function previewChangeValue(
  row: AdminAssignmentPlan["task_rows"][number],
): PreviewChangeValue {
  if (
    row.current_assignee_user_id === row.planned_assignee_user_id &&
    row.planned_assignee_user_id
  ) {
    return "unchanged";
  }
  if (
    row.current_assignee_user_id === row.planned_assignee_user_id &&
    row.is_unassignable
  ) {
    return "no_evaluator_available";
  }
  if (!row.current_assignee_user_id && row.planned_assignee_user_id) {
    return "will_assign";
  }
  if (row.current_assignee_user_id && !row.planned_assignee_user_id) {
    return "will_release";
  }
  if (row.current_assignee_user_id && row.planned_assignee_user_id) {
    return "will_reassign";
  }
  return "unchanged";
}

export function previewFocusTaskId(row: AdminAssignmentPlan["task_rows"][number]) {
  return row.task_id ?? `${row.case_id}:${row.task_key}`;
}

export function previewDisplayTaskId(row: AdminAssignmentPlan["task_rows"][number]) {
  if (row.task_id) {
    return row.task_id;
  }
  const caseRoot = row.case_id.slice(0, 6);
  const suffix =
    row.task_key === "anes_b_evaluation"
      ? "02"
      : row.task_key === "anes_c_evaluation"
        ? "03"
        : row.task_key === "anes_d_evaluation"
          ? "04"
          : "01";
  return `${caseRoot}${suffix}`;
}

export function adminWorkspaceViewLabel(view: NonNullable<AdminCasesSearch["view"]>) {
  switch (view) {
    case "task":
      return "Task View";
    case "matrix":
      return "Matrix";
    case "rater":
      return "Rater View";
    default:
      return "Case View";
  }
}

export function humanizePreviewChangeValue(value: PreviewChangeValue) {
  switch (value) {
    case "will_assign":
      return "Will assign";
    case "will_release":
      return "Will release";
    case "will_reassign":
      return "Will reassign";
    case "no_evaluator_available":
      return "No evaluator available";
    default:
      return "Unchanged";
  }
}

export function taskStatusTone(status: string) {
  return adminTaskTone(status);
}

export function liveTaskId(task: AdminWorkspaceTaskListItem) {
  return task.current.task_id ?? "";
}

export function liveTaskRowId(task: AdminWorkspaceTaskListItem) {
  return task.current.task_uuid ?? "";
}

export function liveTaskStatus(task: AdminWorkspaceTaskListItem) {
  return task.current.status ?? "task_assigned";
}

export function liveTaskStage(task: AdminWorkspaceTaskListItem) {
  return task.current.task_stage ?? task.current.task_step;
}

export function liveTaskDueAt(task: AdminWorkspaceTaskListItem) {
  return task.current.due_at;
}

export function liveTaskSubmittedAt(task: AdminWorkspaceTaskListItem) {
  return task.current.submitted_at;
}

export function liveTaskLockedAt(task: AdminWorkspaceTaskListItem) {
  return task.current.locked_at;
}

type QueueDecoratedLiveTask = AdminWorkspaceTaskListItem & {
  in_admin_queue?: boolean;
  queue_reason?: string | null;
  queue_entered_at?: string | null;
};

export function liveTaskInAdminQueue(task: AdminWorkspaceTaskListItem) {
  return Boolean((task as QueueDecoratedLiveTask).in_admin_queue);
}

export function liveTaskQueueReason(task: AdminWorkspaceTaskListItem) {
  return (task as QueueDecoratedLiveTask).queue_reason ?? null;
}

export function liveTaskQueueEnteredAt(task: AdminWorkspaceTaskListItem) {
  return (task as QueueDecoratedLiveTask).queue_entered_at ?? null;
}

export function humanizeAdminQueueReason(reason: string | null | undefined) {
  switch (reason) {
    case "auto_publish_unassigned":
      return "Unassignable on publish";
    case "released_from_live":
      return "Released from live";
    case "released_for_reviewer_exposure":
      return "Reviewer exposure";
    case "insufficient_expertise_released":
      return "Insufficient expertise";
    case "ineligible_reviewer":
      return "Reviewer no longer eligible";
    case "manual_exclusion_pending":
      return "Manual restriction pending";
    case "started_task_override_required":
      return "Started-task override required";
    default:
      return "Queued";
  }
}

export function liveTaskAssigneeUserId(task: AdminWorkspaceTaskListItem) {
  return task.current.assignee_user_id;
}

export function liveTaskAssigneeDisplayName(task: AdminWorkspaceTaskListItem) {
  return task.current.assignee_display_name;
}

export function dueState(task: AdminWorkspaceTaskListItem) {
  const dueAt = liveTaskDueAt(task);
  if (!dueAt) {
    return "missing" as const;
  }
  const status = liveTaskStatus(task);
  return status === "task_overdue_warning" || status === "task_overdue_escalated"
    ? ("overdue" as const)
    : ("scheduled" as const);
}

export function dueTone(task: AdminWorkspaceTaskListItem) {
  if (!liveTaskDueAt(task)) {
    return "not-applicable";
  }
  return dueState(task) === "overdue" ? "danger" : "assigned";
}

export function submittedState(task: AdminWorkspaceTaskListItem) {
  if (liveTaskSubmittedAt(task)) {
    return "submitted" as const;
  }
  if (liveTaskLockedAt(task)) {
    return "locked_only" as const;
  }
  return "missing" as const;
}

export function submittedTone(task: AdminWorkspaceTaskListItem) {
  if (liveTaskSubmittedAt(task)) {
    return "locked";
  }
  if (liveTaskLockedAt(task)) {
    return "assigned";
  }
  return "not-applicable";
}

export function humanizeSubmittedStateLabel(value: "submitted" | "locked_only" | "missing") {
  if (value === "submitted") {
    return "Submitted";
  }
  if (value === "locked_only") {
    return "Completed";
  }
  return "Not submitted";
}

export function matchesFocusedLiveTask(
  task: AdminWorkspaceTaskListItem,
  search: AdminCasesSearch,
) {
  if (search.focus_task_id && liveTaskId(task) !== search.focus_task_id) {
    return false;
  }
  if (search.focus_case_id && task.case_id !== search.focus_case_id) {
    return false;
  }
  if (search.focus_role && task.role !== search.focus_role) {
    return false;
  }
  return Boolean(search.focus_case_id || search.focus_task_id);
}

export function subsetStateValue(value: boolean | null | undefined) {
  if (value === true) {
    return "yes" as const;
  }
  if (value === false) {
    return "no" as const;
  }
  return "pending" as const;
}

export function humanizeSubsetStateLabel(
  value: NonNullable<AdminCasesSearch["subset_state"]>,
) {
  return yesNoPendingLabel(
    value === "yes" ? true : value === "no" ? false : null,
  );
}

export function assignmentAttentionLabels(
  task: Pick<AdminWorkspaceTaskListItem, "assignment_attention_state" | "active_assignment_concern_status">,
) {
  const labels = [humanizeAssignmentAttentionState(task.assignment_attention_state)];
  if (task.active_assignment_concern_status) {
    const concernLabel = humanizeCaseStatus(task.active_assignment_concern_status);
    if (!labels.includes(concernLabel)) {
      labels.push(concernLabel);
    }
  }
  return labels;
}

export function blockCloseAt(block: AdminAssignmentPlan["block"] | null | undefined) {
  if (!block) {
    return null;
  }
  return new Date(block.end_at);
}

export function humanizeBlockCloseState(
  block: AdminAssignmentPlan["block"] | null | undefined,
  options?: { studyClockActive?: boolean },
) {
  if (!block) {
    return "No block selected";
  }
  if (
    block.phase === "phase_2_queue" ||
    block.phase === "phase_2_active" ||
    block.phase === "complete"
  ) {
    return "Closed";
  }
  if (options?.studyClockActive) {
    return "Open";
  }
  const closesAt = blockCloseAt(block);
  if (!closesAt) {
    return "Open";
  }
  const remainingMs = closesAt.getTime() - Date.now();
  if (remainingMs <= 0) {
    return "Open past close window";
  }
  const remainingDays = Math.ceil(remainingMs / (1000 * 60 * 60 * 24));
  return remainingDays <= 1
    ? "Open · closes within 1 day"
    : `Open · closes in ${remainingDays} days`;
}

export { blockModeForPhase };
