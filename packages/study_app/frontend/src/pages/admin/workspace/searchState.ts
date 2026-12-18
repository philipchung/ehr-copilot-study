import { SortDirection, asOneOf, asPage, asString } from "./shared";
import {
  ADMIN_ACTION_FILTER_VALUES,
  ADMIN_ASSIGNMENT_ATTENTION_STATE_VALUES,
  ADMIN_ASSIGNMENT_CHANGE_VALUES,
  ADMIN_ASSIGNMENT_DUE_STATE_VALUES,
  ADMIN_TASK_WORKSPACE_SORT_KEYS,
  ADMIN_TASK_STAGE_VALUES,
  ADMIN_ASSIGNMENT_STATUS_VALUES,
  ADMIN_ASSIGNMENT_SUBMITTED_STATE_VALUES,
  ADMIN_LIVE_TASK_STATUS_VALUES,
  ADMIN_TASK_COMPLETION_STATE_VALUES,
  AdminAssignmentStatus,
  AdminAssignmentChange,
  AdminAssignmentDueState,
  AdminAssignmentAttentionState,
  AdminAssignmentSubmittedState,
  AdminLiveTaskStatus,
  AdminTaskCompletionState,
  AdminTaskStage,
  AdminTaskWorkspaceSortKey,
} from "../../../adminTaskFilters";
import type { AdminAssignmentPlanSelectionSource } from "../../../api/assignmentPlanTypes";
import { sessionBrowserStorage } from "../../../browserStorage";

const ADMIN_PAGE_SESSION_PREFIX = "study-app:admin-workspace:v10:";
const ADMIN_PAGE_SESSION_VERSION = 10;

export type AdminPageSessionKey = "cases";
export type AdminSubsetState = "all" | "pending" | "yes" | "no";
export type AdminCasesWorkspaceView = "cases" | "matrix" | "rater" | "task";
export type AdminCasesWorkspaceMode = "live" | "preview";
export type AdminCasesWorkspaceKey = "browse" | "planner";
export type AdminCasesBlockPhase =
  | "phase_1_active"
  | "phase_2_queue"
  | "phase_2_active"
  | "complete";
export type AdminCasesBlockScope =
  | { kind: "all" }
  | { kind: "block"; blockId: string }
  | { kind: "phase"; phase: AdminCasesBlockPhase };
const ADMIN_ASSIGNMENT_PLAN_SELECTION_VALUE_RECORD = {
  accepted_version: true,
  latest_saved: true,
  working_draft: true,
} satisfies Record<AdminAssignmentPlanSelectionSource, true>;
export const ADMIN_ASSIGNMENT_PLAN_SELECTION_VALUES = Object.keys(
  ADMIN_ASSIGNMENT_PLAN_SELECTION_VALUE_RECORD,
) as AdminAssignmentPlanSelectionSource[];
export type AdminAssignmentPlanSelectionMode = AdminAssignmentPlanSelectionSource;

export const ADMIN_CASE_STATUS_VALUES = [
  "case_phase_1_active",
  "case_phase_1_ready",
  "case_phase_2_active",
  "case_complete",
  "case_void",
] as const;
export type AdminCaseStatus = (typeof ADMIN_CASE_STATUS_VALUES)[number];

export const ADMIN_CASE_SORT_KEYS = [
  "case_id",
  "block_label",
  "procedure_date",
  "surgical_specialty",
  "procedure_name",
  "case_status",
  "subset_selected",
  "anes_a_display_name",
  "chart_review_plan_creation",
  "anes_a_eval",
  "anes_b_eval",
  "anes_c_eval",
  "anes_d_eval",
] as const;
export type AdminCaseSortKey = (typeof ADMIN_CASE_SORT_KEYS)[number];
export type AdminCasesWorkspaceSortKey = AdminCaseSortKey | AdminTaskWorkspaceSortKey;

export const ADMIN_CASE_ACTION_FILTER_VALUES = [...ADMIN_ACTION_FILTER_VALUES, "multiple"] as const;
export type AdminCaseActionFilterValue = (typeof ADMIN_CASE_ACTION_FILTER_VALUES)[number];

export type AdminCasesSearch = {
  workspace?: AdminCasesWorkspaceKey;
  view?: AdminCasesWorkspaceView;
  mode?: AdminCasesWorkspaceMode;
  block_scope?: "all" | "block" | "phase";
  plan_selection?: AdminAssignmentPlanSelectionMode;
  admin_queue?: "yes" | "no";
  search?: string;
  block_id?: string;
  accepted_version_id?: string;
  block_phase?: AdminCasesBlockPhase;
  admin_action?: AdminCaseActionFilterValue;
  subset_state?: AdminSubsetState;
  case_status?: AdminCaseStatus;
  specialty?: string;
  a_status?: AdminAssignmentStatus;
  b_status?: AdminAssignmentStatus;
  c_status?: AdminAssignmentStatus;
  d_status?: AdminAssignmentStatus;
  a_assignee?: string;
  b_assignee?: string;
  c_assignee?: string;
  d_assignee?: string;
  role?: "A" | "B" | "C" | "D";
  case_id?: string;
  rater_user_id?: string;
  current_rater_user_id?: string;
  status?: AdminAssignmentStatus;
  live_task_status?: AdminLiveTaskStatus;
  completion_state?: AdminTaskCompletionState;
  assignment_attention_state?: AdminAssignmentAttentionState;
  procedure_query?: string;
  procedure_date?: string;
  candidate_count?: string;
  change?: AdminAssignmentChange;
  task_stage?: AdminTaskStage;
  due_state?: AdminAssignmentDueState;
  submitted_state?: AdminAssignmentSubmittedState;
  changed_only?: boolean;
  unassignable_only?: boolean;
  sort_key?: AdminCasesWorkspaceSortKey;
  sort_direction?: SortDirection;
  workflow_role?: "A" | "B" | "C" | "D";
  workflow_progress?: "assigned" | "completed";
  page?: number;
  focus_case_id?: string;
  focus_role?: "A" | "B" | "C" | "D";
  focus_task_id?: string;
  focus_rater_user_id?: string;
};

export type AdminWorkspaceSharedSearch = Pick<
  AdminCasesSearch,
  | "workspace"
  | "view"
  | "mode"
  | "block_scope"
  | "block_id"
  | "block_phase"
  | "accepted_version_id"
  | "case_id"
  | "page"
  | "focus_case_id"
  | "focus_role"
  | "focus_task_id"
  | "focus_rater_user_id"
>;

export type AdminCasesExplorerSearch = Pick<
  AdminCasesSearch,
  | "search"
  | "block_phase"
  | "admin_action"
  | "subset_state"
  | "case_status"
  | "specialty"
  | "a_status"
  | "b_status"
  | "c_status"
  | "d_status"
  | "a_assignee"
  | "b_assignee"
  | "c_assignee"
  | "d_assignee"
  | "workflow_role"
  | "workflow_progress"
> & { sort_key?: AdminCaseSortKey };

type AdminTaskWorkspaceBaseSearch = Pick<
  AdminCasesSearch,
  | "role"
  | "rater_user_id"
  | "sort_direction"
> & { sort_key?: AdminTaskWorkspaceSortKey };

