import { Modal } from "../../../components/common/Modal";

export function TaskWorkspaceParticipantRemovalModal(props: {
  isPending: boolean;
  error: unknown;
  participantRemovalReason: string;
  participantRemovalTarget: { userId: string; displayName: string };
  setParticipantRemovalReason: (value: string) => void;
  setParticipantRemovalTarget: (value: { userId: string; displayName: string } | null) => void;
  onConfirm: () => void;
}) {
  return (
    <Modal
      title={`Remove Anesthetist · ${props.participantRemovalTarget.displayName}`}
      onClose={() => {
        props.setParticipantRemovalTarget(null);
        props.setParticipantRemovalReason("");
      }}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        <p>Enter the required audit reason for removing this anesthetist.</p>
        <textarea
          rows={4}
          value={props.participantRemovalReason}
          onChange={(event) => props.setParticipantRemovalReason(event.target.value)}
          placeholder="Removal reason"
        />
        {props.error ? (
          <div className="field-error">{(props.error as Error).message}</div>
        ) : null}
        <div className="modal-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => {
              props.setParticipantRemovalTarget(null);
              props.setParticipantRemovalReason("");
            }}
          >
            Cancel
          </button>
          <button
            type="button"
            className="danger-button"
            disabled={!props.participantRemovalReason.trim() || props.isPending}
            onClick={props.onConfirm}
          >
            {props.isPending ? "Removing..." : "Remove Anesthetist"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
