import { ReactNode, useId, useState } from "react";

import { ChevronDownIcon, ChevronRightIcon } from "../Icons";
import { HelpTip } from "../HelpTip";

export function ProgressPanelCard(props: {
  title: string;
  titleHelp?: string;
  subtitle?: ReactNode;
  children?: ReactNode;
  controls?: ReactNode;
  className?: string;
  defaultCollapsed?: boolean;
}) {
  const [collapsed, setCollapsed] = useState(props.defaultCollapsed ?? false);
  const panelId = useId();

  return (
    <section
      className={[
        "page-card",
        "field-stack",
        "progress-panel-card",
        collapsed ? "progress-panel-card-collapsed" : "",
        props.className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div className="panel-header-row progress-panel-card-header">
        <div className="field-stack progress-panel-card-copy">
          <div className="inline-help">
            <h3>{props.title}</h3>
            {props.titleHelp ? (
              <HelpTip text={props.titleHelp} label={`${props.title} help`} />
            ) : null}
          </div>
          {props.subtitle && !collapsed ? (
            <span className="panel-context-label">{props.subtitle}</span>
          ) : null}
        </div>
        <div className="progress-panel-card-actions">
          {props.controls}
          <button
            type="button"
            className="progress-panel-toggle-button"
            aria-expanded={!collapsed}
            aria-controls={panelId}
            aria-label={`${collapsed ? "Show" : "Hide"} ${props.title}`}
            onClick={() => setCollapsed((current) => !current)}
          >
            {collapsed ? (
              <ChevronRightIcon className="progress-panel-toggle-icon" />
            ) : (
              <ChevronDownIcon className="progress-panel-toggle-icon" />
            )}
          </button>
        </div>
      </div>
      {!collapsed ? (
        <div id={panelId} className="progress-panel-card-body">
          {props.children}
        </div>
      ) : null}
    </section>
  );
}
