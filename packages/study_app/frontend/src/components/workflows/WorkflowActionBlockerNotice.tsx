import { useId, useState } from "react";

import { Modal } from "../common/Modal";

type WorkflowActionBlockerNoticeBlocker = {
  title: string;
  message: string;
  details?: string[];
  resolutionKind?: string;
  resolutionMessage?: string;
  actions?: Array<{
    label: string;
    onClick: () => void | Promise<void>;
    confirmMessage?: string;
    variant?: "primary" | "danger" | "secondary";
  }>;
};

function actionClassName(variant: "primary" | "danger" | "secondary" | undefined) {
  if (variant === "primary") {
    return "primary-button";
  }
  if (variant === "danger") {
    return "danger-button";
  }
  return "ghost-button";
}

function WorkflowActionBlockerContent(props: {
  blocker: WorkflowActionBlockerNoticeBlocker;
  titleId: string;
  onDismiss?: () => void;
}) {
  const [actionError, setActionError] = useState<string | null>(null);
  const [pendingActionLabel, setPendingActionLabel] = useState<string | null>(null);
  const runAction = async (
    action: NonNullable<WorkflowActionBlockerNoticeBlocker["actions"]>[number],
  ) => {
    if (action.confirmMessage && !window.confirm(action.confirmMessage)) {
      return;
    }
    setActionError(null);
    setPendingActionLabel(action.label);
    try {
      await action.onClick();
    } catch (error) {
      console.error("Workflow action recovery failed.", error);
      setActionError(
        `${action.label} did not complete. Try again when Study App is reachable.`,
      );
    } finally {
      setPendingActionLabel(null);
    }
  };

  return (
    <div
      className="field-stack"
      data-testid="workflow-action-blocker"
      role={props.onDismiss ? undefined : "alert"}
      aria-live={props.onDismiss ? undefined : "assertive"}
    >
      <div className="field-stack">
        <strong id={props.titleId}>{props.blocker.title}</strong>
        <p>{props.blocker.message}</p>
        {props.blocker.resolutionMessage ? (
          <p>
            <strong>Resolution:</strong> {props.blocker.resolutionMessage}
          </p>
        ) : props.blocker.resolutionKind === "support_required" ? (
          <p>
            <strong>Resolution:</strong> Support required. Keep this local work saved and
            contact support with the diagnostics below.
          </p>
        ) : null}
        {props.blocker.details?.length ? (
          <ul className="workflow-action-blocker-details">
            {props.blocker.details.map((detail) => (
              <li key={detail}>{detail}</li>
            ))}
          </ul>
        ) : null}
        {actionError ? <p role="alert">{actionError}</p> : null}
      </div>
      {props.blocker.actions?.length ? (
        <div className="modal-actions">
          {props.blocker.actions.map((action) => (
            <button
              key={action.label}
              type="button"
              className={actionClassName(action.variant)}
              disabled={Boolean(pendingActionLabel)}
              onClick={() => void runAction(action)}
            >
              {pendingActionLabel === action.label ? `${action.label}...` : action.label}
            </button>
          ))}
          {props.onDismiss ? (
            <button type="button" className="ghost-button" onClick={props.onDismiss}>
              Close
            </button>
          ) : null}
        </div>
      ) : props.onDismiss ? (
        <div className="modal-actions">
          <button type="button" className="ghost-button" onClick={props.onDismiss}>
            Close
          </button>
        </div>
      ) : null}
    </div>
  );
}

export function WorkflowActionBlockerNotice(props: {
  blocker: WorkflowActionBlockerNoticeBlocker;
  mode?: "inline" | "dialog";
  onDismiss?: () => void;
}) {
  const titleId = useId();
  if (props.mode === "dialog") {
    return (
      <Modal
        title="Workflow Action Blocked"
        onClose={props.onDismiss ?? (() => undefined)}
        panelClassName="modal-panel-medium"
        blocking
      >
        <WorkflowActionBlockerContent
          blocker={props.blocker}
          titleId={titleId}
          onDismiss={props.onDismiss}
        />
      </Modal>
    );
  }
  return (
    <div
      className="workflow-inline-notice workflow-action-blocker-notice"
      aria-labelledby={titleId}
    >
      <WorkflowActionBlockerContent blocker={props.blocker} titleId={titleId} />
    </div>
  );
}
