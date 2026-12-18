import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useLiveTaskWorkspaceViewModel } from "./useLiveTaskWorkspaceViewModel";

describe("useLiveTaskWorkspaceViewModel", () => {
  it("uses server paging and server filter options as the live source of truth", () => {
    const items = [
      {
        case_id: "CASE051",
        case_uuid: "case-uuid-51",
        case_display_name: "CASE051 · Example",
        role: "B",
        case_status: "case_phase_2_active",
        participant_count: 0,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
        lifecycle: {
          release_action: {
            kind: "disabled",
            task_id: "TASK-51",
            task_uuid: "task-uuid-51",
            role: "B",
            reason_code: "task_not_assigned",
            reason: null,
          },
          findings: [],
          finding_summary: {
            status: "action_required",
            primary_code: "needs_reassignment",
            categories: ["reassignment"],
          },
        },
        subset_selected: true,
        active_assignment_concern_status: null,
        block_id: "block-live",
        block_label: "Block Live",
        assignment_block_id: "block-live",
        assignment_block_label: "Block Live",
        accrual_block_id: null,
        accrual_block_label: null,
        index_accrued_at: null,
        is_carry_forward: false,
        current: {
          task_id: "TASK-51",
          task_uuid: "task-uuid-51",
          workstream_id: "WS-51",
          workflow_step_id: "STEP-51",
          assignee_user_id: "user-51",
          assignee_display_name: "Dr. Reviewer",
          status: "task_assigned",
          task_step: "plan",
          due_at: null,
          opened_at: null,
          started_at: null,
          submitted_at: null,
          locked_at: null,
          candidate_count: 0,
          informational_only: false,
          unassignable: false,
        },
      },
    ];

    const { result } = renderHook(() =>
      useLiveTaskWorkspaceViewModel({
        live: {
          items,
          summary: { open_count: 51, locked_count: 0, needs_reassignment_count: 0, overdue_count: 0 },
          total: 51,
          page: 2,
          page_size: 50,
          aggregates: {
            matrix_cells: [],
            rater_summaries: [],
            task_summaries: [],
          },
          filter_options: {
            blocks: [],
            raters: [],
            statuses: [],
            roles: [],
            assignment_attention_states: [],
            task_stages: [
              { value: "assigned", label: "Assigned" },
              { value: "plan", label: "Plan" },
            ],
          },
        } as never,
        search: {},
      }),
    );

    expect(result.current.liveStepOptions.map((option) => option.label)).toEqual([
      "Assigned",
      "Plan",
    ]);
    expect(result.current.livePageCount).toBe(2);
    expect(result.current.liveCurrentPage).toBe(2);
    expect(result.current.livePageSize).toBe(50);
    expect(result.current.liveTotalCount).toBe(51);
    expect(result.current.visibleLiveRows).toHaveLength(1);
    expect(result.current.visibleLiveRows[0]?.current.task_id).toBe("TASK-51");
    expect(result.current.blockInterventionCount).toBe(1);
  });

  it("keeps server-provided live rows authoritative when the admin queue filter is active", () => {
    const items = [
      {
        case_id: "CASE051",
        case_uuid: "case-uuid-51",
        case_display_name: "CASE051 · Queued",
        role: "B",
        case_status: "case_phase_2_active",
        participant_count: 0,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
        lifecycle: {
          release_action: {
            kind: "disabled",
            task_id: "TASK-51",
            task_uuid: "task-uuid-51",
            role: "B",
            reason_code: "task_not_assigned",
            reason: null,
          },
          findings: [],
          finding_summary: {
            status: "action_required",
            primary_code: "needs_reassignment",
            categories: ["reassignment"],
          },
        },
        subset_selected: true,
        active_assignment_concern_status: null,
        in_admin_queue: true,
        queue_reason: "auto_publish_unassigned",
        queue_entered_at: "2026-04-18T15:30:00Z",
        block_id: "block-live",
        block_label: "Block Live",
        assignment_block_id: "block-live",
        assignment_block_label: "Block Live",
        accrual_block_id: null,
        accrual_block_label: null,
        index_accrued_at: null,
        is_carry_forward: false,
        current: {
          task_id: "TASK-51",
          task_uuid: "task-uuid-51",
          workstream_id: "WS-51",
          workflow_step_id: "STEP-51",
          assignee_user_id: null,
          assignee_display_name: null,
          status: "task_needs_reassignment",
          task_step: "task_started",
          due_at: null,
          opened_at: null,
          started_at: null,
          submitted_at: null,
          locked_at: null,
          candidate_count: 0,
          informational_only: false,
          unassignable: false,
        },
      },
      {
        case_id: "CASE052",
        case_uuid: "case-uuid-52",
        case_display_name: "CASE052 · Live",
        role: "C",
        case_status: "case_phase_2_active",
        participant_count: 0,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
        lifecycle: {
          release_action: {
            kind: "enabled",
            task_id: "TASK-52",
            task_uuid: "task-uuid-52",
            role: "C",
            reason_code: null,
            reason: null,
          },
          findings: [],
          finding_summary: {
            status: "none",
            primary_code: null,
            categories: [],
          },
        },
        subset_selected: true,
        active_assignment_concern_status: null,
        in_admin_queue: false,
        queue_reason: null,
        queue_entered_at: null,
        block_id: "block-live",
        block_label: "Block Live",
        assignment_block_id: "block-live",
        assignment_block_label: "Block Live",
        accrual_block_id: null,
        accrual_block_label: null,
        index_accrued_at: null,
        is_carry_forward: false,
        current: {
          task_id: "TASK-52",
          task_uuid: "task-uuid-52",
          workstream_id: "WS-52",
          workflow_step_id: "STEP-52",
          assignee_user_id: "user-52",
          assignee_display_name: "Dr. Live",
          status: "task_assigned",
          task_step: "plan",
          due_at: null,
          opened_at: null,
          started_at: null,
          submitted_at: null,
          locked_at: null,
          candidate_count: 0,
          informational_only: false,
          unassignable: false,
        },
      },
    ];

    const { result } = renderHook(() =>
      useLiveTaskWorkspaceViewModel({
        live: {
          items,
          summary: { open_count: 2, locked_count: 0, needs_reassignment_count: 1, overdue_count: 0 },
          total: 2,
          page: 1,
          page_size: 50,
          aggregates: {
            matrix_cells: [],
            rater_summaries: [],
            task_summaries: [],
          },
          filter_options: {
            blocks: [],
            raters: [],
            statuses: [],
            roles: [],
            assignment_attention_states: [],
            task_stages: [],
          },
        } as never,
        search: { admin_queue: "yes" },
      }),
    );

    expect(result.current.filteredLiveRows).toHaveLength(2);
    expect(result.current.filteredLiveRows[0]?.case_id).toBe("CASE051");
    expect(result.current.filteredLiveRows[1]?.case_id).toBe("CASE052");
    expect(result.current.visibleLiveRows.map((row) => row.current.task_id)).toEqual([
      "TASK-51",
      "TASK-52",
    ]);
  });
});
