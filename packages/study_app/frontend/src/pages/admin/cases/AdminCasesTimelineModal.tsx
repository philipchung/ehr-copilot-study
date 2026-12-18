import { CaseTimelinePanel } from "../../../components/admin/CaseTimelinePanel";
import { Modal } from "../../../components/common/Modal";
import { ErrorState } from "../../../components/common/PageScaffold";
import { formatDateTimeLabel, roleLabel } from "../../../pageUtils";
import type { AdminCasesPageController } from "./useAdminCasesPageController";

export function AdminCasesTimelineModal(props: Pick<AdminCasesPageController, "timeline">) {
  if (!props.timeline.target) {
    return null;
  }

  return (
    <Modal
      title={`Case Timeline · ${props.timeline.target.caseDisplayName}`}
      onClose={props.timeline.close}
      side="right"
    >
      {props.timeline.query.isError ? (
        <ErrorState message="Unable to load the case timeline." />
      ) : (
        <CaseTimelinePanel
          timeline={props.timeline.query.data?.timeline ?? null}
          loading={props.timeline.query.isLoading}
          formatDateTimeLabel={formatDateTimeLabel}
          roleLabel={roleLabel}
        />
      )}
    </Modal>
  );
}
