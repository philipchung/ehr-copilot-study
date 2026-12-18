import { stableJsonEqual } from "../../../stableJson";
import type { BlockSummary } from "../../../api/admin";
import {
  resolveAdminWorkspaceSelection,
  type AdminWorkspaceSelection,
  type DashboardFocus,
} from "../workspaceResolver";
import {
  buildAdminCasesBrowseSearch,
  buildAdminCasesPlannerSearch,
  canonicalizeAdminCasesRouteSearch,
  classifyAdminCasesRouteSearch,
  normalizeAdminCasesSearchState,
  sanitizeAdminCasesSearch,
  type AdminCasesBlockScope,
  type AdminCasesSearch,
} from "./searchState";

export type AdminCasesRouteSessionResolution = {
  hasExplicitRouteSearch: boolean;
  restoredRouteSearch: AdminCasesSearch | null;
  restoredSessionSearch: AdminCasesSearch | null;
  search: AdminCasesSearch;
  shouldRestoreRoute: boolean;
  storedSessionHasState: boolean;
};

export function hasExplicitAdminCasesRouteSearch(
  rawRouteSearch: Record<string, unknown>,
): boolean {
  return classifyAdminCasesRouteSearch(rawRouteSearch).hasAny;
}

export function resolveAdminCasesRouteSessionState(args: {
  plannerBlockSearch?: Partial<AdminCasesSearch> | null;
  rawRouteSearch: Record<string, unknown>;
  sessionSearch?: AdminCasesSearch | null;
}): AdminCasesRouteSessionResolution {
  const routeSearchSlices = classifyAdminCasesRouteSearch(args.rawRouteSearch);
  const rawRouteSearchState = sanitizeAdminCasesSearch(args.rawRouteSearch);
  const hasExplicitRouteSearch = routeSearchSlices.hasAny;
  const routeSearchState = hasExplicitRouteSearch
    ? canonicalizeAdminCasesRouteSearch(args.rawRouteSearch)
    : rawRouteSearchState;
  const normalizedRouteSearchState = normalizeAdminCasesSearchState(routeSearchState);
  const restoredSessionSearch =
    !hasExplicitRouteSearch && args.sessionSearch
      ? sanitizeAdminCasesSearch(args.sessionSearch)
      : null;
  const normalizedStoredSessionState = restoredSessionSearch
    ? normalizeAdminCasesSearchState(restoredSessionSearch)
    : {};
  const storedSessionHasState = Object.keys(normalizedStoredSessionState).length > 0;
  const search = hasExplicitRouteSearch
    ? routeSearchState
    : sanitizeAdminCasesSearch(restoredSessionSearch ?? args.rawRouteSearch);
  const restoredPlannerBlockSearch =
    !hasExplicitRouteSearch && args.plannerBlockSearch
      ? args.plannerBlockSearch
      : null;
  const restoredRouteSearch =
    restoredSessionSearch && storedSessionHasState
      ? sanitizeAdminCasesSearch({
          ...restoredSessionSearch,
          ...restoredPlannerBlockSearch,
        })
      : null;
  const shouldRestoreRoute = Boolean(
    restoredRouteSearch &&
      !stableJsonEqual(
        normalizeAdminCasesSearchState(restoredRouteSearch),
        normalizedRouteSearchState,
      ),
  );

  return {
    hasExplicitRouteSearch,
    restoredRouteSearch,
    restoredSessionSearch,
    search,
    shouldRestoreRoute,
    storedSessionHasState,
  };
}

export function resolveAdminCasesNavigationSearch(
  search: Record<string, unknown>,
): AdminCasesSearch {
  return canonicalizeAdminCasesRouteSearch(search);
}

export type AdminCasesWorkspaceRouteResolution = {
  blockScope: AdminCasesBlockScope;
  replacementReason: "explicit_canonicalization" | "session_restore" | "workspace_canonicalization" | null;
  replacementSearch: AdminCasesSearch | null;
  workspaceSelection: AdminWorkspaceSelection;
};

function explicitCanonicalReplacementSearch(args: {
  rawRouteSearch: Record<string, unknown>;
  routeState: AdminCasesRouteSessionResolution;
}) {
  if (!args.routeState.hasExplicitRouteSearch) {
    return null;
  }
  const routeSearchSlices = classifyAdminCasesRouteSearch(args.rawRouteSearch);
  const shouldCanonicalize =
    routeSearchSlices.hasCasesExplorer ||
    routeSearchSlices.hasPlanner ||
    routeSearchSlices.hasSurface ||
    routeSearchSlices.hasTaskWorkspace;
  if (!shouldCanonicalize) {
    return null;
  }
  const sanitizedRouteSearch = sanitizeAdminCasesSearch(args.rawRouteSearch);
  return stableJsonEqual(
    normalizeAdminCasesSearchState(sanitizedRouteSearch),
    normalizeAdminCasesSearchState(args.routeState.search),
  )
    ? null
    : args.routeState.search;
}

