import type { TaskContextResponse } from "../../../../api/workflows";
import type { ReactNode } from "react";
import { Modal } from "../../../../components/common/Modal";
import {
  formatDateTimeLabel,
  humanizeCaseStatus,
} from "../../../../pageUtils";
import {
  CaseInfoSummaryCard,
  type CaseInfoSummary,
} from "../CaseInfoSummaryCard";
import {
  firstWorkflowActionBlocker,
  shouldShowExplicitWorkflowActionBlockerDialog,
  type WorkflowActionAvailability,
  type WorkflowActionBlockerAction,
} from "../shared/workflowActionAvailability";

export type ReviewerDeclineDecision =
  | "declined_prior_care"
  | "declined_insufficient_expertise";

type TaskDetailModalsProps = {
  caseInfo: CaseInfoSummary;
  chatRawModalOpen: boolean;
  eligibilityReviewModalOpen: boolean;
  assignmentConcernBlocksEditing: boolean;
  onChatRawClose: () => void;
  onEligibilityReviewClose: () => void;
  onAssignmentConcernReleaseReasonChange: (value: string) => void;
  onRespondAssignmentConcern: (
    decision: "confirm_concern" | "reaffirm_eligible",
    reason?: string,
  ) => void;
  onReturnHome: () => void;
  onShowSkip: () => void;
  onSkipCancel: () => void;
  onSkipConfirm: () => void;
  onSkipDecisionChange: (value: ReviewerDeclineDecision) => void;
  onSkipReasonChange: (value: string) => void;
  onSubmitEligibilityReview: () => void;
  promptText?: string;
  reviewerActionAvailability?: WorkflowActionAvailability;
  reviewerActionBlockerMessage: string | null;
  reviewerAttestationRequired: boolean;
  reviewerEligibilityError: string | null;
  reviewerEligibilityPending: boolean;
  reviewerProgressContent?: ReactNode;
  searchReturnToDashboard: () => Promise<void>;
  showEligibilityReviewModal: boolean;
  assignmentConcernReleaseReason: string;
  skipDecision: ReviewerDeclineDecision;
  skipDialogOpen: boolean;
  skipReason: string;
  taskContext: TaskContextResponse;
};

type ReviewerEligibilityModalProps = {
  actionDisabled?: boolean;
  blockerNotice?: ReactNode;
  caseInfo: CaseInfoSummary;
  error?: string | null;
  onReturnHome: () => void;
  onShowSkip: () => void;
  onSubmitEligibilityReview: () => void;
  pending?: boolean;
  progressContent?: ReactNode;
  reviewerAttestationRequired: boolean;
  tutorialNote?: ReactNode;
};

type ReviewerSkipCaseModalProps = {
  actionDisabled?: boolean;
  blockerNotice?: ReactNode;
  caseInfo: CaseInfoSummary;
  error?: string | null;
  onCancel: () => void;
  onConfirm: () => void;
  onDecisionChange: (value: ReviewerDeclineDecision) => void;
  onReasonChange: (value: string) => void;
  pending?: boolean;
  progressContent?: ReactNode;
  reason: string;
  skipDecision: ReviewerDeclineDecision;
  tutorialNote?: ReactNode;
};

const REVIEWER_ACTIONS_AVAILABLE: WorkflowActionAvailability = {
  available: true,
  blockers: [],
  primaryBlocker: null,
};

function reviewerBlockerActionButtonClass(action: WorkflowActionBlockerAction) {
  if (action.variant === "danger") {
    return "danger-button";
  }
  if (action.variant === "primary") {
    return "primary-button";
  }
  return "ghost-button";
}

export function ReviewerEligibilityModal(props: ReviewerEligibilityModalProps) {
  const pending = Boolean(props.pending);
  const actionDisabled = Boolean(props.actionDisabled);

  return (
    <Modal
      title="Eligibility Review Required"
      onClose={props.onReturnHome}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <p>
          Continue only if you have never taken care of this patient before and
          you believe you have adequate clinical expertise for this case.
          Otherwise Skip Case or return to Task Dashboard.
        </p>
        <CaseInfoSummaryCard variant="dense" caseInfo={props.caseInfo} />
        {props.error ? <div className="field-error">{props.error}</div> : null}
        {props.blockerNotice}
        {props.progressContent ? <div>{props.progressContent}</div> : null}
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            data-testid="review-attestation-dashboard"
            disabled={pending}
            onClick={props.onReturnHome}
          >
            Task Dashboard
          </button>
          <button
            type="button"
            className="danger-button"
            data-testid="review-attestation-skip"
            disabled={pending || actionDisabled}
            onClick={props.onShowSkip}
          >
            Skip Case
          </button>
          <button
            type="button"
            className="success-button"
            data-testid="review-attestation-continue"
            disabled={pending || actionDisabled}
            onClick={props.onSubmitEligibilityReview}
          >
            {props.reviewerAttestationRequired
              ? pending
                ? "Continuing..."
                : "Continue"
              : "Return to Task"}
          </button>
        </div>
        {props.tutorialNote}
      </div>
    </Modal>
  );
}

