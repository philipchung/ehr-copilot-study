import { Modal } from "../common/Modal";

export function PlanLockConfirmationModal(props: {
  cancelLabel?: string;
  confirmLabel?: string;
  confirmationPrompt?: string | null;
  message: string;
  onCancel: () => void;
  onConfirm: () => void | Promise<void>;
  pending?: boolean;
  pendingConfirmLabel?: string;
  title?: string;
}) {
  const confirmLabel =
    props.pending && props.pendingConfirmLabel
      ? props.pendingConfirmLabel
      : props.confirmLabel ?? "Yes";
  const confirmationPrompt =
    props.confirmationPrompt === undefined
      ? "Are you certain that you are ready to proceed?"
      : props.confirmationPrompt;

  return (
    <Modal
      title={props.title ?? "Submit Anesthetic Plan"}
      onClose={props.pending ? () => undefined : props.onCancel}
      panelClassName="modal-panel-medium"
      blocking
    >
      <div className="field-stack" data-testid="plan-lock-confirmation-modal">
        <div className="field-stack">
          <p>{props.message}</p>
          {confirmationPrompt ? <p>{confirmationPrompt}</p> : null}
        </div>
        <div className="modal-actions plan-lock-confirm-actions">
          <button
            type="button"
            className="ghost-button"
            data-testid="plan-lock-confirm-no"
            disabled={props.pending}
            onClick={props.onCancel}
          >
            {props.cancelLabel ?? "No"}
          </button>
          <button
            type="button"
            className="success-button"
            data-testid="plan-lock-confirm-yes"
            disabled={props.pending}
            onClick={() => void props.onConfirm()}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}
