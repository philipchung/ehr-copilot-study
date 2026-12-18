import { type MutableRefObject, type ReactNode, useCallback, useMemo } from "react";

import type {
  AdminCaseActionFilterValue,
  AdminCaseSortKey,
  AdminCasesSearch,
} from "../workspace";
import type { AdminWorkspaceCaseListItem } from "../../../api/admin";
import { FieldLabel, InlineHelpLabel } from "../../../components/common/PageScaffold";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import {
  type FrozenSplitColumn,
  AdminFrozenSplitTable,
} from "../../../components/tables/AdminFrozenSplitTable";
import { AdminLifecycleChip } from "../../../components/admin/AdminLifecycleChip";
import {
  CASE_STATUS_FILTER_HELP,
  CURRENT_EVALUATOR_HELP,
  PLANNED_EVALUATOR_HELP,
  SUBSET_SELECTED_HELP,
  TASK_STATUS_FILTER_HELP,
} from "../../../lifecycleHelp";
import { formatDateLabel } from "../../../pageUtils";
import {
  AdminCaseTaskLinkCell,
  ROLE_ASSIGNEE_SEARCH_KEY,
  ROLE_STATUS_SEARCH_KEY,
  buildAdminCaseLifecycleActionDisplay,
  buildAdminCaseStatusBadge,
  buildAdminReturnHref,
  buildAdminSubsetBadge,
  buildAnesAEvalDisplay,
  buildChartReviewPlanCreationDisplay,
  buildRoleEvalDisplay,
  humanizeAdminActionStatus,
} from "../adminPageHelpers";
import type { AdminCasesExplorerState } from "./useAdminCasesExplorer";

type AdminCasesExplorerTableProps = {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  search: AdminCasesSearch;
  explorer: AdminCasesExplorerState;
  casesSessionState: AdminCasesSearch;
  highlightedCaseId: string | null;
  selectedCaseId: string | undefined;
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  renderToolbar: ReactNode;
  onToggleSort: (nextKey: AdminCaseSortKey) => void;
  onApplyFilter: (next: Partial<AdminCasesSearch>) => void;
  onToggleFocusedCase: (caseId: string) => void;
};

const ADMIN_ACTION_OPTIONS: Array<{
  value: AdminCaseActionFilterValue;
  label: string;
}> = [
  { value: "action_required", label: "Action Required" },
  { value: "needs_reassignment", label: "Needs Assignment" },
  { value: "assignment_concern_escalated", label: "Assignment Concern Escalated" },
  { value: "protocol_deviation", label: "Protocol Deviation" },
  { value: "multiple", label: "Multiple" },
  { value: "no_action", label: "No Action" },
];

