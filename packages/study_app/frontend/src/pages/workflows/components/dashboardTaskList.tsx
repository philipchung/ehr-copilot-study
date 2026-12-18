import type { ReactNode } from "react";

import type { RaterDashboardResponse } from "../../../api/workflows";
import {
  type AdminLifecycleBadge,
  AdminLifecycleChip,
} from "../../../components/admin/AdminLifecycleChip";
import {
  humanizeTaskStatus,
  humanizeWorkflowStep,
  roleLabel,
} from "../../../pageUtils";

export const STUDY_ROLES = ["A", "B", "C", "D"] as const;

export type StudyRole = (typeof STUDY_ROLES)[number];
export type DashboardTaskItem = RaterDashboardResponse["pending_tasks"][number];
export type DashboardTaskPanelKind = "pending" | "completed";
export type DashboardRoleTaskGroup = {
  role: StudyRole;
  tasks: DashboardTaskItem[];
};

export function taskDashboardLinkLabel(args: {
  caseDisplayName: string;
  caseId: string;
  correction?: boolean;
  statusLabel: string;
  subsetSelected?: boolean | null;
  stepLabel: string;
}) {
  return [
    args.caseDisplayName,
    args.caseId,
    args.statusLabel,
    args.stepLabel,
    args.correction ? "Correction" : null,
    args.subsetSelected ? "Subset Case" : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function dashboardTaskTone(status: string): AdminLifecycleBadge["tone"] {
  if (status === "task_locked") {
    return "locked";
  }
  if (
    status === "task_needs_reassignment" ||
    status === "task_needs_assignment" ||
    status === "task_overdue_warning" ||
    status === "task_overdue_escalated"
  ) {
    return "danger";
  }
  if (status === "task_assigned" || status === "task_in_progress") {
    return "assigned";
  }
  return "not-applicable";
}

export function dashboardTaskBadges(
  task: DashboardTaskItem,
  completed = false,
): AdminLifecycleBadge[] {
  const subsetBadges: AdminLifecycleBadge[] = task.subset_selected
    ? [{ label: "Subset Case", tone: "locked", kind: "overlay" }]
    : [];
  const correctionBadges: AdminLifecycleBadge[] =
    task.work_kind === "rater_correction"
      ? [{ label: "Correction", tone: "assigned", kind: "overlay" }]
      : [];
  if (completed) {
    return [
      ...subsetBadges,
      ...correctionBadges,
      { label: "Completed", tone: "locked", kind: "primary" },
    ];
  }
  const tone = dashboardTaskTone(task.status);
  return [
    {
      label: humanizeTaskStatus(task.status),
      tone,
      kind: "primary",
    },
    {
      label: humanizeWorkflowStep(task.task_step),
      tone,
      kind: "secondary",
    },
    ...correctionBadges,
    ...subsetBadges,
  ];
}

export function DashboardTaskIdentity(props: {
  task: DashboardTaskItem;
  completed?: boolean;
}) {
  return (
    <div className="field-stack task-dashboard-task-identity">
      <div className="task-dashboard-task-copy">
        <strong title={props.task.case_display_name}>
          {props.task.case_display_name}
        </strong>
        <div className="task-dashboard-task-subtitle">
          <span>Case ID {props.task.case_id}</span>
          <span>Task ID {props.task.task_id}</span>
        </div>
      </div>
      <div className="task-dashboard-task-badges">
        {dashboardTaskBadges(props.task, props.completed).map((badge) => (
          <AdminLifecycleChip
            key={`${props.task.task_id}-${badge.label}`}
            {...badge}
          />
        ))}
      </div>
    </div>
  );
}

export function groupDashboardTasksByRole(
  taskSet: DashboardTaskItem[],
): DashboardRoleTaskGroup[] {
  return STUDY_ROLES.map((role) => ({
    role,
    tasks: taskSet.filter((task) => task.role === role),
  }));
}

export function firstRoleWithTasks(groups: DashboardRoleTaskGroup[]) {
  return groups.find((group) => group.tasks.length > 0)?.role ?? "A";
}

export function roleTaskCountLabel(args: {
  count: number;
  kind: DashboardTaskPanelKind;
  role: StudyRole;
}) {
  const taskLabel = args.count === 1 ? "task" : "tasks";
  return `${roleLabel(args.role)}, ${args.count} ${args.kind} ${taskLabel}`;
}

export function DashboardTaskRoleBrowser(props: {
  allEmptyMessage: string;
  emptyRoleMessage: (role: StudyRole) => string;
  groups: DashboardRoleTaskGroup[];
  kind: DashboardTaskPanelKind;
  renderTask: (task: DashboardTaskItem, taskIndex: number) => ReactNode;
  selectedRole: StudyRole;
  onSelectedRoleChange: (role: StudyRole) => void;
}) {
  const selectedGroup =
    props.groups.find((group) => group.role === props.selectedRole) ??
    props.groups[0] ??
    null;
  const selectedTasks = selectedGroup?.tasks ?? [];
  const hasAnyTasks = props.groups.some((group) => group.tasks.length > 0);
  const selectedRoleIndex = Math.max(
    0,
    props.groups.findIndex((group) => group.role === props.selectedRole),
  );

  return (
    <div className="task-dashboard-role-browser">
      <div
        className="task-dashboard-role-rail"
        aria-label={`${props.kind === "pending" ? "Pending" : "Completed"} task roles`}
      >
        {props.groups.map((group, roleIndex) => (
          <button
            key={group.role}
            type="button"
            className={`task-dashboard-role-button${
              group.role === props.selectedRole ? " is-selected" : ""
            }`}
            data-dashboard-nav-item="role"
            data-dashboard-nav-section={props.kind}
            data-dashboard-nav-role={group.role}
            aria-pressed={group.role === props.selectedRole}
            tabIndex={roleIndex === selectedRoleIndex ? 0 : -1}
            aria-label={roleTaskCountLabel({
              count: group.tasks.length,
              kind: props.kind,
              role: group.role,
            })}
            onClick={() => props.onSelectedRoleChange(group.role)}
          >
            <span>{roleLabel(group.role)}</span>
            <span className="task-dashboard-role-count">
              {group.tasks.length}
            </span>
          </button>
        ))}
      </div>
      <div className="task-dashboard-role-content">
        {selectedTasks.length ? (
          <div className="task-dashboard-role-task-list">
            {selectedTasks.map((task, taskIndex) =>
              props.renderTask(task, taskIndex),
            )}
          </div>
        ) : (
          <div className="panel-empty-state task-dashboard-role-empty-state">
            {hasAnyTasks && selectedGroup
              ? props.emptyRoleMessage(selectedGroup.role)
              : props.allEmptyMessage}
          </div>
        )}
      </div>
    </div>
  );
}