type AdminTaskWorkspaceModeSearch = AdminTaskWorkspaceBaseSearch &
  Pick<
    AdminCasesSearch,
    | "admin_queue"
    | "current_rater_user_id"
    | "status"
    | "live_task_status"
    | "assignment_attention_state"
    | "procedure_query"
    | "procedure_date"
    | "candidate_count"
    | "change"
    | "completion_state"
    | "task_stage"
    | "due_state"
    | "submitted_state"
    | "specialty"
    | "subset_state"
    | "changed_only"
    | "unassignable_only"
  >;

export type AdminTaskWorkspaceSharedSearch = Pick<
  AdminCasesSearch,
  | "role"
  | "rater_user_id"
  | "sort_direction"
> & { sort_key?: AdminTaskWorkspaceSortKey };

export type AdminTaskWorkspaceLiveSearch = AdminTaskWorkspaceSharedSearch &
  Pick<
    AdminCasesSearch,
    | "admin_action"
    | "admin_queue"
    | "block_id"
    | "case_id"
    | "completion_state"
    | "due_state"
    | "assignment_attention_state"
    | "live_task_status"
    | "page"
    | "subset_state"
    | "submitted_state"
    | "task_stage"
  >;

export type AdminTaskWorkspacePreviewSearch = AdminTaskWorkspaceSharedSearch &
  Pick<
    AdminCasesSearch,
    | "current_rater_user_id"
    | "procedure_query"
    | "procedure_date"
    | "candidate_count"
    | "change"
    | "changed_only"
    | "specialty"
    | "status"
    | "subset_state"
    | "unassignable_only"
  >;

type AdminPageSessionPlannerBlockStateV7 = {
  acceptedVersionId?: string;
  planSelection: AdminAssignmentPlanSelectionMode;
  previewTaskFilters: AdminTaskWorkspacePreviewSearch;
  view: Exclude<AdminCasesWorkspaceView, "cases">;
};

type AdminPageSessionStateV7 = {
  browse: {
    casesFilters: AdminCasesExplorerSearch;
    liveTaskFilters: AdminTaskWorkspaceLiveSearch;
  };
  planner: {
    byBlock: Record<string, AdminPageSessionPlannerBlockStateV7>;
    selectedBlockId?: string;
  };
  shell: {
    blockScope: AdminCasesBlockScope;
    view: AdminCasesWorkspaceView;
    workspace: AdminCasesWorkspaceKey;
  };
  version: typeof ADMIN_PAGE_SESSION_VERSION;
};

function storageKey(key: AdminPageSessionKey) {
  return `${ADMIN_PAGE_SESSION_PREFIX}${key}`;
}

function normalizeAdminCasesBlockScope(
  search: Pick<AdminCasesSearch, "block_scope" | "block_id" | "block_phase" | "view" | "workspace">,
): Pick<AdminCasesSearch, "block_scope" | "block_id" | "block_phase"> {
  const requestedScope = search.block_scope;
  const effectiveWorkspace = search.workspace ?? (requestedScope === "phase" || search.block_phase ? "browse" : undefined);
  const effectiveView =
    search.view ?? (effectiveWorkspace === "planner" ? "task" : search.block_phase ? "cases" : undefined);
  if (requestedScope === "block") {
    return search.block_id
      ? { block_scope: "block", block_id: search.block_id, block_phase: undefined }
      : { block_scope: "all", block_id: undefined, block_phase: undefined };
  }
  if (requestedScope === "phase") {
    return effectiveWorkspace !== "planner" && effectiveView === "cases" && search.block_phase
      ? { block_scope: "phase", block_id: undefined, block_phase: search.block_phase }
      : { block_scope: "all", block_id: undefined, block_phase: undefined };
  }
  if (requestedScope === "all") {
    return { block_scope: "all", block_id: undefined, block_phase: undefined };
  }
  if (search.block_id) {
    return { block_scope: "block", block_id: search.block_id, block_phase: undefined };
  }
  if (effectiveWorkspace !== "planner" && effectiveView === "cases" && search.block_phase) {
    return { block_scope: "phase", block_id: undefined, block_phase: search.block_phase };
  }
  return { block_scope: undefined, block_id: undefined, block_phase: undefined };
}

export function adminCasesBlockScopeFromSearch(search: AdminCasesSearch): AdminCasesBlockScope {
  const sanitized = sanitizeAdminCasesSearch(search);
  if (sanitized.block_scope === "block" && sanitized.block_id) {
    return { kind: "block", blockId: sanitized.block_id };
  }
  if (sanitized.block_scope === "phase" && sanitized.block_phase) {
    return { kind: "phase", phase: sanitized.block_phase };
  }
  return { kind: "all" };
}

function blockScopeSearch(scope: AdminCasesBlockScope | undefined) {
  if (!scope || scope.kind === "all") {
    return {
      block_scope: "all" as const,
      block_id: undefined,
      block_phase: undefined,
    };
  }
  if (scope.kind === "block") {
    return {
      block_scope: "block" as const,
      block_id: scope.blockId,
      block_phase: undefined,
    };
  }
  return {
    block_scope: "phase" as const,
    block_id: undefined,
    block_phase: scope.phase,
  };
}

export type AdminCasesRouteIntent = "browseCases" | "browseLiveTasks" | "planner";

export type AdminCasesRouteSliceClassification = {
  hasAny: boolean;
  hasCasesExplorer: boolean;
  hasFocus: boolean;
  hasPlanner: boolean;
  hasSort: boolean;
  hasSurface: boolean;
  hasTaskWorkspace: boolean;
};

function plannerWorkspaceView(
  view: AdminCasesWorkspaceView | undefined,
): Exclude<AdminCasesWorkspaceView, "cases"> {
  return view === "matrix" || view === "rater" ? view : "task";
}

function browseTaskWorkspaceView(
  view: AdminCasesWorkspaceView | undefined,
): Exclude<AdminCasesWorkspaceView, "cases"> {
  return view === "matrix" || view === "rater" ? view : "task";
}

function supportedBlockScopeForIntent(
  intent: AdminCasesRouteIntent,
  scope: AdminCasesBlockScope,
): AdminCasesBlockScope {
  if (intent === "planner") {
    return scope.kind === "block" ? scope : { kind: "all" };
  }
  if (intent === "browseLiveTasks") {
    return scope.kind === "phase" ? { kind: "all" } : scope;
  }
  return scope;
}

function routeSurfaceForIntent(
  intent: AdminCasesRouteIntent,
  search: Partial<AdminCasesSearch>,
  blockScope?: AdminCasesBlockScope,
): Pick<
  AdminCasesSearch,
  "block_id" | "block_phase" | "block_scope" | "mode" | "page" | "view" | "workspace"
> {
  const requestedScope =
    blockScope ?? adminCasesBlockScopeFromSearch(search as AdminCasesSearch);
  const supportedScope = supportedBlockScopeForIntent(intent, requestedScope);
  if (intent === "planner") {
    return {
      ...blockScopeSearch(supportedScope),
      mode: "preview",
      page: search.page ?? 1,
      view: plannerWorkspaceView(search.view),
      workspace: "planner",
    };
  }
  if (intent === "browseLiveTasks") {
    return {
      ...blockScopeSearch(supportedScope),
      mode: "live",
      page: search.page ?? 1,
      view: browseTaskWorkspaceView(search.view),
      workspace: "browse",
    };
  }
  return {
    ...blockScopeSearch(supportedScope),
    mode: "live",
    page: search.page ?? 1,
    view: "cases",
    workspace: "browse",
  };
}

