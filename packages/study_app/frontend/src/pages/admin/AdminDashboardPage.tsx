import { useState } from "react";

import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import { queryKeys } from "../../api/queryKeys";
import {
  bulkDismissNotifications,
  bulkReadNotifications,
  dismissNotification,
  getBlockIntakeHistory,
  getAdminDashboard,
  getAnesAIntakeControl,
  listNotifications,
  markNotificationRead,
} from "../../api/admin";
import { intakeGateStateFromStatus } from "../../api/workflows";
import {
  buildAdminCasesBrowseSearch,
  buildAdminCasesLiveTaskSearch,
  buildAdminCasesPlannerSearch,
} from "./workspace";
import {
  ErrorState,
  InlineHelpLabel,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { formatActionErrorToast, useToast } from "../../components/common/ToastProvider";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { helpForBlockPhase } from "../../lifecycleHelp";
import { adminPageMetadata } from "../../pageMetadata";
import { humanizeAdminBlockPhase } from "../../pageUtils";
import { retryQueries } from "../../retryQueries";
import { AdminBlockIntakeHistoryModal } from "./AdminBlockIntakeHistoryModal";
import { AdminCasesBlockIntakeStatusModal } from "./cases/AdminCasesBlockIntakeStatusModal";
import { AdminDashboardMetricGroup } from "./components/AdminDashboardMetricGroup";
import { NotificationPanel } from "./components/NotificationPanel";
import { metricCount, metricValue } from "./components/adminDashboardFormatters";
import { useAnesAIntakeControlMutation } from "./useAnesAIntakeControlMutation";

type GoalAwareIntakeStatus = {
  completed_case_count?: number;
  goal_case_count?: number;
  goal_pause_goal_case_count?: number | null;
  message?: string;
  reason?:
    | "open"
    | "no_current_block"
    | "admin_paused"
    | "goal_reached"
    | "awaiting_admin_resume";
  resume_allowed?: boolean;
};

const INTAKE_REASON_LABELS: Record<NonNullable<GoalAwareIntakeStatus["reason"]>, string> = {
  admin_paused: "Admin paused",
  awaiting_admin_resume: "Awaiting admin resume",
  goal_reached: "Accrual goal reached",
  no_current_block: "No current block",
  open: "Open",
};

export function AdminDashboardPage() {
  const page = adminPageMetadata("Dashboard");
  const auth = useProtectedPage({ requiredRole: "admin" });
  const navigate = useNavigate();
  const toast = useToast();
  const [dashboardIntakeReason, setDashboardIntakeReason] = useState("");
  const [dashboardIntakeTarget, setDashboardIntakeTarget] = useState<{
    blockLabel: string;
    nextEnabled: boolean;
  } | null>(null);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);
  const anesAIntakeControl = useAnesAIntakeControlMutation();
  const dashboardQuery = useQuery({
    queryKey: queryKeys.admin.dashboard(),
    queryFn: getAdminDashboard,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const intakeControlQuery = useQuery({
    queryKey: queryKeys.admin.anesAIntakeControl(),
    queryFn: getAnesAIntakeControl,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const notificationsQuery = useQuery({
    queryKey: queryKeys.notifications.all(),
    queryFn: listNotifications,
    enabled: auth.isAuthenticated && auth.hasRequiredRole,
  });
  const hasDedicatedIntakeControl = intakeControlQuery.data !== undefined;
  const intakeHistoryBlockId = hasDedicatedIntakeControl
    ? intakeControlQuery.data.current_block?.id
    : (dashboardQuery.data?.phase_focus?.current_phase_1_block as { id?: string } | undefined)?.id;
  const intakeHistoryQuery = useQuery({
    queryKey: queryKeys.blocks.intakeHistory(intakeHistoryBlockId),
    queryFn: async () => {
      if (!intakeHistoryBlockId) {
        throw new Error("No current Phase 1 block selected.");
      }
      return getBlockIntakeHistory(intakeHistoryBlockId);
    },
    enabled:
      auth.isAuthenticated &&
      auth.hasRequiredRole &&
      isHistoryModalOpen &&
      Boolean(intakeHistoryBlockId),
  });

  if (
    auth.isLoading ||
    dashboardQuery.isLoading ||
    intakeControlQuery.isLoading ||
    notificationsQuery.isLoading
  ) {
    return <LoadingState label="admin" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated || auth.isForbidden) {
    return null;
  }
  if (
    (dashboardQuery.isError && !dashboardQuery.data) ||
    (intakeControlQuery.isError && !intakeControlQuery.data) ||
    (notificationsQuery.isError && !notificationsQuery.data) ||
    !dashboardQuery.data
  ) {
    return (
      <ErrorState
        message="Unable to load the admin dashboard."
        onRetry={async () => {
          await retryQueries(dashboardQuery, intakeControlQuery, notificationsQuery);
        }}
      />
    );
  }

  const dashboard = dashboardQuery.data;
  const intakeControl = intakeControlQuery.data;
  const anesAIntake = intakeControl?.anes_a_intake ?? dashboard.anes_a_intake;
  const goalAwareIntake = anesAIntake as typeof anesAIntake & GoalAwareIntakeStatus;
  const futureAutoCreatedBlocksIntakeEnabled =
    intakeControl?.future_auto_created_blocks_intake_enabled ??
    dashboard.phase_focus?.future_auto_created_block_intake_default?.intake_enabled;
  const notifications = notificationsQuery.data ?? [];
  const currentPhase1Block = (hasDedicatedIntakeControl
    ? intakeControl?.current_block ?? anesAIntake.current_block
    : dashboard?.phase_focus?.current_phase_1_block ?? anesAIntake.current_block) as
    | { id?: string; display_label?: string; phase?: string; intake_enabled?: boolean }
    | undefined;
  const hasCurrentIntakeBlock = Boolean(currentPhase1Block ?? anesAIntake.current_block);
  const assignmentPreviewBlock = dashboard?.phase_focus?.assignment_preview_block as
    | { id?: string; display_label?: string; draft_view_available?: boolean; phase?: string }
    | undefined;
  const phase2FocusBlock = dashboard?.phase_focus?.phase_2_focus_block as
    | { id?: string; display_label?: string; phase?: string }
    | undefined;
  const assignmentPreviewStatus = dashboard?.phase_focus?.assignment_preview_status as
    | { generated_at?: string | null; is_stale?: boolean; ready_count?: number; blocked_count?: number }
    | undefined;
  const currentPhase1IntakeAudit = dashboard?.phase_focus?.current_phase_1_intake_audit as
    | { actor_display_name?: string | null; occurred_at?: string | null; reason?: string | null }
    | undefined;
  const intakeReason = goalAwareIntake.reason;
  const hasGoalIntakeConstraint =
    intakeReason === "goal_reached" || intakeReason === "awaiting_admin_resume";
  const intakeGate =
    hasCurrentIntakeBlock || hasGoalIntakeConstraint
      ? intakeGateStateFromStatus(anesAIntake)
      : null;
  const currentBlockIntakeEnabled = hasCurrentIntakeBlock || hasGoalIntakeConstraint
    ? anesAIntake.is_open
    : futureAutoCreatedBlocksIntakeEnabled ?? intakeControl?.intake_enabled ?? false;
  const completedCaseCount = goalAwareIntake.completed_case_count;
  const goalCaseCount = goalAwareIntake.goal_case_count;
  const goalPauseGoalCaseCount = goalAwareIntake.goal_pause_goal_case_count;
  const hasGoalCounts =
    typeof completedCaseCount === "number" && typeof goalCaseCount === "number";
  const isAtAccrualGoal =
    typeof completedCaseCount === "number" &&
    typeof goalCaseCount === "number" &&
    goalCaseCount > 0 &&
    completedCaseCount >= goalCaseCount;
  const isGoalAwareResume =
    !currentBlockIntakeEnabled &&
    (intakeReason === "goal_reached" || intakeReason === "awaiting_admin_resume");
  const resumeUnavailable =
    !currentBlockIntakeEnabled &&
    (isAtAccrualGoal ||
      intakeReason === "goal_reached" ||
      (isGoalAwareResume && goalAwareIntake.resume_allowed === false));
  const intakeActionLabel = currentBlockIntakeEnabled
    ? "Pause Anes-A Intake"
    : isGoalAwareResume
      ? "Resume Anes-A Intake"
      : "Open Anes-A Intake";
  const resumeExplanation = isAtAccrualGoal
    ? "Anes-A intake cannot resume while completed cases meet or exceed the goal. Increase the Component 1 goal first."
    : goalPauseGoalCaseCount !== null &&
        goalPauseGoalCaseCount !== undefined &&
        typeof goalCaseCount === "number" &&
        goalCaseCount <= goalPauseGoalCaseCount
      ? `Anes-A intake paused at a goal of ${goalPauseGoalCaseCount}. Increase the Component 1 goal above ${goalPauseGoalCaseCount} before resuming.`
    : intakeReason === "awaiting_admin_resume"
      ? "The Component 1 goal was increased, but intake did not reopen automatically. An admin must resume intake."
      : null;
  const dashboardIntakeErrorMessage = anesAIntakeControl.mutation.isError
    ? anesAIntakeControl.mutation.error instanceof Error
      ? anesAIntakeControl.mutation.error.message
      : "Unable to update Anes-A intake."
    : null;

  const closeDashboardIntakeDialog = () => {
    setDashboardIntakeTarget(null);
    setDashboardIntakeReason("");
    anesAIntakeControl.mutation.reset();
  };

  const openDashboardIntakeDialog = (nextEnabled: boolean) => {
    setDashboardIntakeReason("");
    anesAIntakeControl.mutation.reset();
    setDashboardIntakeTarget({
      blockLabel: currentPhase1Block?.display_label ?? "Study-wide intake",
      nextEnabled,
    });
  };

  const overviewMetrics = dashboard.overview as Record<string, unknown> | undefined;
  const operationsMetrics = dashboard.operations as Record<string, unknown> | undefined;
  const exportHealthMetrics = dashboard.export_health as Record<string, unknown> | undefined;
  const needsAdminActionCount = metricCount(overviewMetrics, "needs_admin_action_cases");
  const overdueEscalationsCount = metricCount(overviewMetrics, "overdue_escalations");
  const overdueWarningsCount = metricCount(overviewMetrics, "overdue_warnings");
  const unreadNotificationsCount = metricCount(overviewMetrics, "unread_notifications");
  const plannerReadyCount = assignmentPreviewStatus?.ready_count ?? 0;
  const plannerBlockedCount = assignmentPreviewStatus?.blocked_count ?? 0;
  const plannerIsStale = Boolean(assignmentPreviewStatus?.generated_at && assignmentPreviewStatus.is_stale);
  const openTaskQueueSearch = buildAdminCasesLiveTaskSearch({
    blockScope: { kind: "all" },
    page: 1,
  });
  const adminQueueSearch = buildAdminCasesLiveTaskSearch({
    admin_queue: "yes",
    blockScope: { kind: "all" },
    page: 1,
  });
  const primaryAction = intakeGate
    ? {
        title:
          intakeReason === "goal_reached"
            ? "Anes-A accrual goal reached"
            : intakeReason === "awaiting_admin_resume"
              ? "Anes-A intake requires admin resume"
              : "Anes-A intake paused",
        detail: [goalAwareIntake.message?.trim() || intakeGate.detail, resumeExplanation]
          .filter(Boolean)
          .join(" "),
        actionLabel: intakeActionLabel,
        onClick: () => openDashboardIntakeDialog(!currentBlockIntakeEnabled),
        actionClassName: currentBlockIntakeEnabled ? "danger-button" : "primary-button",
        disabled: resumeUnavailable,
      }
    : needsAdminActionCount > 0
      ? {
          title: "Admin attention needed now",
          detail: `${needsAdminActionCount} cases need intervention across reassignment, assignment concerns, or protocol issues.`,
          actionLabel: "Review Admin Queue",
          onClick: () =>
            void navigate({
              to: "/admin/cases",
              search: adminQueueSearch,
            }),
          actionClassName: "primary-button",
          disabled: false,
        }
      : plannerIsStale
        ? {
            title: "Assignment Plan needs review",
            detail: "Assignment Plan data is stale. Refresh the plan before publishing or triaging queue work.",
            actionLabel: "Open Plan",
            onClick: () =>
              assignmentPreviewBlock?.id &&
              assignmentPreviewBlock.draft_view_available &&
              void navigate({
                to: "/admin/cases",
                search: buildAdminCasesPlannerSearch({
                  blockId: assignmentPreviewBlock.id,
                  page: 1,
                }),
              }),
            actionClassName: "primary-button",
            disabled: !assignmentPreviewBlock?.id || !assignmentPreviewBlock.draft_view_available,
          }
        : {
            title: "Operations are stable",
            detail: "No urgent admin interventions are highlighted right now. Use the dashboard to monitor queue health and current block progress.",
            actionLabel: "Open Current Cases",
            onClick: () =>
              currentPhase1Block?.id &&
              void navigate({
                to: "/admin/cases",
                search: buildAdminCasesBrowseSearch({
                  view: "cases",
                  blockScope: { kind: "block", blockId: currentPhase1Block.id },
                  page: 1,
                }),
              }),
            actionClassName: "primary-button",
            disabled: !currentPhase1Block?.id,
          };
  const notificationPanel = (
    <NotificationPanel
      notifications={notifications}
      variant="command-center"
      onRead={async (notificationId) => {
        try {
          await markNotificationRead(notificationId);
          await notificationsQuery.refetch();
          await dashboardQuery.refetch();
          toast.success("Marked notification read.");
        } catch (error) {
          toast.error(
            formatActionErrorToast(
              "mark the notification read",
              error,
              "Failed to mark the notification read.",
            ),
          );
        }
      }}
      onDismiss={async (notificationId) => {
        try {
          await dismissNotification(notificationId);
          await notificationsQuery.refetch();
          await dashboardQuery.refetch();
          toast.success("Dismissed notification.");
        } catch (error) {
          toast.error(
            formatActionErrorToast(
              "dismiss the notification",
              error,
              "Failed to dismiss the notification.",
            ),
          );
        }
      }}
      onBulkRead={async (notificationIds) => {
        try {
          await bulkReadNotifications(notificationIds);
          await notificationsQuery.refetch();
          await dashboardQuery.refetch();
          toast.success(`Marked ${notificationIds.length} notifications read.`);
        } catch (error) {
          toast.error(
            formatActionErrorToast(
              "mark the visible notifications read",
              error,
              "Failed to mark the visible notifications read.",
            ),
          );
        }
      }}
      onBulkDismiss={async (notificationIds) => {
        try {
          await bulkDismissNotifications(notificationIds);
          await notificationsQuery.refetch();
          await dashboardQuery.refetch();
          toast.success(`Dismissed ${notificationIds.length} notifications.`);
        } catch (error) {
          toast.error(
            formatActionErrorToast(
              "dismiss the visible notifications",
              error,
              "Failed to dismiss the visible notifications.",
            ),
          );
        }
      }}
    />
  );

  return (
    <PageLayout
      title={page.title}
      description={undefined}
      titleHelp={page.description}
      badge="Admin"
      breadcrumbs={page.breadcrumbs}
      wide
    >
      <div className="admin-dashboard-stack">
        <section className="page-card admin-dashboard-command-strip">
          <div className="admin-dashboard-command-main">
            <div className="field-stack">
              <div className="panel-context-label">Daily Operations Command Center</div>
              <h2>{primaryAction.title}</h2>
              <p>{primaryAction.detail}</p>
              {intakeGate && currentPhase1IntakeAudit?.reason ? (
                <div className="panel-context-label">
                  Last change: {currentPhase1IntakeAudit.actor_display_name ?? "Admin"} -{" "}
                  {currentPhase1IntakeAudit.reason}
                </div>
              ) : null}
            </div>
            <div className="admin-dashboard-command-actions">
              <button
                type="button"
                className={primaryAction.actionClassName}
                onClick={primaryAction.onClick}
                disabled={primaryAction.disabled}
              >
                {primaryAction.actionLabel}
              </button>
              <button
                type="button"
                className="ghost-button"
                onClick={() =>
                  void navigate({
                    to: "/admin/cases",
                    search: openTaskQueueSearch,
                  })
                }
              >
                Open Task Queue
              </button>
            </div>
          </div>
          <div className="admin-dashboard-command-kpis" aria-label="Headline KPIs" role="group">
            <div className="admin-dashboard-command-kpi">
              <span>Admin action</span>
              <strong>{metricValue(overviewMetrics, "needs_admin_action_cases")}</strong>
            </div>
            <div className="admin-dashboard-command-kpi">
              <span>Open tasks</span>
              <strong>{metricValue(overviewMetrics, "open_tasks")}</strong>
            </div>
            <div className="admin-dashboard-command-kpi">
              <span>Overdue escalated</span>
              <strong>{metricValue(overviewMetrics, "overdue_escalations")}</strong>
            </div>
            <div className="admin-dashboard-command-kpi">
              <span>Unread alerts</span>
              <strong>{metricValue(overviewMetrics, "unread_notifications")}</strong>
            </div>
          </div>
        </section>

        <div className="admin-dashboard-command-center-grid">
          <div className="admin-dashboard-primary-column">
            <section className="page-card admin-dashboard-flow-board">
              <div className="admin-dashboard-section-header">
                <div className="admin-dashboard-section-heading">
                  <div className="panel-context-label">Flow board</div>
                  <h2>Phase 1 intake to Phase 2 active</h2>
                </div>
              </div>
              <div className="admin-dashboard-flow-steps">
                <article className="admin-dashboard-flow-step">
                  <div className="field-stack">
                    <InlineHelpLabel
                      label={<span className="panel-context-label">Phase 1 intake</span>}
                      help={helpForBlockPhase("phase_1_active")}
                      helpLabel="Phase 1 active help"
                    />
                    <h3>Current Block</h3>
                    <strong>{currentPhase1Block?.display_label ?? "No current block"}</strong>
                    <div className="panel-context-label">
                      {currentPhase1Block?.phase
                        ? humanizeAdminBlockPhase({
                            phase: currentPhase1Block.phase,
                          })
                        : "Unavailable"}
                    </div>
                    <div>
                      <span
                        className={`mini-status-pill ${currentBlockIntakeEnabled ? "intake-open-pill" : "intake-paused-pill"}`}
                      >
                        {currentBlockIntakeEnabled ? "Intake open" : "Intake paused"}
                      </span>
                    </div>
                    {hasGoalCounts ? (
                      <div className="panel-context-label">
                        Completed / goal: {completedCaseCount} / {goalCaseCount}
                      </div>
                    ) : null}
                    {intakeReason ? (
                      <div className="panel-context-label">
                        Reason: {INTAKE_REASON_LABELS[intakeReason]}
                      </div>
                    ) : null}
                    {resumeExplanation ? <p>{resumeExplanation}</p> : null}
                    <div className="panel-context-label">
                      This control also sets the default for future auto-created blocks.
                    </div>
                  </div>
                  <div className="admin-dashboard-flow-actions">
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={!currentPhase1Block?.id}
                      onClick={() =>
                        currentPhase1Block?.id &&
                        void navigate({
                          to: "/admin/cases",
                          search: buildAdminCasesBrowseSearch({
                            view: "cases",
                            blockScope: { kind: "block", blockId: currentPhase1Block.id },
                            page: 1,
                          }),
                        })
                      }
                    >
                      Open Cases
                    </button>
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={resumeUnavailable}
                      title={resumeUnavailable ? resumeExplanation ?? undefined : undefined}
                      onClick={() => openDashboardIntakeDialog(!currentBlockIntakeEnabled)}
                    >
                      {intakeActionLabel}
                    </button>
                    <button
                      type="button"
                      className="ghost-button"
                      aria-label="View Intake History"
                      title="View Intake History"
                      disabled={!currentPhase1Block?.id}
                      onClick={() => setIsHistoryModalOpen(true)}
                    >
                      History
                    </button>
                  </div>
                </article>

                <article className="admin-dashboard-flow-step">
                  <div className="field-stack">
                    <InlineHelpLabel
                      label={<span className="panel-context-label">Assignment Plan</span>}
                      help={helpForBlockPhase("phase_2_queue")}
                      helpLabel="Phase 2 queue help"
                    />
                    <h3>Plan Preview</h3>
                    <strong>{assignmentPreviewBlock?.display_label ?? "No queue block"}</strong>
                    <div className="panel-context-label">
                      {assignmentPreviewBlock?.phase
                        ? humanizeAdminBlockPhase({
                            phase: assignmentPreviewBlock.phase,
                          })
                        : "Plan preview unavailable"}
                    </div>
                    <div className="panel-context-label">
                      {assignmentPreviewStatus?.generated_at
                        ? plannerIsStale
                          ? "Assignment Plan stale"
                          : `Ready ${plannerReadyCount} - Blocked ${plannerBlockedCount}`
                        : "Plan refreshes when opened"}
                    </div>
                  </div>
                  <div className="admin-dashboard-flow-actions">
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={!assignmentPreviewBlock?.id || !assignmentPreviewBlock?.draft_view_available}
                      onClick={() =>
                        assignmentPreviewBlock?.id &&
                        assignmentPreviewBlock.draft_view_available &&
                        void navigate({
                          to: "/admin/cases",
                          search: buildAdminCasesPlannerSearch({
                            blockId: assignmentPreviewBlock.id,
                            page: 1,
                          }),
                        })
                      }
                    >
                      Open Plan
                    </button>
                  </div>
                </article>

                <article className="admin-dashboard-flow-step">
                  <div className="field-stack">
                    <InlineHelpLabel
                      label={<span className="panel-context-label">Phase 2 active</span>}
                      help={helpForBlockPhase("phase_2_active")}
                      helpLabel="Phase 2 active help"
                    />
                    <h3>Active Focus</h3>
                    <strong>{phase2FocusBlock?.display_label ?? "No phase 2 focus block"}</strong>
                    <div className="panel-context-label">
                      {phase2FocusBlock?.phase
                        ? humanizeAdminBlockPhase({
                            phase: phase2FocusBlock.phase,
                          })
                        : "Unavailable"}
                    </div>
                  </div>
                  <div className="admin-dashboard-flow-actions">
                    <button
                      type="button"
                      className="ghost-button"
                      disabled={!phase2FocusBlock?.id}
                      onClick={() =>
                        phase2FocusBlock?.id &&
                        void navigate({
                          to: "/admin/cases",
                          search: buildAdminCasesLiveTaskSearch({
                            blockScope: { kind: "block", blockId: phase2FocusBlock.id },
                            page: 1,
                          }),
                        })
                      }
                    >
                      Open Phase 2
                    </button>
                  </div>
                </article>
              </div>
            </section>

            <AdminDashboardMetricGroup
              eyebrow="Risk panel"
              title="Admin action paths"
              description="Aggregate risks that need review, with deep links into the relevant queue."
              metrics={[
                {
                  label: "Admin action",
                  value: metricValue(overviewMetrics, "needs_admin_action_cases"),
                  detail: "Open the admin queue.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: adminQueueSearch,
                    }),
                  className: needsAdminActionCount > 0 ? "admin-dashboard-metric-card-alert" : undefined,
                },
                {
                  label: "Overdue escalations",
                  value: metricValue(overviewMetrics, "overdue_escalations"),
                  detail: "Escalated overdue tasks.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: buildAdminCasesLiveTaskSearch({
                        blockScope: { kind: "all" },
                        status: "task_overdue_escalated",
                        page: 1,
                      }),
                    }),
                  className: overdueEscalationsCount > 0 ? "admin-dashboard-metric-card-alert" : undefined,
                },
                {
                  label: "Needs Assignment",
                  value: metricValue(overviewMetrics, "needs_reassignment_cases"),
                  detail: "Cases waiting for assignment changes.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: buildAdminCasesLiveTaskSearch({
                        admin_queue: "yes",
                        blockScope: { kind: "all" },
                        admin_action: "needs_reassignment",
                        page: 1,
                      }),
                    }),
                },
                {
                  label: "Protocol deviations",
                  value: metricValue(overviewMetrics, "protocol_deviation_cases"),
                  detail: "Cases with protocol deviation flags.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: buildAdminCasesLiveTaskSearch({
                        admin_queue: "yes",
                        blockScope: { kind: "all" },
                        admin_action: "protocol_deviation",
                        page: 1,
                      }),
                    }),
                },
                {
                  label: "Stale plan",
                  value: plannerIsStale ? "Yes" : "No",
                  detail: "Review the Assignment Plan before publishing.",
                  disabled: !assignmentPreviewBlock?.id || !assignmentPreviewBlock?.draft_view_available,
                  onClick: () =>
                    assignmentPreviewBlock?.id &&
                    assignmentPreviewBlock.draft_view_available &&
                    void navigate({
                      to: "/admin/cases",
                      search: buildAdminCasesPlannerSearch({
                        blockId: assignmentPreviewBlock.id,
                        page: 1,
                      }),
                    }),
                  className: plannerIsStale ? "admin-dashboard-metric-card-attention" : undefined,
                },
                {
                  label: "Export failures",
                  value: metricValue(exportHealthMetrics, "failed_runs"),
                  detail: "Open export operations.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/exports",
                      search: {},
                    }),
                  className:
                    metricCount(exportHealthMetrics, "failed_runs") > 0
                      ? "admin-dashboard-metric-card-alert"
                      : undefined,
                },
              ]}
            />
          </div>

          <aside className="admin-dashboard-command-sidebar">
            {notificationPanel}
            <AdminDashboardMetricGroup
              eyebrow="Progress and throughput"
              title="Current workload"
              description="Live workload and cumulative release context next to the admin inbox."
              className="admin-dashboard-throughput-panel"
              metrics={[
                {
                  label: "Open tasks",
                  value: metricValue(overviewMetrics, "open_tasks"),
                  detail: "Live queue across active tasks.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: openTaskQueueSearch,
                    }),
                },
                {
                  label: "Phase 2 active cases",
                  value: metricValue(overviewMetrics, "phase_2_active_cases"),
                  detail: "Cases currently in live evaluation.",
                  onClick: () =>
                    void navigate({
                      to: "/admin/cases",
                      search: buildAdminCasesBrowseSearch({
                        view: "cases",
                        blockScope: { kind: "phase", phase: "phase_2_active" },
                        page: 1,
                      }),
                    }),
                },
                {
                  label: "Completed cases",
                  value: metricValue(overviewMetrics, "completed_cases"),
                  detail: "Cases fully completed.",
                },
                {
                  label: "Phase 2 releases",
                  value: metricValue(operationsMetrics, "published_assignments"),
                  detail: "Published assignment decisions.",
                },
              ]}
              footer={`${unreadNotificationsCount} unread notification${unreadNotificationsCount === 1 ? "" : "s"} remain in the admin inbox.`}
            />
          </aside>
        </div>

        <div className="admin-dashboard-section-grid admin-dashboard-lower-priority-grid">
          <AdminDashboardMetricGroup
            eyebrow="Progress"
            title="Workflow progress"
            description="Lower-priority completion and queue context."
            metrics={[
              {
                label: "Overdue warnings",
                value: metricValue(overviewMetrics, "overdue_warnings"),
                detail: "Tasks nearing escalation.",
                className: overdueWarningsCount > 0 ? "admin-dashboard-metric-card-attention" : undefined,
              },
              {
                label: "Ready in plan",
                value: plannerReadyCount,
                detail: "Cases ready in the Assignment Plan.",
              },
              {
                label: "Blocked in plan",
                value: plannerBlockedCount,
                detail: "Cases blocked from assignment planning.",
              },
              {
                label: "Released assignments",
                value: metricValue(operationsMetrics, "released_assignments"),
                detail: "Assignments already released live.",
              },
            ]}
          />
          <AdminDashboardMetricGroup
            eyebrow="Operational health"
            title="Workflow Ops"
            description="Background system signals for the current study workflow."
            className="admin-dashboard-ops-panel"
            metrics={[
              {
                label: "Tracked blocks",
                value: metricValue(operationsMetrics, "tracked_blocks"),
                detail: "Current tracked study blocks.",
              },
              {
                label: "Active notifications",
                value: metricValue(operationsMetrics, "active_notifications"),
                detail: "Operational messages still active.",
              },
              {
                label: "Corrections",
                value: metricValue(operationsMetrics, "correction_count"),
                detail: "Workflow corrections logged.",
              },
              {
                label: "Export failures",
                value: metricValue(exportHealthMetrics, "failed_runs"),
                detail: "Failed export runs.",
              },
            ]}
            footer={
              metricCount(exportHealthMetrics, "failed_runs") > 0
                ? `Export failures still require follow-up: ${metricValue(exportHealthMetrics, "failed_runs")}.`
                : undefined
            }
          />
        </div>
      </div>
      <AdminCasesBlockIntakeStatusModal
        blockLabel={dashboardIntakeTarget?.blockLabel ?? null}
        errorMessage={dashboardIntakeErrorMessage}
        isOpen={dashboardIntakeTarget !== null}
        isPending={anesAIntakeControl.mutation.isPending}
        nextEnabled={dashboardIntakeTarget?.nextEnabled ?? false}
        openActionLabel={isGoalAwareResume ? "Resume Anes-A Intake" : undefined}
        onClose={closeDashboardIntakeDialog}
        onConfirm={() => {
          if (!dashboardIntakeTarget) {
            return;
          }
          anesAIntakeControl.mutation.mutate(
            {
              intakeEnabled: dashboardIntakeTarget.nextEnabled,
              reason: dashboardIntakeReason.trim(),
            },
            {
              onSuccess: () => {
                closeDashboardIntakeDialog();
              },
            },
          );
        }}
        onReasonChange={setDashboardIntakeReason}
        reason={dashboardIntakeReason}
      />
      <AdminBlockIntakeHistoryModal
        blockLabel={currentPhase1Block?.display_label ?? null}
        errorMessage={
          intakeHistoryQuery.isError
            ? intakeHistoryQuery.error instanceof Error
              ? intakeHistoryQuery.error.message
              : "Unable to load intake history for this block."
            : null
        }
        isLoading={intakeHistoryQuery.isLoading || intakeHistoryQuery.isFetching}
        isOpen={isHistoryModalOpen}
        items={intakeHistoryQuery.isFetching ? [] : intakeHistoryQuery.data?.items ?? []}
        onClose={() => setIsHistoryModalOpen(false)}
      />
    </PageLayout>
  );
}
