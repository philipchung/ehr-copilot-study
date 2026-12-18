import type {
  AdminAssignmentChange,
  AdminAssignmentDueState,
  AdminAssignmentAttentionState,
  AdminAssignmentStatus,
  AdminAssignmentSubmittedState,
  AdminTaskCompletionState,
  AdminLiveTaskStatus,
  AdminTaskStage,
  AdminTaskWorkspaceSortKey,
} from "../../adminTaskFilters";
import type { AdminAssignmentPlanSelectionSource } from "../assignmentPlanTypes";
import type { SortDirection } from "../../lib/routeSearch";

export type AdminPlanSelectionMode = AdminAssignmentPlanSelectionSource;
export type AdminAssignmentPlanSelectionMode = AdminPlanSelectionMode;

export type AdminCasesRouteSearch = {
  workspace?: "browse" | "planner";
  view?: "cases" | "matrix" | "rater" | "task";
  mode?: "live" | "preview";
  block_scope?: "all" | "block" | "phase";
  plan_selection?: AdminPlanSelectionMode;
  admin_queue?: "yes" | "no";
  search?: string;
  block_id?: string;
  accepted_version_id?: string;
  block_phase?: "phase_1_active" | "phase_2_queue" | "phase_2_active" | "complete";
  admin_action?: AdminCaseActionFilterValue;
  subset_state?: "all" | "pending" | "yes" | "no";
  case_status?:
    | "case_phase_1_active"
    | "case_phase_1_ready"
    | "case_phase_2_active"
    | "case_complete"
    | "case_void";
  specialty?: string;
  a_status?: AdminAssignmentStatus;
  b_status?: AdminAssignmentStatus;
  c_status?: AdminAssignmentStatus;
  d_status?: AdminAssignmentStatus;
  a_assignee?: string;
  b_assignee?: string;
  c_assignee?: string;
  d_assignee?: string;
  role?: "A" | "B" | "C" | "D";
  case_id?: string;
  rater_user_id?: string;
  current_rater_user_id?: string;
  status?: AdminAssignmentStatus;
  live_task_status?: AdminLiveTaskStatus;
  completion_state?: AdminTaskCompletionState;
  assignment_attention_state?: AdminAssignmentAttentionState;
  procedure_query?: string;
  procedure_date?: string;
  candidate_count?: string;
  change?: AdminAssignmentChange;
  task_stage?: AdminTaskStage;
  due_state?: AdminAssignmentDueState;
  submitted_state?: AdminAssignmentSubmittedState;
  changed_only?: boolean;
  unassignable_only?: boolean;
  sort_key?: AdminCasesWorkspaceSortKey;
  sort_direction?: SortDirection;
  workflow_role?: "A" | "B" | "C" | "D";
  workflow_progress?: "assigned" | "completed";
  page?: number;
  focus_case_id?: string;
  focus_role?: "A" | "B" | "C" | "D";
  focus_task_id?: string;
  focus_rater_user_id?: string;
};

export type AdminTaskWorkspaceLiveRouteSearch = Pick<
  AdminCasesRouteSearch,
  | "admin_action"
  | "admin_queue"
  | "block_id"
  | "case_id"
  | "completion_state"
  | "due_state"
  | "assignment_attention_state"
  | "page"
  | "rater_user_id"
  | "role"
  | "sort_direction"
  | "live_task_status"
  | "subset_state"
  | "submitted_state"
  | "task_stage"
> & { sort_key?: AdminTaskWorkspaceSortKey };

export type AdminTaskWorkspacePreviewRouteSearch = Pick<
  AdminCasesRouteSearch,
  | "candidate_count"
  | "change"
  | "changed_only"
  | "current_rater_user_id"
  | "procedure_date"
  | "procedure_query"
  | "role"
  | "rater_user_id"
  | "sort_direction"
  | "specialty"
  | "status"
  | "subset_state"
  | "unassignable_only"
> & { sort_key?: AdminTaskWorkspaceSortKey };

export type AdminOperationsRouteSearch = {
  job_type?: string;
  status?: string;
  source?: string;
  search?: string;
  page?: number;
  focus_row?: string;
};

export type DashboardCompletionResolution = "daily" | "block";

export type AdminCaseSortKey =
  | "case_id"
  | "block_label"
  | "procedure_date"
  | "surgical_specialty"
  | "procedure_name"
  | "case_status"
  | "subset_selected"
  | "anes_a_display_name"
  | "chart_review_plan_creation"
  | "anes_a_eval"
  | "anes_b_eval"
  | "anes_c_eval"
  | "anes_d_eval";

export type AdminCasesWorkspaceSortKey = AdminCaseSortKey | AdminTaskWorkspaceSortKey;

export type AdminCaseActionFilterValue =
  | "action_required"
  | "no_action"
  | "multiple"
  | "needs_reassignment"
  | "protocol_deviation"
  | "assignment_concern_escalated";
