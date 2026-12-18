import { Modal } from "../../../components/common/Modal";
import type { ConcernResolutionTarget } from "./taskWorkspaceTypes";

export function TaskWorkspaceConcernResolutionModal(props: {
  concernResolutionReason: string;
  concernResolutionTarget: Exclude<ConcernResolutionTarget, null>;
  error: unknown;
  isPending: boolean;
  setConcernResolutionReason: (value: string) => void;
  setConcernResolutionTarget: (value: ConcernResolutionTarget) => void;
  onConfirm: () => void;
}) {
  return (
    <Modal
      title={
        props.concernResolutionTarget.decision === "release"
          ? "Release and Block Evaluator"
          : "Keep Assignment and Correct Case Staffing"
      }
      onClose={() => {
        props.setConcernResolutionTarget(null);
        props.setConcernResolutionReason("");
      }}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <p>
          {props.concernResolutionTarget.decision === "release"
            ? `Release the task assigned to ${props.concernResolutionTarget.reviewerDisplayName}, block that evaluator for this task, and return the task to the live admin queue.`
            : `Keep the task assigned to ${props.concernResolutionTarget.reviewerDisplayName} and correct the case staffing roster so future prior-care checks use the right anesthetist list.`}
        </p>
        <textarea
          rows={4}
          value={props.concernResolutionReason}
          onChange={(event) => props.setConcernResolutionReason(event.target.value)}
          placeholder="Resolution reason"
        />
        {props.error ? (
          <div className="field-error">{(props.error as Error).message}</div>
        ) : null}
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => {
              props.setConcernResolutionTarget(null);
              props.setConcernResolutionReason("");
            }}
          >
            Cancel
          </button>
          <button
            type="button"
            className={
              props.concernResolutionTarget.decision === "release"
                ? "danger-button"
                : "success-button"
            }
            disabled={!props.concernResolutionReason.trim() || props.isPending}
            onClick={props.onConfirm}
          >
            {props.isPending
              ? "Saving..."
              : props.concernResolutionTarget.decision === "release"
                ? "Release and Block Evaluator"
                : "Keep Assignment and Correct Staffing"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
