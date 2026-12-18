import type { MutableRefObject } from "react";

import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import { ResizableDataTable } from "../../../components/tables/ResizableDataTable";
import { TablePagination } from "../../../components/tables/TablePagination";
import { formatDateTimeLabel } from "../../../pageUtils";
import type { AdminOperationsSearch } from "../workspace";
import { AppliedFiltersMenu, type ActiveFilterEntry } from "./AppliedFiltersMenu";
import {
  buildOperationsSummary,
  humanizeOperationsJobType,
  humanizeOperationsJobTypeValue,
  humanizeOperationsStatusValue,
  humanizeOperationsStatus,
} from "./operationsDisplay";
import type { AdminOperationsExplorerState } from "./useAdminOperationsExplorerState";

type OperationsExplorerTableProps = {
  activeFilterEntries: ActiveFilterEntry[];
  feed: AdminOperationsExplorerState["feed"];
  hasActiveFilters: boolean;
  highlightedRowKey: string | null;
  onApplyFilter: (next: Partial<AdminOperationsSearch>) => void;
  onClearAllFilters: () => void;
  onNavigatePage: (direction: "next" | "previous") => void;
  onToggleFocusedRow: AdminOperationsExplorerState["toggleFocusedRow"];
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  search: AdminOperationsExplorerState["search"];
  selectedRowKey: string | null;
  toolbarRef: (node: HTMLDivElement | null) => void;
};

export function OperationsExplorerTable(props: OperationsExplorerTableProps) {
  return (
    <>
      <div
        ref={props.toolbarRef}
        className="admin-table-toolbar admin-sticky-table-toolbar admin-operations-toolbar"
      >
        <div className="admin-table-toolbar-primary">
          <div className="table-summary-chip admin-operations-toolbar-chip">
            <span className="panel-context-label">Operations</span>
            <strong>{props.feed.total} records</strong>
          </div>
          <HeaderFilterMenu
            label="Search"
            active={Boolean(props.search.search)}
            align="start"
            triggerClassName="admin-operations-toolbar-filter"
            triggerContent={
              <>
                <span className="panel-context-label">Search</span>
                <strong>{props.search.search?.trim() || "All records"}</strong>
              </>
            }
          >
            <label className="field-stack">
              <span className="panel-context-label">Search operations</span>
              <input
                aria-label="Search operations feed"
                value={props.search.search ?? ""}
                onChange={(event) =>
                  props.onApplyFilter({
                    search: event.target.value || undefined,
                  })
                }
                placeholder="Search job, output, error, hash, or source"
              />
            </label>
          </HeaderFilterMenu>
          <AppliedFiltersMenu
            active={props.hasActiveFilters}
            entries={props.activeFilterEntries}
            onClearAll={props.onClearAllFilters}
            onClearFilter={props.onApplyFilter}
          />
        </div>
        <div className="admin-table-toolbar-trailing">
          <TablePagination
            currentPage={props.feed.page}
            pageSize={props.feed.page_size}
            totalItems={props.feed.total}
            onPrevious={() => props.onNavigatePage("previous")}
            onNext={() => props.onNavigatePage("next")}
            compact
          />
        </div>
      </div>
      <ResizableDataTable
        className="summary-table admin-review-table assignment-detail-table admin-operations-table"
        initialWidths={[14, 20, 12, 12, 20, 14, 16]}
        storageKey="study-app:table-widths:admin-operations"
        columns={[
          { key: "occurred_at", label: "Time" },
          {
            key: "job_type",
            label: (
              <HeaderFilterMenu
                label="Job"
                active={Boolean(props.search.job_type)}
                triggerClassName="admin-operations-header-filter"
              >
                <label className="field-stack">
                  <span className="panel-context-label">Job</span>
                  <select
                    aria-label="Filter operations by job type"
                    value={props.search.job_type ?? ""}
                    onChange={(event) =>
                      props.onApplyFilter({
                        job_type: event.target.value || undefined,
                      })
                    }
                  >
                    <option value="">All jobs</option>
                    {props.feed.filter_options.job_types.map((jobType) => (
                      <option key={jobType} value={jobType}>
                        {humanizeOperationsJobTypeValue(jobType)}
                      </option>
                    ))}
                  </select>
                </label>
              </HeaderFilterMenu>
            ),
            className: "admin-operations-header-cell",
          },
          {
            key: "status",
            label: (
              <HeaderFilterMenu
                label="Status"
                active={Boolean(props.search.status)}
                triggerClassName="admin-operations-header-filter"
              >
                <label className="field-stack">
                  <span className="panel-context-label">Status</span>
                  <select
                    aria-label="Filter operations by status"
                    value={props.search.status ?? ""}
                    onChange={(event) =>
                      props.onApplyFilter({
                        status: event.target.value || undefined,
                      })
                    }
                  >
                    <option value="">All statuses</option>
                    {props.feed.filter_options.statuses.map((status) => (
                      <option key={status} value={status}>
                        {humanizeOperationsStatusValue(status)}
                      </option>
                    ))}
                  </select>
                </label>
              </HeaderFilterMenu>
            ),
            className: "admin-operations-header-cell",
          },
          {
            key: "source",
            label: (
              <HeaderFilterMenu
                label="Source"
                active={Boolean(props.search.source)}
                triggerClassName="admin-operations-header-filter"
              >
                <label className="field-stack">
                  <span className="panel-context-label">Source</span>
                  <select
                    aria-label="Filter operations by source"
                    value={props.search.source ?? ""}
                    onChange={(event) =>
                      props.onApplyFilter({
                        source: event.target.value || undefined,
                      })
                    }
                  >
                    <option value="">All sources</option>
                    {props.feed.filter_options.sources.map((source) => (
                      <option key={source} value={source}>
                        {source}
                      </option>
                    ))}
                  </select>
                </label>
              </HeaderFilterMenu>
            ),
            className: "admin-operations-header-cell",
          },
          { key: "summary", label: "Output" },
          { key: "finished_at", label: "Completed" },
          { key: "error_text", label: "Error" },
        ]}
      >
        {props.feed.items.length ? (
          props.feed.items.map((row) => {
            const rowClassName = [
              "admin-operations-row",
              props.highlightedRowKey === row.row_key ? "table-row-highlight" : "",
              props.selectedRowKey === row.row_key ? "selected-case-row" : "",
            ]
              .filter(Boolean)
              .join(" ");
            return (
              <tr
                key={row.row_key}
                role="row"
                tabIndex={0}
                data-row-id={row.row_key}
                data-testid={`operations-row-${row.row_key.replace(":", "-")}`}
                className={rowClassName}
                ref={(node) => {
                  props.rowRefs.current[row.row_key] = node;
                }}
                onClick={() => props.onToggleFocusedRow(row)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    props.onToggleFocusedRow(row);
                  }
                }}
              >
                <td>{formatDateTimeLabel(row.occurred_at)}</td>
                <td>{humanizeOperationsJobType(row)}</td>
                <td>{humanizeOperationsStatus(row)}</td>
                <td>{row.source ?? "—"}</td>
                <td>{buildOperationsSummary(row)}</td>
                <td>{formatDateTimeLabel(row.finished_at)}</td>
                <td>{row.error_text ?? "—"}</td>
              </tr>
            );
          })
        ) : (
          <tr>
            <td colSpan={7}>
              <span className="panel-context-label">No operations match the current filters.</span>
            </td>
          </tr>
        )}
      </ResizableDataTable>
    </>
  );
}
