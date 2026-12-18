import { type MutableRefObject, useCallback, useMemo } from "react";

import type { AdminAssignmentPlan } from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { FieldLabel } from "../../../components/common/PageScaffold";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import {
  type FrozenSplitColumn,
  AdminFrozenSplitTable,
} from "../../../components/tables/AdminFrozenSplitTable";
import {
  ASSIGNMENTS_BLOCK_HELP,
  CANDIDATE_COUNT_HELP,
  CURRENT_EVALUATOR_HELP,
  DRAFT_CHANGE_HELP,
  PLANNED_EVALUATOR_HELP,
  SUBSET_SELECTED_HELP,
  TASK_ROLE_HELP,
  TASK_RESTRICTIONS_HELP,
  TASK_STATUS_FILTER_HELP,
} from "../../../lifecycleHelp";
import {
  formatDateLabel,
  humanizeCaseStatus,
  roleLabel,
  yesNoPendingLabel,
} from "../../../pageUtils";
import { countedTerm } from "../../../studyTerminology";
import type { NavigateToWorkspace, PreviewChangeValue } from "./derivedData";
import {
  currentCountLabel,
  humanizePreviewChange,
  humanizePreviewStatus,
  isNotApplicablePreviewTask,
  isMutablePreviewTask,
  previewAssigneeNeedsAssignment,
  previewAssigneeDisplayLabel,
  previewCandidateCountLabel,
  previewCandidateCountTitle,
  previewChangeTone,
  previewDisplayTaskId,
  previewFocusTaskId,
  previewRowRestrictionCount,
  previewRowRestrictionTitle,
  taskStatusTone,
} from "./derivedData";
import type { DraftIssueFocusState } from "./taskWorkspaceTypes";
import type { PreviewTaskRow } from "./taskWorkspaceTypes";

type PreviewMatrixRow = {
  userId: string;
  label: string;
  B: number;
  C: number;
  D: number;
  warnings: number;
  unassignable: number;
};

type PreviewRaterSummary = {
  userId: string;
  label: string;
  totalCount: number;
  byRole: {
    B: number;
    C: number;
    D: number;
  };
  unassignableCount: number;
};

type PreviewTaskSummary = {
  role: "B" | "C" | "D";
  label: string;
  totalCount: number;
  changedCount: number;
  unassignableCount: number;
};

const PREVIEW_MATRIX_ROLES = ["B", "C", "D"] as const;

function renderPreviewAssigneeCell(row: PreviewTaskRow, config: { planned: boolean }) {
  const label = previewAssigneeDisplayLabel(row, config);
  return previewAssigneeNeedsAssignment(row, config) ? (
    <span className="assignment-preview-needs-assignment">{label}</span>
  ) : (
    label
  );
}

