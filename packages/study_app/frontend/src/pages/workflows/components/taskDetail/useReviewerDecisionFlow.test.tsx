import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useReviewerDecisionFlow,
  type ReviewerTerminalCommandFailureRetryContext,
} from "./useReviewerDecisionFlow";

type TerminalCommandOptions = {
  commandType: string;
  decision?: string;
  draftSync: { clearLocalDraft: () => Promise<void>; draftState: { draftVersion: number } };
  expectedDraftVersion?: number;
  expectedFinalVersion: number;
  expectedTaskWorkArtifactId: string | null;
  finalizesWorkflow?: (result: { task_released?: boolean }) => boolean;
  formJson?: Record<string, unknown>;
  getTimerSnapshot: () => unknown;
  leaseIdentity: typeof leaseIdentity;
  mode: "final_submit" | "release" | "step_complete" | "workflow_action";
  planText: string;
  reason?: string;
  resumeTrackingAfterFailure: () => void;
  stopTracking?: () => void;
  suspendTracking: () => void;
  taskId: string;
};

const {
  clearLocalDraftMock,
  clearUiStateMock,
  getTimerSnapshotMock,
  guardWorkflowProgressionMock,
  invalidateTaskGraphMock,
  navigateHomeMock,
  onTerminalCommandFailureMock,
  resumeTrackingAfterTerminalSubmitFailureMock,
  runTerminalWorkflowCommandMock,
  setReviewerEligibilityErrorMock,
  setReviewerEligibilityPendingMock,
  stopTrackingMock,
  suspendTrackingForTerminalSubmitMock,
  toastSuccessMock,
} = vi.hoisted(() => ({
  clearLocalDraftMock: vi.fn(async () => undefined),
  clearUiStateMock: vi.fn(),
  getTimerSnapshotMock: vi.fn(() => ({
    timer_snapshot: {
      raw_elapsed_seconds: 12,
      system_active_seconds: 8,
    },
  })),
  guardWorkflowProgressionMock: vi.fn(() => true),
  invalidateTaskGraphMock: vi.fn(async () => undefined),
  navigateHomeMock: vi.fn(async () => undefined),
  onTerminalCommandFailureMock: vi.fn(),
  resumeTrackingAfterTerminalSubmitFailureMock: vi.fn(),
  runTerminalWorkflowCommandMock: vi.fn(async (options: TerminalCommandOptions) => {
    options.suspendTracking();
    options.getTimerSnapshot();
    const result = { task_released: options.mode === "release" };
    const finalizesWorkflow =
      options.mode === "final_submit" ||
      (options.mode === "release" ? (options.finalizesWorkflow?.(result) ?? true) : false);
    if (options.mode !== "workflow_action" && (options.mode !== "release" || finalizesWorkflow)) {
      await options.draftSync.clearLocalDraft().catch(() => undefined);
    }
    if (finalizesWorkflow) {
      options.stopTracking?.();
    }
    return result;
  }),
  setReviewerEligibilityErrorMock: vi.fn(),
  setReviewerEligibilityPendingMock: vi.fn(),
  stopTrackingMock: vi.fn(),
  suspendTrackingForTerminalSubmitMock: vi.fn(),
  toastSuccessMock: vi.fn(),
}));

const leaseIdentity = {
  client_device_id: "device-test",
  client_session_id: "session-test",
  tab_instance_id: "tab-test",
  task_work_artifact_id: "artifact-b-1",
};

vi.mock("../../../../components/common/ToastProvider", () => ({
  useToast: () => ({
    error: vi.fn(),
    success: toastSuccessMock,
  }),
}));

vi.mock("../shared/workflowCoordinatorShared", () => ({
  runTerminalWorkflowCommand: runTerminalWorkflowCommandMock,
}));

vi.mock("./useTaskDetailRefresh", () => ({
  useTaskDetailRefresh: () => ({
    invalidateTaskGraph: invalidateTaskGraphMock,
  }),
}));

