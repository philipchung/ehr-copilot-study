import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./client";
import {
  abandonWorkflowCommand,
  checkTaskEditLease,
  extractIntakeGateState,
  extractIntakeGateStateFromError,
  getWorkflowCommandStatus,
  releaseTaskEditLease,
  submitWorkflowCommand,
} from "./workflows";

const blockedIntake = {
  is_open: false,
  current_block: {
    id: "block-1",
    display_label: "Block 1",
    phase: "phase_1",
    start_at: "2026-05-01T00:00:00Z",
    end_at: "2026-05-08T00:00:00Z",
    intake_enabled: false,
  },
};

const leaseIdentity = {
  client_device_id: "device-test",
  client_session_id: "session-test",
  tab_instance_id: "tab-test",
  task_work_artifact_id: "artifact-b-1",
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("intake gate compatibility mapping", () => {
  it("maps canonical anes_a_intake payloads", () => {
    expect(extractIntakeGateState({ anes_a_intake: blockedIntake })).toMatchObject({
      blockLabel: "Block 1",
      code: "anes_a_intake_closed",
      endAt: "2026-05-08T00:00:00Z",
      startAt: "2026-05-01T00:00:00Z",
    });
  });

  it("does not map bare legacy intake payloads outside the current error contract", () => {
    expect(extractIntakeGateState({ intake: blockedIntake })).toBeNull();
  });

  it("maps the current intake-closed error payload", () => {
    const error = new ApiError(409, "Anes-A intake is currently paused.", {
      code: "anes_a_intake_closed",
      detail: "Block 1 is closed to new Anes-A case intake.",
      intake: blockedIntake,
    });

    expect(extractIntakeGateStateFromError(error)).toMatchObject({
      blockLabel: "Block 1",
      code: "anes_a_intake_closed",
      detail: "Block 1 is closed to new Anes-A case intake.",
      title: "New Cases Creation Blocked",
    });
  });

  it("maps goal-aware status messages, counts, and titles", () => {
    expect(
      extractIntakeGateState({
        anes_a_intake: {
          ...blockedIntake,
          reason: "goal_reached",
          completed_case_count: 250,
          goal_case_count: 250,
          goal_pause_goal_case_count: 250,
          resume_allowed: false,
          message: "The Anes-A accrual goal of 250 completed cases has been reached.",
        },
      }),
    ).toMatchObject({
      code: "anes_a_goal_reached",
      completedCaseCount: 250,
      detail: "The Anes-A accrual goal of 250 completed cases has been reached.",
      goalCaseCount: 250,
      goalPauseGoalCaseCount: 250,
      reason: "goal_reached",
      resumeAllowed: false,
      title: "Anes-A Accrual Goal Reached",
    });
  });

  it("accepts goal-reached create errors and preserves the server message", () => {
    const error = new ApiError(409, "Anes-A accrual goal reached.", {
      code: "anes_a_goal_reached",
      detail: "Completed 250 of 250 Anes-A cases.",
      intake: {
        ...blockedIntake,
        reason: "goal_reached",
        completed_case_count: 250,
        goal_case_count: 250,
        goal_pause_goal_case_count: 250,
        resume_allowed: false,
        message: "The Anes-A accrual goal has been reached.",
      },
    });

    expect(extractIntakeGateStateFromError(error)).toMatchObject({
      code: "anes_a_goal_reached",
      completedCaseCount: 250,
      detail: "Completed 250 of 250 Anes-A cases.",
      goalCaseCount: 250,
      title: "Anes-A Accrual Goal Reached",
    });
  });

  it("makes the explicit admin resume requirement clear", () => {
    expect(
      extractIntakeGateState({
        anes_a_intake: {
          ...blockedIntake,
          reason: "awaiting_admin_resume",
          completed_case_count: 250,
          goal_case_count: 300,
          goal_pause_goal_case_count: 250,
          resume_allowed: true,
          message: "An admin must resume Anes-A intake after the goal increase.",
        },
      }),
    ).toMatchObject({
      reason: "awaiting_admin_resume",
      resumeAllowed: true,
      title: "Admin Resume Required for Anes-A Intake",
    });
  });
});

describe("task edit lease payloads", () => {
  function stubJsonFetch(body: unknown) {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(body), {
        headers: { "Content-Type": "application/json" },
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("checks the current lease without acquiring it", async () => {
    const fetchMock = stubJsonFetch({
      can_edit: true,
      task_id: "TASK-B-1",
      task_work_artifact_id: leaseIdentity.task_work_artifact_id,
      lease: {
        owner_user_id: "user-1",
        client_device_id: leaseIdentity.client_device_id,
        client_session_id: leaseIdentity.client_session_id,
        tab_instance_id: leaseIdentity.tab_instance_id,
        renewed_at: "2026-05-11T00:00:00Z",
        expires_at: "2026-05-11T00:01:00Z",
        is_current_owner: true,
      },
    });

    await checkTaskEditLease("TASK-B-1", leaseIdentity);

    const [url, request] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/tasks/TASK-B-1/edit-lease/check");
    expect(JSON.parse(String(request.body))).toEqual(leaseIdentity);
  });

  it("releases the current lease generation", async () => {
    const fetchMock = stubJsonFetch({
      can_edit: false,
      task_id: "TASK-B-1",
      task_work_artifact_id: leaseIdentity.task_work_artifact_id,
      lease: null,
    });
    const payload = {
      ...leaseIdentity,
      lease_acquired_at: "2026-05-11T00:00:00Z",
    };

    await releaseTaskEditLease("TASK-B-1", payload);

    const [url, request] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/tasks/TASK-B-1/edit-lease/release");
    expect(JSON.parse(String(request.body))).toEqual(payload);
  });
});

describe("workflow command payloads", () => {
  function stubJsonFetch(body: unknown) {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify(body), {
        headers: { "Content-Type": "application/json" },
        status: 200,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("posts and polls terminal workflow commands by task and command id", async () => {
    const fetchMock = stubJsonFetch({
      command_id: "command-1",
      status: "completed",
      result: { status: "ok" },
    });

    await submitWorkflowCommand("TASK-B-1", {
      command_id: "command-1",
      command_type: "TASK_SUBMIT",
      expected_final_version: 3,
      expected_task_work_artifact_id: "artifact-b-1",
      form_json: { plan: "draftless" },
      lease_identity: leaseIdentity,
      plan_text: "Plan",
      questionnaire_json: { submitted: true },
      self_reported_inactive_seconds: 0,
      timer_events: [],
      timer_snapshot: {
        raw_elapsed_seconds: 12,
        system_active_seconds: 8,
      },
    });
    await getWorkflowCommandStatus("TASK-B-1", "command-1");
    await abandonWorkflowCommand("TASK-B-1", "command-1", {
      abandon_reason: "submit current local version",
      command: {
        command_id: "command-1",
        command_type: "TASK_SUBMIT",
        expected_final_version: 3,
        expected_task_work_artifact_id: "artifact-b-1",
        form_json: { plan: "draftless" },
        lease_identity: leaseIdentity,
        plan_text: "Plan",
        questionnaire_json: { submitted: true },
        self_reported_inactive_seconds: 0,
        timer_events: [],
        timer_snapshot: {
          raw_elapsed_seconds: 12,
          system_active_seconds: 8,
        },
      },
    });

    expect(fetchMock.mock.calls[0]?.[0]).toContain(
      "/api/tasks/TASK-B-1/workflow-command",
    );
    expect(JSON.parse(String((fetchMock.mock.calls[0]?.[1] as RequestInit).body))).toEqual(
      expect.objectContaining({
        command_id: "command-1",
        command_type: "TASK_SUBMIT",
        expected_final_version: 3,
      }),
    );
    expect(fetchMock.mock.calls[1]?.[0]).toContain(
      "/api/tasks/TASK-B-1/workflow-command/command-1",
    );
    expect(fetchMock.mock.calls[2]?.[0]).toContain(
      "/api/tasks/TASK-B-1/workflow-command/command-1/abandon",
    );
    expect(JSON.parse(String((fetchMock.mock.calls[2]?.[1] as RequestInit).body))).toEqual(
      expect.objectContaining({
        abandon_reason: "submit current local version",
        command: expect.objectContaining({
          command_id: "command-1",
          command_type: "TASK_SUBMIT",
        }),
      }),
    );
  });
});
