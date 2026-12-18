import { type ReactNode, useState } from "react";

import { Link } from "@tanstack/react-router";

export { buildAdminReturnHref } from "./workspace";
import { buildWorkflowSearch } from "../../workflowRouting";
import {
  AdminCasesSearch,
  buildAdminCasesTaskDetailSearch,
  buildAdminReturnHref as buildAdminReturnHrefImpl,
} from "./workspace";
import type {
  AdminWorkspaceCaseLifecycleSummary,
  AdminWorkspaceCaseListItem,
  AdminWorkspaceTaskCard,
  StudyRole,
} from "../../api/admin";
import { CaseTaskIdentity } from "../../components/CaseTaskIdentity";
import { ChevronDownIcon, ChevronRightIcon, XCircleIcon } from "../../components/Icons";
import { InlineHelpLabel } from "../../components/common/PageScaffold";
import { BreadcrumbItem, PageNavBar } from "../../components/PageNavBar";
import {
  AdminLifecycleBadge,
  AdminLifecycleChip,
  AdminLifecycleChipTone,
} from "../../components/admin/AdminLifecycleChip";
import {
  formatDateLabel,
  humanizeAdminTaskStatus,
  humanizeAdminTaskStep,
  NEEDS_ASSIGNMENT_LABEL,
  roleLabel,
  yesNoPendingLabel,
} from "../../pageUtils";
import { visibleAnesAWorkflowStep } from "../../terminology";
import { CaseWorkflowView, TaskWorkflowView } from "../../workflowViews";
import { SUBSET_SELECTED_HELP } from "../../lifecycleHelp";

export const TABLE_PAGE_SIZE = 50;
export const EXPORT_LEDGER_PAGE_SIZE = 50;

export type AdminCaseRoleStatusKey = "a_status" | "b_status" | "c_status" | "d_status";
export type AdminCaseRoleAssigneeKey = "a_assignee" | "b_assignee" | "c_assignee" | "d_assignee";

export const ROLE_STATUS_SEARCH_KEY: Record<"A" | "B" | "C" | "D", AdminCaseRoleStatusKey> = {
  A: "a_status",
  B: "b_status",
  C: "c_status",
  D: "d_status",
};

export const ROLE_ASSIGNEE_SEARCH_KEY: Record<"A" | "B" | "C" | "D", AdminCaseRoleAssigneeKey> = {
  A: "a_assignee",
  B: "b_assignee",
  C: "c_assignee",
  D: "d_assignee",
};

type CaseTaskCellSummary = {
  role: StudyRole;
  task_id: string | null;
  assignee_user_id: string | null;
  assignee_display_name: string | null;
  status: string | null;
  task_step: string | null;
  due_at: string | null;
  submitted_at: string | null;
  locked_at: string | null;
  draft_present: boolean;
  draft_assignee_user_id: string | null;
  draft_assignee_display_name: string | null;
  draft_status: string | null;
  draft_candidate_count: number;
  draft_unassignable: boolean;
};

function cardByRole(
  taskCards: AdminWorkspaceCaseListItem["task_cards"],
  role: StudyRole,
): AdminWorkspaceTaskCard | undefined {
  return taskCards.find((card) => card.role === role);
}

function caseTaskCell(
  card: AdminWorkspaceTaskCard | undefined,
  role: StudyRole,
): CaseTaskCellSummary {
  return {
    role,
    task_id: card?.current?.task_id ?? null,
    assignee_user_id: card?.current?.assignee_user_id ?? null,
    assignee_display_name: card?.current?.assignee_display_name ?? null,
    status: card?.current?.status ?? null,
    task_step: card?.current?.task_step ?? null,
    due_at: card?.current?.due_at ?? null,
    submitted_at: card?.current?.submitted_at ?? null,
    locked_at: card?.current?.locked_at ?? null,
    draft_present: Boolean(card?.planned),
    draft_assignee_user_id: card?.planned?.assignee_user_id ?? null,
    draft_assignee_display_name: card?.planned?.assignee_display_name ?? null,
    draft_status: card?.planned?.status ?? null,
    draft_candidate_count: card?.planned?.candidate_count ?? 0,
    draft_unassignable: card?.planned?.unassignable ?? false,
  };
}

