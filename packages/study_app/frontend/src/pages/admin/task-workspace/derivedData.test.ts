import { describe, expect, it } from "vitest";

import type {
  AdminAssignmentPlan,
  AdminWorkspaceTaskListItem,
} from "../../../api/admin";
import {
  adminWorkspaceViewLabel,
  liveTaskId,
  liveTaskRowId,
  previewDraftMatchesAcceptedVersion,
  previewDraftMatchesMetadataFreshAcceptedVersion,
} from "./derivedData";

describe("previewDraftMatchesAcceptedVersion", () => {
  it("treats planner inputs and assignments as the semantic save comparison", () => {
    const draft = {
      exclusions_json: {
        "CASE-1": {
          anes_b_evaluation: ["storage-only-draft-value"],
        },
      },
      planner_inputs_json: {
        restrictions: {
          "CASE-1": {
            anes_b_evaluation: ["user-1", "user-2"],
          },
        },
      },
      planned_assignments_json: {
        "CASE-1": {
          "TASK-2": null,
          "TASK-1": "user-1",
        },
      },
    } as unknown as AdminAssignmentPlan["working_draft"];
    const acceptedVersion = {
      exclusions_json: {
        "CASE-1": {
          anes_b_evaluation: ["storage-only-accepted-value"],
        },
      },
      planner_inputs_json: {
        restrictions: {
          "CASE-1": {
            anes_b_evaluation: ["user-1", "user-2"],
          },
        },
      },
      planned_assignments_json: {
        "CASE-1": {
          "TASK-1": "user-1",
          "TASK-2": null,
        },
      },
    } as unknown as AdminAssignmentPlan["accepted_versions"][number];

    expect(previewDraftMatchesAcceptedVersion(draft, acceptedVersion)).toBe(true);
  });

  it("does not treat matching storage-only exclusions as a semantic draft match", () => {
    const draft = {
      exclusions_json: {
        "CASE-1": {
          anes_b_evaluation: ["user-1"],
        },
      },
      planner_inputs_json: {
        restrictions: {
          "CASE-1": {
            anes_b_evaluation: ["user-1"],
          },
        },
      },
      planned_assignments_json: {
        "CASE-1": {
          "TASK-1": "user-1",
        },
      },
    } as unknown as AdminAssignmentPlan["working_draft"];
    const acceptedVersion = {
      exclusions_json: {
        "CASE-1": {
          anes_b_evaluation: ["user-1"],
        },
      },
      planner_inputs_json: {
        restrictions: {
          "CASE-1": {
            anes_b_evaluation: ["user-2"],
          },
        },
      },
      planned_assignments_json: {
        "CASE-1": {
          "TASK-1": "user-1",
        },
      },
    } as unknown as AdminAssignmentPlan["accepted_versions"][number];

    expect(previewDraftMatchesAcceptedVersion(draft, acceptedVersion)).toBe(false);
  });
});

describe("previewDraftMatchesMetadataFreshAcceptedVersion", () => {
  const draft = {
    exclusions_json: {
      "CASE-1": {
        anes_b_evaluation: ["user-2", "user-1"],
      },
    },
    planner_inputs_json: {
      restrictions: {
        "CASE-1": {
          anes_b_evaluation: ["user-1", "user-2"],
        },
      },
    },
    planned_assignments_json: {
      "CASE-1": {
        "TASK-1": "user-1",
      },
    },
  } as unknown as AdminAssignmentPlan["working_draft"];

  const acceptedVersion = {
    exclusions_json: {
      "CASE-1": {
        anes_b_evaluation: ["user-1", "user-2"],
      },
    },
    planner_inputs_json: {
      restrictions: {
        "CASE-1": {
          anes_b_evaluation: ["user-1", "user-2"],
        },
      },
    },
    has_current_scoring_weights: true,
    is_stale: false,
    planned_assignments_json: {
      "CASE-1": {
        "TASK-1": "user-1",
      },
    },
  } as unknown as AdminAssignmentPlan["accepted_versions"][number] & {
    has_current_scoring_weights?: boolean;
  };

  it("allows identical preview data to suppress saving when accepted metadata is fresh", () => {
    expect(previewDraftMatchesMetadataFreshAcceptedVersion(draft, acceptedVersion)).toBe(true);
  });

  it("does not suppress saving identical preview data when the accepted version is stale", () => {
    expect(
      previewDraftMatchesMetadataFreshAcceptedVersion(draft, {
        ...acceptedVersion,
        is_stale: true,
      }),
    ).toBe(false);
  });

  it("does not suppress saving identical preview data when scoring weights are stale", () => {
    expect(
      previewDraftMatchesMetadataFreshAcceptedVersion(draft, {
        ...acceptedVersion,
        has_current_scoring_weights: false,
      }),
    ).toBe(false);
  });
});

describe("adminWorkspaceViewLabel", () => {
  it("uses the renamed workspace view labels", () => {
    expect(adminWorkspaceViewLabel("cases")).toBe("Case View");
    expect(adminWorkspaceViewLabel("task")).toBe("Task View");
    expect(adminWorkspaceViewLabel("rater")).toBe("Rater View");
    expect(adminWorkspaceViewLabel("matrix")).toBe("Matrix");
  });
});

describe("live task identity helpers", () => {
  it("keeps public task ID display separate from stable row UUID selection identity", () => {
    const task = {
      current: {
        task_id: "TASK-201",
        task_uuid: "task-uuid-201",
      },
    } as AdminWorkspaceTaskListItem;

    expect(liveTaskId(task)).toBe("TASK-201");
    expect(liveTaskRowId(task)).toBe("task-uuid-201");
  });
});
