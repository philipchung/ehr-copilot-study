import { useMemo } from "react";

import {
  type AdminWorkspaceCaseListItem,
  type AdminWorkspaceCaseDetail,
  type AdminWorkspaceTaskDetail,
} from "../../../api/admin";
import { CaseTaskIdentity } from "../../../components/CaseTaskIdentity";
import type { AdminCasesSearch } from "../workspace";
import {
  ChevronRightIcon,
  ToolsIcon,
  XCircleIcon,
} from "../../../components/Icons";
import {
  ErrorState,
  LoadingState,
} from "../../../components/common/PageScaffold";
import { PageNavBar } from "../../../components/PageNavBar";
import { formatDateLabel, roleLabel } from "../../../pageUtils";
import {
  AdminCaseInspectorPanel,
  type AdminCaseTaskCardAction,
  buildAdminReturnHref,
} from "../adminPageHelpers";
import {
  buildAnesAStepReopenTaskCardActions,
  type AnesAStepReopenActionTarget,
} from "../anesAStepReopenActions";
import { buildRaterCorrectionTaskCardActions } from "../raterCorrectionActions";
import {
  adminWorkspaceViewLabel,
  humanizeAssignmentAttentionState,
} from "./derivedData";
import type { TaskWorkspaceCapabilities } from "./taskWorkspaceCapabilities";
import { releaseAffordanceFromLifecycleAction } from "./taskWorkspaceCapabilities";
import type { LiveBrowseLifecycleReleaseAuthority } from "./taskWorkspaceReleaseAuthority";
import type {
  AssignmentControlsTarget,
  LiveTaskItem,
  PreviewTaskRow,
  RaterCorrectionTarget,
  SelectedSliceItem,
  TaskWorkspaceReleaseTarget,
  TaskWorkspaceRole,
} from "./taskWorkspaceTypes";
import { isMutableEvaluatorRole } from "./taskWorkspaceTypes";
import type { PlannerInputMutationCompletion } from "./useAdminTaskWorkspaceMutations";

function fallbackCurrentEvaluatorLabel(row: PreviewTaskRow) {
  return row.current_assignee_display_name ?? row.current_assignee_user_id ?? "Unassigned";
}

function fallbackPlannedEvaluatorLabel(row: PreviewTaskRow) {
  return row.planned_assignee_display_name ?? row.planned_assignee_user_id ?? "Needs Assignment";
}

