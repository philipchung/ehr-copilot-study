import { formatDateTimeLabel } from "../../pageUtils";
import { Modal } from "../../components/common/Modal";

type BlockIntakeHistoryItem = {
  id: string;
  occurred_at: string;
  event_type: string;
  intake_enabled: boolean;
  source?: string | null;
  reason?: string | null;
  actor_display_name?: string | null;
};

export function AdminBlockIntakeHistoryModal(props: {
  blockLabel: string | null;
  errorMessage: string | null;
  isLoading: boolean;
  isOpen: boolean;
  items: BlockIntakeHistoryItem[];
  onClose: () => void;
}) {
  if (!props.isOpen) {
    return null;
  }

  return (
    <Modal
      title={`Intake History · ${props.blockLabel ?? "Current block"}`}
      onClose={props.onClose}
      panelClassName="modal-panel-medium"
    >
      <div className="field-stack">
        {props.isLoading ? <div className="panel-context-label">Loading intake history…</div> : null}
        {props.errorMessage ? <div className="field-error">{props.errorMessage}</div> : null}
        {!props.isLoading && !props.errorMessage && props.items.length === 0 ? (
          <div className="panel-context-label">No intake audit entries recorded for this block.</div>
        ) : null}
        {props.items.map((item) => (
          <div key={item.id} className="page-card field-stack">
            <div className="block-cell">
              <strong>{item.intake_enabled ? "Intake opened" : "Intake paused"}</strong>
              <span className="mini-status-pill">
                {item.source?.replaceAll("_", " ") ?? "system event"}
              </span>
            </div>
            <div className="panel-context-label">{formatDateTimeLabel(item.occurred_at)}</div>
            <div className="panel-context-label">
              {item.actor_display_name ?? "System"}
            </div>
            {item.reason ? <div>{item.reason}</div> : null}
          </div>
        ))}
      </div>
    </Modal>
  );
}