export function summarizeFilters(parts: Array<string | null | false | undefined>) {
  const active = parts.filter((value): value is string => Boolean(value));
  return active.length ? active.join(" · ") : "No active filters";
}

type AdminCaseTaskDisplay = {
  emptyLabel?: string;
  title?: string | null;
  badges: AdminLifecycleBadge[];
  draftDetailLabel?: string | null;
  returnHref?: string;
  primaryActionLabel?: string;
  caseTarget?: {
    caseId: string;
    view: CaseWorkflowView;
  };
  taskTarget?: {
    taskId: string;
    view?: TaskWorkflowView;
  };
  tasksWorkbenchSearch?: AdminCasesSearch | null;
  testId?: string;
  ariaLabel?: string;
};

export type AdminCaseTaskCardAction = {
  label: string;
  onSelect: () => void;
  ariaLabel?: string;
  disabled?: boolean;
  title?: string;
};

function evaluatorLabel(args: {
  displayName?: string | null;
  userId?: string | null;
  candidateCount?: number | null;
}) {
  if (args.displayName ?? args.userId) {
    return args.displayName ?? args.userId ?? null;
  }
  if ((args.candidateCount ?? 0) > 0) {
    const count = args.candidateCount ?? 0;
    return `No evaluator (${count} candidate${count === 1 ? "" : "s"})`;
  }
  return "No evaluator";
}

function currentEvaluatorLabel(args: {
  displayName?: string | null;
  userId?: string | null;
}) {
  return args.displayName ?? args.userId ?? "Unassigned";
}

function assigneeComparisonKey(args: {
  displayName?: string | null;
  userId?: string | null;
}) {
  return args.userId ?? args.displayName ?? null;
}

function adminCaseOverviewRows(args: {
  caseId: string;
  focusedTaskId?: string | null;
  patientMrn: string | null | undefined;
  procedureDate: string | null | undefined;
  procedureName: string | null | undefined;
  surgicalSpecialty: string | null | undefined;
  subsetSelected: boolean | null | undefined;
  assignmentBlockLabel?: string | null;
  caseStatus?: string | null | undefined;
}) {
  type OverviewRow = {
    label: string;
    value: ReactNode;
    help?: string;
  };

  const rows: Array<OverviewRow | null> = [
    {
      label: "Case ID",
      value: (
        <span className="admin-case-inspector-inline-chip-value">
          <span>{args.caseId}</span>
          {args.caseStatus ? (
            <AdminLifecycleChip {...buildAdminCaseStatusBadge(args.caseStatus)} />
          ) : null}
        </span>
      ),
    },
    args.focusedTaskId ? { label: "Focused task", value: args.focusedTaskId } : null,
    { label: "MRN", value: args.patientMrn?.trim() ? args.patientMrn : "—" },
    { label: "Procedure", value: args.procedureName?.trim() ? args.procedureName : "—" },
    { label: "Procedure date", value: formatDateLabel(args.procedureDate) },
    {
      label: "Specialty",
      value: args.surgicalSpecialty?.trim() ? args.surgicalSpecialty : "—",
    },
    {
      label: "Subset selected",
      value: yesNoPendingLabel(args.subsetSelected),
      help: SUBSET_SELECTED_HELP,
    },
    args.assignmentBlockLabel
      ? { label: "Assignment block", value: args.assignmentBlockLabel }
      : null,
  ];
  return rows.filter((row): row is OverviewRow => row !== null);
}

export function adminTaskTone(status: string | null | undefined) {
  if (["locked", "task_locked", "task_superseded"].includes(status ?? "")) {
    return "locked" as const;
  }
  if (["assigned", "task_assigned", "task_in_progress"].includes(status ?? "")) {
    return "assigned" as const;
  }
  if (
    [
      "task_needs_reassignment",
      "task_needs_assignment",
      "awaiting_assignment",
      "unassigned",
      "task_overdue_warning",
      "task_overdue_escalated",
    ].includes(status ?? "")
  ) {
    return "danger" as const;
  }
  if (["draft", "pending"].includes(status ?? "")) {
    return "unassigned" as const;
  }
  return "not-applicable" as const;
}

