export const ADMIN_ASSIGNMENT_STATUS_VALUES = [
  "not_applicable",
  "unassigned",
  "task_assigned",
  "task_in_progress",
  "task_locked",
  "task_overdue_warning",
  "task_overdue_escalated",
  "task_needs_reassignment",
  "task_superseded",
] as const;
export type AdminAssignmentStatus = (typeof ADMIN_ASSIGNMENT_STATUS_VALUES)[number];

export const ADMIN_LIVE_TASK_STATUS_VALUES = [
  "task_assigned",
  "task_in_progress",
  "task_locked",
  "task_overdue_warning",
  "task_overdue_escalated",
  "task_needs_reassignment",
  "task_superseded",
] as const;
export type AdminLiveTaskStatus = (typeof ADMIN_LIVE_TASK_STATUS_VALUES)[number];

export const ADMIN_ASSIGNMENT_ATTENTION_STATE_VALUES = [
  "clear",
  "pending_reviewer_response",
  "escalated_to_admin",
  "protocol_deviation",
] as const;
export type AdminAssignmentAttentionState =
  (typeof ADMIN_ASSIGNMENT_ATTENTION_STATE_VALUES)[number];

export const ADMIN_ASSIGNMENT_CHANGE_VALUES = [
  "unchanged",
  "will_assign",
  "will_release",
  "will_reassign",
  "no_evaluator_available",
] as const;
export type AdminAssignmentChange = (typeof ADMIN_ASSIGNMENT_CHANGE_VALUES)[number];

export const ADMIN_ASSIGNMENT_DUE_STATE_VALUES = [
  "overdue",
  "scheduled",
  "missing",
] as const;
export type AdminAssignmentDueState = (typeof ADMIN_ASSIGNMENT_DUE_STATE_VALUES)[number];

export const ADMIN_ASSIGNMENT_SUBMITTED_STATE_VALUES = [
  "submitted",
  "locked_only",
  "missing",
] as const;
export type AdminAssignmentSubmittedState =
  (typeof ADMIN_ASSIGNMENT_SUBMITTED_STATE_VALUES)[number];

export const ADMIN_TASK_COMPLETION_STATE_VALUES = [
  "completed",
  "pending",
] as const;
export type AdminTaskCompletionState = (typeof ADMIN_TASK_COMPLETION_STATE_VALUES)[number];

export const ADMIN_TASK_STAGE_VALUES = [
  "assigned",
  "manual_chart_review",
  "initial_plan",
  "chat_ehr_chart_review",
  "updated_plan",
  "plan",
  "utility_questionnaire",
  "efficiency_questionnaire",
  "submitted",
] as const;
export type AdminTaskStage = (typeof ADMIN_TASK_STAGE_VALUES)[number];

export const ADMIN_ACTION_FILTER_VALUES = [
  "action_required",
  "needs_reassignment",
  "assignment_concern_escalated",
  "protocol_deviation",
  "no_action",
] as const;
export type AdminActionFilterValue = (typeof ADMIN_ACTION_FILTER_VALUES)[number];

export const ADMIN_TASK_WORKSPACE_SORT_KEYS = [
  "case_id",
  "block_label",
  "assignee_display_name",
  "status",
  "task_stage",
  "due_at",
  "submitted_at",
  "locked_at",
] as const;
export type AdminTaskWorkspaceSortKey = (typeof ADMIN_TASK_WORKSPACE_SORT_KEYS)[number];