export function AdminCasesExplorerTable(props: AdminCasesExplorerTableProps) {
  const {
    mode,
    search,
    explorer,
    casesSessionState,
    highlightedCaseId,
    selectedCaseId,
    rowRefs,
    renderToolbar,
    onToggleSort,
    onApplyFilter,
    onToggleFocusedCase,
  } = props;
  const sortKey = (search.sort_key ?? "procedure_date") as AdminCaseSortKey;
  const sortDirection = search.sort_direction ?? "desc";
  const phaseBlockFilterActive =
    search.block_scope === "phase" && Boolean(search.block_phase);
  const phaseBlockFilterLabel =
    explorer.filter_options.block_phases.find((option) => option.value === search.block_phase)
      ?.label ?? "Selected phase";

  const columnFilterLabel = useCallback(
    (
      role: "A" | "B" | "C" | "D",
      label: string,
      options?: { includeAssignee?: boolean },
    ) => {
      const statusKey = ROLE_STATUS_SEARCH_KEY[role];
      const assigneeKey = ROLE_ASSIGNEE_SEARCH_KEY[role];
      const includeAssignee = options?.includeAssignee ?? false;
      const assigneeStateLabel = mode === "preview" && role !== "A" ? "Planned" : "Current";
      const assigneeFieldLabel = `${assigneeStateLabel} evaluator`;
      const assigneeHelp =
        assigneeStateLabel === "Planned" ? PLANNED_EVALUATOR_HELP : CURRENT_EVALUATOR_HELP;
      return (
        <HeaderFilterMenu
          label={label}
          active={Boolean(search[statusKey]) || (includeAssignee && Boolean(search[assigneeKey]))}
        >
          <div className="field-stack">
            <label className="field-stack">
              <FieldLabel label={`${label} status`} help={TASK_STATUS_FILTER_HELP} />
              <select
                aria-label={`Filter cases by ${label} status`}
                value={(search[statusKey] as string | undefined) ?? ""}
                onChange={(event) =>
                  onApplyFilter({
                    [statusKey]: event.target.value || undefined,
                  } as Partial<AdminCasesSearch>)
                }
              >
                <option value="">All task statuses</option>
                {(explorer.filter_options.task_statuses_by_role[role] ?? []).map((status) => (
                  <option key={`${role}-status-${status.value}`} value={status.value}>
                    {status.label}
                  </option>
                ))}
              </select>
            </label>
            {includeAssignee ? (
              <label className="field-stack">
                <FieldLabel label={assigneeFieldLabel} help={assigneeHelp} />
                <select
                  aria-label={`Filter cases by ${label} ${assigneeFieldLabel.toLowerCase()}`}
                  value={(search[assigneeKey] as string | undefined) ?? ""}
                  onChange={(event) =>
                    onApplyFilter({
                      [assigneeKey]: event.target.value || undefined,
                    } as Partial<AdminCasesSearch>)
                  }
                >
                  <option value="">All {assigneeFieldLabel.toLowerCase()}s</option>
                  <option value="unassigned">Unassigned</option>
                  {(explorer.filter_options.assignees_by_role[role] ?? []).map((assignee) => (
                    <option key={`${role}-assignee-${assignee.value}`} value={assignee.value}>
                      {assignee.label}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>
        </HeaderFilterMenu>
      );
    },
    [explorer.filter_options.assignees_by_role, explorer.filter_options.task_statuses_by_role, mode, onApplyFilter, search],
  );

  const roleEvaluationLabel = useCallback(
    (role: "B" | "C" | "D") =>
      `${mode === "preview" ? "Planned" : "Current"} Anes-${role} Evaluation`,
    [mode],
  );

  const columns = useMemo<FrozenSplitColumn<AdminWorkspaceCaseListItem>[]>(() => [
    {
      key: "case_id",
      header: (
        <HeaderFilterMenu label="Case ID" active={Boolean(search.search)}>
          <label className="field-stack">
            <span className="panel-context-label">Search case ID, MRN, or procedure</span>
            <input
              aria-label="Filter cases by case search"
              value={search.search ?? ""}
              onChange={(event) =>
                onApplyFilter({
                  search: event.target.value || undefined,
                })
              }
              placeholder="Search case ID, MRN, or procedure"
            />
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => (
        <div className="field-stack">
          <strong className="case-id-cell">{row.case_id}</strong>
          <span className="panel-context-label">{row.patient_mrn}</span>
        </div>
      ),
      initialWidthPx: 148,
      minWidthPx: 128,
      pinned: true,
    },
    {
      key: "block_label",
      header: (
        <HeaderFilterMenu
          label="Assignment Block"
          active={
            (search.block_scope === "block" && Boolean(search.block_id)) ||
            phaseBlockFilterActive
          }
        >
          <label className="field-stack">
            <span className="panel-context-label">Assignment block</span>
            <select
              aria-label="Filter cases by block"
              value={phaseBlockFilterActive ? "__phase_scope__" : (search.block_id ?? "")}
              onChange={(event) => {
                if (event.target.value === "__phase_scope__") {
                  return;
                }
                onApplyFilter({
                  block_scope: event.target.value ? "block" : "all",
                  block_id: event.target.value || undefined,
                  block_phase: undefined,
                });
              }}
            >
              <option value="">All blocks</option>
              {phaseBlockFilterActive ? (
                <option value="__phase_scope__">Phase: {phaseBlockFilterLabel}</option>
              ) : null}
              {explorer.filter_options.blocks.map((block) => (
                <option key={block.value} value={block.value}>
                  {block.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => (
        <div className="field-stack">
          <strong>{row.assignment_block_label ?? row.block_label ?? "Unblocked"}</strong>
          {row.is_carry_forward ? (
            <span className="panel-context-label">
              Carry-forward from {row.accrual_block_label ?? "Unblocked"}
            </span>
          ) : null}
        </div>
      ),
      initialWidthPx: 168,
      minWidthPx: 148,
      pinned: true,
      resizeLabel: "Assignment Block",
    },
    {
      key: "procedure_date",
      header: (
        <button
          type="button"
          className="sortable-header-button"
          onClick={() => onToggleSort("procedure_date")}
        >
          Procedure date
          {sortKey === "procedure_date" ? ` (${sortDirection})` : ""}
        </button>
      ),
      cell: (row) => formatDateLabel(row.procedure_date),
      initialWidthPx: 176,
      minWidthPx: 156,
      resizeLabel: "Procedure date",
    },
    {
      key: "surgical_specialty",
      header: (
        <HeaderFilterMenu label="Specialty" active={Boolean(search.specialty)}>
          <label className="field-stack">
            <span className="panel-context-label">Specialty</span>
            <select
              aria-label="Filter cases by specialty"
              value={search.specialty ?? ""}
              onChange={(event) =>
                onApplyFilter({
                  specialty: event.target.value || undefined,
                })
              }
            >
              <option value="">All specialties</option>
              {explorer.filter_options.specialties.map((specialty) => (
                <option key={specialty.value} value={specialty.value}>
                  {specialty.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => row.surgical_specialty,
      initialWidthPx: 176,
      minWidthPx: 150,
      resizeLabel: "Specialty",
    },
    {
      key: "procedure_name",
      header: (
        <button
          type="button"
          className="sortable-header-button"
          onClick={() => onToggleSort("procedure_name")}
        >
          Procedure
          {sortKey === "procedure_name" ? ` (${sortDirection})` : ""}
        </button>
      ),
      cell: (row) => row.procedure_name,
      initialWidthPx: 220,
      minWidthPx: 180,
      resizeLabel: "Procedure",
    },
    {
      key: "case_status",
      header: (
        <HeaderFilterMenu
          label="Case status"
          active={Boolean(search.case_status)}
          triggerContent={
            <InlineHelpLabel
              label="Case status"
              help={CASE_STATUS_FILTER_HELP}
              helpLabel="Case status filter help"
            />
          }
        >
          <label className="field-stack">
            <FieldLabel label="Case status" help={CASE_STATUS_FILTER_HELP} />
            <select
              aria-label="Filter cases by case status"
              value={search.case_status ?? ""}
              onChange={(event) =>
                onApplyFilter({
                  case_status:
                    (event.target.value as AdminCasesSearch["case_status"] | "") || undefined,
                })
              }
            >
              <option value="">All case statuses</option>
              {explorer.filter_options.case_statuses.map((status) => (
                <option key={status.value} value={status.value}>
                  {status.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => <AdminLifecycleChip {...buildAdminCaseStatusBadge(row.case_status)} />,
      initialWidthPx: 138,
      minWidthPx: 126,
      resizeLabel: "Case status",
    },
    {
      key: "subset_selected",
      header: (
        <HeaderFilterMenu
          label="Subset"
          active={Boolean(search.subset_state && search.subset_state !== "all")}
          triggerContent={
            <InlineHelpLabel
              label="Subset"
              help={SUBSET_SELECTED_HELP}
              helpLabel="Subset filter help"
            />
          }
        >
          <label className="field-stack">
            <FieldLabel label="Subset" help={SUBSET_SELECTED_HELP} />
            <select
              aria-label="Filter cases by subset state"
              value={search.subset_state === "all" ? "" : (search.subset_state ?? "")}
              onChange={(event) =>
                onApplyFilter({
                  subset_state:
                    (event.target.value as AdminCasesSearch["subset_state"] | "") || "all",
                })
              }
            >
              <option value="">All subset states</option>
              <option value="pending">Pending</option>
              <option value="yes">Yes</option>
              <option value="no">No</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => <AdminLifecycleChip {...buildAdminSubsetBadge(row.subset_selected)} />,
      initialWidthPx: 112,
      minWidthPx: 98,
      resizeLabel: "Subset",
    },
    {
      key: "admin_action",
      header: (
        <HeaderFilterMenu label="Admin Action" active={Boolean(search.admin_action)}>
          <label className="field-stack">
            <span className="panel-context-label">Admin action</span>
            <select
              aria-label="Filter cases by admin action"
              value={search.admin_action ?? ""}
              onChange={(event) =>
                onApplyFilter({
                  admin_action:
                    (event.target.value as AdminCaseActionFilterValue | "") || undefined,
                })
              }
            >
              <option value="">All cases</option>
              {ADMIN_ACTION_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => {
        const adminActionDisplay = buildAdminCaseLifecycleActionDisplay(row);
        return (
          <div className="field-stack">
            <AdminLifecycleChip {...adminActionDisplay.badge} />
            {adminActionDisplay.reasons.length ? (
              <span className="panel-context-label">
                {adminActionDisplay.reasons.join(" · ")}
              </span>
            ) : null}
          </div>
        );
      },
      initialWidthPx: 164,
      minWidthPx: 140,
      resizeLabel: "Admin Action",
    },
    {
      key: "chart_review_plan_creation",
      header: columnFilterLabel("A", "Chart Review & Plan Creation", { includeAssignee: true }),
      cell: (row) => (
        <AdminCaseTaskLinkCell
          display={{
            ...buildChartReviewPlanCreationDisplay(row),
            returnHref: buildAdminReturnHref("/admin/cases", {
              ...casesSessionState,
              focus_case_id: row.case_id,
            }),
          }}
          showActions={false}
        />
      ),
      initialWidthPx: 160,
      minWidthPx: 140,
      resizeLabel: "Chart Review & Plan Creation",
    },
    {
      key: "anes_a_eval",
      header: columnFilterLabel("A", "Anes-A Evaluation", { includeAssignee: true }),
      cell: (row) => (
        <AdminCaseTaskLinkCell
          display={{
            ...buildAnesAEvalDisplay(row),
            returnHref: buildAdminReturnHref("/admin/cases", {
              ...casesSessionState,
              focus_case_id: row.case_id,
            }),
          }}
          showActions={false}
        />
      ),
      initialWidthPx: 160,
      minWidthPx: 140,
      resizeLabel: "Anes-A Evaluation",
    },
    {
      key: "anes_b_eval",
      header: columnFilterLabel("B", roleEvaluationLabel("B"), { includeAssignee: true }),
      cell: (row) => (
        <AdminCaseTaskLinkCell
          display={{
            ...buildRoleEvalDisplay(row, "B", { mode }),
            returnHref: buildAdminReturnHref("/admin/cases", {
              ...casesSessionState,
              focus_case_id: row.case_id,
            }),
          }}
          showActions={false}
        />
      ),
      initialWidthPx: 170,
      minWidthPx: 148,
      resizeLabel: roleEvaluationLabel("B"),
    },
    {
      key: "anes_c_eval",
      header: columnFilterLabel("C", roleEvaluationLabel("C"), { includeAssignee: true }),
      cell: (row) => (
        <AdminCaseTaskLinkCell
          display={{
            ...buildRoleEvalDisplay(row, "C", { mode }),
            returnHref: buildAdminReturnHref("/admin/cases", {
              ...casesSessionState,
              focus_case_id: row.case_id,
            }),
          }}
          showActions={false}
        />
      ),
      initialWidthPx: 170,
      minWidthPx: 148,
      resizeLabel: roleEvaluationLabel("C"),
    },
    {
      key: "anes_d_eval",
      header: columnFilterLabel("D", roleEvaluationLabel("D"), { includeAssignee: true }),
      cell: (row) => (
        <AdminCaseTaskLinkCell
          display={{
            ...buildRoleEvalDisplay(row, "D", { mode }),
            returnHref: buildAdminReturnHref("/admin/cases", {
              ...casesSessionState,
              focus_case_id: row.case_id,
            }),
          }}
          showActions={false}
        />
      ),
      initialWidthPx: 170,
      minWidthPx: 148,
      resizeLabel: roleEvaluationLabel("D"),
    },
  ], [
    casesSessionState,
    columnFilterLabel,
    explorer.filter_options.block_phases,
    explorer.filter_options.blocks,
    explorer.filter_options.case_statuses,
    explorer.filter_options.specialties,
    mode,
    onApplyFilter,
    onToggleSort,
    phaseBlockFilterActive,
    phaseBlockFilterLabel,
    roleEvaluationLabel,
    search,
    sortDirection,
    sortKey,
  ]);

  const getRowKey = useCallback((row: AdminWorkspaceCaseListItem) => row.case_id, []);
  const handleRowClick = useCallback(
    (row: AdminWorkspaceCaseListItem) => onToggleFocusedCase(row.case_id),
    [onToggleFocusedCase],
  );
  const setRowRef = useCallback(
    (rowKey: string, node: HTMLElement | null) => {
      rowRefs.current[rowKey] = node;
    },
    [rowRefs],
  );

  return (
    <AdminFrozenSplitTable
      ariaLabel="Admin cases table"
      className="summary-table admin-review-table assignment-detail-table admin-case-table"
      columns={columns}
      desktopMinWidth={1100}
      emptyState="No cases match the current filters."
      getRowKey={getRowKey}
      highlightedRowKey={highlightedCaseId}
      onRowClick={handleRowClick}
      renderToolbar={renderToolbar}
      rows={explorer.items}
      selectedRowKey={selectedCaseId ?? null}
      setRowRef={setRowRef}
      storageKey="study-app:table-widths:admin-cases"
    />
  );
}
