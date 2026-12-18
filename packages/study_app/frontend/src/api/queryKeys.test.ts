import { describe, expect, it } from "vitest";

import { queryKeys } from "./queryKeys";

describe("admin operation query keys", () => {
  it("has a stable Anes-A intake control key", () => {
    expect(queryKeys.admin.anesAIntakeControl()).toEqual(["anes-a-intake-control"]);
  });
});

describe("admin assignment plan query keys", () => {
  it("uses assignment plan roots for the new helpers", () => {
    expect(queryKeys.adminAssignmentPlan.planRoot()).toEqual(["admin-assignment-plan"]);
    expect(queryKeys.adminAssignmentPlan.ensureDraftRoot()).toEqual([
      "admin-assignment-plan-ensure-draft",
    ]);
    expect(queryKeys.adminAssignmentPlan.ensureDraft("block-1")).toEqual([
      "admin-assignment-plan-ensure-draft",
      "block-1",
    ]);
    expect(
      queryKeys.adminAssignmentPlan.plan("block-1", {
        acceptedVersionId: "accepted-1",
        source: "accepted_version",
      }),
    ).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: "accepted-1",
          plan_selection: "accepted_version",
        },
      },
    ]);
  });

  it("separates working draft, latest saved, and accepted-version selections", () => {
    expect(queryKeys.adminAssignmentPlan.plan("block-1", { source: "working_draft" })).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: null,
          plan_selection: "working_draft",
        },
      },
    ]);
    expect(queryKeys.adminAssignmentPlan.plan("block-1", { source: "latest_saved" })).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: null,
          plan_selection: "latest_saved",
        },
      },
    ]);
    expect(
      queryKeys.adminAssignmentPlan.plan("block-1", {
        acceptedVersionId: "accepted-2",
        source: "accepted_version",
      }),
    ).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: "accepted-2",
          plan_selection: "accepted_version",
        },
      },
    ]);
  });

  it("keeps accepted-version assignment-plan keys render-safe without an accepted version id", () => {
    expect(
      queryKeys.adminAssignmentPlan.plan("block-1", {
        source: "accepted_version",
      } as never),
    ).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: null,
          invalid_reason: "Accepted-version preview source requires accepted_version_id.",
          plan_selection: "invalid",
          requested_plan_selection: "accepted_version",
        },
      },
    ]);
  });

  it("keeps invalid non-accepted assignment-plan keys separate from canonical valid keys", () => {
    const validLatestSavedKey = queryKeys.adminAssignmentPlan.plan("block-1", {
      source: "latest_saved",
    });
    const invalidLatestSavedKey = queryKeys.adminAssignmentPlan.plan("block-1", {
      acceptedVersionId: "accepted-2",
      source: "latest_saved",
    } as never);
    const invalidWorkingDraftKey = queryKeys.adminAssignmentPlan.plan("block-1", {
      acceptedVersionId: "accepted-3",
      source: "working_draft",
    } as never);

    expect(invalidLatestSavedKey).not.toEqual(validLatestSavedKey);
    expect(invalidLatestSavedKey).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: "accepted-2",
          invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
          plan_selection: "invalid",
          requested_plan_selection: "latest_saved",
        },
      },
    ]);
    expect(invalidWorkingDraftKey).toEqual([
      "admin-assignment-plan",
      {
        blockId: "block-1",
        selection: {
          accepted_version_id: "accepted-3",
          invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
          plan_selection: "invalid",
          requested_plan_selection: "working_draft",
        },
      },
    ]);
  });
});

describe("admin workspace task list query keys", () => {
  it("uses live task API filter params without legacy status", () => {
    const key = queryKeys.adminWorkspace.taskList({
      admin_queue: "yes",
      live_task_status: "task_locked",
      page: 2,
      page_size: 50,
    });

    expect(key).toEqual([
      "admin-workspace-task-list",
      {
        admin_queue: "yes",
        live_task_status: "task_locked",
        page: 2,
        page_size: 50,
      },
    ]);
    expect(key[1]).toHaveProperty("admin_queue", "yes");
    expect(key[1]).toHaveProperty("live_task_status", "task_locked");
    expect(key[1]).not.toHaveProperty("status");
  });
});

