import { AdminCaseTimelineResponse } from "../../api/admin";

export function CaseTimelinePanel(props: {
  timeline: AdminCaseTimelineResponse | null;
  loading: boolean;
  formatDateTimeLabel: (value: string | null | undefined) => string;
  roleLabel: (role: "A" | "B" | "C" | "D") => string;
}) {
  if (props.loading) {
    return <div>Loading case timeline...</div>;
  }
  if (!props.timeline) {
    return <div className="panel-empty-state">No timeline is available for this case.</div>;
  }
  if (!props.timeline.events.length) {
    return <div className="panel-empty-state">No timeline events were recorded.</div>;
  }
  return (
    <div className="field-stack timeline-list">
      {props.timeline.events.map((event) => (
        <div key={event.id} className="page-card field-stack timeline-card">
          <div className="panel-header-row">
            <strong>{event.title}</strong>
            <span className="panel-context-label">
              {props.formatDateTimeLabel(event.occurred_at)}
            </span>
          </div>
          <div className="panel-context-label timeline-meta">
            {event.actor_display_name ?? event.actor_user_id ?? "System"}
            {event.role ? ` · ${props.roleLabel(event.role)}` : ""}
            {event.source ? ` · ${event.source}` : ""}
          </div>
          {event.details.length ? (
            <div className="panel-context-label timeline-detail-row">
              {event.details.join(" · ")}
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}
