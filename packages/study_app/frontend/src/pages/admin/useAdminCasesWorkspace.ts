import { useCallback, useEffect, useMemo, useRef } from "react";

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";

import {
  clearAdminPagePlannerBlockAssignmentPlanSelection,
  buildAdminCasesBrowseSearch,
  buildAdminCasesPlannerSearch,
  loadAdminPagePlannerBlockSearchState,
  loadAdminPageSessionState,
  readRawAdminAssignmentPlanSelection,
  type AdminAssignmentPlanSelectionMode,
  resolveAdminAssignmentPlanSelection,
  saveAdminPageSessionState,
} from "./workspace/searchState";
import { queryKeys } from "../../api/queryKeys";
import { normalizeAdminPreviewSource } from "../../api/previewSource";
import { AdminCasesSearch, sanitizeAdminCasesSearch } from "./workspace";
import {
  type AdminAssignmentPlan,
  type AdminAssignmentPlanQuerySelection,
  type AdminWorkspaceCaseDetail,
  type AdminWorkspaceTaskDetail,
  AdminDashboardSummary,
  BlockSummary,
  ensureAdminAssignmentPlanWorkingDraft,
  getAdminDashboard,
  getAdminAssignmentPlan,
  getAdminWorkspaceCaseDetail,
  getAdminWorkspaceTaskDetail,
  listBlocks,
} from "../../api/admin";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import {
  blockModeForPhase,
  blockSupportsMode,
} from "./workspaceResolver";
import {
  hasExplicitAdminCasesRouteSearch,
  resolveAdminCasesNavigationSearch,
  resolveAdminCasesRouteSessionState,
  resolveAdminCasesWorkspaceRouteState,
} from "./workspace/adminCasesRouteResolver";
import { retryQueries } from "../../retryQueries";
import { isMutableEvaluatorRole } from "./task-workspace/taskWorkspaceTypes";

type AdminAssignmentPlanState = AdminAssignmentPlan;

const MUTABLE_EVALUATOR_TASK_KEYS = new Set([
  "anes_b_evaluation",
  "anes_c_evaluation",
  "anes_d_evaluation",
]);
const MUTABLE_EVALUATOR_PUBLIC_TASK_SUFFIXES = new Set(["02", "03", "04"]);

function mutableTaskKeyFromFocusTaskId(focusTaskId: string | undefined) {
  if (!focusTaskId?.includes(":")) {
    return undefined;
  }
  const taskKey = focusTaskId.split(":").slice(1).join(":");
  return MUTABLE_EVALUATOR_TASK_KEYS.has(taskKey) ? taskKey : undefined;
}

function mutablePublicTaskIdFromFocusTaskId(focusTaskId: string | undefined) {
  if (!focusTaskId || !/^[0-9a-fA-F]{8}$/.test(focusTaskId)) {
    return false;
  }
  return MUTABLE_EVALUATOR_PUBLIC_TASK_SUFFIXES.has(focusTaskId.slice(-2).toUpperCase());
}

function shouldLoadLiveTaskDetail(args: {
  focusRole: AdminCasesSearch["focus_role"];
  focusTaskId: string | undefined;
}) {
  if (!args.focusTaskId) {
    return false;
  }
  if (args.focusRole) {
    return isMutableEvaluatorRole(args.focusRole);
  }
  return (
    mutableTaskKeyFromFocusTaskId(args.focusTaskId) !== undefined ||
    mutablePublicTaskIdFromFocusTaskId(args.focusTaskId)
  );
}

export function resolveSelectedTaskDetailQueryState(args: {
  focusCaseId: string | undefined;
  focusRole: AdminCasesSearch["focus_role"];
  focusTaskId: string | undefined;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  resolvedBlockId: string | undefined;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
}) {
  const taskKey =
    args.mode === "preview"
      ? args.focusRole
        ? isMutableEvaluatorRole(args.focusRole)
          ? `anes_${args.focusRole.toLowerCase()}_evaluation`
          : undefined
        : mutableTaskKeyFromFocusTaskId(args.focusTaskId)
      : undefined;
  const taskId =
    args.mode === "live" &&
    shouldLoadLiveTaskDetail({
      focusRole: args.focusRole,
      focusTaskId: args.focusTaskId,
    })
      ? args.focusTaskId
      : undefined;
  const enabled = Boolean(
    (args.mode === "live" && taskId) ||
      (args.focusCaseId &&
        args.workspaceKey === "planner" &&
        args.mode === "preview" &&
        taskKey &&
        args.resolvedBlockId),
  );
  return { enabled, taskId, taskKey };
}

export type AdminCasesPreviewSurfaceKind =
  | "idle"
  | "resolving_workspace"
  | "missing_block"
  | "invalid_source"
  | "ensuring_working_draft"
  | "loading_assignment_plan"
  | "bootstrap_failed"
  | "source_mismatch"
  | "stale_snapshot"
  | "refresh_failed";

export type AdminCasesPreviewSurfaceAction =
  | {
      kind:
        | "retry_bootstrap"
        | "retry_assignment_plan"
        | "switch_to_browse"
        | "switch_to_working_draft";
      label: string;
      run: () => Promise<void>;
    }
  | {
      kind: "recompute_working_draft";
      label: string;
    };

type AdminCasesPreviewSurfaceBase = {
  errorMessage: string | null;
  isActionable: boolean;
  retry: () => Promise<void>;
  assignmentPlanState: AdminAssignmentPlanState | null;
  actions: AdminCasesPreviewSurfaceAction[];
  kind: AdminCasesPreviewSurfaceKind;
  message: string;
  title: string;
};

