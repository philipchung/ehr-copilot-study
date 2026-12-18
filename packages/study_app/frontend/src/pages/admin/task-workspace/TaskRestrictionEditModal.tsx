import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";
import type { AdminTaskRestrictionSummary, TaskRestrictionReasonCode } from "../../../api/admin";

const REASON_LABELS: Record<TaskRestrictionReasonCode, string> = {
  assignment_concern_conflict: "Assignment concern conflict",
  prior_care_relationship: "Prior care relationship",
  admin_override: "Other",
  coverage_decision: "Insufficient expertise",
  other: "Other",
};

const REASON_OPTIONS: Array<{
  value: TaskRestrictionReasonCode;
  label: string;
}> = [
  { value: "prior_care_relationship", label: REASON_LABELS.prior_care_relationship },
  { value: "coverage_decision", label: REASON_LABELS.coverage_decision },
  { value: "other", label: REASON_LABELS.other },
];

export function TaskRestrictionEditModal(props: {
  isOpen: boolean;
  reasonCode: TaskRestrictionReasonCode;
  reasonNote: string;
  restriction: AdminTaskRestrictionSummary | null;
  isPending: boolean;
  errorMessage: string | null;
  onClose: () => void;
  onReasonCodeChange: (value: TaskRestrictionReasonCode) => void;
  onReasonNoteChange: (value: string) => void;
  onConfirm: () => void;
}) {
  if (!props.isOpen || !props.restriction) {
    return null;
  }

  return (
    <Modal title="Edit restriction" onClose={props.onClose} panelClassName="modal-panel-medium">
      <div className="field-stack">
        <div className="page-card field-stack">
          <strong>
            {props.restriction.restricted_display_name ??
              props.restriction.restricted_username ??
              props.restriction.restricted_user_id}
          </strong>
          <span className="panel-context-label">
            {props.restriction.restricted_username ?? props.restriction.restricted_user_id}
          </span>
        </div>
        <label className="field-stack">
          <FieldLabel label="Reason" />
          <select
            value={props.reasonCode}
            onChange={(event) =>
              props.onReasonCodeChange(event.target.value as TaskRestrictionReasonCode)
            }
          >
            {REASON_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field-stack">
          <FieldLabel label="Reason note" help="Optional note for the audit trail." />
          <textarea
            rows={4}
            value={props.reasonNote}
            onChange={(event) => props.onReasonNoteChange(event.target.value)}
            placeholder="Add context for this restriction"
          />
        </label>
        {props.errorMessage ? <div className="field-error">{props.errorMessage}</div> : null}
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="success-button"
            disabled={props.isPending}
            onClick={props.onConfirm}
          >
            {props.isPending ? "Saving..." : "Save changes"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export const TASK_RESTRICTION_REASON_OPTIONS = REASON_OPTIONS;

export function taskRestrictionReasonLabel(reasonCode: TaskRestrictionReasonCode | string) {
  return REASON_LABELS[reasonCode as TaskRestrictionReasonCode] ?? reasonCode;
}