export function adminCaseTone(status: string | null | undefined) {
  if (status === "case_complete") {
    return "locked" as const;
  }
  if (["case_phase_1_ready", "case_phase_2_active"].includes(status ?? "")) {
    return "assigned" as const;
  }
  if (["case_phase_1_active"].includes(status ?? "")) {
    return "unassigned" as const;
  }
  if (["case_void"].includes(status ?? "")) {
    return "danger" as const;
  }
  return "not-applicable" as const;
}

export function buildAdminCaseStatusBadge(status: string | null | undefined): AdminLifecycleBadge {
  return {
    label: status ? status.replace(/^case_/, "").split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ") : "Not applicable",
    tone: adminCaseTone(status),
    kind: "primary",
  };
}

export function buildAdminSubsetBadge(value: boolean | null | undefined): AdminLifecycleBadge {
  return {
    label: value === null || value === undefined ? "Pending" : value ? "Yes" : "No",
    tone:
      value === null || value === undefined
        ? "not-applicable"
        : value
          ? "locked"
          : "unassigned",
    kind: "overlay",
  };
}

export function adminAssignmentAttentionTone(state: string | null | undefined) {
  if (state === "protocol_deviation") {
    return "danger" as const;
  }
  if (state === "pending_reviewer_response") {
    return "assigned" as const;
  }
  if (state === "escalated_to_admin") {
    return "danger" as const;
  }
  return "not-applicable" as const;
}

function stepBadgeTone(status: string | null | undefined): AdminLifecycleChipTone {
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
  if (status === "task_superseded") {
    return "not-applicable";
  }
  return "assigned";
}

export function buildAdminTaskStatusBadge(status: string | null | undefined): AdminLifecycleBadge {
  if (status === "task_superseded") {
    return {
      label: humanizeAdminTaskStatus(status),
      tone: "not-applicable",
      kind: "metadata",
    };
  }
  return {
    label: humanizeAdminTaskStatus(status ?? "task_assigned"),
    tone: adminTaskTone(status),
    kind: "primary",
  };
}

export function buildAdminTaskStepBadge(args: {
  status: string | null | undefined;
  taskStep: string | null | undefined;
}): AdminLifecycleBadge | null {
  const label = humanizeAdminTaskStep(args.taskStep, args.status);
  if (!label) {
    return null;
  }
  return {
    label,
    tone: stepBadgeTone(args.status),
    kind: "secondary",
  };
}

export function buildAdminTaskLifecycleBadges(args: {
  status: string | null | undefined;
  taskStep: string | null | undefined;
}): AdminLifecycleBadge[] {
  const badges = [buildAdminTaskStatusBadge(args.status)];
  const stepBadge = buildAdminTaskStepBadge(args);
  if (stepBadge) {
    badges.push(stepBadge);
  }
  return badges;
}

