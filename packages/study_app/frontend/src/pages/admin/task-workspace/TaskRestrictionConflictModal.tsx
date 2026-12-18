import { Modal } from "../../../components/common/Modal";
import type {
  AdminTaskRestrictionConflictAction,
  AssignmentPreviewCandidateUser,
} from "../../../api/admin";

export function TaskRestrictionConflictModal(props: {
  candidate: AssignmentPreviewCandidateUser | null;
  canReleaseAndBlock: boolean;
  isOpen: boolean;
  isPending: boolean;
  onClose: () => void;
  onChoose: (decision: AdminTaskRestrictionConflictAction) => void;
}) {
  if (!props.isOpen || !props.candidate) {
    return null;
  }

  return (
    <Modal title="Restriction conflict" onClose={props.onClose} panelClassName="modal-panel-medium">
      <div className="field-stack">
        <p>
          {props.candidate.display_name
            ? `${props.candidate.display_name} (${props.candidate.username})`
            : props.candidate.username} is the currently assigned live evaluator.{" "}
          {props.canReleaseAndBlock
            ? "Choose whether to block only future recomputes or release the live task and block this evaluator."
            : "You can block this evaluator for future recomputes, or cancel without changing restrictions."}
        </p>
        {props.canReleaseAndBlock ? (
          <p className="panel-context-label">
            Releasing the live task preserves the current rater’s work state for later same-rater
            resume, removes current ownership, and should usually be followed by recomputing
            assignments.
          </p>
        ) : null}
        <div className="page-card field-stack">
          <strong>
            {props.candidate.display_name
              ? props.candidate.display_name
              : props.candidate.username}
          </strong>
          <span className="panel-context-label">{props.candidate.username}</span>
        </div>
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onClose} disabled={props.isPending}>
            Cancel
          </button>
          <button
            type="button"
            className="ghost-button"
            disabled={props.isPending}
            onClick={() => props.onChoose("block_only")}
          >
            Block for future recompute only
          </button>
          <button
            type="button"
            className="danger-button"
            disabled={props.isPending || !props.canReleaseAndBlock}
            onClick={() => props.onChoose("release_and_block")}
            title={
              props.canReleaseAndBlock
                ? "Release the live task and block this evaluator"
                : "Release-and-block is unavailable for this conflict. Refresh the task detail and try again."
            }
          >
            Release live task and block
          </button>
        </div>
      </div>
    </Modal>
  );
}
