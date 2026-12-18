import { ReactNode } from "react";

export function MetricCard(props: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  className?: string;
  valueClassName?: string;
  onClick?: () => void;
  disabled?: boolean;
}) {
  const className = ["page-card", "metric-card", props.className, props.onClick ? "metric-card-interactive" : ""]
    .filter(Boolean)
    .join(" ");
  const content = (
    <>
      <div className="panel-context-label">{props.label}</div>
      <div className={["metric-card-value", props.valueClassName].filter(Boolean).join(" ")}>
        {props.value}
      </div>
      {props.detail ? <div className="panel-context-label metric-card-detail">{props.detail}</div> : null}
    </>
  );

  if (props.onClick) {
    return (
      <button type="button" className={className} onClick={props.onClick} disabled={props.disabled}>
        {content}
      </button>
    );
  }

  return (
    <div className={className}>
      {content}
    </div>
  );
}
