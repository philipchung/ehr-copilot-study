import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useSelectedAdminTaskDetail } from "./useSelectedAdminTaskDetail";

describe("useSelectedAdminTaskDetail", () => {
  it("ignores the removed task-detail response envelope", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: false,
        mode: "live",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: undefined,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          task_detail: {
            case_id: "CASE001",
            role: "B",
            task_id: "task-1",
            task_key: "anes_b_evaluation",
          },
        } as never,
        selectedTaskDetailErrorMessage: null,
        selectedTaskDetailIsLoading: false,
        workspaceKey: "browse",
      }),
    );

    expect(result.current.taskDetail).toBeNull();
  });

  it("keeps authoritative Browse live task details read-only", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: false,
        mode: "live",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 1,
          candidate_users: [
            {
              display_name: "Jordan Patel",
              excluded: false,
              user_id: "user-1",
              username: "jpatel",
            },
          ],
          case_id: "CASE001",
          label: "Anes-B Evaluation",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
        } as never,
        selectedTaskDetailErrorMessage: null,
        selectedTaskDetailIsLoading: false,
        workspaceKey: "browse",
      }),
    );

    expect(result.current.taskDetail?.taskId).toBe("task-1");
    expect(result.current.canEditRestrictions).toBe(false);
    expect(result.current.isFallback).toBe(false);
  });

  it("treats cached task detail as non-authoritative while detail is in error", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: true,
        mode: "preview",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 1,
          candidate_users: [],
          case_id: "CASE001",
          immutable: false,
          label: "Anes-B Evaluation",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
        } as never,
        selectedTaskDetailErrorMessage: "Unable to load task details.",
        selectedTaskDetailIsLoading: false,
        workspaceKey: "planner",
      }),
    );

    expect(result.current.taskDetail).toBeNull();
    expect(result.current.canEditRestrictions).toBe(false);
    expect(result.current.isFallback).toBe(false);
  });

  it("enables restriction edits from capability plus authoritative mutable task detail", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: true,
        mode: "preview",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 1,
          candidate_users: [],
          case_id: "CASE001",
          label: "Anes-B Evaluation",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
        } as never,
        selectedTaskDetailErrorMessage: null,
        selectedTaskDetailIsLoading: false,
        workspaceKey: "planner",
      }),
    );

    expect(result.current.canEditRestrictions).toBe(true);
  });

  it("does not enable restriction edits for authoritative Anes-A task details", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: true,
        mode: "preview",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: "A",
        selectedLiveTask: null,
        selectedPreviewRow: {
          immutable: false,
          task_key: "anes_a_evaluation",
        } as never,
        selectedTaskDetail: {
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 0,
          candidate_users: [],
          case_id: "CASE001",
          label: "Anes-A Task",
          role: "A",
          task_id: "task-a",
          task_key: "anes_a_evaluation",
        } as never,
        selectedTaskDetailErrorMessage: null,
        selectedTaskDetailIsLoading: false,
        workspaceKey: "planner",
      }),
    );

    expect(result.current.canEditRestrictions).toBe(false);
  });

  it("keeps fallback preview-row task detail displayable without enabling restriction edits", () => {
    const { result } = renderHook(() =>
      useSelectedAdminTaskDetail({
        canEditPlannerRestrictions: true,
        mode: "preview",
        onRetrySelectedTask: vi.fn(),
        selectedCase: null,
        selectedInspectorRole: "B",
        selectedLiveTask: null,
        selectedPreviewRow: {
          active_restriction_count: 1,
          active_restrictions: [
            {
              block_id: null,
              id: "restriction-1",
              case_uuid: "case-uuid-1",
              role: "B",
              task_key: "anes_b_evaluation",
              restricted_user_id: "user-2",
              restricted_display_name: "Taylor Quinn",
              restricted_username: "tquinn",
              status: "active",
              source: "manual_admin",
              reason_code: "admin_override",
              reason_note: "Keep blocked",
              created_at: "2026-04-18T18:00:00Z",
              created_by_display_name: null,
              created_by_user_id: null,
              resolved_at: null,
              resolved_by_display_name: null,
              resolved_by_user_id: null,
              resolution_note: "",
            },
          ],
          candidate_count: 2,
          candidate_users: [
            {
              user_id: "user-1",
              display_name: "Jordan Patel",
              excluded: false,
              username: "jpatel",
            },
          ],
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
          planned_assignee_display_name: "Jordan Patel",
          planned_assignee_user_id: "user-1",
          procedure_date: "2026-04-18",
          procedure_name: "Procedure",
          role: "B",
          status: "assigned",
          submitted_at: null,
          subset_selected: true,
          surgical_specialty: "General Surgery",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_stage: null,
          task_step: null,
          task_uuid: "task-uuid-1",
          workflow_step_id: null,
          workstream_id: null,
        },
        selectedTaskDetail: null,
        selectedTaskDetailErrorMessage: null,
        selectedTaskDetailIsLoading: false,
        workspaceKey: "browse",
      }),
    );

    expect(result.current.taskDetail?.caseId).toBe("CASE001");
    expect(result.current.canEditRestrictions).toBe(false);
    expect(result.current.isFallback).toBe(true);
    expect(result.current.restrictionCount).toBe(1);
    expect(result.current.currentRestrictionLabels).toEqual(["Taylor Quinn"]);
  });
});
