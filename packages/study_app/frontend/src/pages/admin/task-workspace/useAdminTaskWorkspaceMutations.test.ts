import { describe, expect, it, vi } from "vitest";

import { queryKeys } from "../../../api/queryKeys";
import type { AdminAssignmentPlan } from "../../../api/admin";
import { createTestQueryClient } from "../../../test/queryClient";
import { applyPlannerInputMutationCompletion } from "./useAdminTaskWorkspaceMutations";

describe("applyPlannerInputMutationCompletion", () => {
  it("writes optional assignment plans into the working draft cache and preserves refresh invalidation", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");
    const assignmentPlan = {
      context: { preview_source: "working_draft" },
      working_draft: { id: "draft-2" },
    } as unknown as AdminAssignmentPlan;
    const refreshHint = {
      affected_block_ids: ["block-1"],
      affected_case_ids: [],
      affected_task_ids: ["task-1"],
      invalidate_case_lists: false,
      invalidate_planner: true,
      invalidate_task_lists: false,
    };

    await applyPlannerInputMutationCompletion(queryClient, {
      assignmentPlan,
      blockId: "block-1",
      includeDashboard: true,
      refreshHint,
    });

    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-1", { source: "working_draft" }),
      ),
    ).toBe(assignmentPlan);
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.adminAssignmentPlan.planRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.tasks.raterDashboardRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.dashboard(),
    });
  });

  it("writes returned case detail snapshots for case-scoped admin mutations", async () => {
    const queryClient = createTestQueryClient();
    const caseDetail = {
      case: { case_id: "CASE001" },
      exposure_blocked_evaluators: [
        {
          reviewer_user_id: "reviewer-1",
          reviewer_display_name: "Dr. Fresh",
          fresh_assignment_action: { available: true },
          reinstate_prior_work_action: { available: false },
        },
      ],
    };

    await applyPlannerInputMutationCompletion(queryClient, {
      blockId: "block-1",
      caseDetailContext: {
        block_id: "block-1",
        mode: "preview",
        plan_selection: "working_draft",
      },
      caseMutation: {
        assignment_plan: null,
        case_detail: caseDetail,
        refresh_hint: {
          affected_block_ids: [],
          affected_case_ids: ["CASE001"],
          affected_task_ids: [],
          invalidate_case_lists: false,
          invalidate_planner: false,
          invalidate_task_lists: false,
        },
      } as never,
      refreshHint: {
        affected_block_ids: [],
        affected_case_ids: ["CASE001"],
        affected_task_ids: [],
        invalidate_case_lists: false,
        invalidate_planner: false,
        invalidate_task_lists: false,
      },
    });

    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("CASE001", {
          block_id: "block-1",
          mode: "preview",
          plan_selection: "working_draft",
        }),
      ),
    ).toBe(caseDetail);
  });
});