export function ReviewerSkipCaseModal(props: ReviewerSkipCaseModalProps) {
  const pending = Boolean(props.pending);
  const actionDisabled = Boolean(props.actionDisabled);

  return (
    <Modal
      title="Skip Case"
      onClose={props.onCancel}
      panelClassName="modal-panel-medium skip-case-modal"
    >
      <div className="field-stack">
        <CaseInfoSummaryCard variant="dense" caseInfo={props.caseInfo} />
        <p className="skip-case-prompt">Explain why you need to skip this case.</p>
        <fieldset className="field-stack skip-reason-fieldset">
          <legend>Skip reason</legend>
          <label className="skip-reason-option">
            <input
              type="radio"
              name="skip-reason"
              value="declined_prior_care"
              checked={props.skipDecision === "declined_prior_care"}
              onChange={() => props.onDecisionChange("declined_prior_care")}
            />
            <span>
              Cannot provide unbiased assessment because I have previously taken
              care of this patient.
            </span>
          </label>
          <label className="skip-reason-option">
            <input
              type="radio"
              name="skip-reason"
              value="declined_insufficient_expertise"
              checked={props.skipDecision === "declined_insufficient_expertise"}
              onChange={() =>
                props.onDecisionChange("declined_insufficient_expertise")
              }
            />
            <span>
              Cannot accurately assess because case is out of my scope of
              practice.
            </span>
          </label>
        </fieldset>
        <label className="field-stack">
          <span>Justification</span>
          <textarea
            data-testid="skip-case-reason"
            rows={3}
            value={props.reason}
            onChange={(event) => props.onReasonChange(event.target.value)}
            placeholder="Provide a more detailed explanation for your reason (required)"
          />
        </label>
        {props.error ? <div className="field-error">{props.error}</div> : null}
        {props.blockerNotice}
        {props.progressContent ? <div>{props.progressContent}</div> : null}
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            disabled={pending}
            onClick={props.onCancel}
          >
            Cancel
          </button>
          <button
            type="button"
            className="danger-button"
            data-testid="confirm-skip-case"
            disabled={pending || actionDisabled || !props.reason.trim()}
            onClick={props.onConfirm}
          >
            {pending ? "Skipping..." : "Skip Case and Request Reassignment"}
          </button>
        </div>
        {props.tutorialNote}
      </div>
    </Modal>
  );
}

