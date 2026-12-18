import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./client";
import {
  addAdminWorkspaceCaseParticipant,
  adminTaskRestrictionConflictPreviewFromError,
  createAdminTaskRestriction,
  createAdminWorkspaceExposureFreshAssignment,
  cancelRaterCorrection,
  ensureAdminAssignmentPlanWorkingDraft,
  getAnesAIntakeControl,
  getAdminAssignmentPlan,
  getAdminWorkspaceCaseDetail,
  getAdminWorkspaceTaskDetail,
  listAdminWorkspaceCases,
  publishAdminAssignmentPlanVersion,
  previewAnesAStepReopen,
  removeAdminWorkspaceCaseParticipant,
  reopenAnesAStep,
  reinstateAdminWorkspaceExposurePriorWork,
  requestRaterCorrection,
  resolveAdminTaskRestriction,
  resolveAdminWorkspaceReviewerAssignmentConcern,
  resolveAdminTaskWorkspaceImpactRowPolicy,
  resolveAdminTaskWorkspacePublishGate,
  resolveAdminTaskWorkspacePublishStatusViewModel,
  updateAnesAIntakeControl,
} from "./admin";
import type { TaskWorkspacePublishImpactRow, TaskWorkspacePublishPreview } from "./types";

function buildPublishImpactRow(
  overrides: Partial<TaskWorkspacePublishImpactRow> = {},
): TaskWorkspacePublishImpactRow {
  return {
    apply_policy: "publish",
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_uuid: "case-uuid-1",
    change_type: "assign",
    current_assignee_display_name: null,
    current_assignee_user_id: null,
    current_assignment_decision_id: null,
    force_release_confirmation_key: null,
    force_release_required: false,
    force_release_required_task_ids: [],
    ownership_resolution_failed: false,
    ownership_resolution_issue: null,
    planned_assignee_display_name: "Jordan Patel",
    planned_assignee_user_id: "user-1",
    policy_reason_code: "planned_assignment",
    requires_confirmation: false,
    role: "B",
    task_id: "task-1",
    task_key: "anes_b_evaluation",
    task_uuid: "task-uuid-1",
    will_publish: true,
    will_queue: false,
    ...overrides,
  };
}