export function PreviewPane(props: {
  activeDraftIssueScope: DraftIssueFocusState | null;
  filteredPreviewRows: PreviewTaskRow[];
  highlightedRowKey: string | null;
  navigateToWorkspace: NavigateToWorkspace;
  onClearDraftIssueFocus: () => void;
  onOpenConstraints: (row: PreviewTaskRow) => void;
  preview: AdminAssignmentPlan;
  previewCandidateOptions: string[];
  previewChangeOptions: Array<{ value: PreviewChangeValue; label: string }>;
  previewCurrentRaterOptions: Array<{ value: string; label: string }>;
  previewDateOptions: string[];
  previewMatrix: PreviewMatrixRow[];
  previewRaterOptions: Array<{ value: string; label: string }>;
  previewRaterSummaries: PreviewRaterSummary[];
  previewSpecialtyOptions: string[];
  previewStatusOptions: Array<{ value: string; label: string }>;
  previewTaskSummaries: PreviewTaskSummary[];
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  search: AdminCasesSearch;
  selectedBlockLabel: string;
  setBlockPickerOpen: (value: boolean) => void;
  toggleFocusedTask: (args: {
    caseId: string;
    role?: "B" | "C" | "D";
    taskId?: string | null;
  }) => void;
  view: NonNullable<AdminCasesSearch["view"]>;
  onSelectSummarySlice: (args: { raterUserId: string; role?: "B" | "C" | "D" }) => void;
}) {
  const {
    activeDraftIssueScope,
    filteredPreviewRows,
    highlightedRowKey,
    navigateToWorkspace,
    onClearDraftIssueFocus,
    onOpenConstraints,
    preview,
    previewCandidateOptions,
    previewChangeOptions,
    previewCurrentRaterOptions,
    previewDateOptions,
    previewMatrix,
    previewRaterOptions,
    previewRaterSummaries,
    previewSpecialtyOptions,
    previewStatusOptions,
    previewTaskSummaries,
    rowRefs,
    search,
    selectedBlockLabel,
    setBlockPickerOpen,
    toggleFocusedTask,
    view,
    onSelectSummarySlice,
  } = props;

  const getPreviewRowKey = useCallback(
    (row: PreviewTaskRow) => `preview:${previewFocusTaskId(row)}`,
    [],
  );
  const handlePreviewRowClick = useCallback(
    (row: PreviewTaskRow) =>
      toggleFocusedTask({
        caseId: row.case_id,
        role: row.role as "B" | "C" | "D",
        taskId: previewFocusTaskId(row),
      }),
    [toggleFocusedTask],
  );
  const setPreviewRowRef = useCallback(
    (rowKey: string, node: HTMLElement | null) => {
      rowRefs.current[rowKey] = node;
    },
    [rowRefs],
  );
  const previewRowClassName = useCallback(
    (row: PreviewTaskRow) => (row.is_changed_from_current ? "assignment-preview-row is-changed" : undefined),
    [],
  );

  const previewColumns = useMemo<FrozenSplitColumn<PreviewTaskRow>[]>(() => [
    {
      key: "case",
      header: "Case ID",
      cell: (row) => (
        <>
          <strong className="case-id-cell">{row.case_id}</strong>
          <div className="panel-context-label">{row.case_display_name}</div>
        </>
      ),
      initialWidthPx: 136,
      minWidthPx: 120,
      pinned: true,
      resizeLabel: "Case ID",
    },
    {
      key: "task_id",
      header: "Task ID",
      cell: (row) => (
        <>
          <span className="case-id-cell">{previewDisplayTaskId(row)}</span>
          <div className="panel-context-label">{humanizeCaseStatus(row.case_status)}</div>
        </>
      ),
      initialWidthPx: 128,
      minWidthPx: 112,
      pinned: true,
      resizeLabel: "Task ID",
    },
    {
      key: "block",
      header: (
        <HeaderFilterMenu label="Block" active={Boolean(search.block_id)}>
          <div className="field-stack">
            <span className="panel-context-label">{selectedBlockLabel}</span>
            <button type="button" className="ghost-button" onClick={() => setBlockPickerOpen(true)}>
              Choose block
            </button>
          </div>
        </HeaderFilterMenu>
      ),
      cell: () => selectedBlockLabel,
      initialWidthPx: 116,
      minWidthPx: 100,
      pinned: true,
      resizeLabel: "Block",
    },
    {
      key: "date",
      header: (
        <HeaderFilterMenu label="Procedure date" active={Boolean(search.procedure_date)}>
          <label className="field-stack">
            <span className="panel-context-label">Procedure date</span>
            <select
              aria-label="Filter planner procedure dates"
              value={search.procedure_date ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  procedure_date: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All dates</option>
              {previewDateOptions.map((label) => (
                <option key={label} value={label}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => formatDateLabel(row.procedure_date),
      initialWidthPx: 168,
      minWidthPx: 152,
      resizeLabel: "Procedure date",
    },
    {
      key: "specialty",
      header: (
        <HeaderFilterMenu label="Specialty" active={Boolean(search.specialty)}>
          <label className="field-stack">
            <span className="panel-context-label">Specialty</span>
            <select
              aria-label="Filter planner specialties"
              value={search.specialty ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  specialty: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All specialties</option>
              {previewSpecialtyOptions.map((specialty) => (
                <option key={specialty} value={specialty}>
                  {specialty}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => row.surgical_specialty,
      initialWidthPx: 150,
      minWidthPx: 140,
      resizeLabel: "Specialty",
    },
    {
      key: "procedure",
      header: (
        <HeaderFilterMenu label="Procedure" active={Boolean(search.procedure_query)}>
          <label className="field-stack">
            <span className="panel-context-label">Procedure text</span>
            <input
              aria-label="Filter planner procedures"
              value={search.procedure_query ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  procedure_query: event.target.value || undefined,
                  page: 1,
                }))
              }
            />
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => row.procedure_name,
      initialWidthPx: 188,
      minWidthPx: 168,
      resizeLabel: "Procedure",
    },
    {
      key: "subset",
      header: (
        <HeaderFilterMenu label="Subset" active={Boolean(search.subset_state)}>
          <label className="field-stack">
            <FieldLabel label="Subset selected" help={SUBSET_SELECTED_HELP} />
            <select
              aria-label="Filter planner subset states"
              value={search.subset_state ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  subset_state:
                    (event.target.value as AdminCasesSearch["subset_state"] | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All cases</option>
              <option value="yes">Yes</option>
              <option value="no">No</option>
              <option value="pending">Pending</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => yesNoPendingLabel(row.subset_selected),
      initialWidthPx: 108,
      minWidthPx: 96,
      resizeLabel: "Subset",
    },
    {
      key: "task",
      header: (
        <HeaderFilterMenu label="Task" active={Boolean(search.role)}>
          <label className="field-stack">
            <FieldLabel label="Task role" help={TASK_ROLE_HELP} />
            <select
              aria-label="Filter planner tasks"
              value={search.role ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  role: (event.target.value as "B" | "C" | "D" | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All tasks</option>
              <option value="B">Anes-B</option>
              <option value="C">Anes-C</option>
              <option value="D">Anes-D</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => <strong>{row.label}</strong>,
      initialWidthPx: 120,
      minWidthPx: 108,
      resizeLabel: "Task",
    },
    {
      key: "current",
      header: (
        <HeaderFilterMenu label="Current evaluator" active={Boolean(search.current_rater_user_id)}>
          <label className="field-stack">
            <FieldLabel label="Current evaluator" help={CURRENT_EVALUATOR_HELP} />
            <select
              aria-label="Filter current evaluators"
              value={search.current_rater_user_id ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  current_rater_user_id: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All current evaluators</option>
              {previewCurrentRaterOptions.map((rater) => (
                <option key={rater.value} value={rater.value}>
                  {rater.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => renderPreviewAssigneeCell(row, { planned: false }),
      initialWidthPx: 160,
      minWidthPx: 148,
      resizeLabel: "Current evaluator",
    },
    {
      key: "planned",
      header: (
        <HeaderFilterMenu label="Planned evaluator" active={Boolean(search.rater_user_id)}>
          <label className="field-stack">
            <FieldLabel label="Planned evaluator" help={PLANNED_EVALUATOR_HELP} />
            <select
              aria-label="Filter planned evaluators"
              value={search.rater_user_id ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  rater_user_id: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All planned evaluators</option>
              {previewRaterOptions.map((rater) => (
                <option key={rater.value} value={rater.value}>
                  {rater.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => renderPreviewAssigneeCell(row, { planned: true }),
      initialWidthPx: 168,
      minWidthPx: 156,
      resizeLabel: "Planned evaluator",
    },
    {
      key: "candidates",
      header: (
        <HeaderFilterMenu label="Candidates" active={Boolean(search.candidate_count)}>
          <label className="field-stack">
            <FieldLabel label="Candidate count" help={CANDIDATE_COUNT_HELP} />
            <select
              aria-label="Filter planner candidate counts"
              value={search.candidate_count ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  candidate_count: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All counts</option>
              {previewCandidateOptions.map((count) => (
                <option key={count} value={count}>
                  {count}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => (
        <span title={previewCandidateCountTitle(row)}>{previewCandidateCountLabel(row)}</span>
      ),
      initialWidthPx: 108,
      minWidthPx: 96,
      align: "end",
      resizeLabel: "Candidates",
    },
    {
      key: "restrictions",
      header: (
        <FieldLabel label="Anes-B/C/D Task Restrictions" help={TASK_RESTRICTIONS_HELP} />
      ),
      cell: (row) => {
        const count = previewRowRestrictionCount(row);
        const title = previewRowRestrictionTitle(row);
        if (isNotApplicablePreviewTask(row)) {
          return (
            <span className="panel-context-label" title={title}>
              --
            </span>
          );
        }
        if (!isMutablePreviewTask(row)) {
          return <span title={title}>{count ? `${count} blocked` : "Clear"}</span>;
        }
        return (
          <button
            type="button"
            className="ghost-button compact-action-button"
            title={title}
            onClick={(event) => {
              event.stopPropagation();
              onOpenConstraints(row);
            }}
          >
            {count ? `${count} blocked` : "Edit"}
          </button>
        );
      },
      initialWidthPx: 128,
      minWidthPx: 116,
      resizeLabel: "Anes-B/C/D Task Restrictions",
    },
    {
      key: "status",
      header: (
        <HeaderFilterMenu label="Status" active={Boolean(search.status)}>
          <label className="field-stack">
            <FieldLabel label="Task status" help={TASK_STATUS_FILTER_HELP} />
            <select
              aria-label="Filter planner statuses"
              value={search.status ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  status:
                    (event.target.value as AdminCasesSearch["status"] | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All statuses</option>
              {previewStatusOptions.map((status) => (
                <option key={status.value} value={status.value}>
                  {status.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => (
        <span className={`assignment-preview-status-badge status-${taskStatusTone(row.status)}`}>
          {humanizePreviewStatus(row.status)}
        </span>
      ),
      initialWidthPx: 126,
      minWidthPx: 110,
      resizeLabel: "Status",
    },
    {
      key: "changes",
      header: (
        <HeaderFilterMenu label="Change" active={Boolean(search.change)}>
          <label className="field-stack">
            <FieldLabel label="Change" help={DRAFT_CHANGE_HELP} />
            <select
              aria-label="Filter planner changes"
              value={search.change ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  change: (event.target.value as AdminCasesSearch["change"] | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All changes</option>
              {previewChangeOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (row) => (
        <span className={`assignment-preview-change-text status-${previewChangeTone(row)}`}>
          {humanizePreviewChange(row)}
        </span>
      ),
      initialWidthPx: 124,
      minWidthPx: 112,
      resizeLabel: "Change",
    },
  ], [
    navigateToWorkspace,
    previewCandidateOptions,
    previewChangeOptions,
    previewCurrentRaterOptions,
    previewDateOptions,
    onOpenConstraints,
    previewRaterOptions,
    previewSpecialtyOptions,
    previewStatusOptions,
    search,
    selectedBlockLabel,
    setBlockPickerOpen,
  ]);

  const previewMatrixColumns = useMemo<FrozenSplitColumn<PreviewMatrixRow>[]>(() => [
    {
      key: "evaluator",
      header: "Planned evaluator",
      cell: (row) => row.label,
      initialWidthPx: 180,
      minWidthPx: 160,
      pinned: true,
      resizeLabel: "Planned evaluator",
    },
    ...PREVIEW_MATRIX_ROLES.map(
      (role): FrozenSplitColumn<PreviewMatrixRow> => ({
        key: role,
        header: `Anes-${role}`,
        cell: (row) => (
          <button
            type="button"
            className="ghost-button"
            onClick={(event) => {
              event.stopPropagation();
              onSelectSummarySlice({ raterUserId: row.userId, role });
            }}
          >
            {currentCountLabel(row[role], "cases")}
          </button>
        ),
        initialWidthPx: 132,
        minWidthPx: 120,
        align: "center",
        resizeLabel: `Anes-${role}`,
      }),
    ),
    {
      key: "unassignable",
      header: "Unassignable",
      cell: (row) => row.unassignable,
      initialWidthPx: 132,
      minWidthPx: 118,
      align: "center",
      resizeLabel: "Unassignable",
    },
  ], [onSelectSummarySlice]);

  return (
    <>
      {view === "task" ? (
        <div className="page-card page-card-fill compact-panel field-stack assignment-detail-card admin-case-table-card">
          <div className="panel-header-row">
            <h3>Planner Studio · Task View</h3>
            <span className="panel-context-label">
              {filteredPreviewRows.length} of {preview.task_rows.length} task rows
            </span>
          </div>
          {activeDraftIssueScope ? (
            <div
              className="workflow-inline-notice admin-draft-issue-focus-banner"
              data-testid="draft-issue-focus-banner"
            >
              <div className="field-stack">
                <strong>{`Showing tasks for issue: ${activeDraftIssueScope.title}`}</strong>
                <span className="panel-context-label">
                  Assignment Planner filters are temporarily scoped to the affected tasks.
                </span>
              </div>
              <button
                type="button"
                className="ghost-button"
                onClick={onClearDraftIssueFocus}
              >
                Clear issue focus
              </button>
            </div>
          ) : null}
          <div className="panel-context-label">
            Select a row to inspect the case, review task restrictions, or open the workflow.
          </div>
          <AdminFrozenSplitTable
            ariaLabel="Selected-plan task detail table"
            className="summary-table admin-review-table assignment-detail-table"
            columns={previewColumns}
            emptyState="No selected-plan tasks match the current filters."
            getRowKey={getPreviewRowKey}
            highlightedRowKey={highlightedRowKey}
            onRowClick={handlePreviewRowClick}
            rowClassName={previewRowClassName}
            rows={filteredPreviewRows}
            selectedRowKey={search.focus_task_id ? `preview:${search.focus_task_id}` : null}
            setRowRef={setPreviewRowRef}
            storageKey="study-app:table-widths:assignments-preview"
          />
        </div>
      ) : (
        <div
          className={`page-card page-card-fill compact-panel field-stack${view === "matrix" ? " admin-case-table-card" : ""}`}
        >
          <div className="panel-header-row">
            <h3>
              {view === "matrix"
                ? "Planner Studio Matrix"
                : view === "rater"
                  ? "Planner Studio by Planned Evaluator"
                  : "Planner Studio by Task"}
            </h3>
            <span className="panel-context-label">
              {view === "matrix"
                ? "Click a cell to inspect that planned-evaluator role slice."
                : view === "rater"
                  ? "Select a planned evaluator to inspect their planner workload."
                  : "Select a task role to open the filtered planner detail table."}
            </span>
          </div>
          {view === "matrix" ? (
            <AdminFrozenSplitTable
              ariaLabel="Selected-plan matrix table"
              className="summary-table interactive-summary-table assignment-detail-table admin-matrix-table"
              columns={previewMatrixColumns}
              emptyState="No selected-plan matrix rows are available."
              getRowKey={(row) => row.userId}
              rows={previewMatrix}
              storageKey="study-app:table-widths:assignments-preview-matrix"
            />
          ) : view === "rater" ? (
            <div className="page-grid columns-3">
              {previewRaterSummaries.map((rater) => (
                <button
                  key={rater.userId}
                  type="button"
                  className={`page-card field-stack assignment-summary-card${search.focus_rater_user_id === rater.userId ? " selected-summary-card" : ""}`}
                  onClick={() => onSelectSummarySlice({ raterUserId: rater.userId })}
                >
                  <strong>{rater.label}</strong>
                  <span className="panel-context-label">
                    {countedTerm(rater.totalCount, "planned evaluation", "planned evaluations")}
                  </span>
                  <span className="panel-context-label">
                    B {rater.byRole.B} · C {rater.byRole.C} · D {rater.byRole.D}
                  </span>
                  <span className="panel-context-label">
                    Unassignable {rater.unassignableCount}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <div className="page-grid columns-3">
              {previewTaskSummaries.map((summary) => (
                <button
                  key={summary.role}
                  type="button"
                  className={`page-card field-stack assignment-summary-card${search.role === summary.role ? " selected-summary-card" : ""}`}
                  onClick={() =>
                    void navigateToWorkspace((current) => ({
                      ...current,
                      view: "task",
                      role: summary.role,
                      page: 1,
                    }))
                  }
                >
                  <strong>{summary.label}</strong>
                  <span className="panel-context-label">
                    {countedTerm(summary.totalCount, "planned evaluation", "planned evaluations")}
                  </span>
                  <span className="panel-context-label">
                    Changed {summary.changedCount}
                  </span>
                  <span className="panel-context-label">
                    Unassignable {summary.unassignableCount}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </>
  );
}
