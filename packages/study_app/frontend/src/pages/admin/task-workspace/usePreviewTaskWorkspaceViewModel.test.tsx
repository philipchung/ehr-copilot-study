import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { AdminAssignmentPlan } from "../../../api/admin";
import type {
  AssignmentPreviewTaskRow,
  TaskWorkspacePublishIssue,
  TaskWorkspacePublishPreview,
} from "../../../api/types";
import { UNASSIGNED_PREVIEW_RATER_FILTER } from "./derivedData";
import { buildSelectedTaskState } from "./taskWorkspaceViewModelShared";
import { usePreviewTaskWorkspaceViewModel } from "./usePreviewTaskWorkspaceViewModel";

function buildAssignmentPlan(overrides: Partial<AdminAssignmentPlan> = {}): AdminAssignmentPlan {
  return {
    accepted_versions: [],
    block: {} as never,
    context: {} as never,
    initialized: true,
    live_version: null,
    preview: null,
    publish_preview: buildPublishPreview(),
    selected_accepted_version: null,
    task_rows: [],
    working_draft: null,
    ...overrides,
  };
}

function buildPreviewTaskRow(
  overrides: Partial<AssignmentPreviewTaskRow> = {},
): AssignmentPreviewTaskRow {
  return {
    active_restriction_count: 0,
    active_restrictions: [],
    candidate_count: 2,
    candidate_users: [],
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_status: "case_phase_2_active",
    case_uuid: "case-uuid-1",
    current_assignee_display_name: null,
    current_assignee_user_id: null,
    due_at: null,
    restriction_blocked_user_ids: [],
    immutable: false,
    informational_only: false,
    is_changed_from_current: true,
    is_unassignable: false,
    label: "Anes-B Evaluation",
    locked_at: null,
    planned_assignee_display_name: "Dr. B",
    planned_assignee_user_id: "user-1",
    procedure_date: "2026-03-01",
    procedure_name: "Procedure One",
    role: "B",
    status: "task_assigned",
    submitted_at: null,
    subset_selected: true,
    surgical_specialty: "Cardiac",
    task_id: "TASK-1",
    task_key: "anes_b_evaluation",
    task_stage: "assigned",
    task_step: "task_started",
    task_uuid: "task-uuid-1",
    workflow_step_id: "STEP-1",
    workstream_id: "WS-1",
    ...overrides,
  };
}

function buildPublishIssue(
  overrides: Partial<TaskWorkspacePublishIssue> = {},
): TaskWorkspacePublishIssue {
  return {
    action_label: null,
    affected_case_ids: [],
    affected_roles: [],
    affected_rows: [],
    affected_task_ids: [],
    code: "stale_accepted_version",
    detail: "Selected accepted version predates the latest block inputs.",
    row_scoped: false,
    severity: "warning",
    title: "Accepted version is stale",
    ...overrides,
  };
}

function buildPublishPreview(
  overrides: Partial<TaskWorkspacePublishPreview> = {},
): TaskWorkspacePublishPreview {
  return {
    accepted_version_id: "accepted-version-1",
    accepted_version_number: 1,
    assign_count: 0,
    blocker_count: 0,
    blockers: [],
    change_count: 0,
    confirmation_required_count: 0,
    force_release_required_confirmation_keys: [],
    force_release_required_count: 0,
    force_release_required_task_ids: [],
    global_blocker_codes: [],
    global_blocker_count: 0,
    hard_blocked_count: 0,
    has_changes: false,
    has_global_blockers: false,
    impact_rows: [],
    issues: [],
    live_version_id: null,
    live_version_number: null,
    publish_gate_status: "ready",
    publishable_count: 0,
    queued_count: 0,
    queued_without_confirmation_count: 0,
    reassign_count: 0,
    release_count: 0,
    unassignable_count: 0,
    unchanged_count: 0,
    warning_count: 0,
    warnings: [],
    ...overrides,
  };
}

