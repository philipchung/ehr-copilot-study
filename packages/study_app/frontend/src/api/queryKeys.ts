import type {
  AdminCasesRouteSearch,
  AdminOperationsRouteSearch,
} from "./contracts/adminSearch";
import type {
  AdminWorkspaceContextParams,
  AdminWorkspaceCaseListParams,
  AdminWorkspaceTaskListParams,
  AdminAssignmentPlanSelectionSource,
} from "./admin";
import {
  adminAssignmentPlanSelectionKey,
  normalizeAdminPreviewSourceKey,
  type AdminAssignmentPlanQuerySelection,
} from "./previewSource";

export type AdminAssignmentPlanSelectionKey = AdminAssignmentPlanQuerySelection;

export type TaskWorkspaceLiveQueryKey = AdminWorkspaceTaskListParams;

export type StudyProgressOverviewQueryKey = {
  case_scope: "all" | "selected";
  owner_user_ids?: string[];
};

export type AdminWorkspaceCaseListQueryKey = {
  a_assignee?: string;
  a_status?: AdminCasesRouteSearch["a_status"];
  accepted_version_id?: string | null;
  admin_action?: AdminCasesRouteSearch["admin_action"];
  b_assignee?: string;
  b_status?: AdminCasesRouteSearch["b_status"];
  block_id?: string;
  block_phase?: AdminCasesRouteSearch["block_phase"];
  c_assignee?: string;
  c_status?: AdminCasesRouteSearch["c_status"];
  case_id?: string;
  case_status?: AdminCasesRouteSearch["case_status"];
  d_assignee?: string;
  d_status?: AdminCasesRouteSearch["d_status"];
  mode?: "live" | "preview";
  page?: number;
  plan_selection?: AdminAssignmentPlanSelectionSource | string | null;
  search?: string;
  sort_direction?: AdminCasesRouteSearch["sort_direction"];
  sort_key?: AdminWorkspaceCaseListParams["sort_key"];
  specialty?: string;
  subset_state?: AdminCasesRouteSearch["subset_state"];
  workflow_progress?: AdminCasesRouteSearch["workflow_progress"];
  workflow_role?: AdminCasesRouteSearch["workflow_role"];
};

export type AdminWorkspaceTaskListQueryKey = AdminWorkspaceTaskListParams;

export type OperationsFeedQueryKey = {
  job_type?: AdminOperationsRouteSearch["job_type"];
  page?: number;
  status?: AdminOperationsRouteSearch["status"];
  search?: AdminOperationsRouteSearch["search"];
  source?: AdminOperationsRouteSearch["source"];
};

const adminAssignmentPlanQueryKeys = {
  ensureDraftRoot: () => ["admin-assignment-plan-ensure-draft"] as const,
  ensureDraft: (blockId: string | null | undefined) =>
    ["admin-assignment-plan-ensure-draft", blockId ?? null] as const,
  planRoot: () => ["admin-assignment-plan"] as const,
  plan: (
    blockId: string | null | undefined,
    selection?: AdminAssignmentPlanQuerySelection | null | undefined,
  ) =>
    [
      "admin-assignment-plan",
      { blockId: blockId ?? null, selection: adminAssignmentPlanSelectionKey(selection) },
    ] as const,
};

