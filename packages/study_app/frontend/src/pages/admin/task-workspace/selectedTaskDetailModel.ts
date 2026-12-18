import type {
  AdminAssignmentPlan,
  AdminTaskWorkspaceTaskDetail,
  AdminWorkspaceCaseListItem,
  AdminWorkspaceTaskDetail,
  AdminWorkspaceTaskListItem,
} from "../../../api/admin";
import type { TaskWorkspaceRole } from "./taskWorkspaceTypes";
import { isTaskWorkspaceRole } from "./taskWorkspaceTypes";

type TaskDetailShape = Partial<{
  active_restriction_count: number;
  active_restrictions: AdminTaskWorkspaceTaskDetail["activeRestrictions"];
  candidate_count: number;
  candidate_users: AdminTaskWorkspaceTaskDetail["candidateUsers"];
  case: AdminWorkspaceCaseListItem;
  case_display_name: string;
  case_id: string;
  case_uuid: string;
  current: AdminWorkspaceTaskListItem["current"] | null;
  current_assignment_decision_id: string | null;
  current_assignee_display_name: string | null;
  current_assignee_user_id: string | null;
  current_work_artifact_id: string | null;
  immutable: boolean;
  label: string;
  lifecycle: AdminWorkspaceTaskDetail["lifecycle"] | null;
  live_lifecycle: AdminWorkspaceTaskDetail["live_lifecycle"] | null;
  planned: AdminWorkspaceTaskListItem["current"] | null;
  planned_assignee_display_name: string | null;
  planned_assignee_user_id: string | null;
  procedure_date: string | null;
  procedure_name: string | null;
  role: TaskWorkspaceRole;
  status: string | null;
  surgical_specialty: string | null;
  task_id: string | null;
  task_key: string | null;
  task_uuid: string | null;
}>;

function cardByRole(
  caseItem: AdminWorkspaceCaseListItem | null | undefined,
  role: TaskWorkspaceRole,
) {
  return caseItem?.task_cards.find((card) => card.role === role) ?? null;
}

function stateFromCard(
  card: ReturnType<typeof cardByRole>,
  key: "current" | "planned",
) {
  return card?.[key] ?? null;
}

function labelFromRole(role: TaskWorkspaceRole) {
  return role === "A" ? "Anes-A Task" : `Anes-${role} Evaluation`;
}

function taskKeyFromRole(role: TaskWorkspaceRole) {
  if (role === "A") {
    return "anes_a_evaluation";
  }
  return `anes_${role.toLowerCase()}_evaluation`;
}

function apiTaskDetail(value: unknown): TaskDetailShape | null {
  if (!value || typeof value !== "object") {
    return null;
  }
  if ("task_key" in (value as Record<string, unknown>)) {
    return value as TaskDetailShape;
  }
  return null;
}

