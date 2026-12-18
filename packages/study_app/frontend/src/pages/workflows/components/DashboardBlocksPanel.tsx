import { type ReactNode, useMemo, useState } from "react";

import { HelpTip } from "../../../components/HelpTip";
import { ClockIcon } from "../../../components/Icons";
import { ResizableTableHeaderRow, useResizableColumns } from "../../../components/tables/ResizableDataTable";
import type { RaterDashboardResponse } from "../../../api/workflows";
import { BLOCKS_PANEL_HELP } from "../../../lifecycleHelp";
import {
  completionDetailLabel,
  completionTone,
  formatBlockRange,
  formatCompletionRatio,
  roleLabel,
} from "../../../pageUtils";

const DASHBOARD_ROLES = ["A", "B", "C", "D"] as const;

type DashboardBlock = RaterDashboardResponse["blocks"][number];
type DashboardOverallTotals = RaterDashboardResponse["overall_totals"];

function DashboardBlockStatusChips(props: { block: DashboardBlock }) {
  const { block } = props;
  return (
    <>
      {block.is_current_block ? (
        <span className="mini-status-pill active-block-pill">Current block</span>
      ) : null}
    </>
  );
}

function DashboardBlockPendingIndicator(props: { pending: number }) {
  if (props.pending <= 0) {
    return null;
  }

  const label = `${props.pending} pending ${props.pending === 1 ? "task" : "tasks"} in this block`;
  return (
    <span
      className="mini-status-pill pending-tasks-pill"
      title={label}
      aria-label={label}
    >
      <ClockIcon className="pending-tasks-pill-icon" />
      <span>{props.pending}</span>
    </span>
  );
}

