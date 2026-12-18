import { useCallback, useEffect, useMemo, useState } from "react";

import type { RaterDashboardResponse } from "../../../api/workflows";
import { PageLayout } from "../../../components/common/PageScaffold";
import { PersonalGoalsPanel } from "../../../components/progress/PersonalGoalsPanel";
import {
  humanizeTaskStatus,
  humanizeWorkflowStep,
  roleLabel,
} from "../../../pageUtils";
import {
  TUTORIAL_ANES_A_CASE,
  TUTORIAL_REVIEWER_CASES,
} from "../tutorialScenario";
import { TutorialPreviewPanel, type TutorialPreviewProps } from "./shared";
import { DashboardBlocksPanel } from "../../workflows/components/DashboardBlocksPanel";
import {
  DashboardTaskIdentity,
  type DashboardTaskItem,
  DashboardTaskRoleBrowser,
  type StudyRole,
  firstRoleWithTasks,
  groupDashboardTasksByRole,
  taskDashboardLinkLabel,
} from "../../workflows/components/dashboardTaskList";

type DashboardPreviewTask = RaterDashboardResponse["pending_tasks"][number];
type DashboardTaskGroup = {
  pending_tasks: DashboardPreviewTask[];
  completed_tasks: DashboardPreviewTask[];
};
type DashboardTutorialFixture = RaterDashboardResponse & {
  tasks_by_block: Record<string, DashboardTaskGroup>;
};

function dashboardTask(
  task: Omit<DashboardPreviewTask, "correction_request_id" | "work_kind"> &
    Partial<Pick<DashboardPreviewTask, "correction_request_id" | "work_kind">>,
): DashboardPreviewTask {
  return {
    correction_request_id: null,
    work_kind: "standard",
    ...task,
  };
}

