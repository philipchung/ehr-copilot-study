import type { ReactNode } from "react";

import { formatBlockRange, humanizeAdminBlockPhase } from "../../../pageUtils";
import type { AdminCasesSearch } from "../workspace";
import type { BlockSummary } from "../../../api/admin";
import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";

export function AdminWorkspaceHeader(props: {
  badges?: ReactNode;
  blockButtonTestId?: string;
  onOpenBlockPicker: () => void;
  onOpenSelectedBlockHistory?: () => void;
  search: AdminCasesSearch;
  selectedBlock: BlockSummary | null;
  selectedBlockLabel: string;
  selectWorkspace: AdminCasesWorkspaceState["selectWorkspace"];
  selectWorkspaceView: AdminCasesWorkspaceState["selectWorkspaceView"];
  view: NonNullable<AdminCasesSearch["view"]>;
  workspace: NonNullable<AdminCasesSearch["workspace"]>;
}) {
  const blockRange = props.selectedBlock
    ? formatBlockRange(props.selectedBlock.start_at, props.selectedBlock.end_at)
    : "All block dates";
  const blockPhaseLabel = props.selectedBlock
    ? humanizeAdminBlockPhase({ phase: props.selectedBlock.phase })
    : props.search.block_scope === "phase" && props.search.block_phase
      ? humanizeAdminBlockPhase({ phase: props.search.block_phase })
      : "Mixed";
  const blockLabel =
    props.workspace === "planner"
      ? props.selectedBlockLabel
      : props.search.block_scope === "phase"
        ? blockPhaseLabel
        : props.search.block_scope === "all" || !props.selectedBlock
          ? "All blocks"
          : props.selectedBlockLabel;
  const blockSummary =
    props.search.block_scope === "phase" && !props.selectedBlock
      ? `${blockLabel} · Mixed blocks`
      : `${blockLabel} · ${blockPhaseLabel}`;
  const viewOptions =
    props.workspace === "planner"
      ? [
          { value: "task", label: "Task View" },
          { value: "rater", label: "Rater View" },
          { value: "matrix", label: "Matrix" },
        ]
      : [
          { value: "cases", label: "Case View" },
          { value: "task", label: "Task View" },
          { value: "rater", label: "Rater View" },
          { value: "matrix", label: "Matrix" },
        ];

  return (
    <div className="admin-workspace-header field-stack">
      <div className="admin-workspace-header-row">
        <div className="admin-workspace-header-controls">
          <div className="table-actions" role="tablist" aria-label="Cases workspace">
            <button
              type="button"
              className={props.workspace === "browse" ? "primary-button" : "ghost-button"}
              aria-pressed={props.workspace === "browse"}
              onClick={() => void props.selectWorkspace("browse")}
            >
              Browse
            </button>
            <button
              type="button"
              className={props.workspace === "planner" ? "primary-button" : "ghost-button"}
              aria-pressed={props.workspace === "planner"}
              onClick={() => void props.selectWorkspace("planner")}
            >
              Planner Studio
            </button>
          </div>
          <div className="assignment-inline-select table-toolbar-view-select">
            <select
              aria-label="Workspace view"
              value={props.view}
              onChange={(event) =>
                void props.selectWorkspaceView(
                  event.target.value as NonNullable<AdminCasesSearch["view"]>,
                )
              }
            >
              {viewOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="ghost-button table-summary-chip table-summary-chip-button table-block-chip"
            aria-label="Select Block"
            data-testid={props.blockButtonTestId}
            title={`${blockLabel} • ${blockRange} • ${blockPhaseLabel}`}
            onClick={props.onOpenBlockPicker}
          >
            <span className="panel-context-label">Block</span>
            <strong>{blockSummary}</strong>
          </button>
          <div className="table-summary-chip">
            <span className="panel-context-label">Range</span>
            <strong>{blockRange}</strong>
          </div>
          {props.selectedBlock && props.onOpenSelectedBlockHistory ? (
            <button
              type="button"
              className="ghost-button table-summary-chip table-summary-chip-button"
              aria-label="View block intake history"
              title="Open the block intake audit for case intake, block status, and planner input history."
              onClick={props.onOpenSelectedBlockHistory}
            >
              <span className="panel-context-label">History</span>
              <strong>Intake Audit</strong>
            </button>
          ) : null}
          {props.badges}
        </div>
      </div>
    </div>
  );
}