export function buildAdminAssignmentAttentionBadges(task: {
  assignment_attention_state: string | null | undefined;
  active_assignment_concern_status?: string | null | undefined;
}): AdminLifecycleBadge[] {
  const labels = [task.assignment_attention_state ? task.assignment_attention_state.replace(/^case_/, "").split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ") : "Clear"];
  if (task.active_assignment_concern_status) {
    const concernLabel = task.active_assignment_concern_status
      .replace(/^case_/, "")
      .split("_")
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(" ");
    if (!labels.includes(concernLabel)) {
      labels.push(concernLabel);
    }
  }
  return labels.map((label) => ({
    label,
    tone:
      label ===
      (task.assignment_attention_state
        ? task.assignment_attention_state
            .replace(/^case_/, "")
            .split("_")
            .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
            .join(" ")
        : "Clear")
        ? adminAssignmentAttentionTone(task.assignment_attention_state)
        : "assigned",
    kind: "overlay",
  }));
}

type AdminActionBadgeStatus =
  | "none"
  | "action_required"
  | "needs_reassignment"
  | "assignment_concern_escalated"
  | "protocol_deviation"
  | "no_action"
  | "multiple";

function titleCaseStatus(status: string) {
  const value = status.replaceAll("_", " ");
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export function humanizeAdminActionStatus(
  status: AdminActionBadgeStatus | string,
) {
  switch (status) {
    case "action_required":
      return "Action required";
    case "needs_reassignment":
      return NEEDS_ASSIGNMENT_LABEL;
    case "assignment_concern_escalated":
      return "Assignment concern escalated";
    case "protocol_deviation":
      return "Protocol deviation";
    case "no_action":
      return "No action";
    case "multiple":
      return "Multiple";
    default:
      return status === "none" ? "None" : titleCaseStatus(status);
  }
}

export function buildAdminActionBadge(
  status: AdminActionBadgeStatus | string,
): AdminLifecycleBadge {
  return {
    label: humanizeAdminActionStatus(status),
    tone:
      status === "none" || status === "no_action"
        ? "not-applicable"
        : "danger",
    kind: "primary",
  };
}

function normalizeAdminActionReasonLabel(reason: string) {
  return reason
    .replaceAll("Needs Reassignment", NEEDS_ASSIGNMENT_LABEL)
    .replaceAll("Needs reassignment", NEEDS_ASSIGNMENT_LABEL);
}

function normalizeAdminActionStatus(
  status: AdminActionBadgeStatus | string | null | undefined,
) {
  return status?.trim() ? status : "none";
}

export function buildAdminCaseLifecycleActionDisplay(
  caseItem: AdminWorkspaceCaseListItem,
) {
  const lifecycleSummary: AdminWorkspaceCaseLifecycleSummary | null =
    caseItem.lifecycle_summary;
  const status = normalizeAdminActionStatus(
    lifecycleSummary?.public_action_status,
  );
  const reasons = (lifecycleSummary?.visible_reasons ?? []).map(
    normalizeAdminActionReasonLabel,
  );
  const needsAdminAction =
    lifecycleSummary?.public_action_bucket === "action_required" ||
    lifecycleSummary?.public_action_bucket === "multiple" ||
    !["none", "no_action"].includes(status);

  return {
    badge: buildAdminActionBadge(status),
    hasMeaningfulAdminAction:
      needsAdminAction ||
      !["none", "no_action"].includes(status) ||
      reasons.length > 0,
    needsAdminAction,
    reasons,
    status,
  };
}

function buildByTaskSearchForRoleCell(
  row: AdminWorkspaceCaseListItem,
  role: "B" | "C" | "D",
  cell: CaseTaskCellSummary,
  mode: NonNullable<AdminCasesSearch["mode"]> = cell.task_id ? "live" : "preview",
): AdminCasesSearch | null {
  const blockId = row.assignment_block_id ?? row.block_id;
  if (!blockId) {
    return null;
  }
  if (!cell.task_id && !cell.draft_present) {
    return null;
  }
  return buildAdminCasesTaskDetailSearch({
    mode,
    blockId,
    caseId: row.case_id,
    taskId: cell.task_id ?? undefined,
    role,
  });
}

function chartReviewPlanCreationView(row: AdminWorkspaceCaseListItem): CaseWorkflowView {
  const step = visibleAnesAWorkflowStep(
    caseTaskCell(cardByRole(row.task_cards, "A"), "A").task_step,
  );
  if (
    row.subset_selected ||
    step === "updated_plan" ||
    step === "utility_questionnaire" ||
    step === "submitted"
  ) {
    return "updated_plan";
  }
  if (step === "chat_ehr_chart_review") {
    return "chat_ehr_chart_review";
  }
  return "manual_chart_review";
}

function caseEvalTaskView(cell: CaseTaskCellSummary): CaseWorkflowView | undefined {
  const step = cell.task_step;
  if (!cell.task_id) {
    return undefined;
  }
  if (step === "submitted") {
    return "submitted";
  }
  return step === "utility_questionnaire" ? "utility_questionnaire" : "updated_plan";
}

function taskEvalTaskView(
  cell: CaseTaskCellSummary,
  role: "B" | "C" | "D",
): TaskWorkflowView | undefined {
  const step = cell.task_step;
  if (!cell.task_id) {
    return undefined;
  }
  if (step === "submitted") {
    return "submitted";
  }
  if (role === "D") {
    return step === "efficiency_questionnaire" ? "efficiency_questionnaire" : "plan";
  }
  return step === "utility_questionnaire" ? "utility_questionnaire" : "plan";
}

export function buildChartReviewPlanCreationDisplay(
  row: AdminWorkspaceCaseListItem,
): AdminCaseTaskDisplay {
  const cell = caseTaskCell(cardByRole(row.task_cards, "A"), "A");
  if (!cell.task_id) {
    return {
      emptyLabel: "Not created",
      title: null,
      badges: [{ label: "Not created", tone: "unassigned", kind: "primary" }],
    };
  }
  return {
    primaryActionLabel: "Open workflow",
    caseTarget: {
      caseId: row.case_id,
      view: chartReviewPlanCreationView(row),
    },
    title: currentEvaluatorLabel({
      displayName: cell.assignee_display_name,
      userId: cell.assignee_user_id,
    }),
    badges: buildAdminTaskLifecycleBadges({
      status: cell.status ?? "task_in_progress",
      taskStep: visibleAnesAWorkflowStep(cell.task_step) ?? "manual_chart_review",
    }),
    testId: `case-cell-chart-review-plan-${row.case_id}`,
    ariaLabel: `Open chart review and plan creation for ${row.case_id}`,
  };
}

export function buildAnesAEvalDisplay(
  row: AdminWorkspaceCaseListItem,
): AdminCaseTaskDisplay {
  const cell = caseTaskCell(cardByRole(row.task_cards, "A"), "A");
  if (!row.subset_selected) {
    return {
      title: null,
      badges: [{ label: "Not applicable", tone: "not-applicable", kind: "primary" }],
      emptyLabel: "Not applicable",
    };
  }
  if (!cell.task_id) {
    return {
      title: null,
      badges: [{ label: "Not created", tone: "unassigned", kind: "primary" }],
      emptyLabel: "Not created",
    };
  }
  return {
    primaryActionLabel: "Open workflow",
    caseTarget: {
      caseId: row.case_id,
      view: caseEvalTaskView(cell) ?? "utility_questionnaire",
    },
    title: currentEvaluatorLabel({
      displayName: cell.assignee_display_name,
      userId: cell.assignee_user_id,
    }),
    badges: buildAdminTaskLifecycleBadges({
      status: cell.status ?? "task_in_progress",
      taskStep: cell.task_step ?? "utility_questionnaire",
    }),
    testId: `case-cell-anes-a-eval-${row.case_id}`,
    ariaLabel: `Open Anes-A evaluation for ${row.case_id}`,
  };
}

export function buildRoleEvalDisplay(
  row: AdminWorkspaceCaseListItem,
  role: "B" | "C" | "D",
  options?: {
    mode?: NonNullable<AdminCasesSearch["mode"]>;
  },
): AdminCaseTaskDisplay {
  const mode = options?.mode ?? "live";
  const card = cardByRole(row.task_cards, role);
  const cell = caseTaskCell(card, role);
  const draftTask = card?.planned ?? null;
  const draftPresent = Boolean(
    draftTask
      ? !draftTask.informational_only && draftTask.status !== "not_applicable"
      : cell.draft_present,
  );
  const draftStatus = String(draftTask?.status ?? cell.draft_status ?? "draft");
  const draftUnassignable = draftTask?.unassignable ?? cell.draft_unassignable;
  const draftAssigneeDisplayName =
    draftTask?.assignee_display_name ?? cell.draft_assignee_display_name;
  const draftAssigneeUserId =
    draftTask?.assignee_user_id ?? cell.draft_assignee_user_id;
  const draftCandidateCount = draftTask?.candidate_count ?? cell.draft_candidate_count;

  if (mode === "preview" && draftPresent) {
    const currentLabel = currentEvaluatorLabel({
      displayName: cell.assignee_display_name,
      userId: cell.assignee_user_id,
    });
    const plannedLabel = evaluatorLabel({
      displayName: draftAssigneeDisplayName,
      userId: draftAssigneeUserId,
      candidateCount: draftCandidateCount,
    });
    const currentAssigneeKey = assigneeComparisonKey({
      displayName: cell.assignee_display_name,
      userId: cell.assignee_user_id,
    });
    const plannedAssigneeKey = assigneeComparisonKey({
      displayName: draftAssigneeDisplayName,
      userId: draftAssigneeUserId,
    });
    const plannedDiffersFromCurrent =
      currentAssigneeKey !== plannedAssigneeKey || !currentAssigneeKey;

    return {
      primaryActionLabel: cell.task_id ? "Open Task" : undefined,
      taskTarget: cell.task_id
        ? {
            taskId: cell.task_id,
            view: taskEvalTaskView(cell, role),
          }
        : undefined,
      title: `Planned: ${plannedLabel}`,
      badges: [
        {
          label: `Planned ${humanizeAdminTaskStatus(draftStatus)}`,
          tone: draftUnassignable ? "danger" : "unassigned",
          kind: "primary",
        },
      ],
      draftDetailLabel: plannedDiffersFromCurrent
        ? `Current: ${currentLabel} -> Planned: ${plannedLabel}`
        : undefined,
      tasksWorkbenchSearch: buildByTaskSearchForRoleCell(row, role, cell, "preview"),
      testId: `case-cell-anes-${role.toLowerCase()}-eval-${row.case_id}`,
      ariaLabel: `Open ${roleLabel(role)} evaluation for ${row.case_id}`,
    };
  }

  if (!cell.task_id) {
    return {
      title: null,
      badges: [{ label: "Not created", tone: "unassigned", kind: "primary" }],
      emptyLabel: "Not created",
    };
  }
  return {
    primaryActionLabel: "Open Task",
    taskTarget: {
      taskId: cell.task_id,
      view: taskEvalTaskView(cell, role),
    },
    title: cell.assignee_display_name ?? cell.assignee_user_id ?? "Unassigned",
    badges: buildAdminTaskLifecycleBadges({
      status: cell.status ?? "task_assigned",
      taskStep: cell.task_step ?? "task_started",
    }),
    tasksWorkbenchSearch: buildByTaskSearchForRoleCell(row, role, cell, "live"),
    testId: `case-cell-anes-${role.toLowerCase()}-eval-${row.case_id}`,
    ariaLabel: `Open ${roleLabel(role)} evaluation for ${row.case_id}`,
  };
}

export function AdminCaseTaskLinkCell(props: {
  display: AdminCaseTaskDisplay;
  showActions?: boolean;
  compact?: boolean;
  hideBadges?: boolean;
  titleAsSubtitle?: boolean;
  actions?: AdminCaseTaskCardAction[];
}) {
  const hasActions =
    props.showActions !== false &&
    (props.display.caseTarget ||
      props.display.taskTarget ||
      props.display.tasksWorkbenchSearch ||
      props.actions?.length);
  const content: ReactNode = (
    <div
      className={`field-stack admin-case-task-cell${props.compact ? " is-compact" : ""}${
        hasActions ? " has-actions" : ""
      }`}
    >
      <div
        className={`admin-case-task-summary${props.titleAsSubtitle ? " is-subtitle" : ""}`}
      >
        {props.display.title ? (
          props.titleAsSubtitle ? (
            <span className="admin-case-task-title-subtitle">{props.display.title}</span>
          ) : (
            <strong>{props.display.title}</strong>
          )
        ) : null}
        {!props.hideBadges ? (
          <div className="admin-case-task-badges admin-lifecycle-chip-row">
            {props.display.badges.map((badge, index) => (
              <AdminLifecycleChip key={`${badge.label}-${index}`} {...badge} />
            ))}
          </div>
        ) : null}
        {props.display.draftDetailLabel ? (
          <span className="panel-context-label">{props.display.draftDetailLabel}</span>
        ) : null}
      </div>
      {hasActions ? (
        <div
          className={`table-actions admin-case-task-actions${props.compact ? " is-compact" : ""}`}
        >
          {props.display.caseTarget ? (
            <Link
              to="/cases/$caseId"
              params={{ caseId: props.display.caseTarget.caseId }}
              search={buildWorkflowSearch({
                origin: "cases",
                persona: "admin",
                view: props.display.caseTarget.view,
                returnHref: props.display.returnHref,
              })}
              className="nav-link compact-action-link"
              data-testid={props.display.testId}
              aria-label={props.display.ariaLabel}
            >
              {props.display.primaryActionLabel ?? "Open workflow"}
            </Link>
          ) : null}
          {props.display.taskTarget ? (
            <Link
              to="/tasks/$taskId"
              params={{ taskId: props.display.taskTarget.taskId }}
              search={
                props.display.taskTarget.view
                  ? buildWorkflowSearch({
                      origin: "cases",
                      persona: "admin",
                      view: props.display.taskTarget.view,
                      returnHref: props.display.returnHref,
                    })
                  : buildWorkflowSearch({
                      origin: "cases",
                      persona: "admin",
                      returnHref: props.display.returnHref,
                    })
              }
              className="nav-link compact-action-link"
              data-testid={props.display.testId}
              aria-label={props.display.ariaLabel}
            >
              {props.display.primaryActionLabel ?? "Open Task"}
            </Link>
          ) : null}
          {props.display.tasksWorkbenchSearch ? (
            <Link
              to="/admin/cases"
              search={props.display.tasksWorkbenchSearch}
              className="nav-link compact-action-link"
            >
              Open Task View
            </Link>
          ) : null}
          {props.actions?.map((action) => (
            <button
              key={action.label}
              type="button"
              className="ghost-button compact-action-link"
              aria-label={action.ariaLabel}
              disabled={action.disabled}
              title={action.title}
              onClick={action.onSelect}
            >
              {action.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
  return content;
}

function AdminCaseInspectorTaskCard(props: {
  heading: string;
  display: AdminCaseTaskDisplay;
  className?: string;
  actions?: AdminCaseTaskCardAction[];
}) {
  return (
    <div className={props.className ?? "admin-case-inspector-task-card"}>
      <div className="admin-case-inspector-task-card-header">
        <h4>{props.heading}</h4>
        <div className="admin-case-task-badges admin-lifecycle-chip-row">
          {props.display.badges.map((badge, index) => (
            <AdminLifecycleChip key={`${props.heading}-${badge.label}-${index}`} {...badge} />
          ))}
        </div>
      </div>
      <AdminCaseTaskLinkCell
        display={props.display}
        compact
        hideBadges
        titleAsSubtitle
        actions={props.actions}
      />
    </div>
  );
}

export function AdminCaseInspectorPanel(props: {
  caseItem: AdminWorkspaceCaseListItem;
  mode?: NonNullable<AdminCasesSearch["mode"]>;
  searchState: AdminCasesSearch;
  onClose: () => void;
  toolsLauncher?: ReactNode;
  onOpenTimeline?: () => void;
  focusRole?: "A" | "B" | "C" | "D";
  taskCardActionsByRole?: Partial<Record<"A" | "B" | "C" | "D", AdminCaseTaskCardAction[]>>;
  supplementarySections?: ReactNode;
  breadcrumbs?: BreadcrumbItem[];
}) {
  const [caseInfoOpen, setCaseInfoOpen] = useState(true);
  const returnHref = buildAdminReturnHrefImpl("/admin/cases", props.searchState);
  const mode = props.mode ?? "live";
  const roleSectionClass = (role?: "A" | "B" | "C" | "D") =>
    `admin-case-inspector-task-card${role && props.focusRole === role ? " selected-summary-card" : ""}`;
  const focusedTask = props.focusRole
    ? caseTaskCell(cardByRole(props.caseItem.task_cards, props.focusRole), props.focusRole)
    : null;
  const focusedTaskId = focusedTask?.task_id ?? null;
  const adminActionDisplay = buildAdminCaseLifecycleActionDisplay(props.caseItem);
  const toolsLauncher =
    props.toolsLauncher ??
    (props.onOpenTimeline ? (
      <button type="button" className="ghost-button" onClick={props.onOpenTimeline}>
        Open timeline
      </button>
    ) : null);

  return (
    <aside className="page-card admin-case-inspector-panel">
      <div className="admin-inspector-topbar">
        {props.breadcrumbs?.length ? (
          <div className="admin-inspector-nav">
            <PageNavBar breadcrumbs={props.breadcrumbs} />
          </div>
        ) : null}
        <button
          type="button"
          className="panel-close-icon-button"
          aria-label="Close case details"
          title="Close case details"
          onClick={props.onClose}
        >
          <XCircleIcon />
        </button>
      </div>
      <div className="admin-case-inspector-header">
        <div className="field-stack admin-case-inspector-title-block">
          <CaseTaskIdentity
            variant="title"
            caseDisplayName={props.caseItem.case_display_name}
            caseId={props.caseItem.case_id}
            taskId={focusedTaskId}
            showIdentityChips={false}
          />
        </div>
      </div>
      <section className="admin-case-inspector-section">
        <div className="admin-case-inspector-section-heading">
          <h3>Case Info</h3>
          <div className="admin-case-inspector-section-action">
            {toolsLauncher}
            <button
              type="button"
              className="icon-button admin-case-inspector-collapse-button"
              aria-label={caseInfoOpen ? "Collapse Case Info" : "Expand Case Info"}
              title={caseInfoOpen ? "Collapse Case Info" : "Expand Case Info"}
              onClick={() => setCaseInfoOpen((current) => !current)}
            >
              {caseInfoOpen ? <ChevronDownIcon /> : <ChevronRightIcon />}
            </button>
          </div>
        </div>
        {caseInfoOpen ? (
          <div className="admin-case-inspector-meta">
            <dl className="compact-info-grid">
              {adminCaseOverviewRows({
                caseId: props.caseItem.case_id,
                focusedTaskId,
                patientMrn: props.caseItem.patient_mrn,
                procedureDate: props.caseItem.procedure_date,
                procedureName: props.caseItem.procedure_name,
                surgicalSpecialty: props.caseItem.surgical_specialty,
                subsetSelected: props.caseItem.subset_selected,
                assignmentBlockLabel:
                  props.caseItem.assignment_block_label ?? props.caseItem.block_label,
                caseStatus: props.caseItem.case_status,
              }).map((row) => (
                <div key={row.label} className="compact-info-row">
                  <dt>
                    <InlineHelpLabel
                      label={row.label}
                      help={row.help}
                      helpLabel={`Case overview ${row.label} help`}
                    />
                  </dt>
                  <dd>{row.value}</dd>
                </div>
              ))}
            </dl>
            {adminActionDisplay.hasMeaningfulAdminAction ? (
              <div className="admin-lifecycle-chip-row">
                <AdminLifecycleChip {...adminActionDisplay.badge} />
              </div>
            ) : null}
            {adminActionDisplay.reasons.length ? (
              <span className="panel-context-label">
                {adminActionDisplay.reasons.join(" · ")}
              </span>
            ) : null}
            {props.caseItem.is_carry_forward ? (
              <span className="panel-context-label">
                Carry-forward from {props.caseItem.accrual_block_label ?? "Unblocked"}
              </span>
            ) : null}
          </div>
        ) : null}
      </section>
      {props.supplementarySections}
      <section className="admin-case-inspector-section">
        <div className="admin-case-inspector-section-heading">
          <h3>Anes-A Tasks</h3>
        </div>
        <div className="admin-case-inspector-task-stack">
          <AdminCaseInspectorTaskCard
            className={roleSectionClass("A")}
            heading="Chart Review & Plan Creation"
            actions={props.taskCardActionsByRole?.A}
            display={{
              ...buildChartReviewPlanCreationDisplay(props.caseItem),
              returnHref,
            }}
          />
          <AdminCaseInspectorTaskCard
            className={roleSectionClass("A")}
            heading="Anes-A Evaluation"
            display={{
              ...buildAnesAEvalDisplay(props.caseItem),
              returnHref,
            }}
          />
        </div>
      </section>
      <section className="admin-case-inspector-section">
        <div className="admin-case-inspector-section-heading">
          <h3>Anes-B/C/D Tasks</h3>
        </div>
        <div className="admin-case-inspector-task-stack">
          <AdminCaseInspectorTaskCard
            className={roleSectionClass("B")}
            heading="Anes-B Evaluation"
            actions={props.taskCardActionsByRole?.B}
            display={{
              ...buildRoleEvalDisplay(props.caseItem, "B", { mode }),
              returnHref,
            }}
          />
          <AdminCaseInspectorTaskCard
            className={roleSectionClass("C")}
            heading="Anes-C Evaluation"
            actions={props.taskCardActionsByRole?.C}
            display={{
              ...buildRoleEvalDisplay(props.caseItem, "C", { mode }),
              returnHref,
            }}
          />
          <AdminCaseInspectorTaskCard
            className={roleSectionClass("D")}
            heading="Anes-D Evaluation"
            actions={props.taskCardActionsByRole?.D}
            display={{
              ...buildRoleEvalDisplay(props.caseItem, "D", { mode }),
              returnHref,
            }}
          />
        </div>
      </section>
    </aside>
  );
}
