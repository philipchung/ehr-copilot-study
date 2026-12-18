import type { ReactNode } from "react";

import { MetricCard } from "../../../components/admin/MetricCard";

type AdminDashboardMetricItem = {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  className?: string;
  valueClassName?: string;
  onClick?: () => void;
  disabled?: boolean;
};

export function AdminDashboardMetricGroup(props: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  metrics: AdminDashboardMetricItem[];
  footer?: ReactNode;
  className?: string;
}) {
  return (
    <div className={["page-card", "field-stack", "admin-dashboard-metric-group", props.className].filter(Boolean).join(" ")}>
      <div className="admin-dashboard-metric-group-header">
        {props.eyebrow ? <div className="panel-context-label">{props.eyebrow}</div> : null}
        <div className="field-stack">
          <h3>{props.title}</h3>
          {props.description ? <p>{props.description}</p> : null}
        </div>
        {props.actions ? <div className="admin-dashboard-metric-group-actions">{props.actions}</div> : null}
      </div>
      <div className="metric-grid admin-dashboard-metric-group-grid">
        {props.metrics.map((metric) => (
          <MetricCard
            key={metric.label}
            label={metric.label}
            value={metric.value}
            detail={metric.detail}
            className={metric.className}
            valueClassName={metric.valueClassName}
            onClick={metric.onClick}
            disabled={metric.disabled}
          />
        ))}
      </div>
      {props.footer ? <div className="panel-context-label admin-dashboard-metric-group-footer">{props.footer}</div> : null}
    </div>
  );
}