describe("useReviewerDecisionFlow", () => {
  const renderReviewerDecisionFlow = (
    options: {
      leaseIdentity?: typeof leaseIdentity | null;
      taskRole?: "B" | "C" | "D";
    } = {},
  ) =>
    renderHook(() =>
      useReviewerDecisionFlow({
        caseId: "CASE-1",
        clearUiState: clearUiStateMock,
        draftSync: {
          clearLocalDraft: clearLocalDraftMock,
          draftState: { draftVersion: 3 } as never,
        },
        expectedFinalVersion: 5,
        getTimerSnapshot: getTimerSnapshotMock,
        guardWorkflowProgression: guardWorkflowProgressionMock,
        leaseIdentity: options.leaseIdentity === undefined ? leaseIdentity : options.leaseIdentity,
        navigateHome: navigateHomeMock,
        onTerminalCommandFailure: onTerminalCommandFailureMock,
        resumeTrackingAfterTerminalSubmitFailure: resumeTrackingAfterTerminalSubmitFailureMock,
        setReviewerEligibilityError: setReviewerEligibilityErrorMock,
        setReviewerEligibilityPending: setReviewerEligibilityPendingMock,
        stopTracking: stopTrackingMock,
        suspendTrackingForTerminalSubmit: suspendTrackingForTerminalSubmitMock,
        taskId: `TASK-${options.taskRole ?? "B"}-1`,
        taskRole: options.taskRole ?? "B",
      }),
    );

  beforeEach(() => {
    clearLocalDraftMock.mockClear();
    clearUiStateMock.mockClear();
    getTimerSnapshotMock.mockClear();
    guardWorkflowProgressionMock.mockClear();
    guardWorkflowProgressionMock.mockReturnValue(true);
    invalidateTaskGraphMock.mockClear();
    navigateHomeMock.mockClear();
    onTerminalCommandFailureMock.mockClear();
    resumeTrackingAfterTerminalSubmitFailureMock.mockClear();
    runTerminalWorkflowCommandMock.mockClear();
    runTerminalWorkflowCommandMock.mockImplementation(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.getTimerSnapshot();
      const result = { task_released: options.mode === "release" };
      const finalizesWorkflow =
        options.mode === "final_submit" ||
        (options.mode === "release" ? (options.finalizesWorkflow?.(result) ?? true) : false);
      if (options.mode !== "workflow_action" && (options.mode !== "release" || finalizesWorkflow)) {
        await options.draftSync.clearLocalDraft().catch(() => undefined);
      }
      if (finalizesWorkflow) {
        options.stopTracking?.();
      }
      return result;
    });
    setReviewerEligibilityErrorMock.mockClear();
    setReviewerEligibilityPendingMock.mockClear();
    stopTrackingMock.mockClear();
    suspendTrackingForTerminalSubmitMock.mockClear();
    toastSuccessMock.mockClear();
  });

  it("runs skip-to-reassign through the role-explicit reviewer eligibility terminal command", async () => {
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision(
        "declined_prior_care",
        "Prior patient care.",
      );
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(1);
    expect(guardWorkflowProgressionMock).toHaveBeenCalledWith({
      commandMode: "release",
    });
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(expect.objectContaining({
        commandType: "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision: "declined_prior_care",
        expectedFinalVersion: 5,
      expectedTaskWorkArtifactId: "artifact-b-1",
      getTimerSnapshot: getTimerSnapshotMock,
      leaseIdentity,
      mode: "release",
      planText: "",
      reason: "Prior patient care.",
      taskId: "TASK-B-1",
    }));
    expect(suspendTrackingForTerminalSubmitMock).toHaveBeenCalledTimes(1);
    expect(getTimerSnapshotMock).toHaveBeenCalledTimes(1);
    expect(clearLocalDraftMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).toHaveBeenCalledTimes(1);
    expect(toastSuccessMock).toHaveBeenCalledWith("Case skipped and sent for reassignment.");
    expect(invalidateTaskGraphMock).toHaveBeenCalledWith({ clearTaskContext: true });
    expect(clearUiStateMock).toHaveBeenCalledTimes(1);
    expect(navigateHomeMock).toHaveBeenCalledTimes(1);
  });

  it("continues skip-to-reassign cleanup when graph invalidation rejects", async () => {
    invalidateTaskGraphMock.mockImplementationOnce(async () => {
      throw new Error("invalidate failed");
    });
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision(
        "declined_prior_care",
        "Prior patient care.",
      );
    });

    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).toHaveBeenCalledTimes(1);
    expect(clearUiStateMock).toHaveBeenCalledTimes(1);
    expect(navigateHomeMock).toHaveBeenCalledTimes(1);
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      "Workflow cleanup failed during task reassignment graph invalidation.",
      expect.any(Error),
    );

    consoleErrorSpy.mockRestore();
  });

  it("does not run release-producing eligibility command when workflow progression is blocked", async () => {
    guardWorkflowProgressionMock.mockReturnValueOnce(false);
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision(
        "declined_prior_care",
        "Prior patient care.",
      );
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(1);
    expect(guardWorkflowProgressionMock).toHaveBeenCalledWith({
      commandMode: "release",
    });
    expect(runTerminalWorkflowCommandMock).not.toHaveBeenCalled();
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(suspendTrackingForTerminalSubmitMock).not.toHaveBeenCalled();
  });

  it.each([
    ["B", "ANES_B_REVIEWER_ELIGIBILITY_DECISION"],
    ["C", "ANES_C_REVIEWER_ELIGIBILITY_DECISION"],
    ["D", "ANES_D_REVIEWER_ELIGIBILITY_DECISION"],
  ] as const)(
    "routes Anes-%s reviewer eligibility terminal command failures through the coordinator callback",
    async (taskRole, commandType) => {
    const commandError = new Error("release failed");
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.resumeTrackingAfterFailure();
      throw commandError;
    });
    const { result } = renderReviewerDecisionFlow({ taskRole });

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision(
        "declined_prior_care",
        "Prior patient care.",
      );
    });

    expect(suspendTrackingForTerminalSubmitMock).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterTerminalSubmitFailureMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(
      expect.objectContaining({
        commandType,
        taskId: `TASK-${taskRole}-1`,
      }),
    );
    expect(onTerminalCommandFailureMock).toHaveBeenCalledWith(
      commandError,
      "Unable to update reviewer eligibility.",
      "reviewer_eligibility_decision",
      expect.objectContaining({
        decision: "declined_prior_care",
        intent: "reviewer_eligibility_decision",
        reason: "Prior patient care.",
        retry: expect.any(Function),
      }),
    );
    expect(setReviewerEligibilityErrorMock).not.toHaveBeenCalledWith("release failed");
    },
  );

  it("passes reviewer eligibility retry context that re-enters the guarded action flow", async () => {
    const commandError = new Error("release failed");
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.resumeTrackingAfterFailure();
      throw commandError;
    });
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision(
        "declined_insufficient_expertise",
        "Need different reviewer.",
      );
    });

    const retryContext = onTerminalCommandFailureMock.mock.calls[0]?.[3] as
      | ReviewerTerminalCommandFailureRetryContext
      | undefined;
    expect(retryContext).toEqual(
      expect.objectContaining({
        decision: "declined_insufficient_expertise",
        intent: "reviewer_eligibility_decision",
        reason: "Need different reviewer.",
        retry: expect.any(Function),
      }),
    );

    await act(async () => {
      await retryContext?.retry();
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(2);
    expect(guardWorkflowProgressionMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        commandMode: "release",
        terminalCommandType: "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
      }),
    );
    expect(runTerminalWorkflowCommandMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        commandType: "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision: "declined_insufficient_expertise",
        mode: "release",
        reason: "Need different reviewer.",
      }),
    );
  });

  it.each([
    ["B", "ANES_B_ASSIGNMENT_CONCERN_RESPONSE"],
    ["C", "ANES_C_ASSIGNMENT_CONCERN_RESPONSE"],
    ["D", "ANES_D_ASSIGNMENT_CONCERN_RESPONSE"],
  ] as const)(
    "routes Anes-%s assignment concern response/release failures through the coordinator callback",
    async (taskRole, commandType) => {
    const commandError = new Error("assignment concern release failed");
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.resumeTrackingAfterFailure();
      throw commandError;
    });
    const { result } = renderReviewerDecisionFlow({ taskRole });

    await act(async () => {
      await result.current.respondToAssignmentConcern(
        "confirm_concern",
        "Prior patient care.",
      );
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(1);
    expect(suspendTrackingForTerminalSubmitMock).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterTerminalSubmitFailureMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(
      expect.objectContaining({
        commandType,
        taskId: `TASK-${taskRole}-1`,
      }),
    );
    expect(onTerminalCommandFailureMock).toHaveBeenCalledWith(
      commandError,
      "Unable to resolve the assignment concern.",
      "assignment_concern_response",
      expect.objectContaining({
        decision: "confirm_concern",
        intent: "assignment_concern_response",
        reason: "Prior patient care.",
        retry: expect.any(Function),
      }),
    );
    expect(setReviewerEligibilityErrorMock).not.toHaveBeenCalledWith(
      "assignment concern release failed",
    );
    },
  );

  it("passes assignment concern retry context that re-enters the guarded action flow", async () => {
    const commandError = new Error("assignment concern release failed");
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.resumeTrackingAfterFailure();
      throw commandError;
    });
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.respondToAssignmentConcern(
        "confirm_concern",
        "Prior patient care.",
      );
    });

    const retryContext = onTerminalCommandFailureMock.mock.calls[0]?.[3] as
      | ReviewerTerminalCommandFailureRetryContext
      | undefined;
    expect(retryContext).toEqual(
      expect.objectContaining({
        decision: "confirm_concern",
        intent: "assignment_concern_response",
        reason: "Prior patient care.",
        retry: expect.any(Function),
      }),
    );

    await act(async () => {
      await retryContext?.retry();
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(2);
    expect(guardWorkflowProgressionMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        commandMode: "release",
        terminalCommandType: "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
      }),
    );
    expect(runTerminalWorkflowCommandMock).toHaveBeenLastCalledWith(
      expect.objectContaining({
        commandType: "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision: "confirm_concern",
        mode: "release",
        reason: "Prior patient care.",
      }),
    );
  });

  it("records attestation through a terminal command without tracking suspension", async () => {
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision("attested_eligible");
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledWith({
      commandMode: "workflow_action",
    });
    expect(suspendTrackingForTerminalSubmitMock).not.toHaveBeenCalled();
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(
      expect.objectContaining({
        commandType: "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        mode: "workflow_action",
        decision: "attested_eligible",
        reason: undefined,
      }),
    );
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).toHaveBeenCalledWith();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Eligibility confirmed. You can continue this task.",
    );
  });

  it("runs assignment concern release through the role-explicit terminal command", async () => {
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.getTimerSnapshot();
      const result = { task_released: true };
      if (options.finalizesWorkflow?.(result) ?? true) {
        await options.draftSync.clearLocalDraft().catch(() => undefined);
        options.stopTracking?.();
      }
      return result;
    });
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.respondToAssignmentConcern(
        "confirm_concern",
        "Prior patient care.",
      );
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledTimes(1);
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(
      expect.objectContaining({
        commandType: "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision: "confirm_concern",
        mode: "release",
        reason: "Prior patient care.",
      }),
    );
    expect(suspendTrackingForTerminalSubmitMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).toHaveBeenCalledTimes(1);
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Task released and evaluator blocked after prior-care concern confirmation.",
    );
  });

  it("resumes tracking when assignment concern response does not release the task", async () => {
    runTerminalWorkflowCommandMock.mockImplementationOnce(async (options: TerminalCommandOptions) => {
      options.suspendTracking();
      options.getTimerSnapshot();
      return { task_released: false };
    });
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.respondToAssignmentConcern(
        "confirm_concern",
        "Prior patient care.",
      );
    });

    expect(suspendTrackingForTerminalSubmitMock).toHaveBeenCalledTimes(1);
    expect(resumeTrackingAfterTerminalSubmitFailureMock).toHaveBeenCalledTimes(1);
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).toHaveBeenCalledWith();
  });

  it("reaffirms assignment eligibility through a terminal command without tracking suspension", async () => {
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      await result.current.respondToAssignmentConcern("reaffirm_eligible");
    });

    expect(guardWorkflowProgressionMock).toHaveBeenCalledWith({
      commandMode: "workflow_action",
    });
    expect(suspendTrackingForTerminalSubmitMock).not.toHaveBeenCalled();
    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledWith(
      expect.objectContaining({
        commandType: "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision: "reaffirm_eligible",
        mode: "workflow_action",
        reason: undefined,
      }),
    );
    expect(stopTrackingMock).not.toHaveBeenCalled();
    expect(invalidateTaskGraphMock).toHaveBeenCalledWith();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Prior-care concern cleared. You can continue this assignment.",
    );
  });

  it("ignores repeated reviewer decision submits while one is in flight", async () => {
    runTerminalWorkflowCommandMock.mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve({ task_released: false }), 20)),
    );
    const { result } = renderReviewerDecisionFlow();

    await act(async () => {
      void result.current.submitReviewerEligibilityDecision("attested_eligible");
      void result.current.submitReviewerEligibilityDecision("attested_eligible");
      await new Promise((resolve) => setTimeout(resolve, 30));
    });

    expect(runTerminalWorkflowCommandMock).toHaveBeenCalledTimes(1);
  });

  it("blocks reviewer actions when edit lease identity is unavailable", async () => {
    const { result } = renderReviewerDecisionFlow({ leaseIdentity: null });

    await act(async () => {
      await result.current.submitReviewerEligibilityDecision("attested_eligible");
    });

    expect(runTerminalWorkflowCommandMock).not.toHaveBeenCalled();
    expect(setReviewerEligibilityPendingMock).not.toHaveBeenCalledWith(true);
    expect(setReviewerEligibilityErrorMock).toHaveBeenCalledWith(
      "Task edit lease is not available.",
    );
  });
});
