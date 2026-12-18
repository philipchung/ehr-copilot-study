import { useRef } from "react";

import type {
  TaskEditLeaseIdentityPayload,
  WorkflowCommandType,
} from "../../../../api/requestTypes";
import { useToast } from "../../../../components/common/ToastProvider";
import {
  runTerminalWorkflowCommand,
  type WorkflowDraftController,
  type WorkflowTimerSnapshotPayload,
} from "../shared/workflowCoordinatorShared";
import type { TerminalWorkflowCommandMode } from "../shared/terminalWorkflowPreflightPolicy";
import type {
  WorkflowActionProgressBeginInput,
  WorkflowActionProgressCompleteInput,
  WorkflowActionProgressFailInput,
  WorkflowActionProgressUpdateInput,
} from "../shared/workflowActionProgress";
import { useTaskDetailRefresh } from "./useTaskDetailRefresh";

export type ReviewerEligibilityDecision =
  | "attested_eligible"
  | "declined_prior_care"
  | "declined_insufficient_expertise";
export type AssignmentConcernDecision = "confirm_concern" | "reaffirm_eligible";
export type ReviewerTaskRole = "B" | "C" | "D";
export type ReviewerTerminalCommandFailureReason =
  | "assignment_concern_response"
  | "reviewer_eligibility_decision";
export type ReviewerTerminalCommandFailureRetryContext =
  | {
      intent: "assignment_concern_response";
      decision: AssignmentConcernDecision;
      reason?: string;
      retry: () => Promise<void>;
      terminalCommandId?: string;
      terminalCommandType: WorkflowCommandType;
    }
  | {
      intent: "reviewer_eligibility_decision";
      decision: ReviewerEligibilityDecision;
      reason?: string;
      retry: () => Promise<void>;
      terminalCommandId?: string;
      terminalCommandType: WorkflowCommandType;
    };
type ReviewerDecisionRetryOptions = {
  allowTerminalCommandRecovery?: boolean;
  terminalCommandId?: string;
  terminalCommandType?: WorkflowCommandType;
};
type ReviewerDecisionRetryHandlers = {
  respondToAssignmentConcern: (
    decision: AssignmentConcernDecision,
    reason?: string,
    options?: ReviewerDecisionRetryOptions,
  ) => Promise<void>;
  submitReviewerEligibilityDecision: (
    decision: ReviewerEligibilityDecision,
    reason?: string,
    options?: ReviewerDecisionRetryOptions,
  ) => Promise<void>;
};

function reviewerEligibilityCommandType(taskRole: ReviewerTaskRole) {
  return `ANES_${taskRole}_REVIEWER_ELIGIBILITY_DECISION` as const;
}

function assignmentConcernCommandType(taskRole: ReviewerTaskRole) {
  return `ANES_${taskRole}_ASSIGNMENT_CONCERN_RESPONSE` as const;
}