export function TaskWorkspaceInspector(props: {
  capabilities: TaskWorkspaceCapabilities;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
  navigateToWorkspace: (
    next: AdminCasesSearch | ((current: AdminCasesSearch) => AdminCasesSearch),
    replace?: boolean,
  ) => void | Promise<void>;
  onClearFocusedSlice: () => void;
  onClearFocusedTask: () => void;
  onLoadReleasePreview: (
    target: TaskWorkspaceReleaseTarget,
  ) => void | Promise<void>;
  onOpenAnesAStepReopen?: (
    target: NonNullable<AnesAStepReopenActionTarget>,
  ) => void;
  onOpenRaterCorrection?: (target: NonNullable<RaterCorrectionTarget>) => void;
  onOpenAssignmentControls: (
    target: Exclude<AssignmentControlsTarget, null>,
  ) => void;
  onPlannerInputMutationCompleted: (
    completion: PlannerInputMutationCompletion,
  ) => Promise<void> | void;
  onRetrySelectedCase: () => void | Promise<void>;
  onRetrySelectedTask: () => void | Promise<void>;
  onOpenSelectedSliceByTask: () => void;
  raterCorrectionOpenEnabled?: boolean;
  raterCorrectionUiEnabled?: boolean;
  liveBrowseReleaseAuthority?: LiveBrowseLifecycleReleaseAuthority | null;
  search: AdminCasesSearch;
  searchState: AdminCasesSearch;
  selectedCase: AdminWorkspaceCaseListItem | null;
  selectedCaseDetail: AdminWorkspaceCaseDetail | null;
  selectedCaseErrorMessage: string | null;
  selectedCaseIsLoading: boolean;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailIsLoading: boolean;
  selectedInspectorRole: TaskWorkspaceRole | undefined;
  selectedLiveTask: LiveTaskItem | null;
  selectedPreviewRow: PreviewTaskRow | null;
  selectedSliceCount: number;
  selectedSliceItems: SelectedSliceItem[];
  selectedSliceLabel: string | null;
  toggleFocusedTask: (task: {
    caseId: string;
    role?: TaskWorkspaceRole;
    taskId?: string | null;
  }) => void;
  view: NonNullable<AdminCasesSearch["view"]>;
}) {
  const {
    capabilities,
    mode,
    onLoadReleasePreview,
    onOpenAnesAStepReopen = () => undefined,
    onOpenRaterCorrection = () => undefined,
    onOpenAssignmentControls,
    raterCorrectionOpenEnabled = false,
    raterCorrectionUiEnabled = false,
    selectedCase,
    selectedLiveTask,
  } = props;
  const assignmentControlsTarget = useMemo<Exclude<
    AssignmentControlsTarget,
    null
  > | null>(() => {
    if (!selectedCase) {
      return null;
    }
    const caseLabel = `${selectedCase.case_display_name} (${selectedCase.case_id})`;
    return {
      caseId: selectedCase.case_id,
      caseLabel,
      blockId:
        selectedLiveTask?.assignment_block_id ??
        selectedLiveTask?.block_id ??
        selectedCase.assignment_block_id ??
        selectedCase.block_id ??
        null,
      initialRole: isMutableEvaluatorRole(props.selectedInspectorRole)
        ? props.selectedInspectorRole
        : null,
    };
  }, [props.selectedInspectorRole, selectedCase, selectedLiveTask]);
  const releaseTaskCardActionsByRole = useMemo(() => {
    if (!selectedCase) {
      return undefined;
    }
    const liveReleaseRole =
      props.workspaceKey === "browse" &&
      props.mode === "live" &&
      props.selectedInspectorRole &&
      isMutableEvaluatorRole(props.selectedInspectorRole)
        ? props.selectedInspectorRole
        : null;
    const actionsByRole: Partial<
      Record<"B" | "C" | "D", AdminCaseTaskCardAction[]>
    > = {};
    for (const role of ["B", "C", "D"] as const) {
      const isPlannerReleaseRole =
        props.workspaceKey === "planner" && capabilities.canReleaseTaskCards;
      const isLiveReleaseRole = liveReleaseRole === role;
      if (!isPlannerReleaseRole && !isLiveReleaseRole) {
        continue;
      }
      const focusedTaskDetailMatchesRole = props.selectedTaskDetail?.role === role;
      const plannerAuthorityUnavailable = focusedTaskDetailMatchesRole
        ? props.selectedTaskDetailIsLoading ||
          Boolean(props.selectedTaskDetailErrorMessage)
        : props.selectedCaseIsLoading || Boolean(props.selectedCaseErrorMessage);
      const plannerLifecycleReleaseAction =
        isPlannerReleaseRole && !plannerAuthorityUnavailable
          ? focusedTaskDetailMatchesRole
            ? props.selectedTaskDetail?.live_lifecycle?.release_action ?? null
            : props.selectedCaseDetail?.task_details.find((item) => item.role === role)
              ?.live_lifecycle?.release_action ?? null
          : null;
      const lifecycleReleaseAction = isLiveReleaseRole
        ? props.liveBrowseReleaseAuthority?.state === "ready" &&
          props.liveBrowseReleaseAuthority.role === role
          ? props.liveBrowseReleaseAuthority.action
          : null
        : plannerLifecycleReleaseAction;
      const releaseAffordance = releaseAffordanceFromLifecycleAction(
        lifecycleReleaseAction,
        role,
      );
      if (!releaseAffordance) {
        continue;
      }
      const releaseTarget = releaseAffordance.target;
      const target: TaskWorkspaceReleaseTarget = {
        assigneeUserId: releaseTarget.assigneeUserId,
        assignmentDecisionId: releaseTarget.assignmentDecisionId,
        authorityKey: releaseTarget.authorityKey,
        taskId: releaseTarget.taskId,
        taskUuid: releaseTarget.taskUuid,
        taskWorkArtifactId: releaseTarget.taskWorkArtifactId,
        role,
        caseId: selectedCase.case_id,
        caseDisplayName: selectedCase.case_display_name,
        willEnsureRestrictions: releaseTarget.willEnsureRestrictions,
      };
      actionsByRole[role] = [
        {
          label: "Release Task",
          ariaLabel: `Release ${roleLabel(role)} task`,
          title: "Release task for reassignment",
          onSelect: () => {
            void onLoadReleasePreview(target);
          },
        },
      ];
    }
    return Object.keys(actionsByRole).length ? actionsByRole : undefined;
  }, [
    capabilities.canReleaseTaskCards,
    onLoadReleasePreview,
    props.liveBrowseReleaseAuthority,
    props.mode,
    props.selectedCaseDetail,
    props.selectedCaseErrorMessage,
    props.selectedCaseIsLoading,
    props.selectedInspectorRole,
    props.selectedTaskDetail,
    props.selectedTaskDetailErrorMessage,
    props.selectedTaskDetailIsLoading,
    props.workspaceKey,
    selectedCase,
  ]);
  const raterCorrectionTaskCardActionsByRole = useMemo(
    () =>
      buildRaterCorrectionTaskCardActions({
        mode,
        onOpenRaterCorrection,
        openEnabled: raterCorrectionOpenEnabled,
        selectedCase,
        uiEnabled: raterCorrectionUiEnabled,
      }),
    [
      mode,
      onOpenRaterCorrection,
      raterCorrectionOpenEnabled,
      raterCorrectionUiEnabled,
      selectedCase,
    ],
  );
  const anesAStepReopenTaskCardActionsByRole = useMemo(
    () =>
      buildAnesAStepReopenTaskCardActions({
        mode,
        onOpenAnesAStepReopen,
        selectedCase,
      }),
    [mode, onOpenAnesAStepReopen, selectedCase],
  );
  const taskCardActionsByRole = useMemo(() => {
    const actionsByRole: Partial<Record<TaskWorkspaceRole, AdminCaseTaskCardAction[]>> = {};
    for (const role of ["A", "B", "C", "D"] as const) {
      const anesAReopenActions =
        role === "A" ? (anesAStepReopenTaskCardActionsByRole?.A ?? []) : [];
      const correctionActions = raterCorrectionTaskCardActionsByRole?.[role] ?? [];
      const releaseActions =
        role === "A" ? [] : (releaseTaskCardActionsByRole?.[role] ?? []);
      const actions = [
        ...anesAReopenActions,
        ...correctionActions,
        ...releaseActions,
      ];
      if (actions.length) {
        actionsByRole[role] = actions;
      }
    }
    return Object.keys(actionsByRole).length ? actionsByRole : undefined;
  }, [
    anesAStepReopenTaskCardActionsByRole,
    raterCorrectionTaskCardActionsByRole,
    releaseTaskCardActionsByRole,
  ]);

  const selectedCaseBreadcrumbs = props.selectedCase
    ? [
        {
          label: adminWorkspaceViewLabel(props.view),
          href: buildAdminReturnHref("/admin/cases", {
            ...props.searchState,
            focus_case_id: undefined,
            focus_role: undefined,
            focus_task_id: undefined,
          }),
        },
        { label: props.selectedCase.case_display_name },
        ...(props.selectedInspectorRole
          ? [{ label: roleLabel(props.selectedInspectorRole) }]
          : []),
      ]
    : [];

  const selectedSliceBreadcrumbs =
    (props.view === "matrix" || props.view === "rater") &&
    props.search.focus_rater_user_id
      ? [
          {
            label: adminWorkspaceViewLabel(props.view),
            href: buildAdminReturnHref("/admin/cases", {
              ...props.searchState,
              focus_rater_user_id: undefined,
              focus_role: undefined,
            }),
          },
          { label: props.selectedSliceLabel ?? "Selected slice" },
        ]
      : [];

  const fallbackFocusedCase = props.selectedPreviewRow
    ? {
        caseDisplayName: props.selectedPreviewRow.case_display_name,
        caseId: props.selectedPreviewRow.case_id,
        contextLabel: props.selectedPreviewRow.surgical_specialty,
        detailLines: [
          formatDateLabel(props.selectedPreviewRow.procedure_date),
          props.selectedPreviewRow.procedure_name,
          props.selectedPreviewRow.label,
          `Current: ${fallbackCurrentEvaluatorLabel(
            props.selectedPreviewRow,
          )} -> Planned: ${fallbackPlannedEvaluatorLabel(props.selectedPreviewRow)}`,
        ],
        taskId:
          props.selectedPreviewRow.task_id ??
          props.search.focus_task_id ??
          null,
      }
    : props.selectedLiveTask
      ? {
          caseDisplayName: props.selectedLiveTask.case_display_name,
          caseId: props.selectedLiveTask.case_id,
          contextLabel:
            props.selectedLiveTask.assignment_block_label ??
            props.selectedLiveTask.block_label ??
            null,
          detailLines: [
            props.selectedInspectorRole
              ? roleLabel(props.selectedInspectorRole)
              : null,
            props.selectedLiveTask.assignment_block_label
              ? `Assignment block ${props.selectedLiveTask.assignment_block_label}`
              : null,
            `Current evaluator: ${
              props.selectedLiveTask.current.assignee_display_name ??
              props.selectedLiveTask.current.assignee_user_id ??
              "Unassigned"
            }`,
          ],
          taskId:
            props.selectedLiveTask.current.task_id ??
            props.search.focus_task_id ??
            null,
        }
      : null;
  const selectedTaskDetailLifecycle =
    props.selectedTaskDetail?.live_lifecycle ??
    props.selectedTaskDetail?.lifecycle ??
    null;
  const selectedTaskDetailHasProtocolDeviation = selectedTaskDetailLifecycle
    ? selectedTaskDetailLifecycle.findings.some(
        (finding) => finding.code === "protocol_deviation_recorded",
      )
    : null;
  const adminSignal = props.selectedTaskDetail
    ? {
        assignmentAttentionState:
          props.selectedTaskDetail.assignment_attention_state &&
          props.selectedTaskDetail.assignment_attention_state !== "clear"
            ? props.selectedTaskDetail.assignment_attention_state
            : selectedTaskDetailHasProtocolDeviation
              ? "protocol_deviation"
              : "clear",
        hasProtocolDeviation:
          props.selectedTaskDetail.has_protocol_deviation === true ||
          selectedTaskDetailHasProtocolDeviation === true,
      }
    : props.selectedLiveTask
      ? {
          assignmentAttentionState:
            props.selectedLiveTask.assignment_attention_state ?? "clear",
          hasProtocolDeviation:
            props.selectedLiveTask.has_protocol_deviation ?? false,
        }
      : null;
  const adminSignalSection =
    adminSignal &&
    (adminSignal.assignmentAttentionState !== "clear" ||
      adminSignal.hasProtocolDeviation) ? (
      <section className="admin-case-inspector-section">
        <div className="admin-case-inspector-section-heading">
          <h3>Admin signal</h3>
        </div>
        <div className="field-stack">
          <span className="status-chip admin-workspace-summary-chip is-warning">
            {humanizeAssignmentAttentionState(
              adminSignal.assignmentAttentionState,
            )}
          </span>
          {adminSignal.hasProtocolDeviation ? (
            <span className="panel-context-label">
              This task has a protocol deviation recorded from assignment
              concern handling.
            </span>
          ) : null}
        </div>
      </section>
    ) : null;
  const selectedCaseRetrySection = props.selectedCaseErrorMessage ? (
    <section className="admin-case-inspector-section">
      <div className="field-stack">
        <div className="field-error" role="alert">
          {props.selectedCaseErrorMessage}
        </div>
        <div className="table-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => void props.onRetrySelectedCase()}
          >
            Retry case details
          </button>
        </div>
      </div>
    </section>
  ) : null;
  const selectedTaskRetrySection = props.selectedTaskDetailErrorMessage ? (
    <section className="admin-case-inspector-section">
      <div className="field-stack">
        <div className="field-error" role="alert">
          {props.selectedTaskDetailErrorMessage}
        </div>
        <div className="table-actions">
          <button
            type="button"
            className="ghost-button"
            onClick={() => void props.onRetrySelectedTask()}
          >
            Retry task details
          </button>
        </div>
      </div>
    </section>
  ) : null;

  if (props.search.focus_case_id || props.search.focus_task_id) {
    if (props.selectedCaseIsLoading && !props.selectedCase) {
      return (
        <aside className="page-card admin-case-inspector-panel">
          <LoadingState label="selected case" />
        </aside>
      );
    }
    if (
      props.search.focus_task_id &&
      props.selectedTaskDetailIsLoading &&
      !props.selectedTaskDetail &&
      !props.selectedCase
    ) {
      return (
        <aside className="page-card admin-case-inspector-panel">
          <LoadingState label="selected task" />
        </aside>
      );
    }
    if (props.selectedCase) {
      return (
        <>
          <AdminCaseInspectorPanel
            caseItem={props.selectedCase}
            mode={props.mode}
            searchState={props.searchState}
            onClose={props.onClearFocusedTask}
            focusRole={props.selectedInspectorRole}
            toolsLauncher={
              assignmentControlsTarget ? (
                <button
                  type="button"
                  className="icon-button admin-case-inspector-tools-button"
                  aria-label="Open assignment controls"
                  title="Open assignment controls"
                  onClick={() =>
                    onOpenAssignmentControls(assignmentControlsTarget)
                  }
                >
                  <ToolsIcon />
                </button>
              ) : null
            }
            supplementarySections={
              selectedCaseRetrySection ||
              selectedTaskRetrySection ||
              adminSignalSection ? (
                <>
                  {selectedCaseRetrySection}
                  {selectedTaskRetrySection}
                  {adminSignalSection}
                </>
              ) : null
            }
            taskCardActionsByRole={taskCardActionsByRole}
            breadcrumbs={selectedCaseBreadcrumbs}
          />
        </>
      );
    }
    if (fallbackFocusedCase) {
      return (
        <aside className="page-card admin-case-inspector-panel">
          <div className="admin-inspector-topbar">
            <button
              type="button"
              className="panel-close-icon-button"
              aria-label="Close case details"
              title="Close case details"
              onClick={props.onClearFocusedTask}
            >
              <XCircleIcon />
            </button>
          </div>
          <div className="admin-case-inspector-header">
            <div className="field-stack admin-case-inspector-title-block">
              <CaseTaskIdentity
                variant="title"
                caseDisplayName={fallbackFocusedCase.caseDisplayName}
                caseId={fallbackFocusedCase.caseId}
                taskId={fallbackFocusedCase.taskId}
                contextLabel={fallbackFocusedCase.contextLabel}
                showIdentityChips={false}
              />
            </div>
          </div>
          <section className="admin-case-inspector-section">
            <div className="admin-case-inspector-section-heading">
              <h3>Case overview</h3>
            </div>
            <div className="admin-case-inspector-meta">
              <div className="admin-identity-chip-row">
                <span className="admin-identity-chip">
                  Case ID {fallbackFocusedCase.caseId}
                </span>
                {fallbackFocusedCase.taskId ? (
                  <span className="admin-identity-chip">
                    Task ID {fallbackFocusedCase.taskId}
                  </span>
                ) : null}
              </div>
              {fallbackFocusedCase.detailLines
                .filter((value): value is string => Boolean(value))
                .map((value) => (
                  <span key={value} className="panel-context-label">
                    {value}
                  </span>
                ))}
            </div>
          </section>
          <section className="admin-case-inspector-section">
            <div className="field-stack">
              <div className="field-error" role="alert">
                {props.selectedCaseErrorMessage ??
                  props.selectedTaskDetailErrorMessage ??
                  "Detailed case context is temporarily unavailable."}
              </div>
              <div className="table-actions">
                {props.selectedCaseErrorMessage ||
                !props.selectedTaskDetailErrorMessage ? (
                  <button
                    type="button"
                    className="ghost-button"
                    onClick={() => void props.onRetrySelectedCase()}
                  >
                    Retry case details
                  </button>
                ) : null}
                {props.selectedTaskDetailErrorMessage ? (
                  <button
                    type="button"
                    className="ghost-button"
                    onClick={() => void props.onRetrySelectedTask()}
                  >
                    Retry task details
                  </button>
                ) : null}
              </div>
            </div>
          </section>
        </aside>
      );
    }
    if (props.search.focus_task_id) {
      return (
        <aside className="page-card admin-case-inspector-panel">
          <div className="admin-inspector-topbar">
            <button
              type="button"
              className="panel-close-icon-button"
              aria-label="Close task details"
              title="Close task details"
              onClick={props.onClearFocusedTask}
            >
              <XCircleIcon />
            </button>
          </div>
          <div className="field-stack">
            <ErrorState
              message={
                props.selectedCaseErrorMessage ??
                props.selectedTaskDetailErrorMessage ??
                "Unable to load the selected task."
              }
            />
            <div className="table-actions">
              {props.selectedCaseErrorMessage ? (
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => void props.onRetrySelectedCase()}
                >
                  Retry case details
                </button>
              ) : null}
              {props.selectedTaskDetailErrorMessage ||
              !props.selectedCaseErrorMessage ? (
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => void props.onRetrySelectedTask()}
                >
                  Retry task details
                </button>
              ) : null}
            </div>
          </div>
        </aside>
      );
    }
    return (
      <aside className="page-card admin-case-inspector-panel">
        <div className="field-stack">
          <ErrorState
            message={
              props.selectedCaseErrorMessage ??
              "Unable to load the selected case."
            }
          />
          <div className="table-actions">
            <button
              type="button"
              className="ghost-button"
              onClick={() => void props.onRetrySelectedCase()}
            >
              Retry case details
            </button>
          </div>
        </div>
      </aside>
    );
  }

  if (
    (props.view === "matrix" || props.view === "rater") &&
    props.search.focus_rater_user_id
  ) {
    return (
      <aside className="page-card admin-case-inspector-panel">
        <div className="admin-inspector-nav">
          <PageNavBar breadcrumbs={selectedSliceBreadcrumbs} />
        </div>
        <div className="admin-case-inspector-header">
          <div className="field-stack">
            <h3>{props.selectedSliceLabel ?? "Selected slice"}</h3>
            <span className="panel-context-label">
              {props.selectedSliceCount} matching{" "}
              {props.selectedSliceCount === 1 ? "task" : "tasks"}
            </span>
          </div>
          <button
            type="button"
            className="icon-button admin-case-inspector-collapse-button"
            aria-label="Collapse slice details"
            title="Collapse slice details"
            onClick={props.onClearFocusedSlice}
          >
            <ChevronRightIcon />
          </button>
        </div>
        <section className="admin-case-inspector-section">
          <div className="admin-case-inspector-section-heading">
            <h3>Actions</h3>
          </div>
          <div className="table-actions">
            <button
              type="button"
              className="ghost-button"
              onClick={props.onOpenSelectedSliceByTask}
            >
              Open Task View
            </button>
          </div>
        </section>
        <section className="admin-case-inspector-section">
          <div className="admin-case-inspector-section-heading">
            <h3>Matching tasks</h3>
          </div>
          <div className="field-stack">
            {props.selectedSliceItems.length ? (
              props.selectedSliceItems.map((row) => (
                <button
                  key={String(row.rowKey)}
                  type="button"
                  className="page-card field-stack assignment-summary-card"
                  onClick={() =>
                    props.toggleFocusedTask({
                      caseId: row.caseId,
                      role: row.role,
                      taskId: row.taskId,
                    })
                  }
                >
                  <strong>{row.caseDisplayName}</strong>
                  <span className="panel-context-label">
                    Case ID {row.caseLabel} · Task ID {row.displayTaskId}
                  </span>
                  <span className="panel-context-label">
                    {roleLabel(row.role)} · {row.statusLabel}
                  </span>
                  <span className="panel-context-label">
                    {props.mode === "preview" ? "Planned" : "Current"} evaluator:{" "}
                    {row.assigneeLabel}
                  </span>
                </button>
              ))
            ) : (
              <div className="panel-empty-state">
                No tasks match the selected slice after the current filters.
              </div>
            )}
          </div>
        </section>
      </aside>
    );
  }

  return null;
}