export type AdminCasesPreviewSurface =
  | (AdminCasesPreviewSurfaceBase & { state: "idle" })
  | {
      errorMessage: null;
      isActionable: false;
      retry: () => Promise<void>;
      assignmentPlanState: null;
      state: "loading";
      stage: "bootstrap" | "assignment_plan";
      actions: AdminCasesPreviewSurfaceAction[];
      kind: "resolving_workspace" | "ensuring_working_draft" | "loading_assignment_plan";
      message: string;
      title: string;
    }
  | {
      errorMessage: string;
      isActionable: false;
      retry: () => Promise<void>;
      assignmentPlanState: null;
      state: "error";
      stage: "bootstrap" | "assignment_plan";
      error: unknown;
      actions: AdminCasesPreviewSurfaceAction[];
      kind: "missing_block" | "invalid_source" | "bootstrap_failed" | "source_mismatch" | "refresh_failed";
      message: string;
      title: string;
    }
  | {
      state: "ready";
      assignmentPlanState: AdminAssignmentPlanState;
      isRefreshing: boolean;
      errorMessage: null;
      isActionable: true;
      retry: () => Promise<void>;
      actions: AdminCasesPreviewSurfaceAction[];
      kind: "idle";
      message: string;
      title: string;
    }
  | {
      state: "stale";
      assignmentPlanState: AdminAssignmentPlanState;
      error: unknown;
      errorMessage: string;
      isActionable: boolean;
      retry: () => Promise<void>;
      actions: AdminCasesPreviewSurfaceAction[];
      kind: "stale_snapshot" | "refresh_failed";
      message: string;
      title: string;
    };

export function previewSurfaceCanRead(surface: AdminCasesPreviewSurface) {
  return surface.state === "ready" || surface.state === "stale";
}

export function previewSurfaceCanMutate(surface: AdminCasesPreviewSurface) {
  return surface.state === "ready";
}

export function previewSurfaceCanRecover(surface: AdminCasesPreviewSurface) {
  return surface.state === "ready" || surface.state === "stale";
}

function previewSurfaceErrorMessage(args: {
  stage: "bootstrap" | "assignment_plan";
  error: unknown;
}) {
  const prefix =
    args.stage === "bootstrap"
      ? "Unable to initialize the preview workspace."
      : "Preview refresh failed.";
  if (args.error instanceof Error && args.error.message.trim()) {
    return `${prefix} ${args.error.message}`;
  }
  return prefix;
}

function selectedCaseErrorMessage(error: unknown) {
  if (error instanceof Error && error.message.trim()) {
    return `Unable to load the selected case. ${error.message}`;
  }
  return "Unable to load the selected case.";
}

function selectedTaskErrorMessage(error: unknown) {
  if (error instanceof Error && error.message.trim()) {
    return `Unable to load the selected task. ${error.message}`;
  }
  return "Unable to load the selected task.";
}

function isAcceptedVersionMismatchError(error: unknown) {
  return (
    error instanceof Error &&
    error.message.includes("Accepted assignment version not found for this block.")
  );
}

type AssignmentPlanFreshnessIssue = {
  error: Error;
  kind: "mismatch" | "stale";
};

function assignmentPlanFreshnessIssue(args: {
  assignmentPlanSelection: AdminAssignmentPlanSelectionMode | undefined;
  data: AdminAssignmentPlanState | undefined;
  requestedAcceptedVersionId: string | undefined;
  resolvedBlockId: string | undefined;
}): AssignmentPlanFreshnessIssue | null {
  const { data, resolvedBlockId } = args;
  if (!data) {
    return null;
  }
  if (
    !resolvedBlockId ||
    data.context.mode !== "preview" ||
    data.context.block_id !== resolvedBlockId ||
    data.block.id !== resolvedBlockId
  ) {
    return {
      kind: "mismatch",
      error: new Error("Preview data no longer matches the selected block."),
    };
  }
  if (args.assignmentPlanSelection === "accepted_version") {
    const selectedAcceptedVersionId =
      data.selected_accepted_version?.id ?? data.context.accepted_version_id ?? undefined;
    if (
      !args.requestedAcceptedVersionId ||
      selectedAcceptedVersionId !== args.requestedAcceptedVersionId
    ) {
      return {
        kind: "mismatch",
        error: new Error("Preview data no longer matches the selected accepted version."),
      };
    }
  }
  if (
    (args.assignmentPlanSelection === undefined ||
      args.assignmentPlanSelection === "working_draft") &&
    (data.context.preview_source === "accepted_version" || data.context.accepted_version_id)
  ) {
    return {
      kind: "mismatch",
      error: new Error("Preview data no longer matches the selected assignment plan."),
    };
  }
  if (
    (args.assignmentPlanSelection === undefined ||
      args.assignmentPlanSelection === "working_draft") &&
    data.working_draft &&
    !data.working_draft.is_current_with_preview
  ) {
    return {
      kind: "stale",
      error: new Error("Preview working draft is stale. Recompute assignments before continuing."),
    };
  }
  if (
    (args.assignmentPlanSelection === "accepted_version" ||
      args.assignmentPlanSelection === "latest_saved") &&
    data.selected_accepted_version?.is_stale
  ) {
    return {
      kind: "stale",
      error: new Error(
        "Selected saved assignment plan is stale because reviewer reassignment activity, restrictions, block contents, assignment history, reviewer pool, or scoring weights changed after it was saved. It is read-only; recompute the working draft from the current queue before saving or applying a new plan.",
      ),
    };
  }
  if (
    (args.assignmentPlanSelection === "accepted_version" ||
      args.assignmentPlanSelection === "latest_saved") &&
    data.selected_accepted_version?.has_current_scoring_weights === false
  ) {
    return {
      kind: "stale",
      error: new Error(
        "Selected saved assignment plan uses old scoring weights. Use Recompute in the planner toolbar to refresh the working draft before applying.",
      ),
    };
  }
  return null;
}

