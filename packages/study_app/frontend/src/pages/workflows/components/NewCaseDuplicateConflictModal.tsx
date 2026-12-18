import { Modal } from "../../../components/common/Modal";

export type NewCaseDuplicateConflictDisplay = {
  detail: string;
  existingCase: {
    caseDisplayName: string;
    caseId: string;
    raterService: string;
    procedureDate: string;
    surgicalSpecialty: string;
    status: string;
    anesADisplayName: string;
  };
};

export function NewCaseDuplicateConflictModal(props: {
  conflict: NewCaseDuplicateConflictDisplay;
  onClose: () => void;
  onOpenExistingCase?: () => void;
}) {
  const { conflict, onClose, onOpenExistingCase } = props;

  return (
    <Modal title="Possible Duplicate Case" onClose={onClose} wide>
      <div className="field-stack">
        <p>{conflict.detail}</p>
        <dl className="compact-info-grid">
          <div className="compact-info-row">
            <dt>Existing Case</dt>
            <dd>{conflict.existingCase.caseDisplayName}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Case ID</dt>
            <dd>{conflict.existingCase.caseId}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Service</dt>
            <dd>{conflict.existingCase.raterService}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Procedure Date</dt>
            <dd>{conflict.existingCase.procedureDate}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Surgical Specialty</dt>
            <dd>{conflict.existingCase.surgicalSpecialty}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Status</dt>
            <dd>{conflict.existingCase.status}</dd>
          </div>
          <div className="compact-info-row">
            <dt>Anes-A Owner</dt>
            <dd>{conflict.existingCase.anesADisplayName}</dd>
          </div>
        </dl>
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={onClose}>
            Keep Editing
          </button>
          {onOpenExistingCase ? (
            <button
              type="button"
              className="primary-button"
              onClick={onOpenExistingCase}
            >
              Open Existing Case
            </button>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
