import { XCircleIcon } from "../../../../components/Icons";
import { Modal } from "../../../../components/common/Modal";
import {
  ErrorState,
  FieldLabel,
  LoadingState,
} from "../../../../components/common/PageScaffold";
import { formatDateTimeLabel } from "../../../../pageUtils";
import {
  ChatEhrRawDataModal,
  StudyPromptModal,
} from "./AnesAWorkflowPresentation";
import type { CaseParticipantsController } from "./useCaseParticipants";

type CaseWorkflowModalsProps = {
  caseOptionsOpen: boolean;
  canEditActiveStep: boolean;
  chatRawModalMode: "edit" | "view" | null;
  chatRawText: string;
  closeCaseOptions: () => void;
  engage: () => Promise<void>;
  isAdminView: boolean;
  modalRawText: string;
  onApplyChatEhrParse: () => void;
  onChatRawModalClose: () => void;
  onChatRawTextChange: (value: string) => void;
  onParticipantRemovalCancel: () => void;
  onPromptModalClose: () => void;
  participantHelpText: string;
  participants: CaseParticipantsController;
  promptModalOpen: boolean;
  studyPromptText: string;
};

export function CaseWorkflowModals(props: CaseWorkflowModalsProps) {
  const {
    caseOptionsOpen,
    canEditActiveStep,
    chatRawModalMode,
    chatRawText,
    closeCaseOptions,
    engage,
    isAdminView,
    modalRawText,
    onApplyChatEhrParse,
    onChatRawModalClose,
    onChatRawTextChange,
    onParticipantRemovalCancel,
    onPromptModalClose,
    participantHelpText,
    participants,
    promptModalOpen,
    studyPromptText,
  } = props;
  const canEditChatRaw = chatRawModalMode === "edit" && canEditActiveStep;
  const canEditParticipants = canEditActiveStep;
  const displayedChatRawText = chatRawModalMode === "view" ? modalRawText : chatRawText;

  return (
    <>
      {!isAdminView && caseOptionsOpen ? (
        <Modal
          title="Anesthetists on Case"
          onClose={closeCaseOptions}
          panelClassName="modal-panel-medium"
        >
          {participants.participantsQuery.isLoading ? (
            <LoadingState label="anesthetists" />
          ) : participants.participantsQuery.isError ? (
            <ErrorState message="Unable to load case anesthetists." />
          ) : (
            <div className="field-stack">
              <FieldLabel label="Anesthetists involved in this case" help={participantHelpText} />
              <div className="panel-context-label">
                Maintain the anesthetists involved in this patient&apos;s care so Anes-B/C/D
                evaluators remain eligible for assignment.
              </div>
              <select
                aria-label="Add anesthetist"
                data-testid="workflow-anesthetists-picker"
                value={participants.selectedParticipantUserId}
                onChange={(event) => {
                  const nextUserId = event.target.value;
                  participants.setSelectedParticipantUserId(nextUserId);
                  if (!nextUserId) {
                    return;
                  }
                  const selectedRater = participants.availableRaters.find(
                    (rater) => rater.id === nextUserId,
                  );
                  void participants.addParticipantMutation.mutateAsync({
                    userId: nextUserId,
                    displayName: selectedRater?.display_name ?? "Selected anesthetist",
                  });
                }}
	                disabled={
	                  !canEditParticipants ||
	                  participants.addParticipantMutation.isPending ||
	                  participants.ratersQuery.isLoading
	                }
              >
                <option value="">
                  {participants.availableRaters.length
                    ? "Add anesthetist"
                    : "All active raters already added"}
                </option>
                {participants.availableRaters.map((rater) => (
                  <option key={rater.id} value={rater.id}>
                    {rater.display_name} ({rater.username})
                  </option>
                ))}
              </select>
              {participants.addParticipantMutation.isError ? (
                <div className="field-error">
                  {(participants.addParticipantMutation.error as Error).message}
                </div>
              ) : null}
              {participants.activeParticipantsSorted.length ? (
                <div className="selected-rater-token-list">
                  {participants.activeParticipantsSorted.map((participant) => (
                    <div
                      key={participant.user_id}
                      className="selected-rater-token"
                      title={`Added ${formatDateTimeLabel(participant.added_at)} by ${
                        participant.added_by_display_name ?? "System"
                      }`}
                    >
                      <div className="selected-rater-copy">
                        <strong>{participant.display_name}</strong>
                        <span className="selected-rater-meta">{participant.username}</span>
                      </div>
	                      {participant.user_id === participants.caseOwnerUserId || !canEditParticipants ? (
	                        <span className="assignment-preview-status-badge status-assigned">
	                          {participant.user_id === participants.caseOwnerUserId
	                            ? "Anes-A assignee"
	                            : "Read-only"}
	                        </span>
	                      ) : (
                        <button
                          type="button"
                          className="danger-icon-button"
                          aria-label={`Remove ${participant.display_name}`}
                          title={`Remove ${participant.display_name}`}
                          onClick={() =>
                            participants.setParticipantRemovalTarget({
                              userId: participant.user_id,
                              displayName: participant.display_name,
                            })
                          }
                        >
                          <XCircleIcon />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="panel-empty-state">No anesthetists recorded yet.</div>
              )}
            </div>
          )}
        </Modal>
      ) : null}
      {chatRawModalMode ? (
        <ChatEhrRawDataModal
          canEdit={canEditChatRaw}
          rawText={displayedChatRawText}
          onClose={onChatRawModalClose}
          onApplyChatEhrParse={onApplyChatEhrParse}
          onEngage={engage}
          onRawTextChange={onChatRawTextChange}
        />
      ) : null}
      {promptModalOpen ? (
        <StudyPromptModal text={studyPromptText} onClose={onPromptModalClose} />
      ) : null}
      {participants.participantRemovalTarget ? (
        <Modal
          title={`Remove Anesthetist · ${participants.participantRemovalTarget.displayName}`}
          onClose={onParticipantRemovalCancel}
          panelClassName="modal-panel-medium"
        >
          <div className="field-stack">
            <p>
              Removing an anesthetist changes the case-level blocked evaluators. Enter the audit reason for
              this removal.
            </p>
            <textarea
              rows={4}
              value={participants.participantRemovalReason}
              onChange={(event) => participants.setParticipantRemovalReason(event.target.value)}
              placeholder="Removal reason"
            />
            {participants.removeParticipantMutation.isError ? (
              <div className="field-error">
                {(participants.removeParticipantMutation.error as Error).message}
              </div>
            ) : null}
            <div className="modal-actions">
              <button type="button" className="ghost-button" onClick={onParticipantRemovalCancel}>
                Cancel
              </button>
              <button
                type="button"
                className="danger-button"
	                disabled={
	                  !canEditParticipants ||
	                  participants.removeParticipantMutation.isPending ||
	                  !participants.participantRemovalReason.trim()
	                }
                onClick={() =>
                  void participants.removeParticipantMutation.mutateAsync({
                    userId: participants.participantRemovalTarget!.userId,
                    reason: participants.participantRemovalReason,
                    displayName: participants.participantRemovalTarget!.displayName,
                  })
                }
              >
                {participants.removeParticipantMutation.isPending
                  ? "Removing..."
                  : "Remove Anesthetist"}
              </button>
            </div>
          </div>
        </Modal>
      ) : null}
    </>
  );
}