function buildWorkspaceCanonicalSearch(args: {
  search: AdminCasesSearch;
  workspaceSelection: AdminWorkspaceSelection;
}) {
  const blockScope = args.workspaceSelection.blockScope;
  const resolvedBlockScopeBlockId =
    blockScope.kind === "block" ? blockScope.blockId : undefined;
  const workspaceKey = args.workspaceSelection.workspace;
  const blockChanged = args.search.block_id !== resolvedBlockScopeBlockId;
  const modeChanged = args.search.mode !== args.workspaceSelection.expectedMode;
  const shouldClearPlannerSelection =
    modeChanged || (blockChanged && Boolean(args.search.block_id));
  const base = {
    ...args.search,
    ...(blockChanged || modeChanged
      ? {
          accepted_version_id: shouldClearPlannerSelection
            ? undefined
            : args.search.accepted_version_id,
          plan_selection: shouldClearPlannerSelection
            ? undefined
            : args.search.plan_selection,
          block_phase: undefined,
          focus_case_id: undefined,
          focus_role: undefined,
          focus_task_id: undefined,
          focus_rater_user_id: undefined,
          page: 1,
        }
      : {}),
    workspace: workspaceKey,
    view:
      workspaceKey === "planner"
        ? args.search.view === "cases" || !args.search.view
          ? "task"
          : args.search.view
        : args.search.view ?? "cases",
    mode: args.workspaceSelection.expectedMode,
    page: blockChanged || modeChanged ? 1 : (args.search.page ?? 1),
  };
  return workspaceKey === "planner"
    ? buildAdminCasesPlannerSearch({
        ...base,
        blockScope,
      })
    : buildAdminCasesBrowseSearch({
        ...base,
        blockScope,
      });
}

export function resolveAdminCasesWorkspaceRouteState(args: {
  blocks: BlockSummary[];
  dashboardFocus: DashboardFocus;
  invalidRequestedBlockId: boolean;
  rawRouteSearch: Record<string, unknown>;
  routeState: AdminCasesRouteSessionResolution;
}): AdminCasesWorkspaceRouteResolution {
  const search = args.routeState.search;
  const workspaceSelection = resolveAdminWorkspaceSelection({
    blocks: args.blocks,
    dashboardFocus: args.dashboardFocus,
    search,
  });
  if (args.routeState.shouldRestoreRoute && args.routeState.restoredRouteSearch) {
    const restoredWorkspaceSelection = resolveAdminWorkspaceSelection({
      blocks: args.blocks,
      dashboardFocus: args.dashboardFocus,
      search: args.routeState.restoredRouteSearch,
    });
    return {
      blockScope: restoredWorkspaceSelection.blockScope,
      replacementReason: "session_restore",
      replacementSearch: buildWorkspaceCanonicalSearch({
        search: args.routeState.restoredRouteSearch,
        workspaceSelection: restoredWorkspaceSelection,
      }),
      workspaceSelection: restoredWorkspaceSelection,
    };
  }
  const rawRouteSearchState = sanitizeAdminCasesSearch(args.rawRouteSearch);
  const blockScope = workspaceSelection.blockScope;
  const resolvedBlockScopeBlockId =
    blockScope.kind === "block" ? blockScope.blockId : undefined;
  const resolvedBlockScopePhase =
    blockScope.kind === "phase" ? blockScope.phase : undefined;
  const workspaceKey = workspaceSelection.workspace;
  const needsWorkspaceRouteCanonicalization =
    !rawRouteSearchState.view ||
    rawRouteSearchState.workspace !== workspaceKey ||
    rawRouteSearchState.block_scope !==
      (blockScope.kind === "block" ? "block" : blockScope.kind === "phase" ? "phase" : "all") ||
    rawRouteSearchState.block_id !== resolvedBlockScopeBlockId ||
    rawRouteSearchState.block_phase !== resolvedBlockScopePhase ||
    rawRouteSearchState.mode !== workspaceSelection.expectedMode;

  let replacementSearch: AdminCasesSearch | null = null;
  if (
    needsWorkspaceRouteCanonicalization &&
    (args.routeState.hasExplicitRouteSearch || !args.routeState.storedSessionHasState)
  ) {
    replacementSearch = buildWorkspaceCanonicalSearch({ search, workspaceSelection });
  } else {
    const explicitReplacementSearch = explicitCanonicalReplacementSearch({
      rawRouteSearch: args.rawRouteSearch,
      routeState: args.routeState,
    });
    if (explicitReplacementSearch && !args.invalidRequestedBlockId) {
      return {
        blockScope,
        replacementReason: "explicit_canonicalization",
        replacementSearch: explicitReplacementSearch,
        workspaceSelection,
      };
    }
  }

  return {
    blockScope,
    replacementReason: replacementSearch ? "workspace_canonicalization" : null,
    replacementSearch,
    workspaceSelection,
  };
}