function buildDashboardFixture(): DashboardTutorialFixture {
  const counts = (completed: number, pending: number, overdue = 0) => ({
    completed,
    pending,
    overdue,
  });
  const block1Id = "11111111-1111-1111-1111-111111111111";
  const block2Id = "22222222-2222-2222-2222-222222222222";
  const block1PendingTasks: DashboardPreviewTask[] = [
    dashboardTask({
      task_id: TUTORIAL_ANES_A_CASE.taskId,
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa1001",
      case_id: TUTORIAL_ANES_A_CASE.caseId,
      case_uuid: TUTORIAL_ANES_A_CASE.caseUuid,
      case_display_name: TUTORIAL_ANES_A_CASE.displayName,
      subset_selected: null,
      role: "A",
      status: "task_in_progress",
      task_step: "manual_chart_review",
      workflow_step_id: "workflow-step-a-manual",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: TUTORIAL_REVIEWER_CASES.anes_b.taskId,
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa1002",
      case_id: TUTORIAL_REVIEWER_CASES.anes_b.caseId,
      case_uuid: TUTORIAL_REVIEWER_CASES.anes_b.caseUuid,
      case_display_name: TUTORIAL_REVIEWER_CASES.anes_b.displayName,
      subset_selected: true,
      role: "B",
      status: "task_assigned",
      task_step: "plan",
      workflow_step_id: "workflow-step-b-plan",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: TUTORIAL_REVIEWER_CASES.anes_c.taskId,
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa1003",
      case_id: TUTORIAL_REVIEWER_CASES.anes_c.caseId,
      case_uuid: TUTORIAL_REVIEWER_CASES.anes_c.caseUuid,
      case_display_name: TUTORIAL_REVIEWER_CASES.anes_c.displayName,
      subset_selected: true,
      role: "C",
      status: "task_assigned",
      task_step: "plan",
      workflow_step_id: "workflow-step-c-plan",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: TUTORIAL_REVIEWER_CASES.anes_d.taskId,
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa1004",
      case_id: TUTORIAL_REVIEWER_CASES.anes_d.caseId,
      case_uuid: TUTORIAL_REVIEWER_CASES.anes_d.caseUuid,
      case_display_name: TUTORIAL_REVIEWER_CASES.anes_d.displayName,
      subset_selected: true,
      role: "D",
      status: "task_assigned",
      task_step: "plan",
      workflow_step_id: "workflow-step-d-plan",
      workstream_id: "tutorial-dashboard",
    }),
  ];
  const block1CompletedTasks: DashboardPreviewTask[] = [
    dashboardTask({
      task_id: "TASK-A-0901",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0901",
      case_id: "CASE-0901",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb0901",
      case_display_name: "AR · 2030-02-28 · General Surgery",
      subset_selected: false,
      role: "A",
      status: "task_locked",
      task_step: "submitted",
      workflow_step_id: "workflow-step-a-submitted",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: "TASK-B-0902",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa0902",
      case_id: "CASE-0902",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb0902",
      case_display_name: "SC · 2030-02-28 · Orthopedic Surgery",
      subset_selected: false,
      role: "B",
      status: "task_locked",
      task_step: "submitted",
      workflow_step_id: "workflow-step-b-submitted",
      workstream_id: "tutorial-dashboard",
    }),
  ];
  const block2PendingTasks: DashboardPreviewTask[] = [
    dashboardTask({
      task_id: "TASK-A-2001",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa2001",
      case_id: "CASE-2001",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb2001",
      case_display_name: "JL · 2030-03-14 · Urology",
      subset_selected: null,
      role: "A",
      status: "task_assigned",
      task_step: "manual_chart_review",
      workflow_step_id: "workflow-step-a-manual-2",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: "TASK-B-2002",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa2002",
      case_id: "CASE-2002",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb2002",
      case_display_name: "NK · 2030-03-14 · Vascular Surgery",
      subset_selected: true,
      role: "B",
      status: "task_in_progress",
      task_step: "plan",
      workflow_step_id: "workflow-step-b-plan-2",
      workstream_id: "tutorial-dashboard",
    }),
    dashboardTask({
      task_id: "TASK-D-2004",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa2004",
      case_id: "CASE-2004",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb2004",
      case_display_name: "PM · 2030-03-15 · Thoracic Surgery",
      subset_selected: true,
      role: "D",
      status: "task_assigned",
      task_step: "plan",
      workflow_step_id: "workflow-step-d-plan-2",
      workstream_id: "tutorial-dashboard",
    }),
  ];
  const block2CompletedTasks: DashboardPreviewTask[] = [
    dashboardTask({
      task_id: "TASK-A-1901",
      task_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaa1901",
      case_id: "CASE-1901",
      case_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbb1901",
      case_display_name: "DW · 2030-03-11 · ENT",
      subset_selected: false,
      role: "A",
      status: "task_locked",
      task_step: "submitted",
      workflow_step_id: "workflow-step-a-submitted-2",
      workstream_id: "tutorial-dashboard",
    }),
  ];
  return {
    anes_a_intake: {
      completed_case_count: 2,
      is_open: true,
      goal_case_count: 250,
      goal_pause_goal_case_count: null,
      message: "Anes-A intake is open.",
      reason: "open",
      resume_allowed: true,
      current_block: {
        id: block1Id,
        block_id: "BLOCK-1",
        display_label: "Block 1",
        start_at: "2030-03-03T08:00:00Z",
        end_at: "2030-03-09T07:59:59Z",
        phase: "phase_1_active",
        intake_enabled: true,
      },
    },
    selected_block_id: block1Id,
    blocks: [
      {
        id: block1Id,
        block_id: "BLOCK-1",
        display_label: "Block 1",
        start_at: "2030-03-03T08:00:00Z",
        end_at: "2030-03-09T07:59:59Z",
        intake_enabled: true,
        is_current_block: true,
        phase: "phase_1_active",
        pending_correction_count: 0,
        counts: { A: counts(2, 1), B: counts(1, 2), C: counts(1, 1), D: counts(0, 1), total: counts(4, 5) },
      },
      {
        id: block2Id,
        block_id: "BLOCK-2",
        display_label: "Block 2",
        start_at: "2030-03-10T08:00:00Z",
        end_at: "2030-03-16T07:59:59Z",
        intake_enabled: false,
        is_current_block: false,
        phase: "phase_2_active",
        pending_correction_count: 0,
        counts: { A: counts(3, 0), B: counts(2, 1), C: counts(1, 0), D: counts(1, 0), total: counts(7, 1) },
      },
    ],
    pending_tasks: block1PendingTasks,
    completed_tasks: block1CompletedTasks,
    tasks_by_block: {
      [block1Id]: { pending_tasks: block1PendingTasks, completed_tasks: block1CompletedTasks },
      [block2Id]: { pending_tasks: block2PendingTasks, completed_tasks: block2CompletedTasks },
    },
    overall_totals: { A: counts(5, 1), B: counts(3, 3), C: counts(2, 1), D: counts(1, 1), total: counts(11, 6) },
    personal_goal_progress: {
      roles: [
        { workflow_role: "A", label: "Anes-A", completed_case_count: 5, goal_case_count: 16, goal_met: false, remaining_case_count: 11, is_disabled: false },
        { workflow_role: "B", label: "Anes-B", completed_case_count: 3, goal_case_count: 16, goal_met: false, remaining_case_count: 13, is_disabled: false },
        { workflow_role: "C", label: "Anes-C", completed_case_count: 2, goal_case_count: 8, goal_met: false, remaining_case_count: 6, is_disabled: false },
        { workflow_role: "D", label: "Anes-D", completed_case_count: 1, goal_case_count: 8, goal_met: false, remaining_case_count: 7, is_disabled: false },
      ],
      total_completed_case_count: 11,
      total_goal_case_count: 48,
      total_goal_met: false,
      total_remaining_case_count: 37,
    },
  };
}

