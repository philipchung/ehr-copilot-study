import { useEffect, useId, useRef, useState } from "react";

import type {
  WorkflowActionProgressState,
  WorkflowActionProgressStep,
} from "../../pages/workflows/components/shared/workflowActionProgress";

const STEP_STATUS_LABELS: Record<WorkflowActionProgressStep["status"], string> = {
  completed: "Done",
  failed: "Failed",
  pending: "Pending",
  running: "In progress",
};

const PANEL_STATUS_LABELS: Record<WorkflowActionProgressState["status"], string> = {
  completed: "Completed",
  failed: "Failed",
  idle: "Not started",
  running: "In progress",
};

function getPanelStatusLabel(progress: WorkflowActionProgressState) {
  if (progress.status === "failed") {
    return "Needs attention";
  }
  if (
    progress.status === "running" &&
    !progress.steps.some((step) => step.status === "running") &&
    progress.steps.some((step) => step.status === "pending")
  ) {
    return "Ready";
  }
  return PANEL_STATUS_LABELS[progress.status];
}

function WorkflowActionProgressStepRow(props: { step: WorkflowActionProgressStep }) {
  return (
    <li className="workflow-action-progress-step" data-status={props.step.status}>
      <span className="workflow-action-progress-step-marker" aria-hidden="true" />
      <div className="workflow-action-progress-step-copy">
        <div className="workflow-action-progress-step-header">
          <span className="workflow-action-progress-step-label">{props.step.label}</span>
          <span className="workflow-action-progress-step-status">
            {STEP_STATUS_LABELS[props.step.status]}
          </span>
        </div>
        {props.step.description ? (
          <p className="workflow-action-progress-step-description">
            {props.step.description}
          </p>
        ) : null}
        {props.step.detail ? (
          <p className="workflow-action-progress-step-detail">{props.step.detail}</p>
        ) : null}
      </div>
    </li>
  );
}

export function WorkflowActionProgressPanel(props: {
  progress: WorkflowActionProgressState;
  detailsLabel?: string;
  emptyMessage?: string;
  onReset?: () => void;
}) {
  const titleId = useId();
  const statusLabel = getPanelStatusLabel(props.progress);
  const hasEvents = props.progress.events.length > 0;
  const hasSteps = props.progress.steps.length > 0;
  const hasCheckDetails = hasSteps || hasEvents;
  const shouldForceDetailsOpen = props.progress.status === "failed";
  const [detailsOpen, setDetailsOpen] = useState(shouldForceDetailsOpen);
  const previousActiveRef = useRef(props.progress.active);
  const previousStatusRef = useRef(props.progress.status);

  useEffect(() => {
    if (shouldForceDetailsOpen) {
      setDetailsOpen(true);
      previousActiveRef.current = props.progress.active;
      previousStatusRef.current = props.progress.status;
      return;
    }
    if (
      props.progress.status === "idle" ||
      (!previousActiveRef.current && props.progress.active) ||
      (previousStatusRef.current === "failed" && props.progress.active)
    ) {
      setDetailsOpen(false);
    }
    previousActiveRef.current = props.progress.active;
    previousStatusRef.current = props.progress.status;
  }, [props.progress.active, props.progress.status, shouldForceDetailsOpen]);

  return (
    <section
      className="workflow-action-progress-panel"
      data-status={props.progress.status}
      aria-labelledby={titleId}
      aria-live={props.progress.status === "running" ? "polite" : undefined}
    >
      <div className="workflow-action-progress-header">
        <div>
          <strong id={titleId}>{props.progress.title}</strong>
          {props.progress.message ? <p>{props.progress.message}</p> : null}
        </div>
        <span className="workflow-action-progress-status">{statusLabel}</span>
      </div>

      {hasCheckDetails ? (
        <details
          className="workflow-action-progress-details"
          open={detailsOpen}
          onToggle={(event) => setDetailsOpen(event.currentTarget.open)}
        >
          <summary>{props.detailsLabel ?? "Show submission check details"}</summary>
          {hasSteps ? (
            <ol className="workflow-action-progress-checklist">
              {props.progress.steps.map((step) => (
                <WorkflowActionProgressStepRow key={step.id} step={step} />
              ))}
            </ol>
          ) : null}
          {hasEvents ? (
            <div className="workflow-action-progress-event-section">
              <strong>Event details</strong>
              <ol className="workflow-action-progress-event-log">
                {props.progress.events.map((event) => (
                  <li key={event.id} data-status={event.status}>
                    <div className="workflow-action-progress-event-header">
                      <span>{event.label}</span>
                      <time dateTime={event.createdAt}>
                        {new Date(event.createdAt).toLocaleTimeString()}
                      </time>
                    </div>
                    {event.message ? <p>{event.message}</p> : null}
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
        </details>
      ) : (
        <p className="workflow-action-progress-empty">
          {props.emptyMessage ?? "No workflow action has started."}
        </p>
      )}

      {props.onReset ? (
        <div className="workflow-action-progress-actions">
          <button type="button" className="ghost-button" onClick={props.onReset}>
            Reset
          </button>
        </div>
      ) : null}
    </section>
  );
}
