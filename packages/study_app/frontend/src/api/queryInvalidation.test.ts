import { describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../test/queryClient";
import {
  adminWorkspaceRefreshPresets,
  applyAdminWorkspaceRefreshHint,
  invalidateAnesAIntakeControlGraph,
  invalidateBlockGraph,
  invalidateStudyClockGraph,
} from "./queryInvalidation";
import { queryKeys } from "./queryKeys";

const refreshHint = {
  affected_block_ids: ["block-preview"],
  affected_case_ids: ["CASE001"],
  affected_task_ids: ["TASK-1"],
  invalidate_case_lists: true,
  invalidate_planner: true,
  invalidate_task_lists: true,
};

describe("Anes-A intake control query invalidation", () => {
  it("invalidates the dedicated Anes-A intake control key", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

    await invalidateAnesAIntakeControlGraph(queryClient);

    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.anesAIntakeControl(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.dashboard(),
    });
  });
});

describe("admin workspace refresh hint invalidation", () => {
  it("invalidates workspace roots plus dashboard and count surfaces for admin actions", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

    await applyAdminWorkspaceRefreshHint(queryClient, {
      ...adminWorkspaceRefreshPresets.adminAction,
      refreshHint,
    });

    expect(
      invalidateQueriesSpy.mock.calls.map(([filters]) => filters?.queryKey),
    ).toEqual([
      queryKeys.blocks.all(),
      queryKeys.auth.newCaseContextRoot(),
      queryKeys.adminWorkspace.caseListRoot(),
      queryKeys.cases.all(),
      queryKeys.adminWorkspace.taskListRoot(),
      queryKeys.tasks.all(),
      queryKeys.tasks.allTasks(),
      queryKeys.adminAssignmentPlan.planRoot(),
      queryKeys.adminAssignmentPlan.ensureDraft("block-preview"),
      queryKeys.tasks.raterDashboardRoot(),
      queryKeys.admin.dashboard(),
      queryKeys.progress.overviewRoot(),
      queryKeys.progress.completedByRater(),
      queryKeys.progress.pendingByRater(),
      queryKeys.adminWorkspace.caseDetailRoot(),
      queryKeys.adminWorkspace.taskDetailRoot(),
      queryKeys.cases.detail("CASE001"),
      queryKeys.cases.participants("CASE001"),
      queryKeys.tasks.context("TASK-1"),
      queryKeys.tasks.contextRoot(),
      queryKeys.tasks.contextByCaseRoot(),
    ]);
  });

  it("writes case detail refresh data to the canonical preview-source cache key", async () => {
    const queryClient = createTestQueryClient();
    const caseDetail = {
      case: { case_id: "CASE001" },
    };

    await applyAdminWorkspaceRefreshHint(queryClient, {
      caseDetailContext: {
        accepted_version_id: "accepted-version-3",
        block_id: "block-preview",
        mode: "preview",
        plan_selection: "latest_saved",
      },
      caseMutation: {
        case_detail: caseDetail,
        refresh_hint: refreshHint,
      } as never,
      refreshHint: {
        affected_block_ids: [],
        affected_case_ids: [],
        affected_task_ids: [],
        invalidate_case_lists: false,
        invalidate_planner: false,
        invalidate_task_lists: false,
      },
    });

    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("CASE001", {
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "latest_saved",
        }),
      ),
    ).toBe(caseDetail);
    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("CASE001", {
          accepted_version_id: "accepted-version-3",
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "latest_saved",
        }),
      ),
    ).toBeUndefined();
    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("CASE001", {
          accepted_version_id: "accepted-version-3",
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "accepted_version",
        }),
      ),
    ).toBeUndefined();
    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("CASE001", {
          accepted_version_id: "accepted-version-3",
          block_id: "block-preview",
          mode: "preview",
        }),
      ),
    ).toBeUndefined();
  });

  it("invalidates workspace detail roots for broad publish/list/planner hints without affected cases", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

    await applyAdminWorkspaceRefreshHint(queryClient, {
      includeDashboard: true,
      refreshHint: {
        affected_block_ids: ["block-preview"],
        affected_case_ids: [],
        affected_task_ids: [],
        invalidate_case_lists: true,
        invalidate_planner: true,
        invalidate_task_lists: true,
      },
    });

    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.adminWorkspace.caseDetailRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.adminWorkspace.taskDetailRoot(),
    });
    expect(invalidateQueriesSpy).not.toHaveBeenCalledWith({
      queryKey: queryKeys.cases.detail("CASE001"),
    });
  });
});

describe("study clock query invalidation", () => {
  it("invalidates the Anes-A intake control key", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

    await invalidateStudyClockGraph(queryClient);

    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.anesAIntakeControl(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.studyClock(),
    });
  });
});

describe("block query invalidation", () => {
  it("invalidates the complete block-dependent query graph", async () => {
    const queryClient = createTestQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");

    await invalidateBlockGraph(queryClient);

    expect(
      invalidateQueriesSpy.mock.calls.map(([filters]) => filters?.queryKey),
    ).toEqual([
      queryKeys.admin.anesAIntakeControl(),
      queryKeys.blocks.all(),
      queryKeys.blocks.intakeHistoryRoot(),
      queryKeys.auth.newCaseContextRoot(),
      queryKeys.adminWorkspace.caseListRoot(),
      queryKeys.adminWorkspace.taskListRoot(),
      queryKeys.adminWorkspace.caseDetailRoot(),
      queryKeys.adminWorkspace.taskDetailRoot(),
      queryKeys.adminWorkspace.taskRestrictionsRoot(),
      queryKeys.adminAssignmentPlan.planRoot(),
      queryKeys.adminAssignmentPlan.ensureDraftRoot(),
      queryKeys.tasks.raterDashboardRoot(),
      queryKeys.admin.dashboard(),
      queryKeys.progress.overviewRoot(),
      queryKeys.progress.completedByRater(),
      queryKeys.progress.pendingByRater(),
    ]);
  });
});