export function DashboardTutorialPreview({ onNavigate, step }: TutorialPreviewProps) {
  const dashboard = useMemo(() => buildDashboardFixture(), []);
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(dashboard.selected_block_id);
  const [selectedPendingRole, setSelectedPendingRole] = useState<StudyRole>("A");
  const [selectedCompletedRole, setSelectedCompletedRole] = useState<StudyRole>("A");
  const [pendingRoleTouched, setPendingRoleTouched] = useState(false);
  const [completedRoleTouched, setCompletedRoleTouched] = useState(false);
  const selectedBlock = dashboard.blocks.find((block) => block.id === selectedBlockId) ?? dashboard.blocks[0];
  const selectedTasks =
    dashboard.tasks_by_block[selectedBlock.id] ?? {
      pending_tasks: dashboard.pending_tasks,
      completed_tasks: dashboard.completed_tasks,
    };
  const pendingTaskGroups = useMemo(
    () => groupDashboardTasksByRole(selectedTasks.pending_tasks),
    [selectedTasks.pending_tasks],
  );
  const completedTaskGroups = useMemo(
    () => groupDashboardTasksByRole(selectedTasks.completed_tasks),
    [selectedTasks.completed_tasks],
  );
  const defaultPendingRole = useMemo(
    () => firstRoleWithTasks(pendingTaskGroups),
    [pendingTaskGroups],
  );
  const defaultCompletedRole = useMemo(
    () => firstRoleWithTasks(completedTaskGroups),
    [completedTaskGroups],
  );

  const navigateForTask = useCallback((task: DashboardPreviewTask, isPendingTask = false) => {
    if (task.role === "A") {
      onNavigate("anes_a", "anes_a_manual_chart_review");
      return;
    }
    if (task.role === "B") {
      onNavigate("anes_b", isPendingTask ? "reviewer_eligibility" : "reviewer_plan");
      return;
    }
    if (task.role === "C") {
      onNavigate("anes_c", isPendingTask ? "reviewer_eligibility" : "reviewer_plan");
      return;
    }
    onNavigate("anes_d", isPendingTask ? "reviewer_eligibility" : "reviewer_plan");
  }, [onNavigate]);
  const selectPendingRole = useCallback((role: StudyRole) => {
    setPendingRoleTouched(true);
    setSelectedPendingRole(role);
  }, []);
  const selectCompletedRole = useCallback((role: StudyRole) => {
    setCompletedRoleTouched(true);
    setSelectedCompletedRole(role);
  }, []);
  const renderPendingTask = useCallback(
    (task: DashboardTaskItem, taskIndex: number) => (
      <button
        key={task.task_id}
        type="button"
        className="nav-link tutorial-task-link"
        data-dashboard-nav-item="task"
        data-dashboard-nav-section="pending"
        data-dashboard-nav-role={task.role}
        data-dashboard-nav-index={taskIndex}
        data-testid={`tutorial-task-${task.role}-${task.task_id}`}
        aria-label={taskDashboardLinkLabel({
          caseDisplayName: task.case_display_name,
          caseId: task.case_id,
          correction: task.work_kind === "rater_correction",
          statusLabel: humanizeTaskStatus(task.status),
          subsetSelected: task.subset_selected,
          stepLabel: humanizeWorkflowStep(task.task_step),
        })}
        onClick={() => navigateForTask(task, true)}
      >
        <DashboardTaskIdentity task={task} />
      </button>
    ),
    [navigateForTask],
  );
  const renderCompletedTask = useCallback(
    (task: DashboardTaskItem, taskIndex: number) => (
      <button
        key={task.task_id}
        type="button"
        className="nav-link tutorial-task-link"
        data-dashboard-nav-item="task"
        data-dashboard-nav-section="completed"
        data-dashboard-nav-role={task.role}
        data-dashboard-nav-index={taskIndex}
        data-testid={`tutorial-task-${task.role}-${task.task_id}`}
        aria-label={taskDashboardLinkLabel({
          caseDisplayName: task.case_display_name,
          caseId: task.case_id,
          correction: task.work_kind === "rater_correction",
          statusLabel: "completed",
          subsetSelected: task.subset_selected,
          stepLabel: roleLabel(task.role),
        })}
        onClick={() => navigateForTask(task)}
      >
        <DashboardTaskIdentity task={task} completed />
      </button>
    ),
    [navigateForTask],
  );

  useEffect(() => {
    if (!pendingRoleTouched) {
      setSelectedPendingRole(defaultPendingRole);
    }
  }, [defaultPendingRole, pendingRoleTouched]);

  useEffect(() => {
    if (!completedRoleTouched) {
      setSelectedCompletedRole(defaultCompletedRole);
    }
  }, [completedRoleTouched, defaultCompletedRole]);

  return (
    <TutorialPreviewPanel note={step.tutorialNote}>
      <PageLayout title="Task Dashboard" breadcrumbs={[{ label: "Task Dashboard" }]} wide>
        <div className="field-stack task-dashboard-page">
          <PersonalGoalsPanel goalProgress={dashboard.personal_goal_progress} />
          <DashboardBlocksPanel
            blocks={dashboard.blocks}
            overallTotals={dashboard.overall_totals}
            selectedBlockId={selectedBlock.id}
            onSelectBlock={setSelectedBlockId}
            headerAction={
              <button
                type="button"
                className="nav-link compact-action-link"
                data-tutorial-anchor="dashboard-create-case-link"
                onClick={() => onNavigate("anes_a", "anes_a_new_case")}
              >
                Create new Anes-A case
              </button>
            }
          />
          <div className="page-grid columns-2 task-dashboard-task-grid" data-tutorial-anchor="dashboard-task-lists">
            <div className="page-card page-card-fill field-stack compact-home-card task-dashboard-card task-dashboard-task-card">
              <div className="panel-header-row">
                <h3>Pending Tasks</h3>
                <span className="panel-context-label">{selectedBlock.display_label}</span>
              </div>
              <DashboardTaskRoleBrowser
                allEmptyMessage="No assigned tasks in this block."
                emptyRoleMessage={(role) => `No assigned ${roleLabel(role)} tasks.`}
                groups={pendingTaskGroups}
                kind="pending"
                renderTask={renderPendingTask}
                selectedRole={selectedPendingRole}
                onSelectedRoleChange={selectPendingRole}
              />
            </div>
            <div className="page-card page-card-fill field-stack compact-home-card task-dashboard-card task-dashboard-task-card">
              <div className="panel-header-row">
                <h3>Completed Tasks</h3>
                <span className="panel-context-label">{selectedBlock.display_label}</span>
              </div>
              <DashboardTaskRoleBrowser
                allEmptyMessage="No completed tasks in this block yet."
                emptyRoleMessage={(role) => `No completed ${roleLabel(role)} tasks yet.`}
                groups={completedTaskGroups}
                kind="completed"
                renderTask={renderCompletedTask}
                selectedRole={selectedCompletedRole}
                onSelectedRoleChange={selectCompletedRole}
              />
            </div>
          </div>
        </div>
      </PageLayout>
    </TutorialPreviewPanel>
  );
}