function DashboardBlockMetricRows(props: {
  counts: DashboardBlock["counts"] | DashboardOverallTotals;
  showOverdue?: boolean;
}) {
  const showOverdue = props.showOverdue ?? true;
  return (
    <div className="dashboard-block-card-metrics">
      {DASHBOARD_ROLES.map((role) => (
        <div key={role} className="dashboard-block-card-metric-row">
          <span className="dashboard-block-card-metric-label">{roleLabel(role)}</span>
          <div
            className="dashboard-block-card-metric-value"
            title={completionDetailLabel(props.counts[role])}
          >
            <span
              className={`completion-metric ${completionTone(
                props.counts[role].completed,
                props.counts[role].pending,
              )}`}
            >
              {formatCompletionRatio(props.counts[role].completed, props.counts[role].pending)}
            </span>
            {showOverdue && props.counts[role].overdue > 0 ? (
              <span className="mini-status-pill overdue-pill">overdue</span>
            ) : null}
          </div>
        </div>
      ))}
      <div className="dashboard-block-card-metric-row dashboard-block-card-metric-row-total">
        <span className="dashboard-block-card-metric-label">Total</span>
        <div
          className="dashboard-block-card-metric-value"
          title={completionDetailLabel(props.counts.total)}
        >
          <span
            className={`completion-metric ${completionTone(
              props.counts.total.completed,
              props.counts.total.pending,
            )}`}
          >
            {formatCompletionRatio(props.counts.total.completed, props.counts.total.pending)}
          </span>
          {showOverdue && props.counts.total.overdue > 0 ? (
            <span className="mini-status-pill overdue-pill">overdue</span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function DashboardBlockCardDetails(props: {
  startAt?: string;
  endAt?: string;
  counts: DashboardBlock["counts"] | DashboardOverallTotals;
  showOverdue?: boolean;
  testId?: string;
}) {
  return (
    <div className="dashboard-block-card-details" data-testid={props.testId}>
      {props.startAt && props.endAt ? (
        <div className="panel-context-label">{formatBlockRange(props.startAt, props.endAt)}</div>
      ) : null}
      <DashboardBlockMetricRows counts={props.counts} showOverdue={props.showOverdue} />
    </div>
  );
}

export function DashboardBlocksPanel(props: {
  blocks: DashboardBlock[];
  overallTotals: DashboardOverallTotals;
  selectedBlockId: string | null;
  onSelectBlock: (blockId: string) => void;
  headerAction?: ReactNode;
}) {
  const [isOverallTotalExpanded, setIsOverallTotalExpanded] = useState(false);
  const columns = useMemo(
    () => [
      { key: "block", label: "Block" },
      { key: "range", label: "Range" },
      { key: "anes-a", label: "Anes-A" },
      { key: "anes-b", label: "Anes-B" },
      { key: "anes-c", label: "Anes-C" },
      { key: "anes-d", label: "Anes-D" },
      { key: "total", label: "Block Total Completed" },
    ],
    [],
  );
  const {
    widths: dashboardBlockWidths,
    tableWidthPercent: dashboardBlockTableWidthPercent,
    startResize: startDashboardBlockResize,
    resizeWithKeyboard: resizeDashboardBlockWithKeyboard,
  } = useResizableColumns([19, 14, 11, 11, 11, 11, 23], "study-app:table-widths:task-dashboard-blocks");
  const [dashboardBlockTableElement, setDashboardBlockTableElement] = useState<HTMLTableElement | null>(null);
  const selectedBlock =
    props.blocks.find((block) => block.id === props.selectedBlockId) ?? props.blocks[0] ?? null;

  return (
    <div
      className="page-card page-card-fill field-stack compact-home-card home-blocks-panel task-dashboard-card task-dashboard-blocks-card"
      data-tutorial-anchor="dashboard-blocks-panel"
    >
      <div className="panel-header-row">
        <div className="inline-help">
          <h3>Blocks</h3>
          <HelpTip text={BLOCKS_PANEL_HELP} label="Blocks panel help" />
        </div>
        {props.headerAction}
      </div>
      {!props.blocks.length ? <div className="panel-empty-state">No blocks available.</div> : null}
      <div className="dashboard-blocks-table-view">
        <table
          ref={setDashboardBlockTableElement}
          className="summary-table interactive-summary-table"
          data-testid="dashboard-blocks-table"
          style={{ width: `${dashboardBlockTableWidthPercent}%` }}
        >
          <ResizableTableHeaderRow
            columns={columns}
            widths={dashboardBlockWidths}
            tableElement={dashboardBlockTableElement}
            startResize={startDashboardBlockResize}
            resizeWithKeyboard={resizeDashboardBlockWithKeyboard}
            resizeHandleTabIndex={-1}
          />
          <tbody>
            {props.blocks.map((row, rowIndex) => {
              const isSelected = row.id === selectedBlock?.id;
              return (
                <tr
                  key={row.id}
                  className={["summary-row-selectable", isSelected ? "selected-row" : ""]
                    .filter(Boolean)
                    .join(" ")}
                  data-dashboard-nav-item="block"
                  data-dashboard-nav-section="blocks"
                  data-dashboard-nav-index={rowIndex}
                  data-dashboard-nav-selected={isSelected}
                  data-testid={`dashboard-block-row-${row.id}`}
                  aria-selected={isSelected}
                  tabIndex={isSelected ? 0 : -1}
                  onClick={() => props.onSelectBlock(row.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      props.onSelectBlock(row.id);
                    }
                  }}
                >
                  <td>
                    <div className="block-cell">
                      <span>{row.display_label}</span>
                      <DashboardBlockStatusChips block={row} />
                      <DashboardBlockPendingIndicator pending={row.counts.total.pending} />
                    </div>
                  </td>
                  <td>{formatBlockRange(row.start_at, row.end_at)}</td>
                  {DASHBOARD_ROLES.map((role) => (
                    <td key={role}>
                      <span
                        className={`completion-metric ${completionTone(
                          row.counts[role].completed,
                          row.counts[role].pending,
                        )}`}
                        title={completionDetailLabel(row.counts[role])}
                      >
                        {formatCompletionRatio(
                          row.counts[role].completed,
                          row.counts[role].pending,
                        )}
                      </span>
                      {row.counts[role].overdue > 0 ? (
                        <span className="mini-status-pill overdue-pill">overdue</span>
                      ) : null}
                    </td>
                  ))}
                  <td>
                    <span
                      className={`completion-metric ${completionTone(
                        row.counts.total.completed,
                        row.counts.total.pending,
                      )}`}
                      title={completionDetailLabel(row.counts.total)}
                    >
                      {formatCompletionRatio(
                        row.counts.total.completed,
                        row.counts.total.pending,
                      )}
                    </span>
                    {row.counts.total.overdue > 0 ? (
                      <span className="mini-status-pill overdue-pill">overdue</span>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr
              className="summary-total-row dashboard-block-overall-total-row"
              data-testid="dashboard-block-overall-total-row"
            >
              <td>Overall Total</td>
              <td>All Blocks</td>
              {DASHBOARD_ROLES.map((role) => (
                <td key={role}>
                  <span
                    className={`completion-metric ${completionTone(
                      props.overallTotals[role].completed,
                      props.overallTotals[role].pending,
                    )}`}
                    title={completionDetailLabel(props.overallTotals[role])}
                  >
                  {formatCompletionRatio(
                    props.overallTotals[role].completed,
                    props.overallTotals[role].pending,
                  )}
                </span>
                </td>
              ))}
              <td>
                <span
                  className={`completion-metric ${completionTone(
                    props.overallTotals.total.completed,
                    props.overallTotals.total.pending,
                  )}`}
                  title={completionDetailLabel(props.overallTotals.total)}
                >
                  {formatCompletionRatio(
                    props.overallTotals.total.completed,
                    props.overallTotals.total.pending,
                  )}
                </span>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div className="dashboard-blocks-card-view" data-testid="dashboard-blocks-card-view">
        {props.blocks.map((block, rowIndex) => {
          const isSelected = block.id === selectedBlock?.id;
          return (
            <button
              key={block.id}
              type="button"
              className={`dashboard-block-card${isSelected ? " is-selected" : ""}`}
              data-dashboard-nav-item="block"
              data-dashboard-nav-section="blocks"
              data-dashboard-nav-index={rowIndex}
              data-dashboard-nav-selected={isSelected}
              data-testid={`dashboard-block-card-${block.id}`}
              aria-pressed={isSelected}
              aria-expanded={isSelected}
              tabIndex={isSelected ? 0 : -1}
              onClick={() => props.onSelectBlock(block.id)}
            >
              <div className="dashboard-block-card-header">
                <div className="dashboard-block-card-title-row">
                  <strong>{block.display_label}</strong>
                  <DashboardBlockStatusChips block={block} />
                  <DashboardBlockPendingIndicator pending={block.counts.total.pending} />
                </div>
              </div>
              {isSelected ? (
                <DashboardBlockCardDetails
                  startAt={block.start_at}
                  endAt={block.end_at}
                  counts={block.counts}
                  testId={`dashboard-block-card-details-${block.id}`}
                />
              ) : null}
            </button>
          );
        })}
        <button
          type="button"
          className="dashboard-block-card dashboard-block-summary-card"
          data-testid="dashboard-block-overall-total-card"
          aria-expanded={isOverallTotalExpanded}
          onClick={() => setIsOverallTotalExpanded((value) => !value)}
        >
          <div className="dashboard-block-card-header">
            <div className="dashboard-block-card-title-row">
              <strong>Overall Total</strong>
            </div>
            <span className={`dashboard-block-card-toggle${isOverallTotalExpanded ? " is-expanded" : ""}`} aria-hidden="true" />
          </div>
          {isOverallTotalExpanded ? (
            <DashboardBlockCardDetails
              counts={props.overallTotals}
              showOverdue={false}
              testId="dashboard-block-overall-total-details"
            />
          ) : null}
        </button>
      </div>
    </div>
  );
}
