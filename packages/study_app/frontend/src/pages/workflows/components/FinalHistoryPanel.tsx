import { TaskContextResponse } from "../../../api/workflows";
import { formatDateTimeLabel } from "../../../pageUtils";

export function FinalHistoryPanel(props: {
  finals: TaskContextResponse["final_history"];
}) {
  return (
    <div className="page-card field-stack">
      <h3>Final Revision History</h3>
      {props.finals.length ? (
        props.finals.map((finalItem) => (
          <div key={finalItem.id} className="page-card field-stack">
            <strong>Final version {finalItem.final_version}</strong>
            <div>Submitted: {formatDateTimeLabel(finalItem.submitted_at)}</div>
            <div>Lock reason: {finalItem.lock_reason}</div>
            <div>Supersedes: {finalItem.supersedes_final_id ?? "none"}</div>
          </div>
        ))
      ) : (
        <div>No submitted finals yet.</div>
      )}
    </div>
  );
}
