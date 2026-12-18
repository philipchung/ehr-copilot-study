import { ReactNode } from "react";

import { SideDrawer, SideDrawerSection } from "../common/SideDrawer";

export function AdminPageToolbar(props: {
  summary: string;
  filterSummary?: string | null;
  actions?: ReactNode;
}) {
  return (
    <div className="page-card admin-page-toolbar">
      <div className="field-stack admin-page-toolbar-copy">
        <strong>{props.summary}</strong>
        <span className="panel-context-label">{props.filterSummary ?? "No active filters"}</span>
      </div>
      {props.actions ? <div className="admin-page-toolbar-actions">{props.actions}</div> : null}
    </div>
  );
}

export function AdminSideDrawer(props: {
  title: string;
  handleLabel: string;
  compactHandle?: boolean;
  panelClassName?: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <SideDrawer {...props} />
  );
}

export function AdminDrawerSection(props: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return <SideDrawerSection {...props} />;
}

export function DrawerActionRow(props: { onReset?: () => void }) {
  return (
    <div className="drawer-action-row">
      {props.onReset ? (
        <button type="button" className="ghost-button" onClick={props.onReset}>
          Reset
        </button>
      ) : null}
    </div>
  );
}
