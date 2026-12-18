import { WorkflowStepDescriptor } from "../../../api/workflows";
import { LockClosedIcon } from "../../../components/Icons";

export function WorkflowStatusPanel(props: {
  steps: WorkflowStepDescriptor[];
  activeStep: string;
  onStepSelect?: (stepKey: string) => void;
  showWorkflowMetadata?: boolean;
  workflowLabel?: string;
  tutorialAnchorId?: string;
  variant?: "full" | "compact";
}) {
  const variant = props.variant ?? "full";
  const activeStep = props.steps.find((step) => step.key === props.activeStep);

  if (variant === "compact") {
    return (
      <div
        className="workflow-status-panel workflow-status-panel-compact"
        data-testid="workflow-status-panel-compact"
        data-tutorial-anchor={props.tutorialAnchorId}
      >
        <span className="workflow-status-panel-compact-label">
          {activeStep?.label ?? props.activeStep}
        </span>
      </div>
    );
  }

  return (
    <div
      className="page-card page-card-fill workflow-status-panel"
      data-tutorial-anchor={props.tutorialAnchorId}
    >
      <div className="progress-roadmap" aria-label="Workflow progress">
        {props.steps.map((step) => {
          const isViewing = step.key === props.activeStep;
          const isLocked = step.can_view && !step.can_edit;
          return (
            <button
              key={step.key}
              type="button"
              className={[
                "progress-step",
                step.is_current ? "current" : "",
                step.is_complete ? "complete" : "",
                isLocked ? "locked" : "",
                isViewing ? "viewing" : "",
              ]
                .filter(Boolean)
                .join(" ")}
              disabled={!step.can_view}
              aria-current={isViewing ? "step" : undefined}
                title={
                  isLocked
                    ? "View-only: this task stage is completed and no longer editable."
                    : undefined
                }
              data-testid={`workflow-step-${step.key}`}
              onClick={() => props.onStepSelect?.(step.key)}
            >
              <div className="progress-step-dot">
                {isLocked ? <LockClosedIcon className="progress-step-lock" /> : null}
              </div>
              <span className="progress-step-label">{step.label}</span>
            </button>
          );
        })}
      </div>
      {props.showWorkflowMetadata && props.workflowLabel ? (
        <div className="workflow-status-grid">
          <div className="status-item">
            <span className="status-item-label">Workflow</span>
            <strong className="status-item-value">{props.workflowLabel}</strong>
          </div>
        </div>
      ) : null}
    </div>
  );
}
