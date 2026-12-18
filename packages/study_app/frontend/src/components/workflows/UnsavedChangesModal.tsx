import { Modal } from "../common/Modal";

export function UnsavedChangesModal(props: {
  onStay: () => void;
  onLeave: () => void;
}) {
  return (
    <Modal
      title="Unsaved changes"
      onClose={props.onStay}
      panelClassName="modal-panel-compact"
    >
      <div className="field-stack">
        <p>
          This workflow has local changes that are still pending sync or need conflict
          resolution. Leaving now may discard your in-progress work.
        </p>
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onStay}>
            Stay on page
          </button>
          <button type="button" className="danger-button" onClick={props.onLeave}>
            Leave anyway
          </button>
        </div>
      </div>
    </Modal>
  );
}
