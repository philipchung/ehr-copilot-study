import { AssignmentSummary } from "../../../api/admin";
import { formatDateTimeLabel } from "../../../pageUtils";

function reviewerEligibilityLabel(assignment: AssignmentSummary) {
  const recordedAt = assignment.reviewer_eligibility_recorded_at
    ? ` · ${formatDateTimeLabel(assignment.reviewer_eligibility_recorded_at)}`
    : "";
  switch (assignment.reviewer_eligibility_status) {
    case "attested_eligible":
      return `Eligibility review attested${recordedAt}`;
    case "declined_prior_care":
      return `Declined due to prior care${recordedAt}`;
    case "declined_insufficient_expertise":
      return `Declined due to insufficient expertise${recordedAt}`;
    default:
      return "Pending";
  }
}

export function AssignmentHistoryPanel(props: { assignments: AssignmentSummary[] }) {
  return (
    <div className="page-card field-stack">
      {props.assignments.length ? (
        props.assignments.map((assignment) => (
          <div key={assignment.id} className="page-card assignment-history-card">
            <div className="assignment-history-card-header">
              <strong className="assignment-history-title">
                {assignment.case_display_name}
              </strong>
              <span className="admin-identity-chip">Case ID {assignment.case_id}</span>
            </div>
            <span className="panel-context-label assignment-history-context">
              {assignment.role} · {assignment.assigned_display_name}
            </span>
            <dl className="assignment-history-meta">
              <div>
                <dt>Live since</dt>
                <dd>
                  {assignment.published_at
                    ? formatDateTimeLabel(assignment.published_at)
                    : "pending"}
                </dd>
              </div>
              <div>
                <dt>Released</dt>
                <dd>
                  {assignment.released_at
                    ? formatDateTimeLabel(assignment.released_at)
                    : "active"}
                </dd>
              </div>
              <div>
                <dt>Replaces</dt>
                <dd>{assignment.replaces_assignment_id ?? "original"}</dd>
              </div>
              <div>
                <dt>Reason</dt>
                <dd>{assignment.override_reason ?? "none"}</dd>
              </div>
              <div>
                <dt>Eligibility</dt>
                <dd>{reviewerEligibilityLabel(assignment)}</dd>
              </div>
              <div>
                <dt>Note</dt>
                <dd>{assignment.reviewer_eligibility_note ?? "none"}</dd>
              </div>
            </dl>
          </div>
        ))
      ) : (
        <div>No assignment history recorded.</div>
      )}
    </div>
  );
}
