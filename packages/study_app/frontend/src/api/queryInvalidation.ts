import type { QueryClient } from "@tanstack/react-query";

import type {
  AdminWorkspaceCaseMutationResponse,
  AdminAssignmentPlanSelectionSource,
  AdminWorkspaceRefreshHint,
} from "./admin";
import { normalizeAdminPreviewSource } from "./previewSource";
import { queryKeys } from "./queryKeys";

type CaseGraphArgs = {
  caseId: string;
  taskId?: string | null;
};

type TaskGraphArgs = {
  caseId?: string | null;
  clearTaskContext?: boolean;
  taskId: string;
};

type ApplyAdminWorkspaceRefreshHintArgs = {
  caseDetailContext?: {
    accepted_version_id?: string | null;
    block_id?: string;
    mode?: "live" | "preview";
    plan_selection?: AdminAssignmentPlanSelectionSource | null;
  };
  caseMutation?: AdminWorkspaceCaseMutationResponse | null;
  includeAdminActionSurfaces?: boolean;
  includeDashboard?: boolean;
  refreshHint: AdminWorkspaceRefreshHint;
};

function canonicalRefreshHintCaseDetailContext(
  context: ApplyAdminWorkspaceRefreshHintArgs["caseDetailContext"],
) {
  if (!context || context.mode !== "preview") {
    return context;
  }
  const planSelection = context.plan_selection ?? "working_draft";
  const acceptedVersionId =
    planSelection === "accepted_version" ? context.accepted_version_id : undefined;
  try {
    const previewSource = normalizeAdminPreviewSource({
      accepted_version_id: acceptedVersionId,
      plan_selection: planSelection,
    });
    return {
      ...context,
      accepted_version_id:
        "accepted_version_id" in previewSource
          ? previewSource.accepted_version_id
          : undefined,
      plan_selection: previewSource.plan_selection,
    };
  } catch {
    return null;
  }
}

export const adminWorkspaceRefreshPresets = {
  adminAction: {
    includeAdminActionSurfaces: true,
  },
} as const;

async function cancelAndRemoveTaskContext(queryClient: QueryClient, taskId: string) {
  await queryClient.cancelQueries({ queryKey: queryKeys.tasks.context(taskId) });
  queryClient.removeQueries({ queryKey: queryKeys.tasks.context(taskId), exact: true });
}

function invalidateDashboardAndCountSurfaces(queryClient: QueryClient) {
  return [
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.raterDashboardRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.dashboard() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.progress.overviewRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.progress.completedByRater() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.progress.pendingByRater() }),
  ];
}

export async function invalidateCaseGraph(queryClient: QueryClient, args: CaseGraphArgs) {
  const invalidations = [
    queryClient.invalidateQueries({ queryKey: queryKeys.cases.detail(args.caseId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.cases.participants(args.caseId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.cases.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.allTasks() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.raterDashboardRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.planRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
  ];
  if (args.taskId) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.context(args.taskId) }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.tasks.contextByCase(args.caseId, args.taskId),
      }),
    );
  }
  await Promise.all(invalidations);
}

export async function invalidateTaskGraph(queryClient: QueryClient, args: TaskGraphArgs) {
  if (args.clearTaskContext) {
    await cancelAndRemoveTaskContext(queryClient, args.taskId);
  }
  const invalidations = [
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.context(args.taskId) }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.allTasks() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.raterDashboardRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.cases.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.planRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
  ];
  if (args.caseId) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.cases.detail(args.caseId) }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.tasks.contextByCase(args.caseId, args.taskId),
      }),
    );
  }
  await Promise.all(invalidations);
}

export async function applyAdminWorkspaceRefreshHint(
  queryClient: QueryClient,
  args: ApplyAdminWorkspaceRefreshHintArgs,
) {
  const { refreshHint } = args;
  const invalidations = [
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
  ];

  if (refreshHint.invalidate_case_lists) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
      queryClient.invalidateQueries({ queryKey: queryKeys.cases.all() }),
    );
  }
  if (refreshHint.invalidate_task_lists) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.allTasks() }),
    );
  }
  if (refreshHint.invalidate_planner) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.planRoot() }),
    );
    for (const blockId of refreshHint.affected_block_ids ?? []) {
      invalidations.push(
        queryClient.invalidateQueries({
          queryKey: queryKeys.adminAssignmentPlan.ensureDraft(blockId),
        }),
      );
    }
  }

  if (args.includeAdminActionSurfaces || args.includeDashboard) {
    invalidations.push(...invalidateDashboardAndCountSurfaces(queryClient));
  }

  const affectedCaseIds = refreshHint.affected_case_ids ?? [];
  const shouldInvalidateWorkspaceDetailRoots =
    affectedCaseIds.length > 0 ||
    refreshHint.invalidate_case_lists ||
    refreshHint.invalidate_task_lists ||
    refreshHint.invalidate_planner;

  if (shouldInvalidateWorkspaceDetailRoots) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseDetailRoot() }),
      queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskDetailRoot() }),
    );
  }

  for (const caseId of affectedCaseIds) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.cases.detail(caseId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.cases.participants(caseId) }),
    );
  }
  for (const taskId of refreshHint.affected_task_ids ?? []) {
    invalidations.push(
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.context(taskId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.contextRoot() }),
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.contextByCaseRoot() }),
    );
  }

  if (args.caseMutation?.case_detail && args.caseDetailContext) {
    const caseDetailContext = canonicalRefreshHintCaseDetailContext(args.caseDetailContext);
    if (caseDetailContext) {
      queryClient.setQueryData(
        queryKeys.adminWorkspace.caseDetail(
          args.caseMutation.case_detail.case.case_id,
          caseDetailContext,
        ),
        args.caseMutation.case_detail,
      );
    }
  }

  await Promise.all(invalidations);
}

export async function invalidateStudyClockGraph(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.studyClock() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.anesAIntakeControl() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.me() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks.allTasks() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.cases.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.planRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
    ...invalidateDashboardAndCountSurfaces(queryClient),
  ]);
}

export async function invalidateRuntimeSettingsGraph(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
    ...invalidateDashboardAndCountSurfaces(queryClient),
  ]);
}

export async function invalidateBlockGraph(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.anesAIntakeControl() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.intakeHistoryRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseDetailRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskDetailRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskRestrictionsRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.planRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminAssignmentPlan.ensureDraftRoot() }),
    ...invalidateDashboardAndCountSurfaces(queryClient),
  ]);
}

export async function invalidateAnesAIntakeControlGraph(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.anesAIntakeControl() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.all() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.blocks.intakeHistoryRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.admin.runtimeSettings() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.auth.newCaseContextRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.caseListRoot() }),
    queryClient.invalidateQueries({ queryKey: queryKeys.adminWorkspace.taskListRoot() }),
    ...invalidateDashboardAndCountSurfaces(queryClient),
  ]);
}