export type AdminCasesWorkspaceState = {
  auth: ReturnType<typeof useProtectedPage>;
  search: AdminCasesSearch;
  assignmentPlanSelection: AdminAssignmentPlanSelectionMode | undefined;
  requestedAcceptedVersionId: string | undefined;
  resolvedAcceptedVersionId: string | undefined;
  resolvedBlockId: string | undefined;
  workspace: NonNullable<AdminCasesSearch["workspace"]>;
  view: NonNullable<AdminCasesSearch["view"]>;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  dashboard: AdminDashboardSummary | undefined;
  blocks: BlockSummary[];
  selectableBlocks: BlockSummary[];
  selectedBlockFromList: BlockSummary | null;
  selectedCaseDetail: AdminWorkspaceCaseDetail | null;
  selectedCaseDetailErrorMessage: string | null;
  selectedCaseQuery: UseQueryResult<AdminWorkspaceCaseDetail>;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailQuery: UseQueryResult<AdminWorkspaceTaskDetail>;
  sharedLoading: boolean;
  sharedError: boolean;
  retrySharedData: () => Promise<void>;
  retrySelectedCaseDetail: () => Promise<void>;
  retrySelectedTaskDetail: () => Promise<void>;
  currentPhase1BlockId: string | null;
  assignmentPreviewBlockId: string | null;
  phase2FocusBlockId: string | null;
  previewSurface: AdminCasesPreviewSurface;
  navigateToWorkspace: (
    next: AdminCasesSearch | ((current: AdminCasesSearch) => AdminCasesSearch),
    replace?: boolean,
  ) => Promise<void>;
  selectWorkspaceView: (
    nextView: NonNullable<AdminCasesSearch["view"]>,
  ) => Promise<void>;
  selectWorkspace: (
    nextWorkspace: NonNullable<AdminCasesSearch["workspace"]>,
    transform?: (
      current: AdminCasesSearch,
      nextWorkspace: NonNullable<AdminCasesSearch["workspace"]>,
    ) => AdminCasesSearch,
  ) => Promise<void>;
  selectWorkspaceMode: (
    nextMode: NonNullable<AdminCasesSearch["mode"]>,
    transform?: (
      current: AdminCasesSearch,
      nextMode: NonNullable<AdminCasesSearch["mode"]>,
    ) => AdminCasesSearch,
  ) => Promise<void>;
  selectBlock: (blockId: string, blockOverride?: BlockSummary) => Promise<void>;
};

