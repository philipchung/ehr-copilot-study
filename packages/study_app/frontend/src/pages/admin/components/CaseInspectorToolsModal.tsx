import { Modal } from "../../../components/common/Modal";

export type CaseInspectorToolAction = {
  label: string;
  description: string;
  disabled?: boolean;
  onSelect: () => void;
};

export function CaseInspectorToolsModal(props: {
  title: string;
  actions: CaseInspectorToolAction[];
  onClose: () => void;
}) {
  return (
    <Modal title={props.title} onClose={props.onClose} panelClassName="modal-panel-medium">
      <div className="field-stack">
        {props.actions.map((action) => (
          <button
            key={action.label}
            type="button"
            className="page-card admin-case-inspector-tool-card"
            disabled={action.disabled}
            onClick={() => {
              props.onClose();
              action.onSelect();
            }}
          >
            <strong>{action.label}</strong>
            <span className="panel-context-label">{action.description}</span>
          </button>
        ))}
      </div>
    </Modal>
  );
}
