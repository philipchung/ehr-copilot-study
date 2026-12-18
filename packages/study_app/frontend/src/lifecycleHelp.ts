export const BLOCK_PHASE_HELP = {
  phase_1_active:
    "Configured Anes-A block window in the study timezone. New Anes-A intake may be open or paused for this block, while unfinished Anes-A cases still roll forward when the window ends.",
  phase_2_queue:
    "Phase 1 has ended. Admin can review and recompute Anes-B/C/D matching in the Assignment Planner, but Anes-B/C/D raters cannot see or start those tasks yet.",
  phase_2_active:
    "Phase 2 assignments are live. Anes-B/C/D raters can work, admin can reassign incomplete tasks, overdue warning begins after 7 days, and escalation begins after 14 days.",
  complete:
    "All applicable retained tasks in this block are completed. The block is complete and remains available only for review and history.",
} as const;

export const CASE_STATUS_HELP = {
  case_phase_1_active: "Anes-A work is still in progress for this case.",
  case_phase_1_ready:
    "Anes-A is completed and the case is ready to enter Phase 2 once the block is released.",
  case_phase_2_active:
    "At least one applicable Anes-B/C/D task is live or needs assignment.",
  case_complete: "All applicable tasks for this case are completed.",
  case_void: "This case was voided and is no longer part of the active study workflow.",
} as const;

export const TASK_STATUS_HELP = {
  task_assigned: "The task is live and assigned, but the reviewer has not meaningfully started it.",
  task_in_progress: "The reviewer has started working on the task.",
  task_overdue_warning:
    "The task is still incomplete after the expected reviewer deadline.",
  task_overdue_escalated:
    "The task is still incomplete after the escalation threshold and may need admin attention.",
  task_needs_reassignment:
    "The task needs an assignment before reviewer work can proceed.",
  task_locked: "The final submission is complete.",
} as const;

export const TASK_STAGE_HELP =
  "Task stage shows the current workflow position inside a task. Task status separately tracks whether the assignment is active, overdue, needs assignment, or completed.";

export const CASE_STATUS_FILTER_HELP =
  "Case status filters by the case's overall position in the study lifecycle, such as active Anes-A work, ready for Phase 2, active Phase 2 work, or complete.";

export const TASK_STATUS_FILTER_HELP =
  "Task status filters by assignment state such as assigned, in progress, overdue, needs assignment, or completed.";

export const SUBSET_SELECTED_HELP =
  "Subset-selected cases are automatically determined and involve additional evaluation from Anes-A, Anes-C & Anes-D. All cases are evaluated by Anes-B.";

export const ASSIGNMENT_ATTENTION_STATE_HELP =
  "Assignment attention is a reviewer-eligibility overlay driven by prior patient care, participant conflicts, or protocol concerns. It is separate from the primary case and task lifecycle.";

export const PROTOCOL_DEVIATION_HELP =
  "A protocol deviation is recorded on the case timeline when a reviewer was no longer eligible after assignment. It does not change the primary phase by itself.";

export const DUE_STATE_HELP =
  "Due state distinguishes tasks that are still within the expected window, overdue, or missing a due date.";

export const SUBMITTED_STATE_HELP =
  "Submitted state is an admin read-model distinction around the final submit step and lock timestamp. It is not a separate live task lifecycle.";

export const BLOCK_MEMBERSHIP_HELP =
  "Block label plus phase shows which operational block currently owns the case or assignment.";

export const ASSIGNMENTS_BLOCK_HELP =
  "Select the block you want to inspect. Assignment Planner mode is used for Phase 1 and Phase 2 queue blocks; live mode is used for Phase 2 active and completed blocks.";

export const TASK_ROLE_HELP =
  "Task role indicates which evaluator workflow is being assigned or reviewed: Anes-B applies to all cases, while Anes-C and Anes-D apply only to subset-selected cases.";

export const CURRENT_EVALUATOR_HELP =
  "Current evaluator shows who already holds the live task right now. In Assignment Planner views this may differ from the planned evaluator.";

export const PLANNED_EVALUATOR_HELP =
  "Planned evaluator shows who the current plan would assign if those assignments were applied.";

export const CANDIDATE_COUNT_HELP =
  "Candidate count is role-specific. Total starts from active secondary reviewers after hard case-exposure exclusions such as Anes-A, active case participants, or preserved prior review work. Eligible is the subset not blocked by an active task restriction, manual exclusion, or another B/C/D assignment on the same case. A resolved task restriction makes that reviewer eligible again.";

export const TASK_RESTRICTIONS_HELP =
  "Blocked count is the number of active evaluator restrictions on this specific Anes-B/C/D task. Blocked evaluators are excluded from recompute until the restriction is resolved.";

export const DRAFT_CHANGE_HELP =
  "Change shows how the current plan differs from the currently live assignment, such as a new assignment, reassignment, or no change.";

export const PENDING_TASK_LIST_HELP =
  "Tasks that have been Assigned or are In-Progress. Click on a task to start or resume.";

export const COMPLETED_TASK_LIST_HELP =
  "Tasks that have been Completed. Click on a task to review.";

export const BLOCKS_PANEL_HELP =
  'Each block row summarizes number of Cases Completed vs. Remaining for that block. "Pending Tasks" and "Completed Tasks" panes reflect tasks in the highlighted block row.';

export const ASSIGNMENT_CONCERN_STATUS_HELP =
  "Concern status shows whether the reviewer still needs to respond or whether the prior-care concern has already escalated to admin.";

export const ASSIGNMENT_CONCERN_RESPONSE_DUE_HELP =
  "Response due is the deadline for the reviewer to confirm whether they previously participated in the patient's care.";

export const ASSIGNMENT_CONCERN_ACTION_HELP =
  "If the reviewer participated in care, the task is released for reassignment. If not, the participant entry is removed and the assignment stays with the reviewer.";

export const PHASE_TRANSITION_STATE_HELP =
  "This reflects whether the selected block has finished its Phase 1 window and is eligible to move into the Phase 2 queue and Assignment Planner.";

export const STUDY_CLOCK_WARNED_TASKS_HELP =
  "Tasks that crossed the overdue-warning threshold during the most recent Study Clock reconciliation.";

export const STUDY_CLOCK_ESCALATED_TASKS_HELP =
  "Tasks that crossed the escalation threshold during the most recent Study Clock reconciliation.";

export const STUDY_CLOCK_ESCALATED_ASSIGNMENT_CONCERNS_HELP =
  "Assignment concerns that escalated to admin during the most recent Study Clock reconciliation.";

export function helpForBlockPhase(phase: string | null | undefined) {
  return BLOCK_PHASE_HELP[phase as keyof typeof BLOCK_PHASE_HELP] ?? BLOCK_PHASE_HELP.phase_1_active;
}

export function helpForCaseStatus(status: string | null | undefined) {
  return CASE_STATUS_HELP[status as keyof typeof CASE_STATUS_HELP] ?? "Case status summarizes where the case currently sits in the study lifecycle.";
}

export function helpForTaskStatus(status: string | null | undefined) {
  return TASK_STATUS_HELP[status as keyof typeof TASK_STATUS_HELP] ?? "Task status summarizes the current assignment state for this reviewer task.";
}