export function TaskDetailModals(props: TaskDetailModalsProps) {
  const assignmentConcern = props.taskContext.assignment_concern;
  const assignmentConcernAllowsReviewerResponse =
    assignmentConcern?.status === "pending_reviewer_response";
  const reviewerActionAvailability =
    props.reviewerActionAvailability ?? REVIEWER_ACTIONS_AVAILABLE;
  const reviewerActionDisabled = !reviewerActionAvailability.available;
  const reviewerActionBlocker = firstWorkflowActionBlocker(reviewerActionAvailability);
  const visibleReviewerActionBlocker = shouldShowExplicitWorkflowActionBlockerDialog(
    reviewerActionBlocker,
  )
    ? reviewerActionBlocker
    : null;
  const reviewerActionBlockerMessage =
    visibleReviewerActionBlocker?.message ?? props.reviewerActionBlockerMessage;
  const renderReviewerActionBlockerNotice = () => {
    if (!reviewerActionBlockerMessage) {
      return null;
    }
    return (
      <>
        <div className="field-error">{reviewerActionBlockerMessage}</div>
        {visibleReviewerActionBlocker?.actions?.length ? (
          <div className="modal-actions">
            {visibleReviewerActionBlocker.actions.map((action) => (
              <button
                key={action.label}
                type="button"
                className={reviewerBlockerActionButtonClass(action)}
                disabled={props.reviewerEligibilityPending}
                onClick={() => {
                  if (action.confirmMessage && !window.confirm(action.confirmMessage)) {
                    return;
                  }
                  void action.onClick();
                }}
              >
                {action.label}
              </button>
            ))}
          </div>
        ) : null}
      </>
    );
  };

  return (
    <>
      {props.assignmentConcernBlocksEditing ? (
        <Modal
          title="Assignment Concern Review"
          onClose={() => undefined}
          panelClassName="modal-panel-medium"
        >
          <div className="field-stack">
            <p>Double check if you have participated in this patient&apos;s care.</p>
            <p>
              Another anesthetist has indicated that you have participated in this patient&apos;s
              care in the past. To avoid bias in this study, we need to ensure you did not care for
              this patient in the past when doing the study procedures.
            </p>
            {assignmentConcernAllowsReviewerResponse ? (
              <p>
                Click &quot;Release and Block Evaluator&quot; if you did take care of this patient in
                the past and the task should be released. Click &quot;I Did Not Participate&quot; if
                you have never taken care of this patient in the past and you will proceed to the
                study task.
              </p>
            ) : (
              <p>
                This concern has been escalated to study admin. Return to the Task Dashboard while
                admin reviews it.
              </p>
            )}
            <CaseInfoSummaryCard variant="dense" caseInfo={props.caseInfo} />
            <div className="page-card field-stack">
              <div>
                <strong>Concern status:</strong>{" "}
                {humanizeCaseStatus(assignmentConcern?.status ?? "pending_reviewer_response")}
              </div>
              <div>
                <strong>Response due:</strong>{" "}
                {formatDateTimeLabel(assignmentConcern?.response_due_at ?? null)}
              </div>
              <div>
                <strong>Anesthetist entry:</strong> Listed on this case
              </div>
            </div>
            {props.reviewerEligibilityError ? (
              <div className="field-error">{props.reviewerEligibilityError}</div>
            ) : null}
            {renderReviewerActionBlockerNotice()}
            {props.reviewerProgressContent ? (
              <div>{props.reviewerProgressContent}</div>
            ) : null}
            {assignmentConcernAllowsReviewerResponse ? (
              <label className="field-stack">
                <span>Reason</span>
                <textarea
                  data-testid="assignment-concern-release-reason"
                  rows={3}
                  value={props.assignmentConcernReleaseReason}
                  onChange={(event) =>
                    props.onAssignmentConcernReleaseReasonChange(event.target.value)
                  }
                  placeholder="Briefly explain the prior-care concern"
                />
              </label>
            ) : null}
            <div className="modal-actions">
              {assignmentConcernAllowsReviewerResponse ? (
                <>
                  <button
                    type="button"
                    className="danger-button"
                    disabled={
                      props.reviewerEligibilityPending ||
                      reviewerActionDisabled ||
                      !props.assignmentConcernReleaseReason.trim()
                    }
                    onClick={() => {
                      props.onRespondAssignmentConcern(
                        "confirm_concern",
                        props.assignmentConcernReleaseReason,
                      );
                    }}
                  >
                    {props.reviewerEligibilityPending
                      ? "Releasing and blocking..."
                      : "Release and Block Evaluator"}
                  </button>
                  <button
                    type="button"
                    className="success-button"
                    disabled={
                      props.reviewerEligibilityPending ||
                      reviewerActionDisabled
                    }
                    onClick={() => props.onRespondAssignmentConcern("reaffirm_eligible")}
                  >
                    {props.reviewerEligibilityPending ? "Confirming..." : "I Did Not Participate"}
                  </button>
                </>
              ) : (
                <button type="button" className="primary-button" onClick={props.onReturnHome}>
                  Return to Dashboard
                </button>
              )}
            </div>
          </div>
        </Modal>
      ) : null}
      {props.showEligibilityReviewModal ? (
        <ReviewerEligibilityModal
          actionDisabled={reviewerActionDisabled}
          blockerNotice={renderReviewerActionBlockerNotice()}
          caseInfo={props.caseInfo}
          error={props.reviewerEligibilityError}
          onReturnHome={props.onReturnHome}
          onShowSkip={props.onShowSkip}
          onSubmitEligibilityReview={props.onSubmitEligibilityReview}
          pending={props.reviewerEligibilityPending}
          progressContent={props.reviewerProgressContent}
          reviewerAttestationRequired={props.reviewerAttestationRequired}
        />
      ) : null}
      {props.skipDialogOpen ? (
        <ReviewerSkipCaseModal
          actionDisabled={reviewerActionDisabled}
          blockerNotice={renderReviewerActionBlockerNotice()}
          caseInfo={props.caseInfo}
          error={props.reviewerEligibilityError}
          onCancel={props.onSkipCancel}
          onConfirm={props.onSkipConfirm}
          onDecisionChange={props.onSkipDecisionChange}
          onReasonChange={props.onSkipReasonChange}
          pending={props.reviewerEligibilityPending}
          progressContent={props.reviewerProgressContent}
          reason={props.skipReason}
          skipDecision={props.skipDecision}
        />
      ) : null}
      {props.chatRawModalOpen ? (
        <Modal title="ChatEHR Raw Data" onClose={props.onChatRawClose} wide>
          <textarea
            className="modal-textarea"
            rows={20}
            readOnly
            value={
              props.taskContext.case_artifact.chat_ehr_chart_review_raw_text ||
              "No raw ChatEHR text recorded."
            }
          />
        </Modal>
      ) : null}
    </>
  );
}
