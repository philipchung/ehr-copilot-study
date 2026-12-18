import { type ReactNode } from "react";

import { Link } from "@tanstack/react-router";

import { ActionButton } from "../../../components/common/PageScaffold";
import { ReadOnlyTextPanel } from "./ReadOnlyTextPanel";

export function SubmittedReadOnlyLayout(props: {
  children?: ReactNode;
  onViewChatRaw: () => void;
  planText: string;
  rawDataHelp: string;
}) {
  return (
    <div className="page-grid">
      <div className="readonly-toolbar">
        <Link to="/" className="readonly-toolbar-dashboard-link">
          Back to Task Dashboard
        </Link>
        <ActionButton
          label="View ChatEHR Raw Data"
          help={props.rawDataHelp}
          onClick={props.onViewChatRaw}
        />
      </div>
      {props.children}
      <ReadOnlyTextPanel title="Anesthetic Plan" text={props.planText} />
    </div>
  );
}