export function useReviewerDecisionFlow(args: {
  caseId?: string | null;
  clearUiState: () => void;
  draftSync: Pick<WorkflowDraftController, "clearLocalDraft" | "draftState">;
  expectedFinalVersion: number;
  getTimerSnapshot: () => WorkflowTimerSnapshotPayload;
  guardWorkflowProgression: (options?: {
    allowTerminalCommandRecovery?: boolean;
    commandMode?: TerminalWorkflowCommandMode;
    terminalCommandId?: string;
    terminalCommandType?: WorkflowCommandType;
  }) => boolean;
  leaseIdentity: TaskEditLeaseIdentityPayload | null;
  navigateHome: () => Promise<void>;
  onTerminalCommandFailure: (
    error: unknown,
    fallbackMessage: string,
    reason: ReviewerTerminalCommandFailureReason,
    retryContext?: ReviewerTerminalCommandFailureRetryContext,
  ) => void;
  resumeTrackingAfterTerminalSubmitFailure: () => void;
  setReviewerEligibilityError: (value: string | null) => void;
  setReviewerEligibilityPending: (value: boolean) => void;
  stopTracking: () => void;
  suspendTrackingForTerminalSubmit: (options?: { finalizesWorkflow?: boolean }) => void;
  taskId: string;
  taskRole: ReviewerTaskRole;
  workflowActionProgress?: {
    begin: (input: WorkflowActionProgressBeginInput) => void;
    complete: (input?: WorkflowActionProgressCompleteInput) => void;
    fail: (input: WorkflowActionProgressFailInput) => void;
    update: (input: WorkflowActionProgressUpdateInput) => void;
  };
}) {
  const refresh = useTaskDetailRefresh(args.taskId, args.caseId);
  const toast = useToast();
  const actionInFlightRef = useRef(false);
  const retryHandlersRef = useRef<Partial<ReviewerDecisionRetryHandlers>>({});

  const beginAction = () => {
    if (actionInFlightRef.current) {
      return false;
    }
    actionInFlightRef.current = true;
    return true;
  };

  const endAction = () => {
    actionInFlightRef.current = false;
  };

  const requireLeaseIdentity = () => {
    if (args.leaseIdentity) {
      return args.leaseIdentity;
    }
    args.setReviewerEligibilityError("Task edit lease is not available.");
    return null;
  };

  const guardReleaseProducingAction = (
    commandType: WorkflowCommandType,
    commandMode: TerminalWorkflowCommandMode,
    options?: ReviewerDecisionRetryOptions,
  ) => {
    const guardOptions = options?.allowTerminalCommandRecovery
      ? {
          ...options,
          commandMode,
          terminalCommandType: options.terminalCommandType ?? commandType,
        }
      : { ...options, commandMode };
    if (!args.guardWorkflowProgression(guardOptions)) {
      return false;
    }
    return true;
  };

  const beginReviewerProgress = (options: {
    title: string;
    message: string;
    serverStepLabel: string;
    releaseProducing: boolean;
  }) => {
    args.workflowActionProgress?.begin({
      title: options.title,
      message: options.message,
      steps: [
        {
          id: "edit-ownership",
          label: "Edit ownership verified",
          status: "completed",
        },
        {
          id: "server-submit",
          label: options.serverStepLabel,
          status: "running",
        },
        {
          id: "refresh",
          label: options.releaseProducing ? "Task released and dashboard refreshed" : "Task refreshed",
          status: "pending",
        },
      ],
      event: {
        label: "Reviewer action started",
        message: options.message,
        status: "running",
        stepId: "server-submit",
      },
    });
  };

  const markReviewerServerConfirmed = (message: string) => {
    args.workflowActionProgress?.update({
      message,
      stepId: "server-submit",
      stepStatus: "completed",
      event: {
        label: "Server response confirmed",
        message,
        status: "completed",
        stepId: "server-submit",
      },
    });
    args.workflowActionProgress?.update({
      message: "Refreshing workflow status.",
      stepId: "refresh",
      stepStatus: "running",
      event: {
        label: "Workflow refresh started",
        status: "running",
        stepId: "refresh",
      },
    });
  };

  const completeReviewerProgress = (message: string) => {
    args.workflowActionProgress?.complete({
      message,
      stepId: "refresh",
      event: {
        label: "Reviewer action completed",
        message,
        status: "completed",
        stepId: "refresh",
      },
    });
  };

  const failReviewerProgress = (_error: unknown, fallback: string) => {
    args.workflowActionProgress?.fail({
      message: fallback,
      stepId: "server-submit",
    });
  };

  const completeAndReturnHome = async (message: string) => {
    toast.success(message);
    await refresh.invalidateTaskGraph({ clearTaskContext: true }).catch((error) => {
      console.error("Workflow cleanup failed during task reassignment graph invalidation.", error);
    });
    args.clearUiState();
    await args.navigateHome();
  };

  const runReviewerCommand = async <TResult,>(options: {
    commandId?: string;
    commandType: ReturnType<typeof reviewerEligibilityCommandType>
      | ReturnType<typeof assignmentConcernCommandType>;
    decision: ReviewerEligibilityDecision | AssignmentConcernDecision;
    reason?: string;
    leaseIdentity: TaskEditLeaseIdentityPayload;
    releaseProducing: boolean;
  }) => {
    return runTerminalWorkflowCommand<TResult>({
      commandId: options.commandId,
      commandType: options.commandType,
      decision: options.decision,
      draftSync: args.draftSync,
      expectedFinalVersion: args.expectedFinalVersion,
      expectedTaskWorkArtifactId: options.leaseIdentity.task_work_artifact_id ?? null,
      finalizesWorkflow: options.releaseProducing
        ? (result) => Boolean((result as { task_released?: boolean }).task_released)
        : undefined,
      getTimerSnapshot: args.getTimerSnapshot,
      leaseIdentity: options.leaseIdentity,
      mode: options.releaseProducing ? "release" : "workflow_action",
      planText: "",
      reason: options.reason,
      resumeTrackingAfterFailure: () => args.resumeTrackingAfterTerminalSubmitFailure(),
      stopTracking: options.releaseProducing ? () => args.stopTracking() : undefined,
      suspendTracking: options.releaseProducing
        ? () => args.suspendTrackingForTerminalSubmit({ finalizesWorkflow: true })
        : () => undefined,
      taskId: args.taskId,
    });
  };

  const respondToAssignmentConcern = async (
    decision: AssignmentConcernDecision,
    reason?: string,
    options?: ReviewerDecisionRetryOptions,
  ) => {
    if (!beginAction()) {
      return;
    }
    const leaseIdentity = requireLeaseIdentity();
    if (!leaseIdentity) {
      endAction();
      return;
    }
    args.setReviewerEligibilityPending(true);
    args.setReviewerEligibilityError(null);
    let terminalTrackingSuspended = false;
    const commandType = assignmentConcernCommandType(args.taskRole);
    const commandMode = decision === "confirm_concern" ? "release" : "workflow_action";
    try {
      const prepared = guardReleaseProducingAction(commandType, commandMode, options);
      if (!prepared) {
        return;
      }
      if (decision === "confirm_concern") {
        terminalTrackingSuspended = true;
      }
      beginReviewerProgress({
        title: "Reviewer action checks",
        message:
          decision === "confirm_concern"
            ? "Submitting the prior-care concern response and releasing this task."
            : "Submitting the prior-care concern response.",
        serverStepLabel:
          decision === "confirm_concern"
            ? "Concern response and release submitted"
            : "Concern response submitted",
        releaseProducing: decision === "confirm_concern",
      });
      const response = await runReviewerCommand<{ task_released?: boolean }>({
        commandType,
        commandId: options?.terminalCommandId,
        decision,
        leaseIdentity,
        reason: decision === "confirm_concern" ? reason : undefined,
        releaseProducing: decision === "confirm_concern",
      });
      if (response.task_released) {
        markReviewerServerConfirmed("Task release confirmed. Returning to the dashboard.");
        terminalTrackingSuspended = false;
        await completeAndReturnHome(
          "Task released and evaluator blocked after prior-care concern confirmation.",
        );
        completeReviewerProgress("Returned to dashboard.");
        return;
      }
      if (terminalTrackingSuspended) {
        terminalTrackingSuspended = false;
        args.resumeTrackingAfterTerminalSubmitFailure();
      }
      markReviewerServerConfirmed("Concern response confirmed. Refreshing this task.");
      await refresh.invalidateTaskGraph();
      completeReviewerProgress("Task refreshed.");
      toast.success(
        decision === "reaffirm_eligible"
          ? "Prior-care concern cleared. You can continue this assignment."
          : "Assignment concern resolved.",
      );
    } catch (error) {
      const fallbackMessage = "Unable to resolve the assignment concern.";
      failReviewerProgress(error, fallbackMessage);
      args.onTerminalCommandFailure(
        error,
        fallbackMessage,
        "assignment_concern_response",
        {
          intent: "assignment_concern_response",
          decision,
          reason,
          retry: () =>
            retryHandlersRef.current.respondToAssignmentConcern?.(decision, reason, {
              allowTerminalCommandRecovery: true,
              terminalCommandId: options?.terminalCommandId,
              terminalCommandType: commandType,
            }) ?? Promise.resolve(),
          terminalCommandId: options?.terminalCommandId,
          terminalCommandType: commandType,
        },
      );
    } finally {
      args.setReviewerEligibilityPending(false);
      endAction();
    }
  };

  const submitReviewerEligibilityDecision = async (
    decision: ReviewerEligibilityDecision,
    reason?: string,
    options?: ReviewerDecisionRetryOptions,
  ) => {
    if (!beginAction()) {
      return;
    }
    const leaseIdentity = requireLeaseIdentity();
    if (!leaseIdentity) {
      endAction();
      return;
    }
    args.setReviewerEligibilityPending(true);
    args.setReviewerEligibilityError(null);
    let terminalTrackingSuspended = false;
    const commandType = reviewerEligibilityCommandType(args.taskRole);
    const commandMode = decision !== "attested_eligible" ? "release" : "workflow_action";
    try {
      const prepared = guardReleaseProducingAction(commandType, commandMode, options);
      if (!prepared) {
        return;
      }
      if (decision !== "attested_eligible") {
        terminalTrackingSuspended = true;
      }
      beginReviewerProgress({
        title: "Reviewer action checks",
        message:
          decision === "attested_eligible"
            ? "Submitting eligibility confirmation."
            : "Submitting skip decision and releasing this task for reassignment.",
        serverStepLabel:
          decision === "attested_eligible"
            ? "Eligibility decision submitted"
            : "Skip decision submitted",
        releaseProducing: decision !== "attested_eligible",
      });
      await runReviewerCommand({
        commandType,
        commandId: options?.terminalCommandId,
        decision,
        leaseIdentity,
        reason: decision === "attested_eligible" ? undefined : reason,
        releaseProducing: decision !== "attested_eligible",
      });
      if (decision !== "attested_eligible") {
        markReviewerServerConfirmed("Task release confirmed. Returning to the dashboard.");
        terminalTrackingSuspended = false;
        await completeAndReturnHome("Case skipped and sent for reassignment.");
        completeReviewerProgress("Returned to dashboard.");
        return;
      }
      markReviewerServerConfirmed("Eligibility confirmation accepted. Refreshing this task.");
      await refresh.invalidateTaskGraph();
      completeReviewerProgress("Task refreshed.");
      toast.success("Eligibility confirmed. You can continue this task.");
    } catch (error) {
      const fallbackMessage = "Unable to update reviewer eligibility.";
      failReviewerProgress(error, fallbackMessage);
      args.onTerminalCommandFailure(
        error,
        fallbackMessage,
        "reviewer_eligibility_decision",
        {
          intent: "reviewer_eligibility_decision",
          decision,
          reason,
          retry: () =>
            retryHandlersRef.current.submitReviewerEligibilityDecision?.(decision, reason, {
              allowTerminalCommandRecovery: true,
              terminalCommandId: options?.terminalCommandId,
              terminalCommandType: commandType,
            }) ?? Promise.resolve(),
          terminalCommandId: options?.terminalCommandId,
          terminalCommandType: commandType,
        },
      );
    } finally {
      args.setReviewerEligibilityPending(false);
      endAction();
    }
  };

  retryHandlersRef.current.respondToAssignmentConcern = respondToAssignmentConcern;
  retryHandlersRef.current.submitReviewerEligibilityDecision =
    submitReviewerEligibilityDecision;

  return {
    respondToAssignmentConcern,
    submitReviewerEligibilityDecision,
  };
}
