import { Modal } from "../../../components/common/Modal";

export function NewCaseRepeatReminderModal(props: {
  message: string;
  onCancel: () => void;
  onConfirm: () => void;
  pending?: boolean;
  cancelLabel?: string;
  confirmLabel?: string;
  pendingConfirmLabel?: string;
}) {
  const {
    cancelLabel = "Stop and Cancel",
    confirmLabel = "Proceed with Case Creation",
    message,
    onCancel,
    onConfirm,
    pending = false,
    pendingConfirmLabel = confirmLabel,
  } = props;

  return (
    <Modal
      title="Anes-A Case Entry Reminder"
      onClose={onCancel}
      panelClassName="modal-panel-compact"
    >
      <div className="field-stack">
        <p>{message}</p>
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={onCancel}
            disabled={pending}
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            className="primary-button"
            onClick={onConfirm}
            disabled={pending}
          >
            {pending ? pendingConfirmLabel : confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}
