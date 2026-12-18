import { TablePagination } from "../../../components/tables/TablePagination";
import { ASSIGNMENTS_BLOCK_HELP } from "../../../lifecycleHelp";
import type { AdminCasesSearch } from "../workspace";
import { AdminCasesWorkspaceToolbar } from "../components/AdminCasesWorkspaceToolbar";
import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";
import {
  type AssignmentFilterEntry,
  nextTaskWorkspaceStateForView,
} from "./derivedData";

export function TaskWorkspaceToolbarCard(props: {
  activeFilterEntries: AssignmentFilterEntry[];
  assignmentSubsetCases: number;
  assignmentTotalCases: number;
  filteredPreviewRowCount: number;
  hasActiveFilters: boolean;
  liveCurrentPage: number;
  livePageCount: number;
  livePageSize: number;
  liveTotalCount: number;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  navigateToWorkspace: AdminCasesWorkspaceState["navigateToWorkspace"];
  onOpenBlockPicker: () => void;
  search: AdminCasesSearch;
  selectedBlockLabel: string;
  selectedBlockRange: string;
  selectedBlockStatusLabel: string;
  view: NonNullable<AdminCasesSearch["view"]>;
}) {
  const clearToolbarFilters = () =>
    void props.navigateToWorkspace(
      {
        mode: props.mode,
        view: props.view,
        block_id: props.search.block_id,
        page: 1,
        sort_key: props.search.sort_key ?? "locked_at",
        sort_direction: props.search.sort_direction ?? "desc",
      },
      true,
    );

  const toolbarPagination =
    props.view === "task" ? (
      props.mode === "live" ? (
        <TablePagination
          compact
          currentPage={props.liveCurrentPage}
          pageSize={props.livePageSize}
          totalItems={props.liveTotalCount}
          onPrevious={() =>
            void props.navigateToWorkspace((current) => ({
              ...current,
              page: Math.max(1, (current.page ?? 1) - 1),
            }))
          }
          onNext={() =>
            void props.navigateToWorkspace((current) => ({
              ...current,
              page: Math.min(props.livePageCount, (current.page ?? 1) + 1),
            }))
          }
        />
      ) : (
        <TablePagination
          compact
          currentPage={1}
          pageSize={Math.max(1, props.filteredPreviewRowCount || 1)}
          totalItems={props.filteredPreviewRowCount}
          onPrevious={() => undefined}
          onNext={() => undefined}
        />
      )
    ) : (
      <span className="panel-context-label">
        {props.view === "matrix"
          ? "Matrix summary"
          : props.view === "rater"
            ? "Evaluator summary"
            : "Case View"}
      </span>
    );

  return (
    <div className="page-card page-card-fill compact-panel field-stack assignment-detail-card assignment-toolbar-card">
      <AdminCasesWorkspaceToolbar
        className="assignments-table-toolbar"
        view={props.view}
        selectedBlockLabel={props.selectedBlockLabel}
        selectedBlockRange={props.selectedBlockRange}
        selectedBlockStatusLabel={props.selectedBlockStatusLabel}
        blockHelp={ASSIGNMENTS_BLOCK_HELP}
        blockHelpLabel="Task workspace block help"
        blockButtonAriaLabel="Select Block"
        blockButtonTestId="assignments-toolbar-block-button"
        hideBlockButton
        hideViewSelect
        summaryChips={[
          { key: "total", label: "Total cases", value: props.assignmentTotalCases },
          { key: "subset", label: "Subset cases", value: props.assignmentSubsetCases },
        ]}
        activeFilterEntries={props.activeFilterEntries}
        onSelectView={(nextView) =>
          void props.navigateToWorkspace(
            (current) => nextTaskWorkspaceStateForView(current, nextView),
            true,
          )
        }
        onOpenBlockPicker={props.onOpenBlockPicker}
        onApplyFilterClear={(clear) =>
          void props.navigateToWorkspace((current) => ({ ...current, ...clear, page: 1 }), true)
        }
        clearActions={[
          {
            key: "clear-all",
            label: "Clear Filters",
            disabled: !props.hasActiveFilters,
            onClick: clearToolbarFilters,
          },
        ]}
        extraControls={
          props.mode === "live" ? (
            <div className="assignment-inline-select table-toolbar-view-select">
              <select
                aria-label="Admin action filter"
                value={props.search.admin_action ?? ""}
                onChange={(event) =>
                  void props.navigateToWorkspace((current) => ({
                    ...current,
                    admin_action:
                      (event.target.value as AdminCasesSearch["admin_action"] | "") || undefined,
                    page: 1,
                  }))
                }
              >
                <option value="">All admin actions</option>
                <option value="action_required">Action Required</option>
                <option value="needs_reassignment">Needs Assignment</option>
                <option value="assignment_concern_escalated">Assignment Concern Escalated</option>
                <option value="protocol_deviation">Protocol Deviation</option>
                <option value="no_action">No Action</option>
              </select>
            </div>
          ) : null
        }
        trailingContent={toolbarPagination}
      />
    </div>
  );
}
