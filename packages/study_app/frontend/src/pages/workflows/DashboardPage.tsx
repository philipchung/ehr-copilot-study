import {
  type MutableRefObject,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { queryKeys } from "../../api/queryKeys";
import {
  deleteCase,
  getMyDashboard,
  getNewCaseContext,
  intakeGateStateFromStatus,
} from "../../api/workflows";
import { localBrowserStorage } from "../../browserStorage";
import { HelpTip } from "../../components/HelpTip";
import { XCircleIcon } from "../../components/Icons";
import { HelpDrawer } from "../../components/help/HelpDrawer";
import { Modal } from "../../components/common/Modal";
import { PersonalGoalsPanel } from "../../components/progress/PersonalGoalsPanel";
import {
  ErrorState,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import {
  StudyAppTabScopeProvider,
  useOptionalStudyAppTabStop,
} from "../../components/focus/StudyAppTabScope";
import { usePersistentLocalState } from "../../hooks/usePersistentLocalState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import {
  COMPLETED_TASK_LIST_HELP,
  PENDING_TASK_LIST_HELP,
} from "../../lifecycleHelp";
import {
  humanizeTaskStatus,
  humanizeWorkflowStep,
  roleLabel,
  detectBrowserTimeZone,
} from "../../pageUtils";
import { dashboardPageMetadata } from "../../pageMetadata";
import { retryQueries } from "../../retryQueries";
import { consumeWorkflowNotice } from "../../workflowNotices";
import { DashboardAnesANudgePopover } from "./components/DashboardAnesANudgePopover";
import { DashboardBlocksPanel } from "./components/DashboardBlocksPanel";
import {
  DashboardTaskIdentity,
  type DashboardTaskItem,
  DashboardTaskRoleBrowser,
  type StudyRole,
  firstRoleWithTasks,
  groupDashboardTasksByRole,
  taskDashboardLinkLabel,
} from "./components/dashboardTaskList";
import {
  focusInitialDashboardNavigationItem,
  useDashboardKeyboardNavigation,
} from "./components/dashboardKeyboardNavigation";

type DeleteCaseTarget = {
  caseId: string;
  caseLabel: string;
};

const DASHBOARD_SELECTED_BLOCK_STORAGE_KEY =
  "study-app:rater-dashboard:selected-block-id";
const ANES_A_NUDGE_MESSAGE =
  "Contribute one of your assigned patient cases to the study!";

function DashboardTabStopRegistrar(props: {
  dashboardNavigationRef: MutableRefObject<HTMLDivElement | null>;
}) {
  useOptionalStudyAppTabStop({
    elementRef: props.dashboardNavigationRef,
    focus: () => {
      const container = props.dashboardNavigationRef.current;
      return container ? focusInitialDashboardNavigationItem(container) : false;
    },
    id: "dashboard-navigation",
  });
  return null;
}

function anesANudgeDismissalKey(args: { userId: string; blockId: string }) {
  return `study-app:dashboard:anes-a-nudge-dismissed:${args.userId}:${args.blockId}`;
}

export function DashboardPage() {
  const page = dashboardPageMetadata();
  const auth = useProtectedPage();
  const queryClient = useQueryClient();
  const clientTimeZone = useMemo(() => detectBrowserTimeZone(), []);
  const [helpOpen, setHelpOpen] = usePersistentLocalState(
    "study-app:drawer:rater-dashboard-help",
    () => false,
  );
  const [requestedBlockId, setRequestedBlockId] = usePersistentLocalState<
    string | null
  >(DASHBOARD_SELECTED_BLOCK_STORAGE_KEY, () => null);
  const [isIntakeGateModalOpen, setIsIntakeGateModalOpen] = useState(false);
  const dashboardQuery = useQuery({
    queryKey: queryKeys.tasks.raterDashboard(auth.data?.id, requestedBlockId),
    queryFn: () => getMyDashboard(requestedBlockId),
    enabled: auth.isAuthenticated,
    placeholderData: (previousData) => previousData,
  });
  const newCaseContextQuery = useQuery({
    queryKey: queryKeys.auth.newCaseContext(clientTimeZone),
    queryFn: () => getNewCaseContext(clientTimeZone),
    enabled: auth.isAuthenticated,
  });
  const [deleteTarget, setDeleteTarget] = useState<DeleteCaseTarget | null>(
    null,
  );
  const [createCaseNudgeAnchorElement, setCreateCaseNudgeAnchorElement] =
    useState<HTMLElement | null>(null);
  const [dismissedAnesANudgeKey, setDismissedAnesANudgeKey] = useState<
    string | null
  >(null);
  const [selectedPendingRole, setSelectedPendingRole] =
    useState<StudyRole>("A");
  const [selectedCompletedRole, setSelectedCompletedRole] =
    useState<StudyRole>("A");
  const [pendingRoleTouched, setPendingRoleTouched] = useState(false);
  const [completedRoleTouched, setCompletedRoleTouched] = useState(false);
  const [blockSelectionTouched, setBlockSelectionTouched] = useState(false);
  const [workflowNotice] = useState<string | null>(() =>
    consumeWorkflowNotice(),
  );
  const dashboardNavigationRef = useRef<HTMLDivElement | null>(null);
  const handleDashboardNavigationKeyDown = useDashboardKeyboardNavigation(
    dashboardNavigationRef,
  );
  const visibleBlocks = dashboardQuery.data?.blocks ?? [];
  const selectedBlock =
    visibleBlocks.find(
      (block) => block.id === dashboardQuery.data?.selected_block_id,
    ) ??
    visibleBlocks.find((block) => block.id === requestedBlockId) ??
    visibleBlocks[0] ??
    null;
  const pendingTasks = dashboardQuery.data?.pending_tasks ?? [];
  const completedTasks = dashboardQuery.data?.completed_tasks ?? [];
  const pendingTaskGroups = useMemo(
    () => groupDashboardTasksByRole(pendingTasks),
    [pendingTasks],
  );
  const completedTaskGroups = useMemo(
    () => groupDashboardTasksByRole(completedTasks),
    [completedTasks],
  );
  const defaultPendingRole = useMemo(
    () => firstRoleWithTasks(pendingTaskGroups),
    [pendingTaskGroups],
  );
  const defaultCompletedRole = useMemo(
    () => firstRoleWithTasks(completedTaskGroups),
    [completedTaskGroups],
  );
  const intakeGate = intakeGateStateFromStatus(
    newCaseContextQuery.data?.anes_a_intake,
  );
  const currentIntakeBlockId =
    newCaseContextQuery.data?.anes_a_intake.current_block?.id ?? null;
  const currentIntakeBlock = currentIntakeBlockId
    ? (visibleBlocks.find((block) => block.id === currentIntakeBlockId) ?? null)
    : null;
  const anesACurrentBlockContributionCount = currentIntakeBlock
    ? currentIntakeBlock.counts.A.completed +
      currentIntakeBlock.counts.A.pending
    : 0;
  const anesANudgeStorageKey =
    auth.data?.id && currentIntakeBlockId
      ? anesANudgeDismissalKey({
          userId: auth.data.id,
          blockId: currentIntakeBlockId,
        })
      : null;
  const isAnesANudgeDismissed = anesANudgeStorageKey
    ? dismissedAnesANudgeKey === anesANudgeStorageKey ||
      localBrowserStorage.getString(anesANudgeStorageKey) === "true"
    : false;
  const shouldShowAnesANudge =
    Boolean(newCaseContextQuery.isSuccess) &&
    Boolean(newCaseContextQuery.data?.anes_a_intake.is_open) &&
    Boolean(currentIntakeBlock) &&
    !intakeGate &&
    anesACurrentBlockContributionCount === 0 &&
    !isAnesANudgeDismissed;
  useEffect(() => {
    if (!pendingRoleTouched) {
      setSelectedPendingRole(defaultPendingRole);
    }
  }, [defaultPendingRole, pendingRoleTouched]);

  useEffect(() => {
    if (dashboardQuery.isPlaceholderData || blockSelectionTouched || !selectedBlock) {
      return;
    }
    if (selectedBlock.counts.total.pending > 0) {
      return;
    }
    const correctionBlock = visibleBlocks.find(
      (block) =>
        block.id !== selectedBlock.id && (block.pending_correction_count ?? 0) > 0,
    );
    if (!correctionBlock || correctionBlock.id === requestedBlockId) {
      return;
    }
    setPendingRoleTouched(false);
    setRequestedBlockId(correctionBlock.id);
  }, [
    blockSelectionTouched,
    dashboardQuery.isPlaceholderData,
    requestedBlockId,
    selectedBlock,
    setRequestedBlockId,
    visibleBlocks,
  ]);

  useEffect(() => {
    if (!completedRoleTouched) {
      setSelectedCompletedRole(defaultCompletedRole);
    }
  }, [completedRoleTouched, defaultCompletedRole]);

  const dismissAnesANudge = useCallback(() => {
    if (anesANudgeStorageKey) {
      localBrowserStorage.setString(anesANudgeStorageKey, "true");
      setDismissedAnesANudgeKey(anesANudgeStorageKey);
      return;
    }
    setDismissedAnesANudgeKey(null);
  }, [anesANudgeStorageKey]);

  const selectPendingRole = useCallback((role: StudyRole) => {
    setPendingRoleTouched(true);
    setSelectedPendingRole(role);
  }, []);

  const selectCompletedRole = useCallback((role: StudyRole) => {
    setCompletedRoleTouched(true);
    setSelectedCompletedRole(role);
  }, []);

  const selectDashboardBlock = useCallback(
    (blockId: string) => {
      setBlockSelectionTouched(true);
      setRequestedBlockId(blockId);
    },
    [setRequestedBlockId],
  );

  const renderPendingTask = useCallback(
    (task: DashboardTaskItem, taskIndex: number) => {
      if (task.role === "A") {
        return (
          <div key={task.task_id} className="task-link-row">
            <Link
              to="/cases/$caseId"
              params={{ caseId: task.case_id }}
              className="nav-link task-link-main"
              data-dashboard-nav-item="task"
              data-dashboard-nav-section="pending"
              data-dashboard-nav-role={task.role}
              data-dashboard-nav-index={taskIndex}
              data-testid={`assigned-task-${task.role}-${task.task_id}`}
              tabIndex={-1}
              aria-label={taskDashboardLinkLabel({
                caseDisplayName: task.case_display_name,
                caseId: task.case_id,
                correction: task.work_kind === "rater_correction",
                statusLabel: humanizeTaskStatus(task.status),
                subsetSelected: task.subset_selected,
                stepLabel: humanizeWorkflowStep(task.task_step),
              })}
            >
              <DashboardTaskIdentity task={task} />
            </Link>
            <button
              type="button"
              className="danger-icon-button"
              data-testid={`delete-case-${task.case_id}`}
              aria-label={`Delete task for ${task.case_display_name}`}
              title={`Delete task for ${task.case_display_name}`}
              onClick={(event) => {
                event.preventDefault();
                event.stopPropagation();
                setDeleteTarget({
                  caseId: task.case_id,
                  caseLabel: `${task.case_display_name} (${task.case_id})`,
                });
              }}
            >
              <XCircleIcon />
            </button>
          </div>
        );
      }

      return (
        <Link
          key={task.task_id}
          to="/tasks/$taskId"
          params={{ taskId: task.task_id }}
          className="nav-link"
          data-dashboard-nav-item="task"
          data-dashboard-nav-section="pending"
          data-dashboard-nav-role={task.role}
          data-dashboard-nav-index={taskIndex}
          data-testid={`assigned-task-${task.role}-${task.task_id}`}
          tabIndex={-1}
          aria-label={taskDashboardLinkLabel({
            caseDisplayName: task.case_display_name,
            caseId: task.case_id,
            correction: task.work_kind === "rater_correction",
            statusLabel: humanizeTaskStatus(task.status),
            subsetSelected: task.subset_selected,
            stepLabel: humanizeWorkflowStep(task.task_step),
          })}
        >
          <DashboardTaskIdentity task={task} />
        </Link>
      );
    },
    [],
  );

  const renderCompletedTask = useCallback(
    (task: DashboardTaskItem, taskIndex: number) => {
      if (task.role === "A") {
        return (
          <Link
            key={task.task_id}
            to="/cases/$caseId"
            params={{ caseId: task.case_id }}
            className="nav-link"
            data-dashboard-nav-item="task"
            data-dashboard-nav-section="completed"
            data-dashboard-nav-role={task.role}
            data-dashboard-nav-index={taskIndex}
            tabIndex={-1}
            aria-label={taskDashboardLinkLabel({
              caseDisplayName: task.case_display_name,
              caseId: task.case_id,
              correction: task.work_kind === "rater_correction",
              statusLabel: "completed",
              subsetSelected: task.subset_selected,
              stepLabel: roleLabel(task.role),
            })}
          >
            <DashboardTaskIdentity task={task} completed />
          </Link>
        );
      }

      return (
        <Link
          key={task.task_id}
          to="/tasks/$taskId"
          params={{ taskId: task.task_id }}
          className="nav-link"
          data-dashboard-nav-item="task"
          data-dashboard-nav-section="completed"
          data-dashboard-nav-role={task.role}
          data-dashboard-nav-index={taskIndex}
          tabIndex={-1}
          aria-label={taskDashboardLinkLabel({
            caseDisplayName: task.case_display_name,
            caseId: task.case_id,
            correction: task.work_kind === "rater_correction",
            statusLabel: "completed",
            subsetSelected: task.subset_selected,
            stepLabel: roleLabel(task.role),
          })}
        >
          <DashboardTaskIdentity task={task} completed />
        </Link>
      );
    },
    [],
  );

  if (auth.isLoading || (!dashboardQuery.data && dashboardQuery.isLoading)) {
    return <LoadingState label="dashboard" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }
  if (
    (dashboardQuery.isError && !dashboardQuery.data) ||
    !dashboardQuery.data
  ) {
    return (
      <ErrorState
        message="Unable to load dashboard."
        onRetry={async () => {
          await retryQueries(dashboardQuery);
        }}
      />
    );
  }

  const confirmDeleteCase = async () => {
    if (!deleteTarget) {
      return;
    }
    await deleteCase(deleteTarget.caseId);
    setDeleteTarget(null);
    await queryClient.invalidateQueries({
      queryKey: queryKeys.tasks.raterDashboardRoot(),
    });
  };

  return (
    <StudyAppTabScopeProvider
      collectPageRegionStops={false}
      scopeId={`dashboard:${auth.data?.id ?? "unknown"}`}
    >
      <DashboardTabStopRegistrar
        dashboardNavigationRef={dashboardNavigationRef}
      />
      {intakeGate && isIntakeGateModalOpen ? (
        <Modal
          title={intakeGate.title}
          headerAside={
            intakeGate.blockLabel ? (
              <span className="panel-context-label">
                {intakeGate.blockLabel}
              </span>
            ) : null
          }
          onClose={() => setIsIntakeGateModalOpen(false)}
          panelClassName="modal-panel-compact"
        >
          <div className="field-stack">
            <p>{intakeGate.detail}</p>
            {intakeGate.reason ? (
              <div className="panel-context-label">{intakeGate.reason}</div>
            ) : null}
            <div className="modal-actions">
              <button
                type="button"
                className="primary-button"
                onClick={() => setIsIntakeGateModalOpen(false)}
              >
                Okay
              </button>
            </div>
          </div>
        </Modal>
      ) : null}
      <PageLayout
        title={page.title}
        badge={null}
        breadcrumbs={page.breadcrumbs}
        wide
        drawerInset
      >
        <div
          ref={dashboardNavigationRef}
          className="field-stack task-dashboard-page"
          onKeyDownCapture={handleDashboardNavigationKeyDown}
        >
          {workflowNotice ? (
            <div className="workflow-inline-notice">{workflowNotice}</div>
          ) : null}
          <PersonalGoalsPanel
            goalProgress={dashboardQuery.data.personal_goal_progress}
          />
          <DashboardBlocksPanel
            blocks={visibleBlocks}
            overallTotals={dashboardQuery.data.overall_totals}
            selectedBlockId={selectedBlock?.id ?? null}
            onSelectBlock={selectDashboardBlock}
            headerAction={
              <div className="inline-help">
                <span
                  ref={setCreateCaseNudgeAnchorElement}
                  className={
                    shouldShowAnesANudge
                      ? "dashboard-anes-a-nudge-target is-active"
                      : "dashboard-anes-a-nudge-target"
                  }
                >
                  {intakeGate ? (
                    <button
                      type="button"
                      className="nav-link compact-action-link nav-link-buttonlike nav-link-disabled"
                      data-testid="create-case-link"
                      data-tutorial-anchor="dashboard-create-case-link"
                      aria-disabled="true"
                      onClick={() => setIsIntakeGateModalOpen(true)}
                    >
                      Create new Anes-A case
                    </button>
                  ) : (
                    <Link
                      to="/cases/new"
                      className="nav-link compact-action-link"
                      data-testid="create-case-link"
                      data-tutorial-anchor="dashboard-create-case-link"
                    >
                      Create new Anes-A case
                    </Link>
                  )}
                </span>
                <HelpTip
                  text={
                    intakeGate?.detail ??
                    "Start a new Anes-A workflow for one patient case. This creates the case record and the Anes-A task."
                  }
                />
              </div>
            }
          />
          <DashboardAnesANudgePopover
            anchorElement={createCaseNudgeAnchorElement}
            isOpen={shouldShowAnesANudge}
            message={ANES_A_NUDGE_MESSAGE}
            onDismiss={dismissAnesANudge}
          />

          <div
            className="page-grid columns-2 task-dashboard-task-grid"
            data-tutorial-anchor="dashboard-task-lists"
          >
            <div className="page-card page-card-fill field-stack compact-home-card task-dashboard-card task-dashboard-task-card">
              <div className="panel-header-row">
                <div className="inline-help">
                  <h3>Pending Tasks</h3>
                  <HelpTip
                    text={PENDING_TASK_LIST_HELP}
                    label="Pending tasks help"
                  />
                </div>
                <span className="panel-context-label">
                  {selectedBlock
                    ? selectedBlock.display_label
                    : "No block selected"}
                </span>
              </div>
              <DashboardTaskRoleBrowser
                allEmptyMessage="No assigned tasks in this block."
                emptyRoleMessage={(role) =>
                  `No assigned ${roleLabel(role)} tasks.`
                }
                groups={pendingTaskGroups}
                kind="pending"
                renderTask={renderPendingTask}
                selectedRole={selectedPendingRole}
                onSelectedRoleChange={selectPendingRole}
              />
            </div>
            <div className="page-card page-card-fill field-stack compact-home-card task-dashboard-card task-dashboard-task-card">
              <div className="panel-header-row">
                <div className="inline-help">
                  <h3>Completed Tasks</h3>
                  <HelpTip
                    text={COMPLETED_TASK_LIST_HELP}
                    label="Completed tasks help"
                  />
                </div>
                <span className="panel-context-label">
                  {selectedBlock
                    ? selectedBlock.display_label
                    : "No block selected"}
                </span>
              </div>
              <DashboardTaskRoleBrowser
                allEmptyMessage="No completed tasks in this block yet."
                emptyRoleMessage={(role) =>
                  `No completed ${roleLabel(role)} tasks yet.`
                }
                groups={completedTaskGroups}
                kind="completed"
                renderTask={renderCompletedTask}
                selectedRole={selectedCompletedRole}
                onSelectedRoleChange={selectCompletedRole}
              />
            </div>
          </div>
        </div>
        {deleteTarget ? (
          <Modal
            title="Delete Anes-A case"
            onClose={() => setDeleteTarget(null)}
            panelClassName="modal-panel-compact"
          >
            <div className="field-stack">
              <p>
                Are you sure you want to delete task for{" "}
                {deleteTarget.caseLabel}?
              </p>
              <div className="modal-actions">
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => setDeleteTarget(null)}
                >
                  No
                </button>
                <button
                  type="button"
                  className="danger-button"
                  onClick={() => void confirmDeleteCase()}
                >
                  Yes
                </button>
              </div>
            </div>
          </Modal>
        ) : null}
      </PageLayout>
      <HelpDrawer
        open={helpOpen}
        onToggle={() => setHelpOpen((current) => !current)}
        surfaceId="dashboard"
        tutorialSectionId="dashboard"
        tutorialStepId="dashboard_overview"
      />
    </StudyAppTabScopeProvider>
  );
}
