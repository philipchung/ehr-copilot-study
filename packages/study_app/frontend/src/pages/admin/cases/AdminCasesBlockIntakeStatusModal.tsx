import { Modal } from "../../../components/common/Modal";
import { FieldLabel } from "../../../components/common/PageScaffold";

type AdminCasesBlockIntakeStatusModalProps = {
  blockLabel: string | null;
  errorMessage: string | null;
  isOpen: boolean;
  isPending: boolean;
  nextEnabled: boolean;
  openActionLabel?: string;
  onClose: () => void;
  onConfirm: () => void;
  onReasonChange: (value: string) => void;
  reason: string;
};

export function AdminCasesBlockIntakeStatusModal(
  props: AdminCasesBlockIntakeStatusModalProps,
) {
  if (!props.isOpen) {
    return null;
  }

  const actionLabel = props.nextEnabled
    ? props.openActionLabel ?? "Open Anes-A Intake"
    : "Pause Anes-A Intake";
  const title = `${actionLabel} · ${props.blockLabel ?? "Study-wide control"}`;

  return (
    <Modal
      title={title}
      onClose={props.onClose}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <p className="panel-context-label">
          {props.nextEnabled
            ? "This allows new Anes-A cases to be created in the current intake block and makes future auto-created blocks start open. Anes-B/C/D work on prior blocks is unchanged."
            : "This stops new Anes-A case creation in the current intake block and makes future auto-created blocks start paused. Anes-B/C/D work on prior blocks will continue unchanged."}
        </p>
        <label className="field-stack">
          <FieldLabel
            label="Audit reason"
            help="Required. This reason is recorded in the admin audit trail for the intake state change."
          />
          <textarea
            rows={4}
            value={props.reason}
            onChange={(event) => props.onReasonChange(event.target.value)}
            placeholder={
              props.nextEnabled
                ? "Explain why Anes-A intake is reopening."
                : "Explain why Anes-A intake is being paused."
            }
          />
        </label>
        {props.errorMessage ? <div className="field-error">{props.errorMessage}</div> : null}
        <button
          type="button"
          className="primary-button"
          disabled={props.isPending || !props.reason.trim()}
          onClick={props.onConfirm}
        >
          {actionLabel}
        </button>
      </div>
    </Modal>
  );
}