export const queryKeys = {
  auth: {
    me: () => ["me"] as const,
    newCaseContextRoot: () => ["me", "new-case-context"] as const,
    newCaseContext: (clientTimezone?: string | null) =>
      ["me", "new-case-context", clientTimezone ?? null] as const,
  },
  users: {
    all: () => ["users"] as const,
  },
  blocks: {
    all: () => ["blocks"] as const,
    intakeHistoryRoot: () => ["block-intake-history"] as const,
    intakeHistory: (blockId: string | null | undefined) =>
      ["block-intake-history", blockId ?? null] as const,
  },
  cases: {
    all: () => ["cases"] as const,
    detailRoot: () => ["case"] as const,
    detail: (caseId: string) => ["case", caseId] as const,
    participantsRoot: () => ["case-participants"] as const,
    participants: (caseId: string | null | undefined) =>
      ["case-participants", caseId ?? null] as const,
  },
  tasks: {
    activeRaters: () => ["active-raters"] as const,
    all: () => ["tasks"] as const,
    allTasks: () => ["all-tasks"] as const,
    contextRoot: () => ["task-context"] as const,
    context: (taskId: string | null | undefined) => ["task-context", taskId ?? null] as const,
    contextByCaseRoot: () => ["task-context-case"] as const,
    contextByCase: (caseId: string, taskId: string | null | undefined) =>
      ["task-context-case", { caseId, taskId: taskId ?? null }] as const,
    raterDashboardRoot: () => ["rater-dashboard"] as const,
    raterDashboard: (userId: string | null | undefined, blockId: string | null | undefined) =>
      ["rater-dashboard", { blockId: blockId ?? null, userId: userId ?? null }] as const,
  },
  adminAssignmentPlan: adminAssignmentPlanQueryKeys,
  adminWorkspace: {
    caseDetailRoot: () => ["admin-workspace-case-detail"] as const,
    caseDetail: (
      caseId: string | null | undefined,
      context?: AdminWorkspaceContextParams,
    ) => {
      const previewSource =
        context?.mode === "preview" ? normalizeAdminPreviewSourceKey(context) : null;
      return [
        "admin-workspace-case-detail",
        {
          acceptedVersionId: previewSource?.accepted_version_id ?? null,
          blockId: context?.block_id ?? null,
          caseId: caseId ?? null,
          mode: context?.mode ?? "live",
          planSelection: previewSource?.plan_selection ?? null,
          previewSource,
        },
      ] as const;
    },
    taskDetailRoot: () => ["admin-workspace-task-detail"] as const,
    taskDetail: (args: {
      accepted_version_id?: string | null;
      block_id?: string;
      case_id?: string | null;
      mode?: "live" | "preview";
      plan_selection?: AdminAssignmentPlanSelectionSource | string | null;
      task_id?: string | null;
      task_key?: string | null;
    }) => {
      if (args.mode !== "preview") {
        return [
          "admin-workspace-task-detail",
          {
            mode: "live",
            taskId: args.task_id ?? null,
          },
        ] as const;
      }
      const previewSource = normalizeAdminPreviewSourceKey(args);
      return [
        "admin-workspace-task-detail",
        {
          acceptedVersionId: previewSource.accepted_version_id ?? null,
          blockId: args.block_id ?? null,
          caseId: args.case_id ?? null,
          mode: args.mode ?? "live",
          planSelection: previewSource.plan_selection,
          previewSource,
          taskId: args.task_id ?? null,
          taskKey: args.task_key ?? null,
        },
      ] as const;
    },
    caseListRoot: () => ["admin-workspace-case-list"] as const,
    caseList: (search: AdminWorkspaceCaseListQueryKey) =>
      ["admin-workspace-case-list", search] as const,
    taskListRoot: () => ["admin-workspace-task-list"] as const,
    taskList: (search: AdminWorkspaceTaskListQueryKey) =>
      ["admin-workspace-task-list", search] as const,
    taskRestrictionsRoot: () => ["admin-workspace-task-restrictions"] as const,
    taskRestrictions: (caseUuid: string | null | undefined, taskKey: string | null | undefined) =>
      ["admin-workspace-task-restrictions", { caseUuid: caseUuid ?? null, taskKey: taskKey ?? null }] as const,
  },
  admin: {
    anesAIntakeControl: () => ["anes-a-intake-control"] as const,
    dashboard: () => ["admin-dashboard"] as const,
    runtimeSettings: () => ["runtime-settings"] as const,
    studyClock: () => ["study-clock"] as const,
  },
  progress: {
    completedByRater: () => ["completed-cases-by-rater"] as const,
    pendingByRater: () => ["pending-cases-by-rater"] as const,
    overviewRoot: () => ["study-progress-overview"] as const,
    overview: (search: StudyProgressOverviewQueryKey) =>
      ["study-progress-overview", search] as const,
  },
  operations: {
    feedRoot: () => ["operations-feed"] as const,
    feed: (search: OperationsFeedQueryKey) => ["operations-feed", search] as const,
  },
  notifications: {
    all: () => ["notifications"] as const,
  },
} as const;
