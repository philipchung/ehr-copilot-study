import {
  createContext,
  memo,
  type MutableRefObject,
  useCallback,
  useContext,
  useMemo,
} from "react";

import type {
  AdminFilterOption,
  AdminWorkspaceTaskListResponse,
  ReleaseCommandTarget,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { AdminLifecycleChip } from "../../../components/admin/AdminLifecycleChip";
import { FieldLabel, InlineHelpLabel } from "../../../components/common/PageScaffold";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import {
  type FrozenSplitColumn,
  AdminFrozenSplitTable,
} from "../../../components/tables/AdminFrozenSplitTable";
import {
  ASSIGNMENTS_BLOCK_HELP,
  ASSIGNMENT_ATTENTION_STATE_HELP,
  CURRENT_EVALUATOR_HELP,
  DUE_STATE_HELP,
  SUBMITTED_STATE_HELP,
  SUBSET_SELECTED_HELP,
  TASK_ROLE_HELP,
  TASK_STATUS_FILTER_HELP,
  TASK_STAGE_HELP,
} from "../../../lifecycleHelp";
import { formatDateTimeLabel, roleLabel, yesNoPendingLabel } from "../../../pageUtils";
import { countedTerm } from "../../../studyTerminology";
import {
  buildAdminActionBadge,
  buildAdminAssignmentAttentionBadges,
  buildAdminTaskStatusBadge,
  buildAdminTaskStepBadge,
} from "../adminPageHelpers";
import type { NavigateToWorkspace } from "./derivedData";
import {
  dueState,
  dueTone,
  humanizeAdminQueueReason,
  humanizeSubmittedStateLabel,
  liveTaskAssigneeDisplayName,
  liveTaskDueAt,
  liveTaskId,
  liveTaskInAdminQueue,
  liveTaskLockedAt,
  liveTaskQueueEnteredAt,
  liveTaskQueueReason,
  liveTaskRowId,
  liveTaskStatus,
  liveTaskStage,
  liveTaskSubmittedAt,
  submittedState,
  submittedTone,
} from "./derivedData";
import { liveTaskAdminActionStatus } from "./taskWorkspaceCapabilities";
import {
  isTaskWorkspaceRole,
  TASK_WORKSPACE_ROLES,
  type LiveTaskItem,
  type TaskWorkspaceRole,
} from "./taskWorkspaceTypes";

const LIVE_MATRIX_ROLES = TASK_WORKSPACE_ROLES;
type LiveMatrixRaterSummary =
  AdminWorkspaceTaskListResponse["aggregates"]["rater_summaries"][number];

function humanizeCompletionState(value: NonNullable<AdminCasesSearch["completion_state"]>) {
  return value === "completed" ? "Completed" : "Pending";
}

const LiveSelectionContext = createContext<{
  selectedRowIds: Set<string>;
  setSelectedRowIds: (value: Set<string> | ((current: Set<string>) => Set<string>)) => void;
} | null>(null);

const LiveSelectionCell = memo(function LiveSelectionCell(props: { rowId: string }) {
  const selectionContext = useContext(LiveSelectionContext);
  if (!selectionContext) {
    throw new Error("LiveSelectionCell must be rendered inside LiveSelectionContext.");
  }
  const { selectedRowIds, setSelectedRowIds } = selectionContext;
  return (
    <input
      type="checkbox"
      checked={Boolean(props.rowId) && selectedRowIds.has(props.rowId)}
      disabled={!props.rowId}
      title={props.rowId ? undefined : "This row cannot be selected because it is missing a task UUID."}
      onClick={(event) => event.stopPropagation()}
      onChange={(event) =>
        setSelectedRowIds((current) => {
          const next = new Set(current);
          if (event.target.checked) {
            next.add(props.rowId);
          } else {
            next.delete(props.rowId);
          }
          return next;
        })
      }
    />
  );
});

export function LivePane(props: {
  filteredLiveRows: LiveTaskItem[];
  highlightedRowKey: string | null;
  live: AdminWorkspaceTaskListResponse;
  liveCurrentPage: number;
  livePageCount: number;
  liveStaleErrorMessage?: string | null;
  liveStepOptions: AdminFilterOption[];
  navigateToWorkspace: NavigateToWorkspace;
  onLoadBulkReleasePreview: (targets: ReleaseCommandTarget[]) => void | Promise<void>;
  onRecomputeSelectedQueue: () => void | Promise<void>;
  onRetryLive?: () => void | Promise<unknown>;
  recomputeQueuedBlockPending: boolean;
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
  search: AdminCasesSearch;
  selectedBlockLabel: string;
  selectedBlockStatusLabel: string;
  selectedBulkReleaseTargets?: ReleaseCommandTarget[];
  selectedTaskIdList: string[];
  selectedRowIds: Set<string>;
  selectedQueuedBlockCount: number;
  selectedQueuedTaskCount: number;
  selectedTasksIncludeNonMutableRole?: boolean;
  selectedTasksIncludeMissingLifecycleAuthority?: boolean;
  selectedTasksIncludeDisabledReleaseAction?: boolean;
  selectedTasksIncludeDuplicateReleaseTarget?: boolean;
  selectedTasksIncludeHiddenRows?: boolean;
  setBlockPickerOpen: (value: boolean) => void;
  setSelectedRowIds: (value: Set<string> | ((current: Set<string>) => Set<string>)) => void;
  toggleFocusedTask: (args: {
    caseId: string;
    role?: TaskWorkspaceRole;
    taskId?: string | null;
  }) => void;
  view: NonNullable<AdminCasesSearch["view"]>;
  visibleLiveRows: LiveTaskItem[];
}) {
  const {
    filteredLiveRows,
    highlightedRowKey,
    live,
    liveCurrentPage,
    livePageCount,
    liveStaleErrorMessage,
    liveStepOptions,
    navigateToWorkspace,
    onLoadBulkReleasePreview,
    onRecomputeSelectedQueue,
    onRetryLive,
    recomputeQueuedBlockPending,
    rowRefs,
    search,
    selectedBlockLabel,
    selectedBlockStatusLabel,
    selectedBulkReleaseTargets = [],
    selectedTaskIdList,
    selectedRowIds,
    selectedQueuedBlockCount,
    selectedQueuedTaskCount,
    selectedTasksIncludeNonMutableRole = false,
    selectedTasksIncludeMissingLifecycleAuthority = false,
    selectedTasksIncludeDisabledReleaseAction = false,
    selectedTasksIncludeDuplicateReleaseTarget = false,
    selectedTasksIncludeHiddenRows = false,
    setBlockPickerOpen,
    setSelectedRowIds,
    toggleFocusedTask,
    view,
    visibleLiveRows,
  } = props;
  const setAdminQueueFilter = useCallback(
    (value: AdminCasesSearch["admin_queue"]) =>
      void navigateToWorkspace((current) => ({
        ...current,
        admin_queue: value,
        page: 1,
      })),
    [navigateToWorkspace],
  );

  const getLiveRowKey = useCallback((task: LiveTaskItem) => `live:${liveTaskId(task)}`, []);
  const handleLiveRowClick = useCallback(
    (task: LiveTaskItem) =>
      toggleFocusedTask({
        caseId: task.case_id,
        role: isTaskWorkspaceRole(task.role) ? task.role : undefined,
        taskId: liveTaskId(task),
      }),
    [toggleFocusedTask],
  );
  const setLiveRowRef = useCallback(
    (rowKey: string, node: HTMLElement | null) => {
      rowRefs.current[rowKey] = node;
    },
    [rowRefs],
  );
  const liveMatrixCounts = useMemo(() => {
    const next = new Map<string, number>();
    for (const cell of live.aggregates.matrix_cells) {
      next.set(`${cell.rater_user_id}:${cell.role}`, cell.total_count);
    }
    return next;
  }, [live.aggregates.matrix_cells]);
  const liveSelectionContextValue = useMemo(
    () => ({
      selectedRowIds,
      setSelectedRowIds,
    }),
    [selectedRowIds, setSelectedRowIds],
  );
  const visibleAssignmentBlockLabels = useMemo(
    () =>
      Array.from(
        new Set(
          visibleLiveRows.map(
            (task) => task.assignment_block_label ?? task.block_label ?? "Unblocked",
          ),
        ),
      ).sort(),
    [visibleLiveRows],
  );
  const liveScopeSummary = search.block_id
    ? selectedBlockStatusLabel
    : visibleLiveRows.length === 0
      ? "No block filter"
      : visibleAssignmentBlockLabels.length === 1
        ? visibleAssignmentBlockLabels[0]
        : `${visibleAssignmentBlockLabels.length} blocks`;
  const liveTaskHeading = search.block_id
    ? selectedBlockStatusLabel === "Completed"
      ? "Completed Tasks"
      : "Phase 2 Active Tasks"
    : "All-block Live Tasks";
  const liveRoleOptions = live.filter_options.roles;
  const liveRaterOptions = live.filter_options.raters;
  const liveStatusOptions = live.filter_options.statuses;
  const liveAssignmentAttentionOptions = live.filter_options.assignment_attention_states;
  const {
    admin_action: liveAdminActionFilter,
    admin_queue: liveAdminQueueFilter,
    block_id: liveBlockFilter,
    completion_state: liveCompletionStateFilter,
    due_state: liveDueStateFilter,
    assignment_attention_state: liveAssignmentAttentionFilter,
    rater_user_id: liveRaterFilter,
    role: liveRoleFilter,
    live_task_status: liveStatusFilter,
    submitted_state: liveSubmittedFilter,
    subset_state: liveSubsetFilter,
    task_stage: liveTaskStageFilter,
  } = search;

  const liveColumns = useMemo<FrozenSplitColumn<LiveTaskItem>[]>(() => [
    {
      key: "select",
      header: "Select",
      cell: (task) => <LiveSelectionCell rowId={liveTaskRowId(task)} />,
      initialWidthPx: 68,
      minWidthPx: 56,
      pinned: true,
      align: "center",
      resizeLabel: "Select",
    },
    {
      key: "admin_action",
      header: (
        <HeaderFilterMenu label="Admin Action" active={Boolean(liveAdminActionFilter)}>
          <label className="field-stack">
            <span className="panel-context-label">Admin action</span>
            <select
              aria-label="Filter live tasks by admin action"
              value={liveAdminActionFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  admin_action:
                    (event.target.value as AdminCasesSearch["admin_action"] | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All tasks</option>
              <option value="action_required">Action Required</option>
              <option value="needs_reassignment">Needs Assignment</option>
              <option value="assignment_concern_escalated">Assignment Concern Escalated</option>
              <option value="protocol_deviation">Protocol Deviation</option>
              <option value="no_action">No Action</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <AdminLifecycleChip {...buildAdminActionBadge(liveTaskAdminActionStatus(task))} />
      ),
      initialWidthPx: 112,
      minWidthPx: 86,
      pinned: true,
      resizeLabel: "Admin Action",
    },
    {
      key: "case",
      header: "Case ID",
      cell: (task) => (
        <div className="field-stack">
          <strong className="case-id-cell">{task.case_id}</strong>
          <span className="panel-context-label">{task.case_display_name}</span>
        </div>
      ),
      initialWidthPx: 144,
      minWidthPx: 128,
      pinned: true,
      resizeLabel: "Case ID",
    },
    {
      key: "task_id",
      header: "Task ID",
      cell: (task) => <span className="case-id-cell">{liveTaskId(task)}</span>,
      initialWidthPx: 132,
      minWidthPx: 120,
      pinned: true,
      resizeLabel: "Task ID",
    },
    {
      key: "block",
      header: (
        <HeaderFilterMenu label="Assignment Block" active={Boolean(liveBlockFilter)}>
          <div className="field-stack">
            <InlineHelpLabel
              label={<span className="panel-context-label">{selectedBlockLabel}</span>}
              help={ASSIGNMENTS_BLOCK_HELP}
              helpLabel="Live assignments block help"
            />
            <button type="button" className="ghost-button" onClick={() => setBlockPickerOpen(true)}>
              Choose block
            </button>
          </div>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <div className="field-stack">
          <strong>{task.assignment_block_label ?? task.block_label ?? "Unblocked"}</strong>
          {task.is_carry_forward ? (
            <span className="panel-context-label">
              Carry-forward from {task.accrual_block_label ?? "Unblocked"}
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
      key: "subset",
      header: (
        <HeaderFilterMenu label="Subset" active={Boolean(liveSubsetFilter)}>
          <label className="field-stack">
            <FieldLabel label="Subset selected" help={SUBSET_SELECTED_HELP} />
            <select
              aria-label="Filter finalized subset states"
              value={liveSubsetFilter ?? ""}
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
      cell: (task) => yesNoPendingLabel(task.subset_selected),
      initialWidthPx: 102,
      minWidthPx: 90,
      resizeLabel: "Subset",
    },
    {
      key: "role",
      header: (
        <HeaderFilterMenu label="Task" active={Boolean(liveRoleFilter)}>
          <label className="field-stack">
            <FieldLabel label="Task role" help={TASK_ROLE_HELP} />
            <select
              aria-label="Filter finalized tasks"
              value={liveRoleFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  role:
                    (event.target.value as NonNullable<AdminCasesSearch["role"]> | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All tasks</option>
              {liveRoleOptions.map((role) => (
                <option key={role.value} value={role.value}>
                  {role.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => roleLabel(task.role),
      initialWidthPx: 116,
      minWidthPx: 100,
      resizeLabel: "Task",
    },
    {
      key: "assignee",
      header: (
        <HeaderFilterMenu label="Current evaluator" active={Boolean(liveRaterFilter)}>
          <label className="field-stack">
            <FieldLabel label="Current evaluator" help={CURRENT_EVALUATOR_HELP} />
            <select
              aria-label="Filter finalized current evaluators"
              value={liveRaterFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  rater_user_id: event.target.value || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All current evaluators</option>
              {liveRaterOptions.map((rater) => (
                <option key={rater.value} value={rater.value}>
                  {rater.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <div className="field-stack">
          <strong>{liveTaskAssigneeDisplayName(task) ?? "Unassigned"}</strong>
          <span className="panel-context-label">
            {countedTerm(task.participant_count, "anesthetist")} on case
          </span>
        </div>
      ),
      initialWidthPx: 168,
      minWidthPx: 152,
      resizeLabel: "Current evaluator",
    },
    {
      key: "status",
      header: (
        <HeaderFilterMenu label="Status" active={Boolean(liveStatusFilter)}>
          <label className="field-stack">
            <FieldLabel label="Task status" help={TASK_STATUS_FILTER_HELP} />
            <select
              aria-label="Filter finalized statuses"
              value={liveStatusFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  live_task_status:
                    (event.target.value as AdminCasesSearch["live_task_status"] | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All statuses</option>
              {liveStatusOptions.map((status) => (
                <option key={status.value} value={status.value}>
                  {status.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <AdminLifecycleChip {...buildAdminTaskStatusBadge(liveTaskStatus(task))} />
      ),
      initialWidthPx: 112,
      minWidthPx: 86,
      resizeLabel: "Status",
    },
    {
      key: "completion",
      header: (
        <HeaderFilterMenu label="Completion" active={Boolean(liveCompletionStateFilter)}>
          <label className="field-stack">
            <FieldLabel label="Completion state" />
            <select
              aria-label="Filter finalized completion states"
              value={liveCompletionStateFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  completion_state:
                    (event.target.value as AdminCasesSearch["completion_state"] | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All</option>
              <option value="completed">{humanizeCompletionState("completed")}</option>
              <option value="pending">{humanizeCompletionState("pending")}</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) =>
        liveTaskStatus(task) === "task_locked" && liveTaskLockedAt(task) ? (
          <AdminLifecycleChip label="Completed" tone="locked" kind="metadata" />
        ) : (
          <AdminLifecycleChip label="Pending" tone="assigned" kind="metadata" />
        ),
      initialWidthPx: 104,
      minWidthPx: 84,
      resizeLabel: "Completion",
    },
    {
      key: "queue",
      header: (
        <HeaderFilterMenu label="Admin queue" active={Boolean(liveAdminQueueFilter)}>
          <label className="field-stack">
            <span className="panel-context-label">Queue state</span>
            <select
              aria-label="Filter live tasks by admin queue state"
              value={liveAdminQueueFilter ?? ""}
              onChange={(event) =>
                setAdminQueueFilter(
                  (event.target.value as AdminCasesSearch["admin_queue"] | "") || undefined,
                )
              }
            >
              <option value="">All rows</option>
              <option value="yes">Queue only</option>
              <option value="no">Exclude queue</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) =>
        liveTaskInAdminQueue(task) ? (
          <div className="field-stack">
            <AdminLifecycleChip label="In Queue" tone="unassigned" kind="metadata" />
            <span className="panel-context-label">
              {humanizeAdminQueueReason(liveTaskQueueReason(task))}
            </span>
            {liveTaskQueueEnteredAt(task) ? (
              <span className="panel-context-label">
                {`Queued ${formatDateTimeLabel(liveTaskQueueEnteredAt(task))}`}
              </span>
            ) : null}
          </div>
        ) : (
          <span className="panel-context-label">—</span>
        ),
      initialWidthPx: 198,
      minWidthPx: 176,
      resizeLabel: "Admin queue",
    },
    {
      key: "assignment_attention",
      header: (
        <HeaderFilterMenu
          label="Assignment attention"
          active={Boolean(liveAssignmentAttentionFilter)}
        >
          <label className="field-stack">
            <FieldLabel label="Attention state" help={ASSIGNMENT_ATTENTION_STATE_HELP} />
            <select
              aria-label="Filter assignment attention states"
              value={liveAssignmentAttentionFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  assignment_attention_state:
                    (event.target.value as AdminCasesSearch["assignment_attention_state"] | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All attention states</option>
              {liveAssignmentAttentionOptions.map((state) => (
                <option key={state.value} value={state.value}>
                  {state.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <div className="field-stack admin-lifecycle-chip-row">
          {buildAdminAssignmentAttentionBadges(task).map((badge) => (
            <AdminLifecycleChip key={`${liveTaskId(task)}-${badge.label}`} {...badge} />
          ))}
        </div>
      ),
      initialWidthPx: 168,
      minWidthPx: 150,
      resizeLabel: "Assignment attention",
    },
    {
      key: "step",
      header: (
        <HeaderFilterMenu label="Task stage" active={Boolean(liveTaskStageFilter)}>
          <label className="field-stack">
            <FieldLabel label="Task stage" help={TASK_STAGE_HELP} />
            <select
              aria-label="Filter finalized task stages"
              value={liveTaskStageFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  task_stage:
                    (event.target.value as AdminCasesSearch["task_stage"] | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All stages</option>
              {liveStepOptions.map((step) => (
                <option key={step.value} value={step.value}>
                  {step.label}
                </option>
              ))}
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => {
        const stepBadge = buildAdminTaskStepBadge({
          status: liveTaskStatus(task),
          taskStep: liveTaskStage(task),
        });
        return stepBadge ? <AdminLifecycleChip {...stepBadge} /> : <span className="panel-context-label">—</span>;
      },
      initialWidthPx: 128,
      minWidthPx: 112,
      resizeLabel: "Task stage",
    },
    {
      key: "due",
      header: (
        <HeaderFilterMenu label="Due" active={Boolean(liveDueStateFilter)}>
          <label className="field-stack">
            <FieldLabel label="Due state" help={DUE_STATE_HELP} />
            <select
              aria-label="Filter finalized due states"
              value={liveDueStateFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  due_state: (event.target.value as AdminCasesSearch["due_state"] | "") || undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All due states</option>
              <option value="overdue">Overdue</option>
              <option value="scheduled">Scheduled</option>
              <option value="missing">No due date</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => {
        const dueLabel =
          dueState(task) === "overdue"
            ? "Overdue"
            : dueState(task) === "scheduled"
              ? "Scheduled"
              : "No Due Date";
        return (
          <div className="field-stack">
            <AdminLifecycleChip label={dueLabel} tone={dueTone(task)} kind="metadata" />
            {liveTaskDueAt(task) ? (
              <span className="panel-context-label">
                {formatDateTimeLabel(liveTaskDueAt(task))}
              </span>
            ) : null}
          </div>
        );
      },
      initialWidthPx: 158,
      minWidthPx: 142,
      resizeLabel: "Due",
    },
    {
      key: "submitted",
      header: (
        <HeaderFilterMenu label="Submitted" active={Boolean(liveSubmittedFilter)}>
          <label className="field-stack">
            <FieldLabel label="Submitted state" help={SUBMITTED_STATE_HELP} />
            <select
              aria-label="Filter finalized submitted states"
              value={liveSubmittedFilter ?? ""}
              onChange={(event) =>
                void navigateToWorkspace((current) => ({
                  ...current,
                  submitted_state:
                    (event.target.value as AdminCasesSearch["submitted_state"] | "") ||
                    undefined,
                  page: 1,
                }))
              }
            >
              <option value="">All submitted states</option>
              <option value="submitted">Submitted</option>
              <option value="locked_only">Completed</option>
              <option value="missing">Not submitted</option>
            </select>
          </label>
        </HeaderFilterMenu>
      ),
      cell: (task) => (
        <div className="field-stack">
          <AdminLifecycleChip
            label={humanizeSubmittedStateLabel(submittedState(task))}
            tone={submittedTone(task)}
            kind="metadata"
          />
          {liveTaskSubmittedAt(task) || liveTaskLockedAt(task) ? (
            <span className="panel-context-label">
              {formatDateTimeLabel(liveTaskSubmittedAt(task) ?? liveTaskLockedAt(task))}
            </span>
          ) : null}
        </div>
      ),
      initialWidthPx: 162,
      minWidthPx: 146,
      resizeLabel: "Submitted",
    },
  ], [
    liveAdminActionFilter,
    liveAdminQueueFilter,
    liveBlockFilter,
    liveCompletionStateFilter,
    liveDueStateFilter,
    liveAssignmentAttentionOptions,
    liveAssignmentAttentionFilter,
    liveRaterOptions,
    liveRaterFilter,
    liveRoleOptions,
    liveRoleFilter,
    liveStatusOptions,
    liveStatusFilter,
    liveSubmittedFilter,
    liveSubsetFilter,
    liveStepOptions,
    liveTaskStageFilter,
    navigateToWorkspace,
    selectedBlockLabel,
    setAdminQueueFilter,
    setBlockPickerOpen,
  ]);

  const liveMatrixColumns = useMemo<FrozenSplitColumn<LiveMatrixRaterSummary>[]>(
    () => [
      {
        key: "evaluator",
        header: "Current evaluator",
        cell: (rater) => rater.display_name,
        initialWidthPx: 180,
        minWidthPx: 160,
        pinned: true,
        resizeLabel: "Current evaluator",
      },
      ...LIVE_MATRIX_ROLES.map(
        (role): FrozenSplitColumn<LiveMatrixRaterSummary> => ({
          key: role,
          header: `Anes-${role}`,
          cell: (rater) => (
            <button
              type="button"
              className="ghost-button"
              onClick={(event) => {
                event.stopPropagation();
                void navigateToWorkspace((current) => ({
                  ...current,
                  focus_rater_user_id: rater.user_id,
                  focus_role: role,
                  focus_case_id: undefined,
                  focus_task_id: undefined,
                  page: 1,
                }));
              }}
            >
              {liveMatrixCounts.get(`${rater.user_id}:${role}`) ?? 0}
            </button>
          ),
          initialWidthPx: 132,
          minWidthPx: 120,
          align: "center",
          resizeLabel: `Anes-${role}`,
        }),
      ),
      {
        key: "total",
        header: "Total",
        cell: (rater) => rater.total_count,
        initialWidthPx: 108,
        minWidthPx: 96,
        align: "center",
        resizeLabel: "Total",
      },
    ],
    [liveMatrixCounts, navigateToWorkspace],
  );

  return (
    <>
      {liveStaleErrorMessage ? (
        <div className="field-error" role="alert">
          {liveStaleErrorMessage}{" "}
          {onRetryLive ? (
            <button type="button" className="ghost-button" onClick={() => void onRetryLive()}>
              Retry
            </button>
          ) : null}
        </div>
      ) : null}
      {selectedRowIds.size > 0 && view === "task" ? (
        <div className="page-card page-card-fill compact-panel live-task-selection-bar">
          <div className="live-task-selection-summary">
            <strong>{selectedRowIds.size} selected</strong>
            {selectedQueuedTaskCount > 0 ? (
              <span className="panel-context-label">
                {`${selectedQueuedTaskCount} selected row(s) are in the admin queue.`}
              </span>
            ) : null}
            {selectedQueuedTaskCount > 0 && selectedQueuedBlockCount !== 1 ? (
              <span className="field-error">
                Select queued tasks from a single assignment block before recomputing.
              </span>
            ) : null}
            {selectedTasksIncludeHiddenRows ? (
              <span className="field-error">
                Some selected rows are no longer visible. Clear the selection and select the current rows before using bulk release.
              </span>
            ) : null}
            {selectedTasksIncludeNonMutableRole ? (
              <span className="field-error">
                Bulk release is only available for Anes-B, Anes-C, and Anes-D tasks.
              </span>
            ) : null}
            {selectedTasksIncludeMissingLifecycleAuthority ? (
              <span className="field-error">
                Some selected rows are missing lifecycle release authority. Refresh live tasks before using bulk release.
              </span>
            ) : null}
            {selectedTasksIncludeDisabledReleaseAction ? (
              <span className="field-error">
                Bulk release is only available when every selected task can be released.
              </span>
            ) : null}
            {selectedTasksIncludeDuplicateReleaseTarget ? (
              <span className="field-error">
                Bulk release requires each selected row to have a distinct lifecycle release target.
              </span>
            ) : null}
            {liveStaleErrorMessage ? (
              <span className="field-error">
                Refresh live tasks before using bulk release.
              </span>
            ) : null}
          </div>
          <div className="table-actions">
            {selectedQueuedTaskCount > 0 ? (
              <button
                type="button"
                className="ghost-button"
                disabled={selectedQueuedBlockCount !== 1 || recomputeQueuedBlockPending}
                onClick={() => void onRecomputeSelectedQueue()}
              >
                {recomputeQueuedBlockPending ? "Recomputing..." : "Recompute selected block"}
              </button>
            ) : null}
            <button
              type="button"
              className="ghost-button"
              disabled={
                selectedTasksIncludeHiddenRows ||
                selectedTasksIncludeNonMutableRole ||
                selectedTasksIncludeMissingLifecycleAuthority ||
                selectedTasksIncludeDisabledReleaseAction ||
                selectedTasksIncludeDuplicateReleaseTarget ||
                Boolean(liveStaleErrorMessage)
              }
              onClick={() => void onLoadBulkReleasePreview(selectedBulkReleaseTargets)}
            >
              Bulk release
            </button>
            <button type="button" className="ghost-button" onClick={() => setSelectedRowIds(new Set())}>
              Clear selection
            </button>
          </div>
        </div>
      ) : null}
      {view === "task" ? (
        <div className="page-card page-card-fill compact-panel field-stack assignment-detail-card admin-case-table-card">
          <div className="panel-header-row">
            <h3>{liveTaskHeading}</h3>
            <span className="panel-context-label">
              {filteredLiveRows.length} task(s) · {liveScopeSummary}
            </span>
          </div>
          <div className="panel-context-label">
            Select a row to inspect the case, open the task, or view available actions.
          </div>
          <LiveSelectionContext.Provider value={liveSelectionContextValue}>
            <AdminFrozenSplitTable
              ariaLabel="Live task detail table"
              className="summary-table admin-review-table assignment-detail-table"
              columns={liveColumns}
              emptyState="No live tasks match the current filters."
              getRowKey={getLiveRowKey}
              highlightedRowKey={highlightedRowKey}
              onRowClick={handleLiveRowClick}
              rows={visibleLiveRows}
              selectedRowKey={search.focus_task_id ? `live:${search.focus_task_id}` : null}
              setRowRef={setLiveRowRef}
              storageKey="study-app:table-widths:assignments-live:v2"
            />
          </LiveSelectionContext.Provider>
        </div>
      ) : (
        <div
          className={`page-card page-card-fill compact-panel field-stack${view === "matrix" ? " admin-case-table-card" : ""}`}
        >
          <div className="panel-header-row">
            <h3>
              {view === "matrix"
                ? selectedBlockStatusLabel === "Completed"
                  ? "Completed Matrix"
                  : "Phase 2 Active Matrix"
                : view === "rater"
                  ? selectedBlockStatusLabel === "Completed"
                    ? "Completed by Current Evaluator"
                    : "Phase 2 Active by Current Evaluator"
                  : selectedBlockStatusLabel === "Completed"
                    ? "Completed by Task"
                    : "Phase 2 Active by Task"}
            </h3>
            <span className="panel-context-label">
              {view === "matrix"
                ? "Click a cell to inspect that current-evaluator role slice."
                : view === "rater"
                  ? "Select a current evaluator to inspect their live workload."
                  : "Select a task role to open the filtered detail table."}
            </span>
          </div>
          {view === "matrix" ? (
            <AdminFrozenSplitTable
              ariaLabel="Live matrix table"
              className="summary-table interactive-summary-table assignment-detail-table admin-matrix-table"
              columns={liveMatrixColumns}
              emptyState="No live matrix rows are available."
              getRowKey={(rater) => rater.user_id}
              rows={live.aggregates.rater_summaries}
              storageKey="study-app:table-widths:assignments-live-matrix"
            />
          ) : view === "rater" ? (
            <div className="page-grid columns-3">
              {live.aggregates.rater_summaries.map((rater) => (
                <button
                  key={rater.user_id}
                  type="button"
                  className={`page-card field-stack assignment-summary-card${search.focus_rater_user_id === rater.user_id ? " selected-summary-card" : ""}`}
                  onClick={() =>
                    void navigateToWorkspace((current) => ({
                      ...current,
                      focus_rater_user_id: rater.user_id,
                      focus_role: undefined,
                      focus_case_id: undefined,
                      focus_task_id: undefined,
                      page: 1,
                    }))
                  }
                >
                  <strong>{rater.display_name}</strong>
                  <span className="panel-context-label">
                    {countedTerm(rater.total_count, "live evaluation", "live evaluations")}
                  </span>
                  <span className="panel-context-label">
                    Assigned {rater.assigned_count} · In progress {rater.in_progress_count}
                  </span>
                  <span className="panel-context-label">
                    Completed {rater.completed_count} · Overdue {rater.overdue_count}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <div className="page-grid columns-3">
              {live.aggregates.task_summaries
                .filter((summary): summary is typeof summary & { role: TaskWorkspaceRole } =>
                  isTaskWorkspaceRole(summary.role),
                )
                .map((summary) => (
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
                      {countedTerm(summary.total_count, "live evaluation", "live evaluations")}
                    </span>
                    <span className="panel-context-label">
                      Assigned {summary.assigned_count} · In progress {summary.in_progress_count}
                    </span>
                    <span className="panel-context-label">
                      Completed {summary.completed_count} · Overdue {summary.overdue_count}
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
