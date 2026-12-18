import { type ReactNode } from "react";

type CaseTaskIdentityProps = {
  caseDisplayName: string;
  caseId: string;
  taskId?: string | null;
  variant?: "compact" | "title";
  showDisplayName?: boolean;
  showIdentityChips?: boolean;
  contextLabel?: ReactNode;
  className?: string;
};

export function CaseTaskIdentity(props: CaseTaskIdentityProps) {
  const variant = props.variant ?? "compact";
  const showDisplayName = props.showDisplayName ?? true;
  const showIdentityChips = props.showIdentityChips ?? true;
  const classes = ["field-stack", "case-task-identity", props.className]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes}>
      {showDisplayName
        ? variant === "title"
          ? <h3>{props.caseDisplayName}</h3>
          : <strong>{props.caseDisplayName}</strong>
        : null}
      {showIdentityChips ? (
        <div className="admin-identity-chip-row">
          <span className="admin-identity-chip">Case ID {props.caseId}</span>
          {props.taskId ? <span className="admin-identity-chip">Task ID {props.taskId}</span> : null}
        </div>
      ) : null}
      {props.contextLabel ? <span className="panel-context-label">{props.contextLabel}</span> : null}
    </div>
  );
}
