import { useQuery } from "@tanstack/react-query";

import { queryKeys } from "../../../api/queryKeys";
import type { AdminWorkspaceCaseListQueryKey } from "../../../api/queryKeys";
import {
  getAdminWorkspaceCaseDetail,
  listAdminWorkspaceCases,
  type AdminWorkspaceCaseListResponse,
} from "../../../api/admin";
import { TABLE_PAGE_SIZE } from "../adminPageHelpers";
import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";
import { previewSurfaceCanRead } from "../useAdminCasesWorkspace";
import { adminCasesExplorerSearch, readRawAdminAssignmentPlanSelection } from "../workspace";

type AdminWorkspaceCaseListParams = NonNullable<
  Parameters<typeof listAdminWorkspaceCases>[0]
>;

export function useAdminCasesExplorer(args: {
  workspace: AdminCasesWorkspaceState;
  timelineTarget: { caseId: string; caseDisplayName: string } | null;
}) {
  const { auth, search, view } = args.workspace;
  const effectiveBlockId =
    args.workspace.mode === "preview"
      ? args.workspace.resolvedBlockId
      : args.workspace.resolvedBlockId;
  const effectiveAcceptedVersionId =
    args.workspace.mode === "preview"
      ? args.workspace.resolvedAcceptedVersionId
      : search.accepted_version_id;
  const rawPlanSelection =
    args.workspace.mode === "preview"
      ? readRawAdminAssignmentPlanSelection(search)
      : undefined;
  const effectivePlanSelection =
    args.workspace.mode === "preview"
      ? (args.workspace.assignmentPlanSelection ?? rawPlanSelection)
      : undefined;
  const requestAcceptedVersionId =
    args.workspace.mode === "preview"
      ? effectivePlanSelection === "accepted_version"
        ? args.workspace.requestedAcceptedVersionId
        : undefined
      : search.accepted_version_id;
  const adminEnabled = auth.isAuthenticated && auth.hasRequiredRole;
  const previewReadyForRead =
    args.workspace.mode !== "preview" ||
    previewSurfaceCanRead(args.workspace.previewSurface);
  const caseFilters = adminCasesExplorerSearch({
    ...search,
    mode: args.workspace.mode,
  });
  const caseListQueryKey: AdminWorkspaceCaseListQueryKey = {
    page: search.page ?? 1,
    mode: args.workspace.mode,
    accepted_version_id: requestAcceptedVersionId,
    plan_selection: effectivePlanSelection,
    search: caseFilters.search,
    block_id: effectiveBlockId,
    block_phase: caseFilters.block_phase,
    admin_action: caseFilters.admin_action,
    subset_state: caseFilters.subset_state,
    case_status: caseFilters.case_status,
    specialty: caseFilters.specialty,
    a_status: caseFilters.a_status,
    b_status: caseFilters.b_status,
    c_status: caseFilters.c_status,
    d_status: caseFilters.d_status,
    a_assignee: caseFilters.a_assignee,
    b_assignee: caseFilters.b_assignee,
    c_assignee: caseFilters.c_assignee,
    d_assignee: caseFilters.d_assignee,
    sort_key: caseFilters.sort_key ?? "procedure_date",
    sort_direction: search.sort_direction ?? "desc",
    workflow_role: caseFilters.workflow_role,
    workflow_progress: caseFilters.workflow_progress,
  };
  const caseListParams = {
    ...caseListQueryKey,
    page_size: TABLE_PAGE_SIZE,
  } as AdminWorkspaceCaseListParams;

  const casesQuery = useQuery({
    queryKey: queryKeys.adminWorkspace.caseList(caseListQueryKey),
    queryFn: () => listAdminWorkspaceCases(caseListParams),
    enabled: adminEnabled && previewReadyForRead && view === "cases",
    placeholderData: (previousData) => previousData,
  });

  const timelineQuery = useQuery({
    queryKey: queryKeys.adminWorkspace.caseDetail(args.timelineTarget?.caseId, {
      accepted_version_id: requestAcceptedVersionId,
      block_id: effectiveBlockId,
      mode: args.workspace.mode,
      plan_selection: effectivePlanSelection,
    }),
    queryFn: () =>
      getAdminWorkspaceCaseDetail(args.timelineTarget!.caseId, {
        accepted_version_id: requestAcceptedVersionId,
        block_id: effectiveBlockId,
        mode: args.workspace.mode,
        plan_selection: effectivePlanSelection,
      }),
    enabled: adminEnabled && previewReadyForRead && Boolean(args.timelineTarget?.caseId),
  });

  const explorer: AdminWorkspaceCaseListResponse =
    casesQuery.data ??
    ({
      context: {
        mode: args.workspace.mode,
        block_id: effectiveBlockId ?? null,
        accepted_version_id: effectiveAcceptedVersionId ?? null,
        workspace: args.workspace.workspace ?? null,
        plan_selection:
          args.workspace.mode === "preview"
            ? (effectivePlanSelection ?? null)
            : null,
        preview_source:
          args.workspace.mode === "preview"
            ? (effectivePlanSelection ?? null)
            : null,
      },
      filter_options: {
        assignees_by_role: {},
        block_phases: [],
        blocks: [],
        case_statuses: [],
        specialties: [],
        task_statuses_by_role: {},
      },
      items: [],
      page: search.page ?? 1,
      page_size: TABLE_PAGE_SIZE,
      summary: {
        block_context: null,
        subset_cases: 0,
        task_stage_counts: [],
        total_cases: 0,
      },
      total: 0,
    } as AdminWorkspaceCaseListResponse);

  return {
    casesQuery,
    timelineQuery,
    explorer,
  };
}

export type AdminCasesExplorerState = ReturnType<typeof useAdminCasesExplorer>["explorer"];