export function useAdminCasesWorkspaceState(): AdminCasesWorkspaceState {
  const auth = useProtectedPage({ requiredRole: "admin" });
  const navigate = useNavigate();
  const routeSearch = useSearch({ from: "/admin/cases" });
  const routeSearchRecord = routeSearch as Record<string, unknown>;
  const routeHasExplicitSearch = useMemo(
    () => hasExplicitAdminCasesRouteSearch(routeSearchRecord),
    [routeSearchRecord],
  );
  const storedCasesSessionState = routeHasExplicitSearch
    ? null
    : loadAdminPageSessionState<AdminCasesSearch>("cases");
  const storedPlannerBlockSearch = storedCasesSessionState
    ? loadAdminPagePlannerBlockSearchState("cases", storedCasesSessionState.block_id)
    : null;
  const routeSessionState = useMemo(
    () =>
      resolveAdminCasesRouteSessionState({
        plannerBlockSearch: storedPlannerBlockSearch,
        rawRouteSearch: routeSearchRecord,
        sessionSearch: storedCasesSessionState,
      }),
    [routeSearchRecord, storedCasesSessionState, storedPlannerBlockSearch],
  );
  const {
    hasExplicitRouteSearch,
    restoredSessionSearch,
    search,
  } = routeSessionState;
  const navigateToWorkspace = useCallback(
    async (
      next: AdminCasesSearch | ((current: AdminCasesSearch) => AdminCasesSearch),
      replace = false,
    ) => {
      await navigate({
        to: "/admin/cases",
        search: (current) =>
          resolveAdminCasesNavigationSearch(
            typeof next === "function" ? next(sanitizeAdminCasesSearch(current)) : next,
          ),
        replace,
      });
    },
    [navigate],
  );
  const adminEnabled = auth.isAuthenticated && auth.hasRequiredRole;

  const blocksQuery = useQuery({
    queryKey: queryKeys.blocks.all(),
    queryFn: listBlocks,
    enabled: adminEnabled,
  });
  const dashboardQuery = useQuery({
    queryKey: queryKeys.admin.dashboard(),
    queryFn: getAdminDashboard,
    enabled: adminEnabled,
  });
  const blocks = useMemo(() => blocksQuery.data ?? [], [blocksQuery.data]);
  const selectableBlocks = useMemo(
    () =>
      [...blocks].sort(
        (left, right) => Date.parse(right.start_at) - Date.parse(left.start_at),
      ),
    [blocks],
  );
  const selectedBlockFromList =
    selectableBlocks.find((block) => block.id === search.block_id) ?? null;
  const dashboard = dashboardQuery.data;
  const currentPhase1BlockId =
    (dashboard?.phase_focus?.current_phase_1_block as { id?: string } | undefined)?.id ??
    null;
  const assignmentPreviewBlockId =
    (dashboard?.phase_focus?.assignment_preview_block as { id?: string } | undefined)?.id ??
    null;
  const phase2FocusBlockId =
    (dashboard?.phase_focus?.phase_2_focus_block as { id?: string } | undefined)?.id ?? null;
  const invalidRequestedBlockId =
    Boolean(search.block_id) &&
    !blocksQuery.isLoading &&
    !selectedBlockFromList;
  const workspaceRouteState = useMemo(
    () =>
      resolveAdminCasesWorkspaceRouteState({
        blocks: selectableBlocks,
        dashboardFocus: {
          currentPhase1BlockId,
          assignmentPreviewBlockId,
          phase2FocusBlockId,
        },
        invalidRequestedBlockId,
        rawRouteSearch: routeSearchRecord,
        routeState: routeSessionState,
      }),
    [
      assignmentPreviewBlockId,
      currentPhase1BlockId,
      invalidRequestedBlockId,
      phase2FocusBlockId,
      routeSearchRecord,
      routeSessionState,
      selectableBlocks,
    ],
  );
  const workspaceSelection = workspaceRouteState.workspaceSelection;
  const workspaceKey = workspaceSelection.workspace;
  const view = search.view ?? (workspaceKey === "planner" ? "task" : "cases");
  const mode = workspaceSelection.expectedMode;
  const resolvedBlockScope = workspaceRouteState.blockScope;
  const resolvedBlockId = workspaceSelection.nextBlockId ?? undefined;
  const routeAssignmentPlanSelection = resolveAdminAssignmentPlanSelection({
    accepted_version_id: search.accepted_version_id,
    mode,
    plan_selection: search.plan_selection,
  });
  const hasInvalidAssignmentPlanSelection =
    mode === "preview" &&
    Boolean(search.plan_selection) &&
    !routeAssignmentPlanSelection;
  const assignmentPlanSelection =
    !hasExplicitRouteSearch && mode === "preview"
      ? restoredSessionSearch?.plan_selection ?? routeAssignmentPlanSelection
      : routeAssignmentPlanSelection;
  const rawAssignmentPlanSelection =
    mode === "preview" ? readRawAdminAssignmentPlanSelection(search) : undefined;
  const requestedAcceptedVersionId =
    mode === "preview" &&
    search.block_id === resolvedBlockId &&
    assignmentPlanSelection === "accepted_version"
      ? search.accepted_version_id
      : undefined;
  const previewSourceErrorMessage =
    mode === "preview"
      ? hasInvalidAssignmentPlanSelection
        ? "Preview source selection is invalid."
        : search.block_id === resolvedBlockId &&
          assignmentPlanSelection === "accepted_version" &&
          !requestedAcceptedVersionId
        ? "Accepted-version preview source requires accepted_version_id."
        : search.block_id === resolvedBlockId &&
            search.accepted_version_id &&
            assignmentPlanSelection !== "accepted_version"
          ? "accepted_version_id requires plan_selection=accepted_version."
          : null
      : null;
  const assignmentPlanQuerySelection = useMemo<AdminAssignmentPlanQuerySelection>(() => {
    if (assignmentPlanSelection === "accepted_version") {
      return {
        acceptedVersionId: requestedAcceptedVersionId ?? "",
        source: "accepted_version",
      };
    }
    if (assignmentPlanSelection === "latest_saved") {
      return { source: "latest_saved" };
    }
    if (rawAssignmentPlanSelection) {
      return { source: rawAssignmentPlanSelection };
    }
    return { source: "working_draft" };
  }, [assignmentPlanSelection, rawAssignmentPlanSelection, requestedAcceptedVersionId]);
  const hasDashboardFocusData = Boolean(dashboardQuery.data);
  const requiresDashboardFocusForBootstrap =
    (invalidRequestedBlockId && workspaceKey === "planner") ||
    (workspaceKey === "planner" && !search.block_id && !restoredSessionSearch?.block_id);
  const dashboardFocusReady =
    hasDashboardFocusData || dashboardQuery.isSuccess || dashboardQuery.isError;
  const dashboardBootstrapLoading =
    requiresDashboardFocusForBootstrap && !hasDashboardFocusData && dashboardQuery.isLoading;
  const dashboardBootstrapError =
    requiresDashboardFocusForBootstrap && !hasDashboardFocusData && dashboardQuery.isError;
  const blocksBootstrapError = blocksQuery.isError && blocksQuery.data === undefined;
  const workspaceSelectionReady =
    !blocksQuery.isLoading &&
    !blocksBootstrapError &&
    (!requiresDashboardFocusForBootstrap || dashboardFocusReady);
  const previewQueriesEnabled =
    adminEnabled &&
    workspaceSelectionReady &&
    mode === "preview" &&
    !previewSourceErrorMessage &&
    Boolean(resolvedBlockId);
  const usesWorkingDraftPreviewSource = assignmentPlanQuerySelection.source === "working_draft";
  const previewBootstrapEnabled = previewQueriesEnabled && usesWorkingDraftPreviewSource;
  const previewBootstrapQuery = useQuery({
    queryKey: queryKeys.adminAssignmentPlan.ensureDraft(resolvedBlockId),
    queryFn: () => ensureAdminAssignmentPlanWorkingDraft(resolvedBlockId!),
    enabled: previewBootstrapEnabled,
    staleTime: Infinity,
  });
  const assignmentPlanStateQuery = useQuery({
    queryKey: queryKeys.adminAssignmentPlan.plan(
      resolvedBlockId,
      assignmentPlanQuerySelection,
    ),
    queryFn: () => {
      if (previewSourceErrorMessage) {
        throw new Error(previewSourceErrorMessage);
      }
      return getAdminAssignmentPlan(resolvedBlockId!, assignmentPlanQuerySelection);
    },
    enabled:
      previewQueriesEnabled &&
      (!usesWorkingDraftPreviewSource || previewBootstrapQuery.isSuccess),
  });
  const assignmentPlanIssue = assignmentPlanFreshnessIssue({
    assignmentPlanSelection,
    data: assignmentPlanStateQuery.data,
    requestedAcceptedVersionId,
    resolvedBlockId,
  });
  const previewSurface = useMemo<AdminCasesPreviewSurface>(() => {
    const idleRetry = async () => undefined;
    if (mode !== "preview") {
      return {
        errorMessage: null,
        isActionable: false,
        retry: idleRetry,
        assignmentPlanState: null,
        state: "idle",
        actions: [],
        kind: "idle",
        message: "",
        title: "",
      };
    }
    const retryBootstrap = async () => {
      await previewBootstrapQuery.refetch();
    };
    const retryAssignmentPlan = async () => {
      await assignmentPlanStateQuery.refetch();
    };
    const switchToWorkingDraft = async () => {
      await navigateToWorkspace(
        (current) => ({
          ...current,
          accepted_version_id: undefined,
          plan_selection: "working_draft",
          page: 1,
        }),
        true,
      );
    };
    const switchToBrowse = async () => {
      await navigateToWorkspace(
        (current) =>
          buildAdminCasesBrowseSearch({
            ...current,
            accepted_version_id: undefined,
            blockScope: { kind: "all" },
            focus_case_id: undefined,
            focus_rater_user_id: undefined,
            focus_role: undefined,
            focus_task_id: undefined,
            mode: "live",
            page: 1,
            plan_selection: undefined,
            view: "cases",
            workspace: "browse",
          }),
        true,
      );
    };
    const retryBootstrapAction: AdminCasesPreviewSurfaceAction = {
      kind: "retry_bootstrap",
      label: "Retry setup",
      run: retryBootstrap,
    };
    const retryAssignmentPlanAction: AdminCasesPreviewSurfaceAction = {
      kind: "retry_assignment_plan",
      label: "Retry preview",
      run: retryAssignmentPlan,
    };
    const switchToWorkingDraftAction: AdminCasesPreviewSurfaceAction = {
      kind: "switch_to_working_draft",
      label: "Use working draft",
      run: switchToWorkingDraft,
    };
    const switchToBrowseAction: AdminCasesPreviewSurfaceAction = {
      kind: "switch_to_browse",
      label: "Open Browse",
      run: switchToBrowse,
    };
    const recomputeWorkingDraftAction: AdminCasesPreviewSurfaceAction = {
      kind: "recompute_working_draft",
      label: "Recompute plan",
    };
    if (previewSourceErrorMessage) {
      const previewSourceError = new Error(previewSourceErrorMessage);
      const errorMessage = previewSurfaceErrorMessage({
        stage: "assignment_plan",
        error: previewSourceError,
      });
      return {
        errorMessage,
        state: "error",
        stage: "assignment_plan",
        error: previewSourceError,
        isActionable: false,
        retry: retryAssignmentPlan,
        assignmentPlanState: null,
        actions: [switchToWorkingDraftAction],
        kind: "invalid_source",
        message: errorMessage,
        title: "Preview source needs attention",
      };
    }
    if (!previewQueriesEnabled) {
      if (workspaceSelectionReady && !resolvedBlockId) {
        const error = new Error("Select a block with an assignment-plan preview before continuing.");
        const errorMessage = previewSurfaceErrorMessage({
          stage: "bootstrap",
          error,
        });
        return {
          errorMessage,
          isActionable: false,
          state: "error",
          stage: "bootstrap",
          error,
          retry: retryBootstrap,
          assignmentPlanState: null,
          actions: [switchToBrowseAction],
          kind: "missing_block",
          message: errorMessage,
          title: "No preview block selected",
        };
      }
      return {
        errorMessage: null,
        isActionable: false,
        state: "loading",
        stage: "bootstrap",
        retry: retryBootstrap,
        assignmentPlanState: null,
        actions: [],
        kind: "resolving_workspace",
        message: "Resolving the planner block before loading the Assignment Plan preview.",
        title: "Preparing Assignment Plan preview",
      };
    }
    if (usesWorkingDraftPreviewSource && previewBootstrapQuery.isLoading) {
      return {
        errorMessage: null,
        isActionable: false,
        state: "loading",
        stage: "bootstrap",
        retry: retryBootstrap,
        assignmentPlanState: null,
        actions: [],
        kind: "ensuring_working_draft",
        message: "Creating or refreshing the working draft before showing planner data.",
        title: "Preparing Assignment Plan preview",
      };
    }
    if (usesWorkingDraftPreviewSource && previewBootstrapQuery.isError) {
      const errorMessage = previewSurfaceErrorMessage({
        stage: "bootstrap",
        error: previewBootstrapQuery.error,
      });
      return {
        errorMessage,
        state: "error",
        stage: "bootstrap",
        error: previewBootstrapQuery.error,
        isActionable: false,
        retry: retryBootstrap,
        assignmentPlanState: null,
        actions: [retryBootstrapAction],
        kind: "bootstrap_failed",
        message: errorMessage,
        title: "Preview setup failed",
      };
    }
    if (
      assignmentPlanStateQuery.data &&
      assignmentPlanIssue?.kind === "mismatch" &&
      (assignmentPlanStateQuery.isLoading || assignmentPlanStateQuery.isFetching)
    ) {
      return {
        errorMessage: null,
        isActionable: false,
        state: "loading",
        stage: "assignment_plan",
        retry: retryAssignmentPlan,
        assignmentPlanState: null,
        actions: [],
        kind: "loading_assignment_plan",
        message: "Refreshing the Assignment Plan snapshot for the selected source.",
        title: "Loading Assignment Plan preview",
      };
    }
    if (assignmentPlanStateQuery.data && assignmentPlanIssue?.kind === "mismatch") {
      const errorMessage = previewSurfaceErrorMessage({
        stage: "assignment_plan",
        error: assignmentPlanIssue.error,
      });
      return {
        errorMessage,
        state: "error",
        stage: "assignment_plan",
        error: assignmentPlanIssue.error,
        isActionable: false,
        retry: retryAssignmentPlan,
        assignmentPlanState: null,
        actions: [retryAssignmentPlanAction, switchToWorkingDraftAction],
        kind: "source_mismatch",
        message: errorMessage,
        title: "Preview source changed",
      };
    }
    if (assignmentPlanStateQuery.data && assignmentPlanIssue?.kind === "stale") {
      const errorMessage = assignmentPlanIssue.error.message;
      const staleSavedSource =
        assignmentPlanSelection === "accepted_version" ||
        assignmentPlanSelection === "latest_saved";
      return {
        state: "stale",
        assignmentPlanState: assignmentPlanStateQuery.data,
        error: assignmentPlanIssue.error,
        errorMessage,
        isActionable: false,
        retry: retryAssignmentPlan,
        actions: [
          recomputeWorkingDraftAction,
          ...(staleSavedSource ? [switchToWorkingDraftAction] : []),
        ],
        kind: "stale_snapshot",
        message: errorMessage,
        title: staleSavedSource ? "Saved plan needs refresh" : "Preview needs refresh",
      };
    }
    if (assignmentPlanStateQuery.data && assignmentPlanStateQuery.isError) {
      const errorMessage = previewSurfaceErrorMessage({
        stage: "assignment_plan",
        error: assignmentPlanStateQuery.error,
      });
      return {
        state: "stale",
        assignmentPlanState: assignmentPlanStateQuery.data,
        error: assignmentPlanStateQuery.error,
        errorMessage,
        isActionable: false,
        retry: retryAssignmentPlan,
        actions: [retryAssignmentPlanAction, recomputeWorkingDraftAction],
        kind: "refresh_failed",
        message: errorMessage,
        title: "Preview refresh failed",
      };
    }
    if (assignmentPlanStateQuery.data) {
      return {
        state: "ready",
        assignmentPlanState: assignmentPlanStateQuery.data,
        isRefreshing: assignmentPlanStateQuery.isFetching,
        errorMessage: null,
        isActionable: true,
        retry: retryAssignmentPlan,
        actions: [],
        kind: "idle",
        message: "",
        title: "",
      };
    }
    if (assignmentPlanStateQuery.isLoading || assignmentPlanStateQuery.isFetching) {
      return {
        errorMessage: null,
        isActionable: false,
        state: "loading",
        stage: "assignment_plan",
        retry: retryAssignmentPlan,
        assignmentPlanState: null,
        actions: [],
        kind: "loading_assignment_plan",
        message: "Loading the Assignment Plan snapshot for the selected source.",
        title: "Loading Assignment Plan preview",
      };
    }
    if (assignmentPlanStateQuery.isError) {
      const errorMessage = previewSurfaceErrorMessage({
        stage: "assignment_plan",
        error: assignmentPlanStateQuery.error,
      });
      return {
        errorMessage,
        state: "error",
        stage: "assignment_plan",
        error: assignmentPlanStateQuery.error,
        isActionable: false,
        retry: retryAssignmentPlan,
        assignmentPlanState: null,
        actions: [retryAssignmentPlanAction, switchToWorkingDraftAction],
        kind: "refresh_failed",
        message: errorMessage,
        title: "Preview failed to load",
      };
    }
    return {
      errorMessage: null,
      isActionable: false,
      state: "loading",
      stage: "assignment_plan",
      retry: retryAssignmentPlan,
      assignmentPlanState: null,
      actions: [],
      kind: "loading_assignment_plan",
      message: "Loading the Assignment Plan snapshot for the selected source.",
      title: "Loading Assignment Plan preview",
    };
  }, [
    mode,
    navigateToWorkspace,
    previewQueriesEnabled,
    previewBootstrapQuery,
    assignmentPlanStateQuery,
    assignmentPlanIssue,
    assignmentPlanSelection,
    previewSourceErrorMessage,
    resolvedBlockId,
    usesWorkingDraftPreviewSource,
    workspaceSelectionReady,
  ]);
  const previewRenderable =
    mode !== "preview" ||
    previewSurfaceCanRead(previewSurface);
  const previewReadyForReadQueries = previewRenderable;
  const resolvedAcceptedVersionId =
    mode !== "preview"
      ? search.accepted_version_id
      : assignmentPlanSelection === "accepted_version"
        ? requestedAcceptedVersionId
        : assignmentPlanSelection === "latest_saved"
          ? previewSurface.assignmentPlanState?.selected_accepted_version?.id ?? undefined
          : undefined;
  const previewDetailSourceInvalid =
    mode === "preview" && Boolean(previewSourceErrorMessage);
  const previewDetailPlanSelection =
    mode === "preview"
      ? (assignmentPlanSelection ?? rawAssignmentPlanSelection)
      : undefined;
  const previewDetailAcceptedVersionId =
    mode === "preview"
      ? previewDetailPlanSelection === "accepted_version"
        ? requestedAcceptedVersionId
        : previewSourceErrorMessage
          ? search.accepted_version_id
          : undefined
      : search.accepted_version_id;
  const validatePreviewDetailSource = () => {
    if (mode !== "preview") {
      return;
    }
    normalizeAdminPreviewSource({
      accepted_version_id: previewDetailAcceptedVersionId,
      plan_selection: previewDetailPlanSelection,
    });
  };
  const selectedTaskQueryState = resolveSelectedTaskDetailQueryState({
    focusCaseId: search.focus_case_id,
    focusRole: search.focus_role,
    focusTaskId: search.focus_task_id,
    mode,
    resolvedBlockId,
    workspaceKey,
  });
  const selectedTaskDetailQuery = useQuery({
    queryKey: queryKeys.adminWorkspace.taskDetail({
      accepted_version_id: previewDetailAcceptedVersionId,
      block_id: resolvedBlockId,
      case_id: search.focus_case_id,
      mode,
      plan_selection: previewDetailPlanSelection,
      task_id: selectedTaskQueryState.taskId,
      task_key: selectedTaskQueryState.taskKey,
    }),
    queryFn: () => {
      validatePreviewDetailSource();
      return getAdminWorkspaceTaskDetail(selectedTaskQueryState.taskId, {
        accepted_version_id: previewDetailAcceptedVersionId,
        block_id: resolvedBlockId,
        case_id: search.focus_case_id,
        mode,
        plan_selection: previewDetailPlanSelection,
        task_key: selectedTaskQueryState.taskKey,
      });
    },
    enabled:
      adminEnabled &&
      workspaceSelectionReady &&
      previewReadyForReadQueries &&
      !previewDetailSourceInvalid &&
      selectedTaskQueryState.enabled,
  });
  const selectedFocusCaseId =
    search.focus_case_id ??
    (mode === "live" ? selectedTaskDetailQuery.data?.case?.case_id : undefined);
  const selectedCaseQuery = useQuery({
    queryKey: queryKeys.adminWorkspace.caseDetail(selectedFocusCaseId, {
      accepted_version_id: previewDetailAcceptedVersionId,
      block_id: resolvedBlockId,
      mode,
      plan_selection: previewDetailPlanSelection,
    }),
    queryFn: () => {
      validatePreviewDetailSource();
      return getAdminWorkspaceCaseDetail(selectedFocusCaseId!, {
        accepted_version_id: previewDetailAcceptedVersionId,
        block_id: resolvedBlockId,
        mode,
        plan_selection: previewDetailPlanSelection,
      });
    },
    enabled:
      adminEnabled &&
      workspaceSelectionReady &&
      previewReadyForReadQueries &&
      !previewDetailSourceInvalid &&
      Boolean(selectedFocusCaseId),
  });

  const restoredCasesSessionRef = useRef(false);
  useEffect(() => {
    if (!adminEnabled) {
      return;
    }
    if (!workspaceRouteState.replacementSearch) {
      restoredCasesSessionRef.current = true;
      return;
    }
    if (workspaceRouteState.replacementReason !== "session_restore") {
      restoredCasesSessionRef.current = true;
    }
    if (
      blocksQuery.isLoading ||
      blocksBootstrapError ||
      dashboardBootstrapLoading ||
      dashboardBootstrapError ||
      (workspaceRouteState.replacementReason === "explicit_canonicalization" &&
        (invalidRequestedBlockId ||
          assignmentPlanStateQuery.isError ||
          Boolean(search.accepted_version_id)))
    ) {
      return;
    }
    if (workspaceRouteState.replacementReason === "session_restore") {
      if (restoredCasesSessionRef.current) {
        return;
      }
      restoredCasesSessionRef.current = true;
    }
    void navigateToWorkspace(workspaceRouteState.replacementSearch, true);
  }, [
    adminEnabled,
    assignmentPlanStateQuery.isError,
    blocksBootstrapError,
    blocksQuery.isLoading,
    dashboardBootstrapError,
    dashboardBootstrapLoading,
    invalidRequestedBlockId,
    navigateToWorkspace,
    search.accepted_version_id,
    workspaceRouteState.replacementReason,
    workspaceRouteState.replacementSearch,
  ]);

  useEffect(() => {
    if (!adminEnabled || !restoredCasesSessionRef.current) {
      return;
    }
    if (!hasExplicitRouteSearch) {
      return;
    }
    saveAdminPageSessionState("cases", search);
  }, [adminEnabled, hasExplicitRouteSearch, search]);

  useEffect(() => {
    if (
      !adminEnabled ||
      mode !== "preview" ||
      !search.accepted_version_id ||
      !assignmentPlanStateQuery.isError ||
      !isAcceptedVersionMismatchError(assignmentPlanStateQuery.error)
    ) {
      return;
    }
    void navigateToWorkspace(
      (current) => ({
        ...current,
        accepted_version_id: undefined,
        plan_selection: undefined,
        focus_case_id: undefined,
        focus_role: undefined,
        focus_task_id: undefined,
        focus_rater_user_id: undefined,
        page: 1,
      }),
      true,
    );
    clearAdminPagePlannerBlockAssignmentPlanSelection("cases", resolvedBlockId);
  }, [
    adminEnabled,
    mode,
    navigateToWorkspace,
    assignmentPlanStateQuery.error,
    assignmentPlanStateQuery.isError,
    resolvedBlockId,
    search.accepted_version_id,
  ]);

  const selectWorkspaceView = async (
    nextView: NonNullable<AdminCasesSearch["view"]>,
  ) => {
    await navigateToWorkspace(
      (current) =>
        workspaceKey === "planner"
          ? buildAdminCasesPlannerSearch({
              ...current,
              view: nextView === "cases" ? "task" : nextView,
              blockId: resolvedBlockId,
              page: 1,
            })
          : buildAdminCasesBrowseSearch({
              ...current,
              view: nextView,
              blockScope:
                nextView === "cases" ? resolvedBlockScope : resolvedBlockScope.kind === "block" ? resolvedBlockScope : { kind: "all" },
              page: 1,
            }),
      true,
    );
  };

  const selectWorkspace = async (
    nextWorkspace: NonNullable<AdminCasesSearch["workspace"]>,
    transform?: (
      current: AdminCasesSearch,
      nextWorkspace: NonNullable<AdminCasesSearch["workspace"]>,
    ) => AdminCasesSearch,
  ) => {
    await navigateToWorkspace(
      (current) => {
        const transformed = transform ? transform(current, nextWorkspace) : current;
        const nextMode: NonNullable<AdminCasesSearch["mode"]> =
          nextWorkspace === "planner" ? "preview" : "live";
        const candidateBlockId = transformed.block_id ?? current.block_id ?? resolvedBlockId;
        const candidateBlock = selectableBlocks.find((block) => block.id === candidateBlockId) ?? null;
        const nextPlannerSearch =
          nextMode === "preview"
            ? loadAdminPagePlannerBlockSearchState("cases", candidateBlockId)
            : null;
        const baseSearch = {
          ...transformed,
          ...nextPlannerSearch,
          workspace: nextWorkspace,
          view:
            nextWorkspace === "planner"
              ? nextPlannerSearch?.view ??
                (transformed.view === "cases" || !transformed.view
                  ? "task"
                  : transformed.view)
              : transformed.view ?? "cases",
          mode: nextMode,
          page: 1,
        };
        return nextWorkspace === "planner"
          ? buildAdminCasesPlannerSearch({
              ...baseSearch,
              blockId: baseSearch.block_id ?? current.block_id ?? resolvedBlockId,
            })
          : buildAdminCasesBrowseSearch({
              ...baseSearch,
              blockScope:
                candidateBlockId && blockSupportsMode(candidateBlock, "live")
                  ? { kind: "block", blockId: candidateBlockId }
                  : { kind: "all" },
            });
      },
      true,
    );
  };

  const selectWorkspaceMode = async (
    nextMode: NonNullable<AdminCasesSearch["mode"]>,
    transform?: (
      current: AdminCasesSearch,
      nextMode: NonNullable<AdminCasesSearch["mode"]>,
    ) => AdminCasesSearch,
  ) => {
    await navigateToWorkspace(
      (current) => {
        const base = transform ? transform(current, nextMode) : current;
        const nextPlannerSearch =
          nextMode === "preview"
            ? loadAdminPagePlannerBlockSearchState("cases", base.block_id ?? current.block_id)
            : null;
        const baseSearch = {
          ...base,
          ...nextPlannerSearch,
          workspace:
            nextMode === "preview" && current.workspace !== "browse"
              ? "planner"
              : current.workspace ?? (nextMode === "preview" ? "planner" : "browse"),
          view:
            nextMode === "preview"
              ? nextPlannerSearch?.view ??
                (base.view === "cases" || !base.view ? "task" : base.view)
              : base.view ?? "cases",
          mode: nextMode,
          page: 1,
        };
        if (nextMode === "preview") {
          return buildAdminCasesPlannerSearch({
            ...baseSearch,
            blockId: baseSearch.block_id ?? current.block_id ?? resolvedBlockId,
          });
        }
        const candidateBlockId = baseSearch.block_id ?? current.block_id ?? resolvedBlockId;
        const candidateBlock =
          selectableBlocks.find((block) => block.id === candidateBlockId) ?? null;
        const supportsLiveBlockScope =
          Boolean(candidateBlockId) && blockSupportsMode(candidateBlock, "live");
        return buildAdminCasesBrowseSearch({
          ...baseSearch,
          ...(supportsLiveBlockScope
            ? {}
            : {
                accepted_version_id: undefined,
                plan_selection: undefined,
                focus_case_id: undefined,
                focus_role: undefined,
                focus_task_id: undefined,
                focus_rater_user_id: undefined,
              }),
          blockScope:
            supportsLiveBlockScope && candidateBlockId
              ? { kind: "block", blockId: candidateBlockId }
              : { kind: "all" },
        });
      },
      true,
    );
  };

  const selectBlock = async (blockId: string, blockOverride?: BlockSummary) => {
    const block = blockOverride ?? selectableBlocks.find((item) => item.id === blockId);
    const nextWorkspace =
      workspaceKey === "browse" &&
      !blockSupportsMode(block, "live") &&
      blockSupportsMode(block, "preview")
        ? "planner"
        : workspaceKey === "planner" && !blockSupportsMode(block, "preview")
        ? "browse"
        : workspaceKey;
    const nextMode =
      nextWorkspace === "planner"
        ? "preview"
        : blockSupportsMode(block, "live")
          ? "live"
          : blockModeForPhase(block);
    const nextPlannerSearch =
      nextMode === "preview"
        ? loadAdminPagePlannerBlockSearchState("cases", blockId)
        : null;
    await navigateToWorkspace(
      (current) => {
        const base = {
          ...current,
          ...nextPlannerSearch,
          workspace: nextWorkspace,
          block_id: blockId,
          accepted_version_id: nextPlannerSearch?.accepted_version_id,
          block_phase: undefined,
          focus_case_id: undefined,
          focus_role: undefined,
          focus_task_id: undefined,
          focus_rater_user_id: undefined,
          plan_selection: nextPlannerSearch?.plan_selection,
          view:
            nextWorkspace === "planner"
              ? nextPlannerSearch?.view ??
                (current.view === "cases" ? "task" : current.view)
              : current.view,
          mode: nextMode,
          page: 1,
        };
        return nextWorkspace === "planner"
          ? buildAdminCasesPlannerSearch({ ...base, blockId })
          : buildAdminCasesBrowseSearch({
              ...base,
              blockScope: { kind: "block", blockId },
            });
      },
      true,
    );
  };

  return {
    auth,
    search,
    assignmentPlanSelection,
    requestedAcceptedVersionId,
    resolvedAcceptedVersionId,
    resolvedBlockId,
    workspace: workspaceKey,
    view,
    mode,
    dashboard,
    blocks,
    selectableBlocks,
    selectedBlockFromList,
    selectedCaseDetail: previewDetailSourceInvalid || selectedCaseQuery.isError
      ? null
      : selectedCaseQuery.data ?? null,
    selectedCaseDetailErrorMessage: !previewDetailSourceInvalid && selectedCaseQuery.isError
      ? selectedCaseErrorMessage(selectedCaseQuery.error)
      : null,
    selectedCaseQuery,
    selectedTaskDetail: previewDetailSourceInvalid || selectedTaskDetailQuery.isError
      ? null
      : selectedTaskDetailQuery.data ?? null,
    selectedTaskDetailErrorMessage: !previewDetailSourceInvalid && selectedTaskDetailQuery.isError
      ? selectedTaskErrorMessage(selectedTaskDetailQuery.error)
      : null,
    selectedTaskDetailQuery,
    sharedLoading: blocksQuery.isLoading || dashboardBootstrapLoading,
    sharedError: blocksBootstrapError || dashboardBootstrapError,
    retrySharedData: async () => {
      await retryQueries(blocksQuery, dashboardQuery);
    },
    retrySelectedCaseDetail: async () => {
      await selectedCaseQuery.refetch();
    },
    retrySelectedTaskDetail: async () => {
      await selectedTaskDetailQuery.refetch();
    },
    currentPhase1BlockId,
    assignmentPreviewBlockId,
    phase2FocusBlockId,
    previewSurface,
    navigateToWorkspace,
    selectWorkspaceView,
    selectWorkspace,
    selectWorkspaceMode,
    selectBlock,
  };
}
