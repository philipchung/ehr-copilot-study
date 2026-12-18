import { fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { TaskDetailModals } from "./TaskDetailModals";
import type {
  WorkflowActionAvailability,
  WorkflowActionBlocker,
} from "../shared/workflowActionAvailability";

vi.mock("../../../../components/common/Modal", () => ({
  Modal: (props: { title: string; children?: ReactNode; onClose?: () => void }) => (
    <div aria-label={props.title} role="dialog">
      <h2>{props.title}</h2>
      <button
        type="button"
        data-testid={`modal-backdrop-${props.title}`}
        onClick={props.onClose}
      >
        Backdrop
      </button>
      {props.children}
    </div>
  ),
}));

vi.mock("../CaseInfoSummaryCard", () => ({
  CaseInfoSummaryCard: () => <div>Case Info</div>,
}));

function reviewerActionAvailability(
  blockers: WorkflowActionBlocker[] = [],
): WorkflowActionAvailability {
  return {
    available: blockers.length === 0,
    blockers,
    primaryBlocker: blockers[0] ?? null,
  };
}

function buildProps(): ComponentProps<typeof TaskDetailModals> {
  const caseInfo = {
    anes_a_user_id: "11111111-1111-1111-1111-111111111111",
    case_display_name: "Case 1",
    case_id: "CASE-1",
    case_uuid: "00000000-0000-0000-0000-000000000001",
    patient_first_name: "Jane",
    patient_last_name: "Doe",
    patient_mrn: "MRN-1",
    procedure_date: "2030-03-15",
    procedure_name: "Appendectomy",
    rater_service: "OR",
    status: "subset_selected",
    subset_selected: true,
    surgical_specialty: "General Surgery",
  };

  return {
    assignmentConcernBlocksEditing: true,
    assignmentConcernReleaseReason: "",
    caseInfo,
    chatRawModalOpen: false,
    eligibilityReviewModalOpen: false,
    onAssignmentConcernReleaseReasonChange: vi.fn(),
    onChatRawClose: vi.fn(),
    onEligibilityReviewClose: vi.fn(),
    onRespondAssignmentConcern: vi.fn(),
    onReturnHome: vi.fn(),
    onShowSkip: vi.fn(),
    onSkipCancel: vi.fn(),
    onSkipConfirm: vi.fn(),
    onSkipDecisionChange: vi.fn(),
    onSkipReasonChange: vi.fn(),
    onSubmitEligibilityReview: vi.fn(),
    reviewerActionAvailability: reviewerActionAvailability(),
    reviewerActionBlockerMessage: null,
    reviewerAttestationRequired: false,
    reviewerEligibilityError: null,
    reviewerEligibilityPending: false,
    searchReturnToDashboard: vi.fn(async () => undefined),
    showEligibilityReviewModal: false,
    skipDecision: "declined_prior_care",
    skipDialogOpen: false,
    skipReason: "",
    taskContext: {
      assignment_concern: {
        case_id: "CASE-1",
        case_uuid: "00000000-0000-0000-0000-000000000001",
        id: "00000000-0000-0000-0000-000000000010",
        opened_at: "2030-03-14T08:00:00Z",
        opened_by_display_name: "Dr. Anes A Creator",
        opened_by_user_id: "11111111-1111-1111-1111-111111111111",
        participant_display_name: "Dr. Anes A Creator",
        participant_user_id: "11111111-1111-1111-1111-111111111111",
        response_due_at: "2030-03-16T08:00:00Z",
        reviewer_display_name: "Dr. Reviewer B",
        reviewer_user_id: "22222222-2222-2222-2222-222222222222",
        status: "pending_reviewer_response",
        task_id: "TASK-B-1",
        task_uuid: "00000000-0000-0000-0000-000000000002",
      },
    },
  } as unknown as ComponentProps<typeof TaskDetailModals>;
}

describe("TaskDetailModals", () => {
  it("uses concise eligibility review instructions without the extra notice", () => {
    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    expect(screen.getByRole("dialog", { name: "Eligibility Review Required" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Continue only if you have never taken care of this patient before and you believe you have adequate clinical expertise for this case. Otherwise Skip Case or return to Task Dashboard.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("review-attestation-dashboard")).toHaveTextContent(
      "Task Dashboard",
    );
    expect(
      screen.queryByText(/If you should not complete this assignment/),
    ).not.toBeInTheDocument();
  });

  it("lets reviewers return to the task dashboard from eligibility review without recording a decision", () => {
    const onReturnHome = vi.fn();
    const onShowSkip = vi.fn();
    const onSubmitEligibilityReview = vi.fn();

    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        onReturnHome={onReturnHome}
        onShowSkip={onShowSkip}
        onSubmitEligibilityReview={onSubmitEligibilityReview}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    fireEvent.click(screen.getByTestId("review-attestation-dashboard"));

    expect(onReturnHome).toHaveBeenCalledTimes(1);
    expect(onShowSkip).not.toHaveBeenCalled();
    expect(onSubmitEligibilityReview).not.toHaveBeenCalled();
  });

  it("returns to the task dashboard when the eligibility modal backdrop is clicked", () => {
    const onReturnHome = vi.fn();

    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        onReturnHome={onReturnHome}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    fireEvent.click(screen.getByTestId("modal-backdrop-Eligibility Review Required"));

    expect(onReturnHome).toHaveBeenCalledTimes(1);
  });

  it("does not show rater identities in assignment concern review", () => {
    render(<TaskDetailModals {...buildProps()} />);

    expect(screen.getByRole("dialog", { name: "Assignment Concern Review" })).toBeInTheDocument();
    expect(
      screen.getByText("Double check if you have participated in this patient's care."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Anesthetist entry:/)).toBeInTheDocument();
    expect(screen.getByText("Listed on this case")).toBeInTheDocument();
    expect(screen.queryByText("Assignment concern response")).not.toBeInTheDocument();
    expect(screen.queryByText("Dr. Anes A Creator")).not.toBeInTheDocument();
    expect(screen.queryByText("11111111-1111-1111-1111-111111111111")).not.toBeInTheDocument();
  });

  it("routes escalated assignment concerns back to dashboard without reviewer actions", () => {
    const onReturnHome = vi.fn();
    const props = buildProps();
    props.taskContext.assignment_concern!.status = "escalated_to_admin";

    render(<TaskDetailModals {...props} onReturnHome={onReturnHome} />);

    expect(screen.getByText(/escalated to study admin/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Release and Block Evaluator" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "I Did Not Participate" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Return to Dashboard" }));

    expect(onReturnHome).toHaveBeenCalledTimes(1);
  });

  it("disables reviewer decision buttons from the shared availability blocker", () => {
    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        reviewerActionAvailability={reviewerActionAvailability([
          {
            code: "edit_session_locked",
            title: "Editing is open somewhere else",
            message: "This task is locked by another browser tab or session.",
          },
        ])}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    expect(screen.getByTestId("review-attestation-skip")).toBeDisabled();
    expect(screen.getByTestId("review-attestation-continue")).toBeDisabled();
    expect(
      screen.getByText("This task is locked by another browser tab or session."),
    ).toBeInTheDocument();
  });

  it("keeps local in-flight reviewer action blockers transient", () => {
    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        reviewerActionAvailability={reviewerActionAvailability([
          {
            code: "terminal_action_in_flight",
            title: "Workflow action already in progress",
            message: "Wait for the current workflow action to finish before trying again.",
          },
        ])}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    expect(screen.getByTestId("review-attestation-skip")).toBeDisabled();
    expect(screen.getByTestId("review-attestation-continue")).toBeDisabled();
    expect(
      screen.queryByText("Wait for the current workflow action to finish before trying again."),
    ).not.toBeInTheDocument();
  });

  it("renders terminal recovery blocker actions in reviewer modals", () => {
    const refreshStatus = vi.fn();

    render(
      <TaskDetailModals
        {...buildProps()}
        assignmentConcernBlocksEditing={false}
        reviewerActionAvailability={reviewerActionAvailability([
          {
            code: "terminal_command_recovery_pending",
            title: "Workflow command recovery pending",
            message: "Refresh workflow status before submitting more changes.",
            actions: [
              {
                label: "Refresh status",
                onClick: refreshStatus,
                variant: "primary",
              },
            ],
          },
        ])}
        reviewerAttestationRequired
        showEligibilityReviewModal
      />,
    );

    expect(
      screen.getByText("Refresh workflow status before submitting more changes."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh status" }));

    expect(refreshStatus).toHaveBeenCalledTimes(1);
  });
});