function buildPublishPreview(
  overrides: Partial<TaskWorkspacePublishPreview> = {},
): TaskWorkspacePublishPreview {
  return {
    accepted_version_id: "accepted-version-1",
    accepted_version_number: 1,
    assign_count: 1,
    blocker_count: 0,
    blockers: [],
    change_count: 1,
    confirmation_required_count: 0,
    force_release_required_confirmation_keys: [],
    force_release_required_count: 0,
    force_release_required_task_ids: [],
    global_blocker_codes: [],
    global_blocker_count: 0,
    hard_blocked_count: 0,
    has_changes: true,
    has_global_blockers: false,
    impact_rows: [buildPublishImpactRow()],
    issues: [],
    live_version_id: null,
    live_version_number: null,
    publish_gate_status: "ready",
    publishable_count: 1,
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

describe("admin assignment plan API", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads the assignment plan for an accepted version explicitly", async () => {
    const snapshot = { working_draft: { id: "draft-1" } };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(snapshot), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(getAdminAssignmentPlan("block-1", "accepted-1")).resolves.toEqual(snapshot);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/preview/blocks/block-1?accepted_version_id=accepted-1&plan_selection=accepted_version",
      expect.any(Object),
    );
  });

  it("loads the working draft when no planner selection is provided", async () => {
    const snapshot = { working_draft: { id: "draft-1" } };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(snapshot), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(getAdminAssignmentPlan("block-1")).resolves.toEqual(snapshot);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/preview/blocks/block-1?plan_selection=working_draft",
      expect.any(Object),
    );
  });

  it("loads the working draft with an explicit planner selection", async () => {
    const snapshot = { working_draft: { id: "draft-1" } };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(snapshot), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      getAdminAssignmentPlan("block-1", { source: "working_draft" }),
    ).resolves.toEqual(snapshot);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/preview/blocks/block-1?plan_selection=working_draft",
      expect.any(Object),
    );
  });

  it("rejects malformed accepted-version planner selections before fetch", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      getAdminAssignmentPlan("block-1", {
        source: "accepted_version",
      } as never),
    ).rejects.toThrow("Accepted-version preview source requires accepted_version_id.");
    await expect(
      getAdminAssignmentPlan("block-1", {
        acceptedVersionId: "accepted-1",
        source: "working_draft",
      } as never),
    ).rejects.toThrow("accepted_version_id requires plan_selection=accepted_version.");
    await expect(
      getAdminAssignmentPlan("block-1", {
        source: "unknown",
      } as never),
    ).rejects.toThrow("Unsupported planner preview source.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("initializes the working draft explicitly with a PUT", async () => {
    const response = {
      assignment_plan: { working_draft: { id: "draft-1" } },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(ensureAdminAssignmentPlanWorkingDraft("block-1")).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/preview/blocks/block-1/working-draft",
      expect.objectContaining({ method: "PUT" }),
    );
  });

  it("publishes assignment plans with confirmation keys", async () => {
    const response = {
      assignment_plan: {},
      publish: {},
      refresh_hint: {},
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      publishAdminAssignmentPlanVersion("block-1", "accepted-1", {
        confirmed_force_release_confirmation_keys: ["confirm-key-1"],
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/preview/blocks/block-1/versions/accepted-1/publish",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          confirmed_force_release_confirmation_keys: ["confirm-key-1"],
        }),
      }),
    );
  });

  it("adds participants through the task-workspace preview endpoint", async () => {
    const response = {
      case: { case_id: "CASE001" },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      addAdminWorkspaceCaseParticipant("CASE001", "user-1", {
        mode: "preview",
        block_id: "block-1",
        working_draft: true,
        working_draft_id: "draft-1",
        working_draft_token: "token-1",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/participants?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ user_id: "user-1" }),
      }),
    );
  });

  it("requests rater correction through the live task-workspace endpoint", async () => {
    const response = {
      status: "correction_open",
      task_uuid: "task-uuid-1",
      correction_request_id: "correction-request-1",
      task_work_artifact_id: "artifact-1",
      final_version: null,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      requestRaterCorrection("TASK-A-1001", "Wrong patient data."),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-A-1001/rater-correction",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Wrong patient data." }),
      }),
    );
  });

  it("cancels rater correction through the live task-workspace endpoint", async () => {
    const response = {
      status: "correction_canceled",
      task_uuid: "task-uuid-1",
      correction_request_id: "correction-request-1",
      task_work_artifact_id: "artifact-1",
      final_version: null,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      cancelRaterCorrection("TASK-D-1004", "Correction no longer needed."),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-D-1004/rater-correction/cancel",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Correction no longer needed." }),
      }),
    );
  });

  it("previews Anes-A step reopen through the live task-workspace endpoint", async () => {
    const response = {
      blocking_reasons: [],
      case_id: "CASE001",
      case_uuid: "case-uuid-1",
      current_step: "utility_questionnaire",
      current_step_label: "Utility Questionnaire",
      eligible: true,
      latest_draft_id: "draft-1",
      latest_draft_version: 1,
      preserved_content_summary: [],
      targets: [],
      task_id: "TASK-A-1001",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      previewAnesAStepReopen("TASK-A-1001", {
        expected_task_work_artifact_id: "artifact-1",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-A-1001/anes-a-step-reopen/preview",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          expected_task_work_artifact_id: "artifact-1",
        }),
      }),
    );
  });

  it("reopens Anes-A step through the live task-workspace endpoint", async () => {
    const response = {
      case_id: "CASE001",
      case_uuid: "case-uuid-1",
      cleared_milestones: ["updated_plan_completed"],
      from_step: "utility_questionnaire",
      new_draft_id: "draft-2",
      new_draft_version: 2,
      previous_draft_version: 1,
      refresh_hint: {
        affected_block_ids: [],
        affected_case_ids: ["CASE001"],
        affected_task_ids: ["TASK-A-1001"],
        invalidate_case_lists: true,
        invalidate_planner: false,
        invalidate_task_lists: true,
      },
      status: "reopened",
      target_step: "updated_plan",
      task_id: "TASK-A-1001",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      reopenAnesAStep("TASK-A-1001", {
        expected_draft_version: 1,
        expected_task_work_artifact_id: "artifact-1",
        reason: "Wrong ChatEHR prompt template.",
        target_step: "updated_plan",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-A-1001/anes-a-step-reopen",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          expected_draft_version: 1,
          expected_task_work_artifact_id: "artifact-1",
          reason: "Wrong ChatEHR prompt template.",
          target_step: "updated_plan",
        }),
      }),
    );
  });

  it("adds participants through the task-workspace live endpoint", async () => {
    const response = {
      case: { case_id: "CASE001" },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      addAdminWorkspaceCaseParticipant("CASE001", "user-1", {
        mode: "live",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/participants?mode=live",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ user_id: "user-1" }),
      }),
    );
  });

  it("requires workspace context when adding participants", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      addAdminWorkspaceCaseParticipant("CASE001", "user-1", undefined as never),
    ).rejects.toThrow("Add case participant requires workspace context.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("removes participants through the task-workspace preview endpoint", async () => {
    const response = {
      case: { case_id: "CASE001" },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      removeAdminWorkspaceCaseParticipant("CASE001", "user-1", "Incorrect participant.", {
        mode: "preview",
        block_id: "block-1",
        working_draft: true,
        working_draft_id: "draft-1",
        working_draft_token: "token-1",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/participants/user-1/remove?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Incorrect participant." }),
      }),
    );
  });

  it("removes participants through the task-workspace live endpoint", async () => {
    const response = {
      case: { case_id: "CASE001" },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      removeAdminWorkspaceCaseParticipant("CASE001", "user-1", "Incorrect participant.", {
        mode: "live",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/participants/user-1/remove?mode=live",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Incorrect participant." }),
      }),
    );
  });

  it("requires workspace context when removing participants", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      removeAdminWorkspaceCaseParticipant(
        "CASE001",
        "user-1",
        "Incorrect participant.",
        undefined as never,
      ),
    ).rejects.toThrow("Remove case participant requires workspace context.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("starts a fresh exposure assignment with workspace context", async () => {
    const response = {
      assignment_plan: null,
      case_detail: { case: { case_id: "CASE001" } },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      createAdminWorkspaceExposureFreshAssignment(
        "CASE001",
        "reviewer-1",
        "Restart from blank work.",
        {
          mode: "preview",
          block_id: "block-1",
          working_draft: true,
          working_draft_id: "draft-1",
          working_draft_token: "token-1",
        },
      ),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/exposure-blocks/reviewer-1/fresh-assignment?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Restart from blank work." }),
      }),
    );
  });

  it("reinstates exposure prior work with workspace context", async () => {
    const response = {
      assignment_plan: null,
      case_detail: { case: { case_id: "CASE001" } },
      refresh_hint: { affected_case_ids: ["CASE001"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      reinstateAdminWorkspaceExposurePriorWork(
        "CASE001",
        "reviewer-1",
        "Restore preserved work.",
        {
          mode: "preview",
          block_id: "block-1",
          working_draft: true,
          working_draft_id: "draft-1",
          working_draft_token: "token-1",
        },
      ),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/cases/CASE001/exposure-blocks/reviewer-1/reinstate-prior-work?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ reason: "Restore preserved work." }),
      }),
    );
  });

  it("resolves reviewer assignment concerns without create_restriction", async () => {
    const response = {
      assignment: {},
      refresh_hint: { affected_task_ids: ["TASK-1"] },
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      resolveAdminWorkspaceReviewerAssignmentConcern(
        "TASK-1",
        "release",
        "Escalated concern resolved.",
      ),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-1/assignment-concerns/current/resolve",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          decision: "release",
          reason: "Escalated concern resolved.",
        }),
      }),
    );
    expect(JSON.parse(fetchMock.mock.calls[0]?.[1]?.body as string)).not.toHaveProperty(
      "create_restriction",
    );
  });

  it("creates task restrictions with preview working-draft context", async () => {
    const response = {
      active_restrictions: [],
      conflict_preview: null,
      refresh_hint: { affected_task_ids: ["TASK-1"] },
      restriction: { id: "restriction-1" },
      status: "created",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          reason_code: "other",
          reason_note: "Keep this evaluator out of the draft.",
          restricted_user_id: "user-1",
          conflict_resolution: "release_and_block",
          release_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "assignment-1",
            authority_key: "authority-1",
            role: "B",
            task_id: "TASK-1",
            task_uuid: "task-uuid-1",
            task_work_artifact_id: "artifact-1",
          },
        },
        {
          block_id: "block-1",
          mode: "preview",
          working_draft: true,
          working_draft_id: "draft-1",
          working_draft_token: "token-1",
        },
      ),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-1/restrictions?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          restricted_user_id: "user-1",
          reason_note: "Keep this evaluator out of the draft.",
          reason_code: "other",
          conflict_resolution: "release_and_block",
          release_target: {
            assignee_user_id: "user-1",
            assignment_decision_id: "assignment-1",
            authority_key: "authority-1",
            role: "B",
            task_id: "TASK-1",
            task_uuid: "task-uuid-1",
            task_work_artifact_id: "artifact-1",
          },
        }),
      }),
    );
  });

  it("normalizes task restriction conflict previews from errors", () => {
    const preview = adminTaskRestrictionConflictPreviewFromError(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          choices: ["release_and_block", "block_only", "bogus", "block_only"],
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: null,
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "TASK-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
        },
      }),
    );

    expect(preview?.choices).toEqual(["block_only"]);
    expect(preview?.release_target).toBeNull();
  });

  it("defaults task restriction conflict previews to block-only and cancel choices", () => {
    const preview = adminTaskRestrictionConflictPreviewFromError(
      new ApiError(409, "Restriction conflict", {
        conflict_preview: {
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          current_assignment_decision_id: "assignment-1",
          detail: "The selected rater owns the current live assignment.",
          release_target: null,
          restricted_display_name: "Jordan Patel",
          restricted_user_id: "user-1",
          task_id: "TASK-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
        },
      }),
    );

    expect(preview?.choices).toEqual(["block_only", "cancel"]);
  });

  it("rejects task restriction creation without actionable preview working-draft context", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          reason_code: "other",
          reason_note: "Keep this evaluator out of the draft.",
          restricted_user_id: "user-1",
        },
        undefined as never,
      ),
    ).rejects.toThrow("Create task restriction requires actionable preview working-draft context.");
    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          reason_code: "other",
          restricted_user_id: "user-1",
        },
        {
          block_id: "block-1",
          mode: "preview",
          working_draft: true,
          working_draft_id: "draft-1",
        } as never,
      ),
    ).rejects.toThrow(
      "Create task restriction requires working_draft_token in preview working-draft context.",
    );
    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          reason_code: "other",
          restricted_user_id: "user-1",
        },
        {
          accepted_version_id: "accepted-version-1",
          block_id: "block-1",
          mode: "preview",
          working_draft: true,
          working_draft_id: "draft-1",
          working_draft_token: "token-1",
        } as never,
      ),
    ).rejects.toThrow(
      "Create task restriction requires working-draft context without accepted_version_id.",
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects inconsistent task restriction conflict payloads before fetch", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const context = {
      block_id: "block-1",
      mode: "preview" as const,
      working_draft: true as const,
      working_draft_id: "draft-1",
      working_draft_token: "token-1",
    };
    const releaseTarget = {
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      authority_key: "authority-1",
      role: "B" as const,
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
    };

    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          conflict_resolution: "release_and_block",
          reason_code: "other",
          restricted_user_id: "user-1",
        },
        context,
      ),
    ).rejects.toThrow("Create task restriction requires release_target for release_and_block.");
    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          conflict_resolution: "block_only",
          reason_code: "other",
          release_target: releaseTarget,
          restricted_user_id: "user-1",
        },
        context,
      ),
    ).rejects.toThrow("Create task restriction release_target is only valid for release_and_block.");
    await expect(
      createAdminTaskRestriction(
        "TASK-1",
        {
          conflict_resolution: "cancel" as never,
          reason_code: "other",
          restricted_user_id: "user-1",
        },
        context,
      ),
    ).rejects.toThrow("Create task restriction received an invalid conflict_resolution.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("resolves task restrictions with preview working-draft context", async () => {
    const response = {
      active_restrictions: [],
      conflict_preview: null,
      refresh_hint: { affected_task_ids: ["TASK-1"] },
      restriction: { id: "restriction-1" },
      status: "resolved",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      resolveAdminTaskRestriction("TASK-1", "restriction-1", "Resolved for draft review.", {
        block_id: "block-1",
        mode: "preview",
        working_draft: true,
        working_draft_id: "draft-1",
        working_draft_token: "token-1",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/task-workspace/live/tasks/TASK-1/restrictions/restriction-1/resolve?block_id=block-1&mode=preview&working_draft=true&working_draft_id=draft-1&working_draft_token=token-1",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ resolution_note: "Resolved for draft review." }),
      }),
    );
  });

  it("rejects task restriction resolution without actionable preview working-draft context", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      resolveAdminTaskRestriction(
        "TASK-1",
        "restriction-1",
        "Resolved for draft review.",
        undefined as never,
      ),
    ).rejects.toThrow("Resolve task restriction requires actionable preview working-draft context.");
    await expect(
      resolveAdminTaskRestriction("TASK-1", "restriction-1", "", {
        mode: "live",
      } as never),
    ).rejects.toThrow("Resolve task restriction requires actionable preview working-draft context.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("updates the study-wide Anes-A intake control", async () => {
    const response = {
      anes_a_intake: { is_open: false, current_block: null },
      current_block: null,
      future_auto_created_blocks_intake_enabled: false,
      intake_enabled: false,
      runtime_updated_at: "2030-05-01T12:00:00Z",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(
      updateAnesAIntakeControl({
        intake_enabled: false,
        reason: "Pause enrollment.",
      }),
    ).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/operations/anes-a-intake",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({
          intake_enabled: false,
          reason: "Pause enrollment.",
        }),
      }),
    );
  });

  it("loads the study-wide Anes-A intake control", async () => {
    const response = {
      anes_a_intake: { is_open: true, current_block: null },
      current_block: null,
      future_auto_created_blocks_intake_enabled: true,
      intake_enabled: true,
      runtime_updated_at: "2030-05-01T12:00:00Z",
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    await expect(getAnesAIntakeControl()).resolves.toEqual(response);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/operations/anes-a-intake",
      expect.objectContaining({ credentials: "include" }),
    );
    expect(fetchMock.mock.calls[0]?.[1]).not.toHaveProperty("method");
  });

  it("trusts the backend publish gate status even when blocker details exist", () => {
    expect(
      resolveAdminTaskWorkspacePublishGate(buildPublishPreview({
        blocker_count: 1,
        blockers: ["Resolve blocking issue."],
        impact_rows: [],
        issues: [],
        publish_gate_status: "ready",
        warnings: [],
      })),
    ).toEqual({ blockerCount: 1, status: "ready" });
  });

  it("uses global and row blocker counts for blocked planner review labels", () => {
    const publishPreview = buildPublishPreview({
      blocker_count: 0,
      blockers: [],
      global_blocker_count: 1,
      global_blocker_codes: ["stale_accepted_version"],
      hard_blocked_count: 0,
      has_global_blockers: true,
      impact_rows: [],
      issues: [],
      publish_gate_status: "blocked",
    });

    expect(resolveAdminTaskWorkspacePublishGate(publishPreview)).toEqual({
      blockerCount: 1,
      status: "blocked",
    });
    expect(resolveAdminTaskWorkspacePublishStatusViewModel(publishPreview)).toEqual({
      clickTarget: "planner_review",
      label: "Blocked (1)",
      tone: "blocked",
    });

    expect(resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview({
      blocker_count: 2,
      blockers: ["Resolve blocking rows.", "Resolve global blocker."],
      global_blocker_count: 1,
      global_blocker_codes: ["stale_accepted_version"],
      hard_blocked_count: 2,
      has_global_blockers: true,
      impact_rows: [],
      issues: [],
      publish_gate_status: "blocked",
    }))).toMatchObject({
      label: "Blocked (3)",
      tone: "blocked",
    });
  });

  it("builds publish status display from the gate before issue details", () => {
    expect(
      resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview({
        confirmation_required_count: 1,
        issues: [
          {
            action_label: "Show affected tasks",
            affected_case_ids: ["CASE101"],
            affected_roles: ["B"],
            affected_rows: [
              {
                case_id: "CASE101",
                case_uuid: "case-uuid-101",
                current_assignment_decision_id: "decision-101",
                force_release_confirmation_key: "force-release-101",
                role: "B",
                task_id: "TASK-101",
                task_key: "anes_b_evaluation",
                task_uuid: "task-uuid-101",
              },
            ],
            affected_task_ids: ["TASK-101"],
            code: "force_release_confirmation_required",
            detail: "Started live tasks need confirmation before force release.",
            row_scoped: true,
            severity: "warning",
            title: "Started live tasks need confirmation",
          } as never,
        ],
        publish_gate_status: "requires_confirmation",
        warning_count: 1,
        warnings: ["Started live tasks need confirmation before force release."],
      })),
    ).toEqual({
      clickTarget: "planner_review",
      label: "Confirm (1)",
      tone: "warning",
    });

    expect(
      resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview({
        issues: [
          {
            action_label: "Show affected tasks",
            affected_case_ids: ["CASE401"],
            affected_roles: ["D"],
            affected_rows: [
              {
                case_id: "CASE401",
                case_uuid: "case-uuid-401",
                current_assignment_decision_id: null,
                force_release_confirmation_key: null,
                role: "D",
                task_id: "TASK-401",
                task_key: "anes_d_evaluation",
                task_uuid: "task-uuid-401",
              },
            ],
            affected_task_ids: ["TASK-401"],
            code: "ineligible_reviewer_rows",
            detail: "Planned reviewer is no longer eligible and will remain queued.",
            row_scoped: true,
            severity: "warning",
            title: "Planned reviewers are no longer eligible",
          } as never,
        ],
        publish_gate_status: "partially_publishable",
        queued_without_confirmation_count: 1,
        warning_count: 1,
        warnings: ["Planned reviewer is no longer eligible and will remain queued."],
      })),
    ).toEqual({
      clickTarget: "planner_review",
      label: "Partial (1)",
      tone: "warning",
    });
  });

  it("routes ready warnings by whether row-scoped issue details exist", () => {
    expect(
      resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview({
        issues: [
          {
            action_label: "Show affected tasks",
            affected_case_ids: ["CASE401"],
            affected_roles: ["D"],
            affected_rows: [
              {
                case_id: "CASE401",
                case_uuid: "case-uuid-401",
                current_assignment_decision_id: null,
                force_release_confirmation_key: null,
                role: "D",
                task_id: "TASK-401",
                task_key: "anes_d_evaluation",
                task_uuid: "task-uuid-401",
              },
            ],
            affected_task_ids: ["TASK-401"],
            code: "ineligible_reviewer_rows",
            detail: "Planned reviewer is no longer eligible and will remain queued.",
            row_scoped: true,
            severity: "warning",
            title: "Planned reviewers are no longer eligible",
          } as never,
        ],
        publish_gate_status: "ready",
        warning_count: 1,
        warnings: ["Planned reviewer is no longer eligible and will remain queued."],
      })),
    ).toEqual({
      clickTarget: "draft_issues",
      label: "Warnings (1)",
      tone: "warning",
    });

    expect(
      resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview({
        issues: [],
        publish_gate_status: "ready",
        warning_count: 1,
        warnings: ["Planned reviewer is no longer eligible and will remain queued."],
      })),
    ).toEqual({
      clickTarget: "planner_review",
      label: "Warnings (1)",
      tone: "warning",
    });
  });

  it("keeps clean ready publish status non-interactive", () => {
    expect(resolveAdminTaskWorkspacePublishStatusViewModel(buildPublishPreview())).toEqual({
      clickTarget: null,
      label: "Ready",
      tone: "ready",
    });
  });

  it("resolves publish row policy from backend apply policy fields only", () => {
    expect(
      resolveAdminTaskWorkspaceImpactRowPolicy(buildPublishImpactRow({
        apply_policy: "queue",
        change_type: "assign",
        planned_assignee_user_id: "user-1",
        policy_reason_code: "no_planned_assignee",
        requires_confirmation: false,
        will_publish: false,
        will_queue: true,
      })),
    ).toMatchObject({
      isQueued: true,
      policy: "queue",
      reason: "No planned evaluator; row stays queued",
      requiresConfirmation: false,
    });

    expect(
      resolveAdminTaskWorkspaceImpactRowPolicy(buildPublishImpactRow({
        apply_policy: "blocked",
        change_type: "reassign",
        planned_assignee_user_id: "user-2",
        policy_reason_code: "task_locked_or_submitted",
        requires_confirmation: false,
        will_publish: false,
        will_queue: false,
      })),
    ).toMatchObject({
      isBlocking: true,
      policy: "blocked",
      reason: "Completed or submitted task",
      requiresConfirmation: false,
    });

    expect(
      resolveAdminTaskWorkspaceImpactRowPolicy(buildPublishImpactRow({
        apply_policy: "publish_with_confirmation",
        change_type: "reassign",
        planned_assignee_user_id: "user-2",
        policy_reason_code: "started_work_confirmation_required",
        requires_confirmation: true,
        will_publish: false,
        will_queue: true,
      })),
    ).toMatchObject({
      isQueued: false,
      policy: "confirm_force_release",
      reason: "Started work requires confirmation",
      requiresConfirmation: true,
    });
  });

  it("defensively rejects missing or unknown publish row apply policy contracts", () => {
    expect(() =>
      resolveAdminTaskWorkspaceImpactRowPolicy({
        change_type: "assign",
        planned_assignee_user_id: "user-1",
      } as never),
    ).toThrow("Publish impact row is missing apply_policy.");

    expect(() =>
      resolveAdminTaskWorkspaceImpactRowPolicy({
        apply_policy: "apply_live",
        change_type: "assign",
        planned_assignee_user_id: "user-1",
      } as never),
    ).toThrow("Unknown publish impact row apply_policy: apply_live");
  });

  it("rejects incomplete preview task detail context instead of falling back to live", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      getAdminWorkspaceTaskDetail("task-1", {
        block_id: "block-1",
        mode: "preview",
      } as never),
    ).rejects.toThrow("Task detail requires case_id in preview mode.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("adds explicit preview source to preview case and task detail requests", async () => {
    const detail = { case: { case_id: "CASE001" } };
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify(detail), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await getAdminWorkspaceCaseDetail("CASE001", {
      block_id: "block-1",
      mode: "preview",
      plan_selection: "latest_saved",
    });
    await getAdminWorkspaceTaskDetail(null, {
      block_id: "block-1",
      case_id: "CASE001",
      mode: "preview",
      plan_selection: "latest_saved",
      task_key: "anes_b_evaluation",
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/admin/task-workspace/preview/blocks/block-1/cases/CASE001?plan_selection=latest_saved",
      expect.any(Object),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/admin/task-workspace/preview/blocks/block-1/cases/CASE001/tasks/anes_b_evaluation?plan_selection=latest_saved",
      expect.any(Object),
    );
  });

  it("rejects malformed preview source params before case and task detail fetches", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      getAdminWorkspaceCaseDetail("CASE001", {
        accepted_version_id: "accepted-1",
        block_id: "block-1",
        mode: "preview",
        plan_selection: "working_draft",
      }),
    ).rejects.toThrow("accepted_version_id requires plan_selection=accepted_version.");
    await expect(
      getAdminWorkspaceTaskDetail(null, {
        block_id: "block-1",
        case_id: "CASE001",
        mode: "preview",
        plan_selection: "accepted_version",
        task_key: "anes_b_evaluation",
      } as never),
    ).rejects.toThrow("Accepted-version preview source requires accepted_version_id.");
    await expect(
      listAdminWorkspaceCases({
        block_id: "block-1",
        mode: "preview",
        plan_selection: "accepted_version",
      } as never),
    ).rejects.toThrow("Accepted-version preview source requires accepted_version_id.");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