describe("usePreviewTaskWorkspaceViewModel", () => {
  it("filters preview rows and summarizes publish blockers from the selected version", () => {
    const { result } = renderHook(() =>
      usePreviewTaskWorkspaceViewModel({
        activeDraftIssueScope: null,
        preview: buildAssignmentPlan({
          block: { phase: "phase_2_queue" } as never,
          preview: {
            generated_at: "2026-03-01T00:00:00Z",
            warnings: ["One row still needs review"],
            unassignable_cases: [{ case_id: "CASE002", unassignable_roles: ["C"] }],
          } as never,
          publish_preview: buildPublishPreview({
            blocker_count: 2,
            blockers: [
              "Resolve unassignable evaluator rows before publishing this version.",
              "One or more selected task changes would release a started live task.",
            ],
            issues: [
              buildPublishIssue({
                code: "unassignable_evaluator_rows",
                severity: "blocker",
                title: "Unassignable evaluator rows",
                detail: "Resolve unassignable evaluator rows before publishing this version.",
                action_label: "Show affected tasks",
                affected_case_ids: ["CASE002"],
                affected_task_ids: ["TASK-2"],
                affected_roles: ["C"],
                affected_rows: [
                  {
                    case_id: "CASE002",
                    case_uuid: "case-uuid-2",
                    current_assignment_decision_id: null,
                    force_release_confirmation_key: null,
                    role: "C",
                    task_key: "anes_c_evaluation",
                    task_id: "TASK-2",
                    task_uuid: "task-uuid-2",
                  },
                ],
                row_scoped: true,
              }),
              buildPublishIssue({
                code: "force_release_confirmation_required",
                severity: "blocker",
                title: "Started live tasks need confirmation",
                detail: "One or more selected task changes would release a started live task.",
                action_label: "Show affected tasks",
                affected_case_ids: ["CASE003"],
                affected_task_ids: ["TASK-3"],
                affected_roles: ["B"],
                affected_rows: [],
                row_scoped: true,
              }),
              buildPublishIssue({
                code: "stale_accepted_version",
                severity: "warning",
                title: "Accepted version is stale",
                detail: "Selected accepted version predates the latest block inputs.",
                action_label: "Recompute Assignments",
                affected_case_ids: [],
                affected_task_ids: [],
                affected_roles: [],
                affected_rows: [],
                row_scoped: false,
              }),
            ],
            warning_count: 1,
            warnings: ["Selected accepted version predates the latest block inputs."],
          }),
          task_rows: [
            buildPreviewTaskRow(),
            buildPreviewTaskRow({
              case_id: "CASE002",
              case_uuid: "case-uuid-2",
              case_display_name: "CASE002 · Example",
              surgical_specialty: "Thoracic",
              procedure_name: "Procedure Two",
              subset_selected: false,
              task_key: "anes_c_evaluation",
              label: "Anes-C Evaluation",
              role: "C",
              task_id: "TASK-2",
              task_uuid: "task-uuid-2",
              workstream_id: "WS-2",
              workflow_step_id: "STEP-2",
              current_assignee_user_id: "user-2",
              current_assignee_display_name: "Dr. C",
              planned_assignee_user_id: null,
              planned_assignee_display_name: null,
              status: "task_needs_reassignment",
              task_step: "task_started",
              immutable: false,
              informational_only: false,
              is_changed_from_current: true,
              is_unassignable: true,
              candidate_count: 0,
            }),
          ],
        }),
        search: { role: "B", changed_only: true },
      }),
    );

    expect(result.current.filteredPreviewRows).toHaveLength(1);
    expect(result.current.filteredPreviewRows[0]?.task_id).toBe("TASK-1");
    expect(result.current.previewRaterOptions).toContainEqual({
      value: "user-1",
      label: "Dr. B",
    });
    expect(result.current.publishBlockingSummary).toBe("2 blocking items");
  });

  it("temporarily scopes By Task preview rows to the selected issue without mutating filters", () => {
    const { result } = renderHook(() =>
      usePreviewTaskWorkspaceViewModel({
        activeDraftIssueScope: {
          code: "unassignable_evaluator_rows",
          title: "Unassignable evaluator rows",
          rowScoped: true,
          affectedRows: [
            {
              case_id: "CASE002",
              case_uuid: "case-uuid-2",
              current_assignment_decision_id: null,
              force_release_confirmation_key: null,
              role: "C",
              task_key: "anes_c_evaluation",
              task_id: "TASK-2",
              task_uuid: "task-uuid-2",
            },
          ],
        },
        preview: buildAssignmentPlan({
          block: { phase: "phase_2_queue" } as never,
          preview: {
            generated_at: "2026-03-01T00:00:00Z",
            warnings: [],
            unassignable_cases: [],
          } as never,
          publish_preview: buildPublishPreview(),
          task_rows: [
            buildPreviewTaskRow(),
            buildPreviewTaskRow({
              case_id: "CASE002",
              case_uuid: "case-uuid-2",
              case_display_name: "CASE002 · Example",
              surgical_specialty: "Thoracic",
              procedure_name: "Procedure Two",
              subset_selected: false,
              task_key: "anes_c_evaluation",
              label: "Anes-C Evaluation",
              role: "C",
              task_id: "TASK-2",
              task_uuid: "task-uuid-2",
              workstream_id: "WS-2",
              workflow_step_id: "STEP-2",
              current_assignee_user_id: "user-2",
              current_assignee_display_name: "Dr. C",
              planned_assignee_user_id: null,
              planned_assignee_display_name: null,
              status: "task_needs_reassignment",
              task_step: "task_started",
              immutable: false,
              informational_only: false,
              is_changed_from_current: true,
              is_unassignable: true,
              candidate_count: 0,
            }),
          ],
        }),
        search: {
          view: "task",
          role: "B",
          changed_only: false,
          rater_user_id: "user-1",
        },
      }),
    );

    expect(result.current.filteredPreviewRows).toHaveLength(1);
    expect(result.current.filteredPreviewRows[0]?.task_id).toBe("TASK-2");
    expect(result.current.activeDraftIssueScope?.code).toBe("unassignable_evaluator_rows");
  });

  it("keeps not-applicable non-subset Anes-C/D rows out of unassigned preview buckets", () => {
    const assignedRow = buildPreviewTaskRow({
      planned_assignee_display_name: "Dr. Assigned",
      planned_assignee_user_id: "user-assigned",
      task_id: "TASK-ASSIGNED",
    });
    const notApplicableRow = buildPreviewTaskRow({
      candidate_count: 0,
      case_display_name: "CASE002 · Not subset",
      case_id: "CASE002",
      case_uuid: "case-uuid-2",
      current_assignee_display_name: null,
      current_assignee_user_id: null,
      is_changed_from_current: false,
      is_unassignable: false,
      label: "Anes-C Evaluation",
      planned_assignee_display_name: null,
      planned_assignee_user_id: null,
      role: "C",
      status: "not_applicable",
      subset_selected: false,
      task_id: "TASK-NA",
      task_key: "anes_c_evaluation",
      task_uuid: "task-uuid-na",
      workflow_step_id: null,
      workstream_id: null,
    });

    const { result } = renderHook(() =>
      usePreviewTaskWorkspaceViewModel({
        activeDraftIssueScope: null,
        preview: buildAssignmentPlan({
          task_rows: [assignedRow, notApplicableRow],
        }),
        search: {
          mode: "preview",
          rater_user_id: UNASSIGNED_PREVIEW_RATER_FILTER,
          view: "task",
        },
      }),
    );

    expect(result.current.previewRaterOptions).not.toContainEqual({
      value: UNASSIGNED_PREVIEW_RATER_FILTER,
      label: "Needs Assignment",
    });
    expect(result.current.previewCandidateOptions).toEqual(["2"]);
    expect(result.current.filteredPreviewRows).toHaveLength(0);
    expect(result.current.previewMatrix).toEqual([
      {
        userId: "user-assigned",
        label: "Dr. Assigned",
        B: 1,
        C: 0,
        D: 0,
        warnings: 0,
        unassignable: 0,
      },
    ]);
    expect(result.current.previewRaterSummaries).toEqual([
      {
        userId: "user-assigned",
        label: "Dr. Assigned",
        totalCount: 1,
        byRole: { B: 1, C: 0, D: 0 },
        unassignableCount: 0,
      },
    ]);
  });

  it("preserves true unassigned rows in filters, summaries, and selected slices", () => {
    const notApplicableRow = buildPreviewTaskRow({
      candidate_count: 0,
      case_display_name: "CASE002 · Not subset",
      case_id: "CASE002",
      case_uuid: "case-uuid-2",
      current_assignee_display_name: null,
      current_assignee_user_id: null,
      is_changed_from_current: false,
      is_unassignable: false,
      label: "Anes-C Evaluation",
      planned_assignee_display_name: null,
      planned_assignee_user_id: null,
      role: "C",
      status: "not_applicable",
      subset_selected: false,
      task_id: "TASK-NA",
      task_key: "anes_c_evaluation",
      task_uuid: "task-uuid-na",
      workflow_step_id: null,
      workstream_id: null,
    });
    const unassignedRow = buildPreviewTaskRow({
      candidate_count: 0,
      case_display_name: "CASE003 · Needs evaluator",
      case_id: "CASE003",
      case_uuid: "case-uuid-3",
      current_assignee_display_name: null,
      current_assignee_user_id: null,
      is_changed_from_current: true,
      is_unassignable: true,
      label: "Anes-D Evaluation",
      planned_assignee_display_name: null,
      planned_assignee_user_id: null,
      role: "D",
      status: "task_needs_assignment",
      subset_selected: true,
      task_id: "TASK-UNASSIGNED",
      task_key: "anes_d_evaluation",
      task_uuid: "task-uuid-unassigned",
      workflow_step_id: null,
      workstream_id: null,
    });

    const { result } = renderHook(() =>
      usePreviewTaskWorkspaceViewModel({
        activeDraftIssueScope: null,
        preview: buildAssignmentPlan({
          task_rows: [notApplicableRow, unassignedRow],
        }),
        search: {
          mode: "preview",
          rater_user_id: UNASSIGNED_PREVIEW_RATER_FILTER,
          view: "task",
        },
      }),
    );

    expect(result.current.previewRaterOptions).toContainEqual({
      value: UNASSIGNED_PREVIEW_RATER_FILTER,
      label: "Needs Assignment",
    });
    expect(result.current.previewCandidateOptions).toEqual(["0"]);
    expect(result.current.filteredPreviewRows.map((row) => row.task_id)).toEqual([
      "TASK-UNASSIGNED",
    ]);
    expect(result.current.previewMatrix).toEqual([
      {
        userId: UNASSIGNED_PREVIEW_RATER_FILTER,
        label: "Needs Assignment",
        B: 0,
        C: 0,
        D: 1,
        warnings: 0,
        unassignable: 1,
      },
    ]);
    expect(result.current.previewRaterSummaries).toEqual([
      {
        userId: UNASSIGNED_PREVIEW_RATER_FILTER,
        label: "Needs Assignment",
        totalCount: 1,
        byRole: { B: 0, C: 0, D: 1 },
        unassignableCount: 1,
      },
    ]);

    const selectedSlice = buildSelectedTaskState({
      filteredLiveRows: [],
      filteredPreviewRows: [notApplicableRow, unassignedRow],
      live: { items: [], page: 1, page_size: 50, total: 0 } as never,
      mode: "preview",
      previewRaterSummaries: result.current.previewRaterSummaries,
      search: {
        focus_rater_user_id: UNASSIGNED_PREVIEW_RATER_FILTER,
        mode: "preview",
        view: "rater",
      },
      view: "rater",
    });

    expect(selectedSlice.selectedSliceLabel).toBe("Needs Assignment");
    expect(selectedSlice.selectedSliceCount).toBe(1);
    expect(selectedSlice.selectedSliceItems).toMatchObject([
      {
        assigneeLabel: "Needs Assignment",
        caseId: "CASE003",
        taskId: "TASK-UNASSIGNED",
      },
    ]);
  });
});