export function normalizeAdminCasesSearchState<TSearch extends Record<string, unknown>>(
  search: TSearch,
): Record<string, unknown> {
  const normalized = Object.fromEntries(
    Object.entries(search).filter(
      ([, value]) =>
        value !== undefined &&
        value !== null &&
        value !== "" &&
        value !== false &&
        !(typeof value === "number" && !Number.isFinite(value)),
    ),
  );
  const planSelection = normalized.plan_selection;
  if (planSelection !== undefined) {
    normalized.plan_selection = planSelection;
  } else if (normalized.accepted_version_id !== undefined) {
    normalized.plan_selection = "accepted_version";
  }
  if (normalized.plan_selection !== "accepted_version") {
    delete normalized.accepted_version_id;
  }
  return normalized;
}

const ADMIN_CASES_SURFACE_SEARCH_KEYS = [
  "workspace",
  "view",
  "mode",
  "block_scope",
  "block_id",
  "block_phase",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

const ADMIN_CASES_PLANNER_SEARCH_KEYS = [
  "accepted_version_id",
  "plan_selection",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

const ADMIN_CASES_FOCUS_SEARCH_KEYS = [
  "page",
  "focus_case_id",
  "focus_role",
  "focus_task_id",
  "focus_rater_user_id",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

const ADMIN_CASES_EXPLORER_SEARCH_KEYS = [
  "search",
  "admin_action",
  "subset_state",
  "case_status",
  "specialty",
  "a_status",
  "b_status",
  "c_status",
  "d_status",
  "a_assignee",
  "b_assignee",
  "c_assignee",
  "d_assignee",
  "workflow_role",
  "workflow_progress",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

const ADMIN_CASES_TASK_WORKSPACE_SEARCH_KEYS = [
  "role",
  "rater_user_id",
  "current_rater_user_id",
  "admin_queue",
  "case_id",
  "live_task_status",
  "completion_state",
  "assignment_attention_state",
  "procedure_query",
  "procedure_date",
  "candidate_count",
  "change",
  "task_stage",
  "due_state",
  "submitted_state",
  "changed_only",
  "unassignable_only",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

const ADMIN_CASES_ROUTE_SEARCH_KEYS = [
  ...ADMIN_CASES_SURFACE_SEARCH_KEYS,
  ...ADMIN_CASES_PLANNER_SEARCH_KEYS,
  ...ADMIN_CASES_FOCUS_SEARCH_KEYS,
  ...ADMIN_CASES_EXPLORER_SEARCH_KEYS,
  ...ADMIN_CASES_TASK_WORKSPACE_SEARCH_KEYS,
  "sort_key",
  "sort_direction",
] satisfies ReadonlyArray<keyof AdminCasesSearch>;

function hasNormalizedSearchKey(
  search: Record<string, unknown>,
  keys: ReadonlyArray<keyof AdminCasesSearch>,
) {
  return keys.some((key) => Object.prototype.hasOwnProperty.call(search, key));
}

function hasRawRouteKey(search: Record<string, unknown>, key: string) {
  return Object.prototype.hasOwnProperty.call(search, key) && search[key] !== undefined;
}

function hasRoutePresenceValue(search: Record<string, unknown>, key: string) {
  return hasRawRouteKey(search, key) && search[key] !== false && search[key] !== "false";
}

function hasExplicitAdminCasesRouteKey(
  search: Record<string, unknown>,
  key: keyof AdminCasesSearch,
  includeRoutePresence: boolean,
) {
  if (!includeRoutePresence) {
    return false;
  }
  if (key === "block_scope") {
    return (
      hasRawRouteKey(search, "block_scope") ||
      hasRawRouteKey(search, "block_id") ||
      hasRawRouteKey(search, "block_phase")
    );
  }
  if (key === "plan_selection") {
    return (
      hasRawRouteKey(search, "plan_selection") ||
      hasRawRouteKey(search, "accepted_version_id")
    );
  }
  return hasRawRouteKey(search, key);
}

function hasExplicitAdminCasesRouteKeys(
  search: Record<string, unknown>,
  keys: ReadonlyArray<keyof AdminCasesSearch>,
  includeRoutePresence: boolean,
) {
  return keys.some((key) =>
    hasExplicitAdminCasesRouteKey(search, key, includeRoutePresence),
  );
}

function hasAdminCasesRoutePresenceKey(
  search: Record<string, unknown>,
  key: keyof AdminCasesSearch,
  includeRoutePresence: boolean,
) {
  if (!includeRoutePresence) {
    return false;
  }
  if (key === "block_scope") {
    return (
      hasRoutePresenceValue(search, "block_scope") ||
      hasRoutePresenceValue(search, "block_id") ||
      hasRoutePresenceValue(search, "block_phase")
    );
  }
  if (key === "plan_selection") {
    return (
      hasRoutePresenceValue(search, "plan_selection") ||
      hasRoutePresenceValue(search, "accepted_version_id")
    );
  }
  return hasRoutePresenceValue(search, key);
}

function hasAdminCasesRoutePresenceKeys(
  search: Record<string, unknown>,
  keys: ReadonlyArray<keyof AdminCasesSearch>,
  includeRoutePresence: boolean,
) {
  return keys.some((key) =>
    hasAdminCasesRoutePresenceKey(search, key, includeRoutePresence),
  );
}

export function classifyAdminCasesRouteSearch(
  search: Record<string, unknown>,
  options: { includeRoutePresence?: boolean } = {},
): AdminCasesRouteSliceClassification {
  const includeRoutePresence = options.includeRoutePresence ?? true;
  const sanitized = sanitizeAdminCasesSearch(search);
  const normalized = normalizeAdminCasesSearchState(sanitized);
  const caseSortKey = ADMIN_CASE_SORT_KEYS.includes(sanitized.sort_key as AdminCaseSortKey);
  const taskSortKey =
    ADMIN_TASK_WORKSPACE_SORT_KEYS.includes(sanitized.sort_key as AdminTaskWorkspaceSortKey) &&
    !caseSortKey;
  return {
    hasAny:
      Object.keys(normalized).length > 0 ||
      hasExplicitAdminCasesRouteKeys(
        search,
        ADMIN_CASES_ROUTE_SEARCH_KEYS,
        includeRoutePresence,
      ),
    hasCasesExplorer:
      hasNormalizedSearchKey(normalized, ADMIN_CASES_EXPLORER_SEARCH_KEYS) ||
      hasAdminCasesRoutePresenceKeys(search, ADMIN_CASES_EXPLORER_SEARCH_KEYS, includeRoutePresence) ||
      caseSortKey,
    hasFocus:
      hasNormalizedSearchKey(normalized, ADMIN_CASES_FOCUS_SEARCH_KEYS) ||
      hasAdminCasesRoutePresenceKeys(search, ADMIN_CASES_FOCUS_SEARCH_KEYS, includeRoutePresence),
    hasPlanner:
      hasNormalizedSearchKey(normalized, ADMIN_CASES_PLANNER_SEARCH_KEYS) ||
      hasAdminCasesRoutePresenceKeys(search, ADMIN_CASES_PLANNER_SEARCH_KEYS, includeRoutePresence),
    hasSort:
      Boolean(sanitized.sort_key || sanitized.sort_direction) ||
      (includeRoutePresence &&
        (hasRawRouteKey(search, "sort_key") || hasRawRouteKey(search, "sort_direction"))),
    hasSurface:
      hasNormalizedSearchKey(normalized, ADMIN_CASES_SURFACE_SEARCH_KEYS) ||
      hasAdminCasesRoutePresenceKeys(search, ADMIN_CASES_SURFACE_SEARCH_KEYS, includeRoutePresence),
    hasTaskWorkspace:
      hasNormalizedSearchKey(normalized, ADMIN_CASES_TASK_WORKSPACE_SEARCH_KEYS) ||
      hasAdminCasesRoutePresenceKeys(
        search,
        ADMIN_CASES_TASK_WORKSPACE_SEARCH_KEYS,
        includeRoutePresence,
      ) ||
      taskSortKey,
  };
}

function inferAdminCasesRouteIntent(
  search: Partial<AdminCasesSearch> | Record<string, unknown>,
  options: { includeRoutePresence?: boolean } = {},
): AdminCasesRouteIntent {
  const sanitized = sanitizeAdminCasesSearch(search);
  const routeSlices = classifyAdminCasesRouteSearch(search as Record<string, unknown>, options);
  if (sanitized.workspace === "planner" || sanitized.mode === "preview") {
    return "planner";
  }
  if (sanitized.workspace !== "browse" && sanitized.mode !== "live" && routeSlices.hasPlanner) {
    return "planner";
  }
  if (sanitized.view === "cases") {
    return "browseCases";
  }
  if (
    sanitized.view === "task" ||
    sanitized.view === "matrix" ||
    sanitized.view === "rater" ||
    routeSlices.hasTaskWorkspace
  ) {
    return "browseLiveTasks";
  }
  return "browseCases";
}

function rawAssignmentPlanSelectionValue(
  search: Pick<AdminCasesSearch, "plan_selection"> | Record<string, unknown>,
) {
  return asString("plan_selection" in search ? search.plan_selection : undefined);
}

export function readRawAdminAssignmentPlanSelection(
  search: Pick<AdminCasesSearch, "plan_selection"> | Record<string, unknown>,
): AdminAssignmentPlanSelectionMode | string | undefined {
  return rawAssignmentPlanSelectionValue(search);
}

function resolveAssignmentPlanSelectionValue(
  search: Pick<AdminCasesSearch, "plan_selection"> | Record<string, unknown>,
) {
  return asOneOf(ADMIN_ASSIGNMENT_PLAN_SELECTION_VALUES, rawAssignmentPlanSelectionValue(search));
}

export function sanitizeAdminCasesSearch(
  search: Record<string, unknown>,
): AdminCasesSearch {
  const adminQueueFilterTruthy =
    search.admin_queue === true ||
    search.admin_queue === "true" ||
    search.admin_queue === 1 ||
    search.admin_queue === "1";
  const adminQueueFilter =
    asOneOf(["yes", "no"], search.admin_queue) ?? (adminQueueFilterTruthy ? "yes" : undefined);
  const legacyMode = asOneOf(["live", "preview"], search.mode);
  const explicitWorkspace = asOneOf(["browse", "planner"], search.workspace);
  const requestedBlockScope = asOneOf(["all", "block", "phase"], search.block_scope);
  const rawBlockPhase = asOneOf(
    ["phase_1_active", "phase_2_queue", "phase_2_active", "complete"],
    search.block_phase,
  );
  const normalizedWorkspace =
    explicitWorkspace ??
    (legacyMode === "preview"
      ? "planner"
      : legacyMode === "live" || requestedBlockScope === "phase" || rawBlockPhase
        ? "browse"
        : undefined);
  const normalizedMode =
    normalizedWorkspace === "planner"
      ? "preview"
      : normalizedWorkspace === "browse"
        ? "live"
        : adminQueueFilter === "yes"
          ? legacyMode ?? "live"
          : legacyMode;
  const normalizedView = asOneOf(["cases", "matrix", "rater", "task"], search.view);
  const canonicalView =
    normalizedWorkspace === "planner"
      ? normalizedView === "cases"
        ? "task"
        : normalizedView ?? "task"
      : adminQueueFilter === "yes"
        ? normalizedView ?? "task"
        : normalizedView ?? (requestedBlockScope === "phase" || rawBlockPhase ? "cases" : undefined);
  const acceptedVersionId = asString(search.accepted_version_id);
  const rawPlanSelection = rawAssignmentPlanSelectionValue(search);
  const explicitPlanSelection = resolveAssignmentPlanSelectionValue(search);
  const normalizedPlanSelection =
    normalizedMode === "live"
      ? undefined
      : (() => {
          if (explicitPlanSelection && explicitPlanSelection !== "accepted_version") {
            return explicitPlanSelection;
          }
          if (explicitPlanSelection === "accepted_version") {
            return normalizedMode === "preview" ? "accepted_version" : undefined;
          }
          if (rawPlanSelection) {
            return rawPlanSelection;
          }
          return normalizedMode === "preview" ? "working_draft" : undefined;
        })();
  const isLiveTaskSearch =
    normalizedMode === "live" ||
    (normalizedMode !== "preview" &&
      normalizedWorkspace !== "planner" &&
      (canonicalView === "task" ||
        canonicalView === "matrix" ||
        canonicalView === "rater" ||
        search.live_task_status !== undefined));
  const liveTaskStatus =
    isLiveTaskSearch
      ? asOneOf(ADMIN_LIVE_TASK_STATUS_VALUES, search.live_task_status)
      : undefined;
  const status = isLiveTaskSearch
    ? undefined
    : asOneOf(ADMIN_ASSIGNMENT_STATUS_VALUES, search.status);
  const blockScope = normalizeAdminCasesBlockScope({
    block_scope: requestedBlockScope,
    block_id: asString(search.block_id),
    block_phase: rawBlockPhase,
    view: canonicalView,
    workspace: normalizedWorkspace,
  });
  return {
    workspace: normalizedWorkspace,
    view: canonicalView,
    mode: normalizedMode,
    block_scope: blockScope.block_scope,
    admin_queue: adminQueueFilter,
    plan_selection: normalizedPlanSelection as AdminAssignmentPlanSelectionMode | undefined,
    search: asString(search.search),
    block_id: blockScope.block_id,
    accepted_version_id:
      normalizedMode === "live" ||
      (normalizedPlanSelection !== "accepted_version" && !acceptedVersionId)
        ? undefined
        : acceptedVersionId,
    block_phase: blockScope.block_phase,
    admin_action: asOneOf(ADMIN_CASE_ACTION_FILTER_VALUES, search.admin_action),
    subset_state: asOneOf(["all", "pending", "yes", "no"], search.subset_state),
    case_status: asOneOf(ADMIN_CASE_STATUS_VALUES, search.case_status),
    specialty: asString(search.specialty),
    a_status: asOneOf(ADMIN_ASSIGNMENT_STATUS_VALUES, search.a_status),
    b_status: asOneOf(ADMIN_ASSIGNMENT_STATUS_VALUES, search.b_status),
    c_status: asOneOf(ADMIN_ASSIGNMENT_STATUS_VALUES, search.c_status),
    d_status: asOneOf(ADMIN_ASSIGNMENT_STATUS_VALUES, search.d_status),
    a_assignee: asString(search.a_assignee),
    b_assignee: asString(search.b_assignee),
    c_assignee: asString(search.c_assignee),
    d_assignee: asString(search.d_assignee),
    role: asOneOf(["A", "B", "C", "D"], search.role),
    case_id: asString(search.case_id),
    rater_user_id: asString(search.rater_user_id),
    current_rater_user_id: asString(search.current_rater_user_id),
    status,
    live_task_status: liveTaskStatus,
    completion_state: asOneOf(ADMIN_TASK_COMPLETION_STATE_VALUES, search.completion_state),
    assignment_attention_state: asOneOf(
      ADMIN_ASSIGNMENT_ATTENTION_STATE_VALUES,
      search.assignment_attention_state,
    ),
    procedure_query: asString(search.procedure_query),
    procedure_date: asString(search.procedure_date),
    candidate_count: asString(search.candidate_count),
    change: asOneOf(ADMIN_ASSIGNMENT_CHANGE_VALUES, search.change),
    task_stage: asOneOf(ADMIN_TASK_STAGE_VALUES, asString(search.task_stage)),
    due_state: asOneOf(ADMIN_ASSIGNMENT_DUE_STATE_VALUES, search.due_state),
    submitted_state: asOneOf(
      ADMIN_ASSIGNMENT_SUBMITTED_STATE_VALUES,
      search.submitted_state,
    ),
    changed_only: search.changed_only === true || search.changed_only === "true",
    unassignable_only:
      search.unassignable_only === true || search.unassignable_only === "true",
    sort_key: asOneOf(
      [...ADMIN_CASE_SORT_KEYS, ...ADMIN_TASK_WORKSPACE_SORT_KEYS] as const,
      asString(search.sort_key),
    ),
    sort_direction: asOneOf(["asc", "desc"], search.sort_direction),
    workflow_role: asOneOf(["A", "B", "C", "D"], search.workflow_role),
    workflow_progress: asOneOf(["assigned", "completed"], search.workflow_progress),
    page: asPage(search.page),
    focus_case_id: asString(search.focus_case_id),
    focus_role: asOneOf(["A", "B", "C", "D"], search.focus_role),
    focus_task_id: asString(search.focus_task_id),
    focus_rater_user_id: asString(search.focus_rater_user_id),
  };
}

export function resolveAdminAssignmentPlanSelection(
  search: Pick<
    AdminCasesSearch,
    "accepted_version_id" | "mode" | "plan_selection"
  >,
): AdminAssignmentPlanSelectionMode | undefined {
  if (search.mode === "live") {
    return undefined;
  }
  const explicitSelection = resolveAssignmentPlanSelectionValue(search);
  if (explicitSelection) {
    return explicitSelection;
  }
  if (rawAssignmentPlanSelectionValue(search)) {
    return undefined;
  }
  if (search.mode === "preview") {
    return "working_draft";
  }
  return undefined;
}

export function sharedAdminWorkspaceSearch(
  search: AdminCasesSearch,
): AdminWorkspaceSharedSearch {
  return normalizeAdminCasesSearchState(
    sanitizeAdminCasesSearch({
      view: search.view,
      workspace: search.workspace,
      mode: search.mode,
      block_scope: search.block_scope,
      block_id: search.block_id,
      block_phase: search.block_phase,
      accepted_version_id: search.accepted_version_id,
      case_id: search.case_id,
      page: search.page,
      focus_case_id: search.focus_case_id,
      focus_role: search.focus_role,
      focus_task_id: search.focus_task_id,
      focus_rater_user_id: search.focus_rater_user_id,
    }),
  ) as AdminWorkspaceSharedSearch;
}

export function adminCasesExplorerSearch(
  search: AdminCasesSearch,
): AdminCasesExplorerSearch {
  const liveMode = search.mode === "live";
  return normalizeAdminCasesSearchState(
    sanitizeAdminCasesSearch({
      search: search.search,
      block_phase: search.block_phase,
      admin_action: search.admin_action,
      subset_state: search.subset_state,
      case_status: search.case_status,
      specialty: search.specialty,
      a_status: search.a_status,
      b_status: liveMode && search.b_status === "not_applicable" ? undefined : search.b_status,
      c_status: liveMode && search.c_status === "not_applicable" ? undefined : search.c_status,
      d_status: liveMode && search.d_status === "not_applicable" ? undefined : search.d_status,
      a_assignee: search.a_assignee,
      b_assignee: search.b_assignee,
      c_assignee: search.c_assignee,
      d_assignee: search.d_assignee,
      workflow_role: search.workflow_role,
      workflow_progress: search.workflow_progress,
      sort_key: ADMIN_CASE_SORT_KEYS.includes(search.sort_key as AdminCaseSortKey)
        ? (search.sort_key as AdminCaseSortKey)
        : undefined,
    }),
  ) as AdminCasesExplorerSearch;
}

export function adminTaskWorkspaceModeSearch(
  search: AdminCasesSearch,
): AdminTaskWorkspaceModeSearch {
  const sanitized = sanitizeAdminCasesSearch({
    mode: search.mode,
    view: search.view,
    workspace: search.workspace,
    role: search.role,
    rater_user_id: search.rater_user_id,
    current_rater_user_id: search.current_rater_user_id,
    admin_queue: search.admin_queue,
    status: search.status,
    live_task_status: search.live_task_status,
    completion_state: search.completion_state,
    assignment_attention_state: search.assignment_attention_state,
    procedure_query: search.procedure_query,
    procedure_date: search.procedure_date,
    candidate_count: search.candidate_count,
    change: search.change,
    task_stage: search.task_stage,
    due_state: search.due_state,
    submitted_state: search.submitted_state,
    specialty: search.specialty,
    subset_state: search.subset_state,
    changed_only: search.changed_only,
    unassignable_only: search.unassignable_only,
    sort_key: ADMIN_TASK_WORKSPACE_SORT_KEYS.includes(
      search.sort_key as AdminTaskWorkspaceSortKey,
    )
      ? (search.sort_key as AdminTaskWorkspaceSortKey)
      : undefined,
    sort_direction: search.sort_direction,
  });
  return normalizeAdminCasesSearchState(
    {
      role: sanitized.role,
      rater_user_id: sanitized.rater_user_id,
      current_rater_user_id: sanitized.current_rater_user_id,
      admin_queue: sanitized.admin_queue,
      status: sanitized.status,
      live_task_status: sanitized.live_task_status,
      completion_state: sanitized.completion_state,
      assignment_attention_state: sanitized.assignment_attention_state,
      procedure_query: sanitized.procedure_query,
      procedure_date: sanitized.procedure_date,
      candidate_count: sanitized.candidate_count,
      change: sanitized.change,
      task_stage: sanitized.task_stage,
      due_state: sanitized.due_state,
      submitted_state: sanitized.submitted_state,
      specialty: sanitized.specialty,
      subset_state: sanitized.subset_state,
      changed_only: sanitized.changed_only,
      unassignable_only: sanitized.unassignable_only,
      sort_key: sanitized.sort_key,
      sort_direction: sanitized.sort_direction,
    },
  ) as AdminTaskWorkspaceModeSearch;
}

export function adminTaskWorkspaceSharedSearch(
  search: AdminCasesSearch,
): AdminTaskWorkspaceSharedSearch {
  return normalizeAdminCasesSearchState(
    sanitizeAdminCasesSearch({
      role: search.role,
      rater_user_id: search.rater_user_id,
      admin_queue: search.admin_queue,
      sort_direction: search.sort_direction,
      sort_key: ADMIN_TASK_WORKSPACE_SORT_KEYS.includes(
        search.sort_key as AdminTaskWorkspaceSortKey,
      )
        ? (search.sort_key as AdminTaskWorkspaceSortKey)
        : undefined,
    }),
  ) as AdminTaskWorkspaceSharedSearch;
}

export function adminTaskWorkspaceLiveSearch(
  search: AdminCasesSearch,
): AdminTaskWorkspaceLiveSearch {
  const sanitized = sanitizeAdminCasesSearch({
    ...adminTaskWorkspaceSharedSearch(search),
    mode: "live",
    view: "task",
    admin_queue: search.admin_queue,
    admin_action: search.admin_action,
    block_id: search.block_id,
    case_id: search.case_id,
    completion_state: search.completion_state,
    live_task_status: search.live_task_status,
    due_state: search.due_state,
    assignment_attention_state: search.assignment_attention_state,
    page: search.page,
    subset_state: search.subset_state,
    submitted_state: search.submitted_state,
    task_stage: search.task_stage,
  });
  return normalizeAdminCasesSearchState(
    {
      ...sanitized,
      role: sanitized.role === "A" ? undefined : sanitized.role,
      mode: undefined,
      view: undefined,
      workspace: undefined,
    },
  ) as AdminTaskWorkspaceLiveSearch;
}

export function adminTaskWorkspacePreviewSearch(
  search: AdminCasesSearch,
): AdminTaskWorkspacePreviewSearch {
  const sanitized = sanitizeAdminCasesSearch({
    ...adminTaskWorkspaceSharedSearch(search),
    mode: "preview",
    view: "task",
    candidate_count: search.candidate_count,
    change: search.change,
    changed_only: search.changed_only,
    current_rater_user_id: search.current_rater_user_id,
    procedure_date: search.procedure_date,
    procedure_query: search.procedure_query,
    specialty: search.specialty,
    status: search.status,
    subset_state: search.subset_state,
    unassignable_only: search.unassignable_only,
  });
  return normalizeAdminCasesSearchState(
    {
      ...sanitized,
      mode: undefined,
      view: undefined,
      workspace: undefined,
    },
  ) as AdminTaskWorkspacePreviewSearch;
}

export function mergeAdminWorkspaceSearchSlices(args: {
  shared?: Partial<AdminWorkspaceSharedSearch>;
  casesExplorer?: Partial<AdminCasesExplorerSearch>;
  taskWorkspace?: Partial<AdminTaskWorkspaceModeSearch>;
}): AdminCasesSearch {
  return sanitizeAdminCasesSearch({
    ...normalizeAdminCasesSearchState(args.shared ?? {}),
    ...normalizeAdminCasesSearchState(args.casesExplorer ?? {}),
    ...normalizeAdminCasesSearchState(args.taskWorkspace ?? {}),
  });
}

export function persistedAdminCasesSearch(search: AdminCasesSearch): AdminCasesSearch {
  return mergeAdminWorkspaceSearchSlices({
    shared: sharedAdminWorkspaceSearch({
      ...search,
      accepted_version_id: undefined,
      plan_selection: undefined,
      focus_case_id: undefined,
      focus_role: undefined,
      focus_task_id: undefined,
      focus_rater_user_id: undefined,
    }),
    casesExplorer: adminCasesExplorerSearch(search),
    taskWorkspace: adminTaskWorkspaceModeSearch(search),
  });
}

function dropPlannerOnlySearch(search: AdminCasesSearch): AdminCasesSearch {
  return {
    ...search,
    accepted_version_id: undefined,
    plan_selection: undefined,
    current_rater_user_id: undefined,
    procedure_query: undefined,
    procedure_date: undefined,
    candidate_count: undefined,
    change: undefined,
    changed_only: undefined,
    unassignable_only: undefined,
  };
}

function dropLiveOnlySearch(search: AdminCasesSearch): AdminCasesSearch {
  return {
    ...search,
    admin_queue: undefined,
    admin_action: undefined,
    due_state: undefined,
    assignment_attention_state: undefined,
    live_task_status: undefined,
    submitted_state: undefined,
    task_stage: undefined,
  };
}

function browseCaseSearch(search: Partial<AdminCasesSearch>): AdminCasesSearch {
  return sanitizeAdminCasesSearch({
    ...adminCasesExplorerSearch(sanitizeAdminCasesSearch({ ...search, mode: "live" })),
    block_id: search.block_id,
    block_phase: search.block_phase,
    block_scope: search.block_scope,
    focus_case_id: search.focus_case_id,
    focus_role: search.focus_role,
    focus_task_id: search.focus_task_id,
    focus_rater_user_id: search.focus_rater_user_id,
    mode: "live",
    page: search.page,
    sort_direction: search.sort_direction,
    view: "cases",
    workspace: "browse",
  });
}

function browseLiveTaskSearch(search: Partial<AdminCasesSearch>): AdminCasesSearch {
  return sanitizeAdminCasesSearch({
    ...adminTaskWorkspaceLiveSearch(sanitizeAdminCasesSearch(search)),
    block_id: search.block_id,
    block_phase: search.block_phase,
    block_scope: search.block_scope,
    case_id: search.case_id,
    focus_case_id: search.focus_case_id,
    focus_role: search.focus_role,
    focus_task_id: search.focus_task_id,
    focus_rater_user_id: search.focus_rater_user_id,
    mode: "live",
    page: search.page,
    view: search.view === "matrix" || search.view === "rater" ? search.view : "task",
    workspace: "browse",
  });
}

function plannerTaskSearch(search: Partial<AdminCasesSearch>): AdminCasesSearch {
  return sanitizeAdminCasesSearch({
    ...adminTaskWorkspacePreviewSearch(sanitizeAdminCasesSearch(search)),
    accepted_version_id: search.accepted_version_id,
    block_id: search.block_id,
    block_scope: search.block_scope,
    focus_case_id: search.focus_case_id,
    focus_role: search.focus_role,
    focus_task_id: search.focus_task_id,
    focus_rater_user_id: search.focus_rater_user_id,
    mode: "preview",
    page: search.page,
    plan_selection: search.plan_selection,
    view: search.view === "matrix" || search.view === "rater" ? search.view : "task",
    workspace: "planner",
  });
}

type AdminCasesRouteBuilderArgs = Partial<AdminCasesSearch> & {
  blockId?: string;
  blockScope?: AdminCasesBlockScope;
};

export function buildAdminCasesSearchForRouteIntent(
  intent: AdminCasesRouteIntent,
  args: AdminCasesRouteBuilderArgs = {},
): AdminCasesSearch {
  const plannerBlockId =
    args.blockId ??
    (args.blockScope?.kind === "block" ? args.blockScope.blockId : undefined) ??
    args.block_id;
  const blockScope =
    intent === "planner"
      ? plannerBlockId
        ? ({ kind: "block", blockId: plannerBlockId } as const)
        : ({ kind: "all" } as const)
      : args.blockScope;
  const routeSurface = routeSurfaceForIntent(intent, args, blockScope);
  const searchWithRouteSurface = {
    ...args,
    ...routeSurface,
  };
  if (intent === "planner") {
    return normalizeAdminCasesSearchState(
      plannerTaskSearch(dropLiveOnlySearch(searchWithRouteSurface)),
    ) as AdminCasesSearch;
  }
  const browseSearch = dropPlannerOnlySearch(searchWithRouteSurface);
  return normalizeAdminCasesSearchState(
    intent === "browseCases" ? browseCaseSearch(browseSearch) : browseLiveTaskSearch(browseSearch),
  ) as AdminCasesSearch;
}

export function buildAdminCasesBrowseSearch(
  args: Partial<AdminCasesSearch> & { blockScope?: AdminCasesBlockScope } = {},
): AdminCasesSearch {
  const intent =
    args.view === "cases"
      ? "browseCases"
      : args.view
        ? "browseLiveTasks"
        : inferAdminCasesRouteIntent(args, { includeRoutePresence: false });
  return buildAdminCasesSearchForRouteIntent(intent, args);
}

export function buildAdminCasesPlannerSearch(
  args: Partial<AdminCasesSearch> & { blockId?: string; blockScope?: AdminCasesBlockScope } = {},
): AdminCasesSearch {
  return buildAdminCasesSearchForRouteIntent("planner", args);
}

export function buildAdminCasesLiveTaskSearch(
  args: Partial<AdminCasesSearch> & { blockScope?: AdminCasesBlockScope } = {},
): AdminCasesSearch {
  return buildAdminCasesBrowseSearch({
    ...args,
    view: "task",
    blockScope:
      args.blockScope?.kind === "phase"
        ? { kind: "all" }
        : args.blockScope ?? adminCasesBlockScopeFromSearch(args as AdminCasesSearch),
  });
}

export function buildAdminCasesTaskDetailSearch(
  args: Partial<AdminCasesSearch> & {
    blockId?: string;
    caseId?: string;
    taskId?: string;
    role?: AdminCasesSearch["role"];
    mode?: AdminCasesWorkspaceMode;
  } = {},
): AdminCasesSearch {
  const mode = args.mode ?? (args.workspace === "planner" ? "preview" : "live");
  const detailSearch = {
    ...args,
    block_id: args.blockId ?? args.block_id,
    focus_case_id: args.caseId ?? args.focus_case_id ?? args.case_id,
    focus_task_id: args.taskId ?? args.focus_task_id,
    focus_role: args.role ?? args.focus_role,
    role: args.role,
    case_id: undefined,
    view: "task" as const,
    page: args.page ?? 1,
  };
  return mode === "preview"
    ? buildAdminCasesPlannerSearch(detailSearch)
    : buildAdminCasesLiveTaskSearch(detailSearch);
}

export function canonicalizeAdminCasesRouteSearch(
  search: Record<string, unknown>,
  options: { includeRoutePresence?: boolean } = {},
): AdminCasesSearch {
  const sanitized = sanitizeAdminCasesSearch(search);
  const intent = inferAdminCasesRouteIntent(search, options);
  const canonical = buildAdminCasesSearchForRouteIntent(intent, {
    ...sanitized,
    blockScope: adminCasesBlockScopeFromSearch(sanitized),
  });
  Object.entries(search).forEach(([key, value]) => {
    if (value === undefined) {
      (canonical as Record<string, unknown>)[key] = undefined;
    }
  });
  return canonical;
}

export function buildAdminCasesHref(search: AdminCasesSearch) {
  return buildAdminReturnHref(
    "/admin/cases",
    canonicalizeAdminCasesRouteSearch(search, { includeRoutePresence: false }),
  );
}

function plannerBlockSearchStateV7(
  selection: AdminPageSessionPlannerBlockStateV7 | null | undefined,
): Partial<AdminCasesSearch> {
  if (!selection) {
    return {};
  }
  const sanitized = sanitizeAdminCasesSearch({
    ...selection.previewTaskFilters,
    accepted_version_id:
      selection.planSelection === "accepted_version" ? selection.acceptedVersionId : undefined,
    mode: "preview",
    plan_selection: selection.planSelection,
    view: selection.view,
    workspace: "planner",
  });
  return Object.fromEntries(
    Object.entries(sanitized).filter(
      ([, value]) =>
        value !== undefined &&
        value !== null &&
        value !== "" &&
        value !== false &&
        !(typeof value === "number" && !Number.isFinite(value)),
    ),
  ) as Partial<AdminCasesSearch>;
}

function sanitizePlannerBlockSessionStateV7(
  search: AdminCasesSearch,
): AdminPageSessionPlannerBlockStateV7 | null {
  const selection = resolveAdminAssignmentPlanSelection({
    accepted_version_id: search.accepted_version_id,
    mode: "preview",
    plan_selection: search.plan_selection,
  });
  if (!selection) {
    return null;
  }
  return {
    acceptedVersionId: selection === "accepted_version" ? search.accepted_version_id : undefined,
    planSelection: selection,
    previewTaskFilters: adminTaskWorkspacePreviewSearch(search),
    view: search.view === "matrix" || search.view === "rater" ? search.view : "task",
  };
}

function searchFromV7Session(session: AdminPageSessionStateV7): AdminCasesSearch {
  const shellSearch = sanitizeAdminCasesSearch({
    workspace: session.shell.workspace,
    view: session.shell.view,
    mode: session.shell.workspace === "planner" ? "preview" : "live",
    ...blockScopeSearch(session.shell.blockScope),
  });
  if (session.shell.workspace === "planner") {
    const blockId =
      session.shell.blockScope.kind === "block"
        ? session.shell.blockScope.blockId
        : session.planner.selectedBlockId;
    return buildAdminCasesPlannerSearch({
      ...shellSearch,
      ...plannerBlockSearchStateV7(blockId ? session.planner.byBlock[blockId] : null),
      blockId,
    });
  }
  return buildAdminCasesBrowseSearch({
    ...shellSearch,
    ...(session.shell.view === "cases"
      ? session.browse.casesFilters
      : session.browse.liveTaskFilters),
    blockScope: session.shell.blockScope,
  });
}

function coerceSessionModelV7(parsed: unknown): AdminPageSessionStateV7 | null {
  if (!parsed || typeof parsed !== "object") {
    return null;
  }
  const version =
    typeof (parsed as { version?: unknown }).version === "number"
      ? (parsed as { version: number }).version
      : null;
  if (version !== ADMIN_PAGE_SESSION_VERSION) {
    return null;
  }
  const shellRaw =
    (parsed as { shell?: unknown }).shell && typeof (parsed as { shell?: unknown }).shell === "object"
      ? ((parsed as { shell: Record<string, unknown> }).shell)
      : {};
  const shellSearch = sanitizeAdminCasesSearch({
    workspace: asOneOf(["browse", "planner"], shellRaw.workspace) ?? "browse",
    view: asOneOf(["cases", "matrix", "rater", "task"], shellRaw.view) ?? "cases",
    ...(shellRaw.blockScope && typeof shellRaw.blockScope === "object"
      ? blockScopeSearch(
          (shellRaw.blockScope as { kind?: unknown }).kind === "block" &&
            typeof (shellRaw.blockScope as { blockId?: unknown }).blockId === "string"
            ? { kind: "block", blockId: String((shellRaw.blockScope as { blockId: string }).blockId) }
            : (shellRaw.blockScope as { kind?: unknown }).kind === "phase" &&
                asOneOf(
                  ["phase_1_active", "phase_2_queue", "phase_2_active", "complete"],
                  (shellRaw.blockScope as { phase?: unknown }).phase,
                )
              ? {
                  kind: "phase",
                  phase: asOneOf(
                    ["phase_1_active", "phase_2_queue", "phase_2_active", "complete"],
                    (shellRaw.blockScope as { phase?: unknown }).phase,
                  )!,
                }
              : { kind: "all" },
        )
      : {}),
  });
  const browseRaw =
    (parsed as { browse?: unknown }).browse && typeof (parsed as { browse?: unknown }).browse === "object"
      ? ((parsed as { browse: Record<string, unknown> }).browse)
      : {};
  const plannerRaw =
    (parsed as { planner?: unknown }).planner && typeof (parsed as { planner?: unknown }).planner === "object"
      ? ((parsed as { planner: Record<string, unknown> }).planner)
      : {};
  const plannerByBlock =
    plannerRaw.byBlock && typeof plannerRaw.byBlock === "object"
      ? Object.fromEntries(
          Object.entries(plannerRaw.byBlock as Record<string, unknown>).flatMap(([blockId, value]) => {
            if (!blockId || !value || typeof value !== "object") {
              return [];
            }
            const item = value as Record<string, unknown>;
            const planSelection = asOneOf(
              ADMIN_ASSIGNMENT_PLAN_SELECTION_VALUES,
              item.planSelection,
            );
            if (!planSelection) {
              return [];
            }
            const search = sanitizeAdminCasesSearch({
              ...(item.previewTaskFilters && typeof item.previewTaskFilters === "object"
                ? (item.previewTaskFilters as Record<string, unknown>)
                : {}),
              accepted_version_id: asString(item.acceptedVersionId),
              mode: "preview",
              plan_selection: planSelection,
              view: asOneOf(["task", "matrix", "rater"], item.view),
              workspace: "planner",
            });
            const sanitized = sanitizePlannerBlockSessionStateV7(search);
            return sanitized ? [[blockId, sanitized]] : [];
          }),
        )
      : {};
  return {
    browse: {
      casesFilters: adminCasesExplorerSearch(
        sanitizeAdminCasesSearch(
          browseRaw.casesFilters && typeof browseRaw.casesFilters === "object"
            ? { ...(browseRaw.casesFilters as Record<string, unknown>), mode: "live" }
            : { mode: "live" },
        ),
      ),
      liveTaskFilters: adminTaskWorkspaceLiveSearch(
        sanitizeAdminCasesSearch(
          browseRaw.liveTaskFilters && typeof browseRaw.liveTaskFilters === "object"
            ? (browseRaw.liveTaskFilters as Record<string, unknown>)
            : {},
        ),
      ),
    },
    planner: {
      byBlock: plannerByBlock,
      selectedBlockId: asString(plannerRaw.selectedBlockId),
    },
    shell: {
      blockScope: adminCasesBlockScopeFromSearch(shellSearch),
      view: shellSearch.view ?? "cases",
      workspace: shellSearch.workspace ?? "browse",
    },
    version: ADMIN_PAGE_SESSION_VERSION,
  };
}

function loadSessionModelV7(key: AdminPageSessionKey): AdminPageSessionStateV7 | null {
  return coerceSessionModelV7(sessionBrowserStorage.getJson<unknown>(storageKey(key)));
}

export function loadAdminPagePlannerBlockSearchState(
  key: AdminPageSessionKey,
  blockId: string | null | undefined,
): Partial<AdminCasesSearch> | null {
  if (!blockId) {
    return null;
  }
  const sessionState = loadSessionModelV7(key);
  if (!sessionState?.planner.byBlock) {
    return null;
  }
  const selection = sessionState.planner.byBlock[blockId];
  const plannerSearch = plannerBlockSearchStateV7(selection);
  return Object.keys(normalizeAdminCasesSearchState(plannerSearch)).length > 0
    ? plannerSearch
    : null;
}

export function clearAdminPagePlannerBlockAssignmentPlanSelection(
  key: AdminPageSessionKey,
  blockId: string | null | undefined,
) {
  if (!blockId) {
    return;
  }
  const sessionState = loadSessionModelV7(key);
  if (!sessionState?.planner.byBlock?.[blockId]) {
    return;
  }
  sessionBrowserStorage.setJson(storageKey(key), {
    ...sessionState,
    planner: {
      ...sessionState.planner,
      byBlock: {
        ...sessionState.planner.byBlock,
        [blockId]: {
          ...sessionState.planner.byBlock[blockId],
          acceptedVersionId: undefined,
          planSelection: "working_draft",
        },
      },
    },
  } satisfies AdminPageSessionStateV7);
}

export function loadAdminPageSessionState<TSearch extends Record<string, unknown>>(
  key: AdminPageSessionKey,
): TSearch | null {
  const sessionStateV7 = loadSessionModelV7(key);
  if (sessionStateV7) {
    const search = searchFromV7Session(sessionStateV7);
    if (Object.keys(normalizeAdminCasesSearchState(search)).length > 0) {
      return search as TSearch;
    }
  }
  return null;
}

function sessionStateFromSearch(
  search: AdminCasesSearch,
  existing: AdminPageSessionStateV7 | null,
): AdminPageSessionStateV7 {
  const sanitized = sanitizeAdminCasesSearch(search);
  const inferredWorkspace =
    sanitized.workspace ?? (sanitized.mode === "preview" ? "planner" : "browse");
  const canonical = inferredWorkspace === "planner"
    ? buildAdminCasesPlannerSearch(sanitized)
    : buildAdminCasesBrowseSearch({
        ...sanitized,
        view: sanitized.view ?? "cases",
        blockScope: adminCasesBlockScopeFromSearch(sanitized),
      });
  const workspace = canonical.workspace ?? "browse";
  const view = canonical.view ?? (workspace === "planner" ? "task" : "cases");
  const blockScope = adminCasesBlockScopeFromSearch(canonical);
  const browse = {
    casesFilters: existing?.browse.casesFilters ?? {},
    liveTaskFilters: existing?.browse.liveTaskFilters ?? {},
  };
  const planner = {
    byBlock: { ...(existing?.planner.byBlock ?? {}) },
    selectedBlockId: existing?.planner.selectedBlockId,
  };
  if (workspace === "browse") {
    if (view === "cases") {
      browse.casesFilters = adminCasesExplorerSearch(canonical);
    } else {
      browse.liveTaskFilters = adminTaskWorkspaceLiveSearch(canonical);
    }
  }
  if (workspace === "planner" && canonical.block_id) {
    const plannerState = sanitizePlannerBlockSessionStateV7(canonical);
    if (plannerState) {
      planner.byBlock[canonical.block_id] = plannerState;
    }
    planner.selectedBlockId = canonical.block_id;
  }
  return {
    browse,
    planner,
    shell: {
      blockScope,
      view,
      workspace,
    },
    version: ADMIN_PAGE_SESSION_VERSION,
  };
}

export function saveAdminPageSessionState(
  key: AdminPageSessionKey,
  search: AdminCasesSearch,
) {
  const existing = loadSessionModelV7(key);
  sessionBrowserStorage.setJson(
    storageKey(key),
    sessionStateFromSearch(search, existing),
  );
}

export function clearAdminPageSessionState() {
  for (const key of ["cases"] as const) {
    sessionBrowserStorage.remove(storageKey(key));
  }
}

export function buildAdminReturnHref(
  pathname: string,
  search: Record<string, unknown>,
): string {
  const params = new URLSearchParams();
  const normalizedSearch =
    pathname === "/admin/cases" &&
    (() => {
      const slices = classifyAdminCasesRouteSearch(search, { includeRoutePresence: false });
      return (
        slices.hasSurface ||
        slices.hasCasesExplorer ||
        slices.hasPlanner ||
        slices.hasTaskWorkspace
      );
    })()
      ? canonicalizeAdminCasesRouteSearch(search, { includeRoutePresence: false })
      : pathname === "/admin/cases"
        ? sanitizeAdminCasesSearch(search)
        : search;
  for (const [key, value] of Object.entries(normalizeAdminCasesSearchState(normalizedSearch))) {
    params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `${pathname}?${query}` : pathname;
}