export function normalizeSelectedAdminTaskDetail(args: {
  taskDetail?: AdminWorkspaceTaskDetail | null;
  previewRow?: AdminAssignmentPlan["task_rows"][number] | null;
  liveTask?: AdminWorkspaceTaskListItem | null;
  selectedCase?: AdminWorkspaceCaseListItem | null;
  role?: TaskWorkspaceRole | null;
}): AdminTaskWorkspaceTaskDetail | null {
  const previewRow = args.previewRow ?? null;
  const liveTask = args.liveTask ?? null;
  const sharedDetail = apiTaskDetail(args.taskDetail);
  const previewDetail = sharedDetail ?? apiTaskDetail(previewRow);
  const liveDetail = apiTaskDetail(liveTask);
  const role =
    args.role ??
    previewDetail?.role ??
    (isTaskWorkspaceRole(previewRow?.role)
      ? previewRow.role
      : (liveDetail?.role ??
        (isTaskWorkspaceRole(liveTask?.role) ? liveTask.role : null)));
  if (!role) {
    return null;
  }
  const caseCard = cardByRole(args.selectedCase, role);
  const currentState =
    previewDetail?.current ??
    liveDetail?.current ??
    stateFromCard(caseCard, "current");
  const plannedState =
    previewDetail?.planned ??
    liveDetail?.planned ??
    stateFromCard(caseCard, "planned");
  const detailSource =
    previewDetail ??
    liveDetail ??
    (caseCard
      ? ({ current: currentState, planned: plannedState } as TaskDetailShape)
      : null);

  return {
    activeRestrictionCount:
      previewDetail?.active_restriction_count ??
      (previewRow as TaskDetailShape | null)?.active_restriction_count ??
      previewDetail?.active_restrictions?.length ??
      (previewRow as TaskDetailShape | null)?.active_restrictions?.length ??
      0,
    activeRestrictions:
      previewDetail?.active_restrictions ??
      (previewRow as TaskDetailShape | null)?.active_restrictions ??
      [],
    candidateCount:
      previewDetail?.candidate_count ??
      previewDetail?.candidate_users?.length ??
      (previewRow as TaskDetailShape | null)?.candidate_count ??
      0,
    candidateUsers:
      previewDetail?.candidate_users ??
      (previewRow as TaskDetailShape | null)?.candidate_users ??
      [],
    caseDisplayName:
      previewDetail?.case_display_name ??
      liveDetail?.case_display_name ??
      previewDetail?.case?.case_display_name ??
      previewRow?.case_display_name ??
      liveTask?.case_display_name ??
      args.selectedCase?.case_display_name ??
      "",
    caseId:
      previewDetail?.case_id ??
      liveDetail?.case_id ??
      previewDetail?.case?.case_id ??
      previewRow?.case_id ??
      liveTask?.case_id ??
      args.selectedCase?.case_id ??
      "",
    caseUuid:
      previewDetail?.case_uuid ??
      liveDetail?.case_uuid ??
      previewDetail?.case?.case_uuid ??
      previewRow?.case_uuid ??
      liveTask?.case_uuid ??
      args.selectedCase?.case_uuid ??
      "",
    currentAssigneeDisplayName:
      previewDetail?.current_assignee_display_name ??
      liveDetail?.current_assignee_display_name ??
      previewRow?.current_assignee_display_name ??
      currentState?.assignee_display_name ??
      liveTask?.current.assignee_display_name ??
      null,
    currentAssignmentDecisionId:
      previewDetail?.current_assignment_decision_id ??
      liveDetail?.current_assignment_decision_id ??
      currentState?.current_assignment_decision_id ??
      liveTask?.current.current_assignment_decision_id ??
      null,
    currentAssigneeUserId:
      previewDetail?.current_assignee_user_id ??
      liveDetail?.current_assignee_user_id ??
      previewRow?.current_assignee_user_id ??
      currentState?.assignee_user_id ??
      liveTask?.current.assignee_user_id ??
      null,
    currentWorkArtifactId:
      previewDetail?.current_work_artifact_id ??
      liveDetail?.current_work_artifact_id ??
      currentState?.current_work_artifact_id ??
      liveTask?.current.current_work_artifact_id ??
      null,
    immutable:
      previewDetail?.immutable ??
      liveDetail?.immutable ??
      previewRow?.immutable ??
      false,
    label:
      previewDetail?.label ??
      liveDetail?.label ??
      previewRow?.label ??
      labelFromRole(role),
    lifecycle:
      previewDetail?.lifecycle ??
      liveDetail?.lifecycle ??
      null,
    liveLifecycle:
      previewDetail?.live_lifecycle ??
      liveDetail?.live_lifecycle ??
      null,
    plannedAssigneeDisplayName:
      previewDetail?.planned_assignee_display_name ??
      liveDetail?.planned_assignee_display_name ??
      previewRow?.planned_assignee_display_name ??
      plannedState?.assignee_display_name ??
      null,
    plannedAssigneeUserId:
      previewDetail?.planned_assignee_user_id ??
      liveDetail?.planned_assignee_user_id ??
      previewRow?.planned_assignee_user_id ??
      plannedState?.assignee_user_id ??
      null,
    procedureDate:
      previewDetail?.procedure_date ??
      liveDetail?.procedure_date ??
      previewDetail?.case?.procedure_date ??
      previewRow?.procedure_date ??
      args.selectedCase?.procedure_date ??
      null,
    procedureName:
      previewDetail?.procedure_name ??
      liveDetail?.procedure_name ??
      previewDetail?.case?.procedure_name ??
      previewRow?.procedure_name ??
      args.selectedCase?.procedure_name ??
      null,
    role,
    source: previewDetail
      ? "task_detail"
      : liveDetail
        ? "task_detail"
        : previewRow
          ? "preview_row"
          : liveTask
            ? "live_row"
            : detailSource
              ? "case_card"
              : "case_card",
    status:
      previewDetail?.status ??
      liveDetail?.status ??
      previewRow?.status ??
      plannedState?.status ??
      currentState?.status ??
      liveTask?.current.status ??
      null,
    surgicalSpecialty:
      previewDetail?.surgical_specialty ??
      liveDetail?.surgical_specialty ??
      previewDetail?.case?.surgical_specialty ??
      previewRow?.surgical_specialty ??
      args.selectedCase?.surgical_specialty ??
      null,
    taskId:
      previewDetail?.task_id ??
      liveDetail?.task_id ??
      previewRow?.task_id ??
      currentState?.task_id ??
      liveTask?.current.task_id ??
      null,
    taskKey:
      previewDetail?.task_key ??
      liveDetail?.task_key ??
      previewRow?.task_key ??
      taskKeyFromRole(role) ??
      null,
    taskUuid:
      previewDetail?.task_uuid ??
      liveDetail?.task_uuid ??
      previewRow?.task_uuid ??
      currentState?.task_uuid ??
      liveTask?.current.task_uuid ??
      null,
  };
}