describe("admin workspace task detail query keys", () => {
  it("keys live task detail by live task identity only", () => {
    expect(
      queryKeys.adminWorkspace.taskDetail({
        accepted_version_id: "accepted-1",
        block_id: "block-1",
        case_id: "case-1",
        mode: "live",
        task_id: "00000102",
        task_key: "anes_b_evaluation",
      }),
    ).toEqual([
      "admin-workspace-task-detail",
      {
        mode: "live",
        taskId: "00000102",
      },
    ]);
  });

  it("keys preview task detail by planner context", () => {
    expect(
      queryKeys.adminWorkspace.taskDetail({
        accepted_version_id: "accepted-1",
        block_id: "block-1",
        case_id: "case-1",
        mode: "preview",
        plan_selection: "accepted_version",
        task_id: "00000102",
        task_key: "anes_b_evaluation",
      }),
    ).toEqual([
      "admin-workspace-task-detail",
      {
        acceptedVersionId: "accepted-1",
        blockId: "block-1",
        caseId: "case-1",
        mode: "preview",
        planSelection: "accepted_version",
        previewSource: {
          accepted_version_id: "accepted-1",
          plan_selection: "accepted_version",
        },
        taskId: "00000102",
        taskKey: "anes_b_evaluation",
      },
    ]);
  });

  it("canonicalizes valid non-accepted preview task detail source keys without accepted-version ids", () => {
    expect(
      queryKeys.adminWorkspace.taskDetail({
        block_id: "block-1",
        case_id: "case-1",
        mode: "preview",
        plan_selection: "latest_saved",
        task_key: "anes_b_evaluation",
      }),
    ).toEqual([
      "admin-workspace-task-detail",
      {
        acceptedVersionId: null,
        blockId: "block-1",
        caseId: "case-1",
        mode: "preview",
        planSelection: "latest_saved",
        previewSource: {
          accepted_version_id: null,
          plan_selection: "latest_saved",
        },
        taskId: null,
        taskKey: "anes_b_evaluation",
      },
    ]);
  });

  it("keeps invalid non-accepted preview task detail source keys fully descriptive", () => {
    expect(
      queryKeys.adminWorkspace.taskDetail({
        accepted_version_id: "accepted-1",
        block_id: "block-1",
        case_id: "case-1",
        mode: "preview",
        plan_selection: "latest_saved",
        task_key: "anes_b_evaluation",
      }),
    ).toEqual([
      "admin-workspace-task-detail",
      {
        acceptedVersionId: "accepted-1",
        blockId: "block-1",
        caseId: "case-1",
        mode: "preview",
        planSelection: "invalid",
        previewSource: {
          accepted_version_id: "accepted-1",
          invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
          plan_selection: "invalid",
          requested_plan_selection: "latest_saved",
        },
        taskId: null,
        taskKey: "anes_b_evaluation",
      },
    ]);
  });

  it("keeps invalid preview case detail source keys fully descriptive", () => {
    expect(
      queryKeys.adminWorkspace.caseDetail("case-1", {
        block_id: "block-1",
        mode: "preview",
        plan_selection: "accepted_version",
      }),
    ).toEqual([
      "admin-workspace-case-detail",
      {
        acceptedVersionId: null,
        blockId: "block-1",
        caseId: "case-1",
        mode: "preview",
        planSelection: "invalid",
        previewSource: {
          accepted_version_id: null,
          invalid_reason: "Accepted-version preview source requires accepted_version_id.",
          plan_selection: "invalid",
          requested_plan_selection: "accepted_version",
        },
      },
    ]);
  });
});
