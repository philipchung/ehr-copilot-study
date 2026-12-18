export type * from "./types";
export {
  listOperationsFeed,
  queueOverdueScan,
  runExports,
  runPendingJobs,
  runPgDump,
  sendRaterStatusEmails,
} from "./operations";

import { ApiError, apiFetch } from "./client";
import type { paths } from "./types";
import {
  normalizeAdminAssignmentPlanQuerySelection,
  previewSourceQueryParams,
  type AdminAssignmentPlanQuerySelection,
  type AdminAssignmentPlanSelectionSource,
  type AdminPreviewSourceParams,
} from "./previewSource";
export type {
  AdminAssignmentPlanQuerySelection,
  AdminAssignmentPlanSelectionSource,
  AdminPreviewSource,
  AdminPreviewSourceParams,
} from "./previewSource";
import {
  AdminAssignmentPlan,
  AdminAssignmentPlanMutationResponse,
  AdminAssignmentPlanPublishMutationResponse,
  AdminDashboardAnalyticsResponse,
  AdminDashboardSummary,
  CompletedCasesByRaterReportResponse,
  AdminNotificationSummary,
  AdminWorkspaceCaseDetail as GeneratedAdminWorkspaceCaseDetail,
  AdminWorkspaceCaseListResponse,
  AdminWorkspaceTaskDetail,
  SecondaryWorkflowLifecyclePayload,
  AdminWorkspaceTaskListResponse,
  AdminTaskRestrictionListResponse,
  AdminTaskRestrictionMutationResponse,
  AdminTaskRestrictionSummary,
  AdminTaskScopedRestrictionCreateRequest,
  AnesAIntakeControlResponse,
  AnesAStepReopenMutationResponse,
  AnesAStepReopenPreviewRequest,
  AnesAStepReopenPreviewResponse,
  AnesAStepReopenRequest,
  BlockIntakeAuditHistoryResponse,
  BlockSummary,
  NotificationBulkActionResponse,
  PendingCasesByRaterReportResponse,
  StudyProgressOverviewResponse,
  RuntimeSettingsResponse,
  StudyClockResponse,
  AssignmentPreviewCandidateUser,
  TaskWorkspacePublishImpactRow,
  TaskWorkspacePublishPreview,
  TaskRestrictionReasonCode,
  TaskRestrictionConflictPreview,
  TaskRestrictionStatus,
  TaskTimerSnapshot,
  UserSummary,
  ReleaseCommandTarget,
  ReleasePreviewTarget,
  RaterCorrectionMutationResponse,
} from "./types";
import type {
  CreateCorrectionPayload,
  CreateUserPayload,
  RecomputeAdminAssignmentPlanPayload,
  ResetAdminAssignmentPlanPayload,
  ResetUserPasswordPayload,
  SaveBlockPayload,
  SaveAdminAssignmentPlanPayload,
  UpdateAnesAIntakeControlPayload,
  UpdateRuntimeSettingsPayload,
  UpdateUserPayload,
} from "./requestTypes";

type JsonResponse<T> = T extends { content: { "application/json": infer Body } } ? Body : never;
type JsonRequestBody<T> = T extends {
  requestBody: { content: { "application/json": infer Body } };
}
  ? Body
  : never;

type AdminWorkspaceCaseListResult = AdminWorkspaceCaseListResponse;
type GeneratedAdminWorkspaceLiveCaseListParams = NonNullable<
  paths["/api/admin/cases"]["get"]["parameters"]["query"]
>;
type GeneratedAdminWorkspacePreviewCaseListQuery = NonNullable<
  paths["/api/admin/task-workspace/preview/blocks/{block_id}/cases"]["get"]["parameters"]["query"]
>;
export type AdminWorkspaceLiveCaseListParams =
  GeneratedAdminWorkspaceLiveCaseListParams & { mode?: "live" };
export type AdminWorkspacePreviewCaseListParams =
  Omit<
    GeneratedAdminWorkspacePreviewCaseListQuery,
    "accepted_version_id" | "plan_selection"
  > & {
    block_id?: string;
    mode: "preview";
  } & AdminPreviewSourceParams;
export type AdminWorkspaceCaseListParams =
  | AdminWorkspaceLiveCaseListParams
  | AdminWorkspacePreviewCaseListParams;
export type AdminWorkspaceExposureActionAvailability = {
  available: boolean;
  disabled_reason?: string | null;
  reason?: string | null;
  role?: "B" | "C" | "D" | null;
  task_id?: string | null;
  task_key?: string | null;
  preserved_work_artifact_id?: string | null;
};

export type AdminWorkspaceExposureBlockedEvaluator = {
  evaluator_user_id?: string;
  evaluator_display_name?: string | null;
  evaluator_username?: string | null;
  reviewer_user_id?: string;
  reviewer_display_name?: string | null;
  reviewer_username?: string | null;
  roles?: Array<"A" | "B" | "C" | "D">;
  task_keys?: string[];
  sources?: unknown[];
  evidence?: unknown[];
  fresh_assignment_action?: AdminWorkspaceExposureActionAvailability | null;
  reinstate_prior_work_action?: AdminWorkspaceExposureActionAvailability | null;
  actions?: {
    fresh_assignment?: AdminWorkspaceExposureActionAvailability | null;
    reinstate_prior_work?: AdminWorkspaceExposureActionAvailability | null;
  } | null;
};

export type AdminWorkspaceCaseDetail = GeneratedAdminWorkspaceCaseDetail & {
  exposure_blocked_evaluators?: AdminWorkspaceExposureBlockedEvaluator[];
};

type AdminWorkspaceCaseDetailResult = AdminWorkspaceCaseDetail;
type AdminWorkspaceTaskListResult = AdminWorkspaceTaskListResponse;
export type AdminWorkspaceTaskListParams = NonNullable<
  paths["/api/admin/task-workspace/live/tasks"]["get"]["parameters"]["query"]
>;
type AdminWorkspaceTaskDetailResult = AdminWorkspaceTaskDetail;
type AdminAssignmentPlanResult = AdminAssignmentPlan;
type AdminAssignmentPlanMutationResult = AdminAssignmentPlanMutationResponse;
type AdminAssignmentPlanPublishMutationResult = AdminAssignmentPlanPublishMutationResponse;
type GeneratedAdminAssignmentPlanPublishPayload = JsonRequestBody<
  paths["/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish"]["post"]
>;
export type AdminAssignmentPlanPublishPayload = GeneratedAdminAssignmentPlanPublishPayload;
type AdminWorkspaceTaskMutationResult = JsonResponse<
  paths["/api/admin/task-workspace/live/tasks/{task_id}/release"]["post"]["responses"][200]
>;
type AdminWorkspaceTaskPreviewEnvelopeResult = JsonResponse<
  paths["/api/admin/task-workspace/live/tasks/{task_id}/release/preview"]["post"]["responses"][200]
>;
type AdminWorkspaceBulkReleasePreviewEnvelopeResult = JsonResponse<
  paths["/api/admin/task-workspace/live/tasks/release/preview"]["post"]["responses"][200]
>;
type AnesAStepReopenPreviewResult = AnesAStepReopenPreviewResponse;
type AnesAStepReopenMutationResult = AnesAStepReopenMutationResponse;
export type AdminWorkspaceCaseMutationResponse = Omit<
  JsonResponse<
    paths["/api/admin/task-workspace/cases/{case_id}/participants"]["post"]["responses"][200]
  >,
  "case_detail"
> & {
  case_detail: AdminWorkspaceCaseDetail;
};
type AdminWorkspaceCaseMutationResult = AdminWorkspaceCaseMutationResponse;
type CorrectionResult = JsonResponse<
  paths["/api/admin/cases/corrections/{task_id}"]["post"]["responses"][200]
>;

export type AdminTaskRestrictionConflictAction = NonNullable<
  AdminTaskScopedRestrictionCreateRequest["conflict_resolution"]
>;

export type AdminTaskRestrictionConflictChoice =
  | "block_only"
  | "release_and_block"
  | "cancel";

export type AdminTaskRestrictionConflictPreview = Omit<
  TaskRestrictionConflictPreview,
  "choices" | "release_target"
> & {
  choices: AdminTaskRestrictionConflictChoice[];
  release_target: ReleaseCommandTarget | null;
};

const DEFAULT_TASK_RESTRICTION_CONFLICT_CHOICES: AdminTaskRestrictionConflictChoice[] = [
  "block_only",
  "cancel",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function readRequiredString(
  source: Record<string, unknown>,
  key: string,
): string | null {
  const value = source[key];
  return typeof value === "string" ? value : null;
}

function readNullableString(source: Record<string, unknown>, key: string): string | null {
  const value = source[key];
  return typeof value === "string" ? value : null;
}

function isAdminTaskRestrictionConflictChoice(
  value: unknown,
): value is AdminTaskRestrictionConflictChoice {
  return value === "block_only" || value === "release_and_block" || value === "cancel";
}

function isAdminTaskRestrictionConflictAction(
  value: unknown,
): value is AdminTaskRestrictionConflictAction {
  return value === "block_only" || value === "release_and_block";
}

function normalizeReleaseCommandTarget(value: unknown): ReleaseCommandTarget | null {
  if (!isRecord(value)) {
    return null;
  }
  const role = value.role;
  const target = {
    assignee_user_id: readRequiredString(value, "assignee_user_id"),
    assignment_decision_id: readRequiredString(value, "assignment_decision_id"),
    authority_key: readRequiredString(value, "authority_key"),
    role,
    task_id: readRequiredString(value, "task_id"),
    task_uuid: readRequiredString(value, "task_uuid"),
    task_work_artifact_id: readRequiredString(value, "task_work_artifact_id"),
  };
  if (
    !target.assignee_user_id ||
    !target.assignment_decision_id ||
    !target.authority_key ||
    (target.role !== "B" && target.role !== "C" && target.role !== "D") ||
    !target.task_id ||
    !target.task_uuid ||
    !target.task_work_artifact_id
  ) {
    return null;
  }
  return target as ReleaseCommandTarget;
}

function normalizeTaskRestrictionConflictChoices(
  choices: unknown,
  releaseTarget: ReleaseCommandTarget | null,
): AdminTaskRestrictionConflictChoice[] {
  const rawChoices = Array.isArray(choices) ? choices : DEFAULT_TASK_RESTRICTION_CONFLICT_CHOICES;
  const normalizedChoices = rawChoices.reduce<AdminTaskRestrictionConflictChoice[]>(
    (result, choice) => {
      if (!isAdminTaskRestrictionConflictChoice(choice)) {
        return result;
      }
      if (choice === "release_and_block" && !releaseTarget) {
        return result;
      }
      if (!result.includes(choice)) {
        result.push(choice);
      }
      return result;
    },
    [],
  );
  return normalizedChoices.length
    ? normalizedChoices
    : DEFAULT_TASK_RESTRICTION_CONFLICT_CHOICES;
}

function normalizeTaskRestrictionConflictPreview(
  preview: unknown,
): AdminTaskRestrictionConflictPreview | null {
  if (!isRecord(preview)) {
    return null;
  }
  const caseUuid = readRequiredString(preview, "case_uuid");
  const caseId = readRequiredString(preview, "case_id");
  const taskKey = readRequiredString(preview, "task_key");
  const restrictedUserId = readRequiredString(preview, "restricted_user_id");
  const detail = readRequiredString(preview, "detail");
  if (!caseUuid || !caseId || !taskKey || !restrictedUserId || !detail) {
    return null;
  }
  const releaseTarget = normalizeReleaseCommandTarget(preview.release_target);
  return {
    case_uuid: caseUuid,
    case_id: caseId,
    task_key: taskKey,
    task_uuid: readNullableString(preview, "task_uuid"),
    task_id: readNullableString(preview, "task_id"),
    restricted_user_id: restrictedUserId,
    restricted_display_name: readNullableString(preview, "restricted_display_name"),
    current_assignee_user_id: readNullableString(preview, "current_assignee_user_id"),
    current_assignee_display_name: readNullableString(
      preview,
      "current_assignee_display_name",
    ),
    current_assignment_decision_id: readNullableString(
      preview,
      "current_assignment_decision_id",
    ),
    release_target: releaseTarget,
    detail,
    choices: normalizeTaskRestrictionConflictChoices(preview.choices, releaseTarget),
  };
}

export function adminTaskRestrictionConflictPreviewFromError(
  error: unknown,
): AdminTaskRestrictionConflictPreview | null {
  if (!(error instanceof ApiError) || error.status !== 409 || !error.body) {
    return null;
  }
  const body = error.body as { conflict_preview?: unknown };
  const preview = body.conflict_preview;
  if (!preview || typeof preview !== "object") {
    return null;
  }
  return normalizeTaskRestrictionConflictPreview(preview);
}

export type StudyProgressOverviewParams = {
  case_scope?: "all" | "selected";
  owner_user_ids?: string[];
};

export type AdminWorkspacePreviewContextParams = {
  mode: "preview";
  block_id: string;
  accepted_version_id?: string | null;
  plan_selection?: AdminAssignmentPlanSelectionSource | string | null;
  working_draft?: boolean;
  working_draft_id?: string | null;
  working_draft_token?: string | null;
};

export type AdminWorkspaceContextParams = {
  mode?: "live" | "preview";
  block_id?: string;
  accepted_version_id?: string | null;
  plan_selection?: AdminAssignmentPlanSelectionSource | string | null;
  working_draft?: boolean;
  working_draft_id?: string | null;
  working_draft_token?: string | null;
};

export type AdminWorkspacePreviewWorkingDraftContext =
  AdminWorkspacePreviewContextParams & {
    accepted_version_id?: never;
    block_id: string;
    mode: "preview";
    working_draft: true;
    working_draft_id: string;
    working_draft_token: string;
  };

export type AdminWorkspaceTaskDetailPreviewParams = AdminWorkspacePreviewContextParams & {
  case_id: string;
  task_key: string;
};

export type AdminWorkspaceTaskDetailParams = AdminWorkspaceContextParams & {
  case_id?: string | null;
  task_key?: string | null;
};

export type AdminTaskWorkspaceTaskDetail = {
  activeRestrictionCount: number;
  activeRestrictions: AdminTaskRestrictionSummary[];
  candidateCount: number;
  candidateUsers: AssignmentPreviewCandidateUser[];
  caseDisplayName: string;
  caseId: string;
  caseUuid: string;
  currentAssignmentDecisionId: string | null;
  currentAssigneeDisplayName: string | null;
  currentAssigneeUserId: string | null;
  currentWorkArtifactId: string | null;
  immutable?: boolean;
  label: string;
  lifecycle?: SecondaryWorkflowLifecyclePayload | null;
  liveLifecycle?: SecondaryWorkflowLifecyclePayload | null;
  plannedAssigneeDisplayName: string | null;
  plannedAssigneeUserId: string | null;
  procedureDate: string | null;
  procedureName: string | null;
  role: "A" | "B" | "C" | "D";
  source: "task_detail" | "preview_row" | "live_row" | "case_card";
  status: string | null;
  surgicalSpecialty: string | null;
  taskId: string | null;
  taskKey: string | null;
  taskUuid: string | null;
};

export type AdminTaskWorkspaceImpactRowPolicy =
  | "publish"
  | "queue"
  | "confirm_force_release"
  | "blocked"
  | "unchanged";

export type AdminTaskWorkspacePublishImpactPolicy = {
  isBlocking: boolean;
  isChanged: boolean;
  isQueued: boolean;
  label: string;
  policy: AdminTaskWorkspaceImpactRowPolicy;
  reason: string | null;
  requiresConfirmation: boolean;
};

export type AdminTaskWorkspacePublishGateStatus =
  | "ready"
  | "requires_confirmation"
  | "partially_publishable"
  | "blocked";

export type AdminTaskWorkspacePublishStatusTone = "ready" | "warning" | "blocked";

export type AdminTaskWorkspacePublishStatusClickTarget =
  | "draft_issues"
  | "planner_review"
  | null;

export type AdminTaskWorkspacePublishStatusViewModel = {
  clickTarget: AdminTaskWorkspacePublishStatusClickTarget;
  label: string;
  tone: AdminTaskWorkspacePublishStatusTone;
};

function explicitImpactPolicy(
  row: TaskWorkspacePublishImpactRow,
): AdminTaskWorkspaceImpactRowPolicy {
  const rawPolicy = row.apply_policy;
  if (!rawPolicy) {
    throw new Error("Publish impact row is missing apply_policy.");
  }
  if (rawPolicy === "unchanged") {
    return "unchanged";
  }
  if (rawPolicy === "blocked") {
    return "blocked";
  }
  if (rawPolicy === "queue") {
    return "queue";
  }
  if (rawPolicy === "publish_with_confirmation") {
    return "confirm_force_release";
  }
  if (rawPolicy === "publish") {
    return "publish";
  }
  throw new Error(`Unknown publish impact row apply_policy: ${rawPolicy}`);
}

export function resolveAdminTaskWorkspaceImpactRowPolicy(
  row: TaskWorkspacePublishImpactRow,
): AdminTaskWorkspacePublishImpactPolicy {
  const explicitPolicy = explicitImpactPolicy(row);
  const requiresConfirmation = row.requires_confirmation;
  const willPublish = row.will_publish;
  const willQueue = row.will_queue;
  const reasonCode = row.policy_reason_code;
  const reason =
    reasonCode === "started_work_confirmation_required"
      ? "Started work requires confirmation"
      : reasonCode === "blocked_by_restriction"
        ? "Blocked by active task restriction"
      : reasonCode === "blocked_by_reviewer_exposure"
        ? "Blocked by reviewer exposure"
        : reasonCode === "blocked_by_ineligible_reviewer"
          ? "Reviewer is no longer eligible"
          : reasonCode === "no_planned_assignee"
            ? "No planned evaluator; row stays queued"
            : reasonCode === "task_locked_or_submitted"
              ? "Completed or submitted task"
            : reasonCode === "planned_reassign"
              ? "Will reassign live task"
              : reasonCode === "planned_release"
                ? "Will release live task"
                : reasonCode === "planned_assignment"
                  ? "Will assign planned evaluator"
                  : reasonCode === "no_change"
                    ? "No live change"
                    : reasonCode;
  const policy = explicitPolicy;
  switch (policy) {
    case "blocked":
      return {
        isBlocking: true,
        isChanged: row.change_type !== "unchanged" || willPublish || willQueue,
        isQueued: willQueue,
        label: "Blocked",
        policy,
        reason,
        requiresConfirmation: false,
      };
    case "confirm_force_release":
      return {
        isBlocking: false,
        isChanged: row.change_type !== "unchanged" || willPublish,
        isQueued: false,
        label: "Requires confirmation",
        policy,
        reason,
        requiresConfirmation: true,
      };
    case "queue":
      return {
        isBlocking: false,
        isChanged: row.change_type !== "unchanged",
        isQueued: willQueue,
        label: "Stay queued",
        policy,
        reason,
        requiresConfirmation: false,
      };
    case "unchanged":
      return {
        isBlocking: false,
        isChanged: false,
        isQueued: willQueue,
        label: "No live change",
        policy,
        reason,
        requiresConfirmation: false,
      };
    case "publish":
    default:
      return {
        isBlocking: false,
        isChanged: row.change_type !== "unchanged" || willPublish,
        isQueued: willQueue,
        label: "Apply live",
        policy: "publish",
        reason,
        requiresConfirmation: false,
      };
  }
}

export async function getAdminWorkspaceTaskDetail(
  taskId: string | null | undefined,
  context?: AdminWorkspaceTaskDetailParams,
) {
  if (context?.mode === "preview") {
    const previewContext = requirePreviewTaskDetailContext(context);
    return apiFetch<AdminWorkspaceTaskDetailResult>(
      `/api/admin/task-workspace/preview/blocks/${previewContext.block_id}/cases/${previewContext.case_id}/tasks/${previewContext.task_key}${buildQueryString(
        previewSourceQueryParams(previewContext),
      )}`,
    );
  }
  if (!taskId) {
    throw new Error("Task detail requires a task identifier in live mode.");
  }
  return apiFetch<AdminWorkspaceTaskDetail>(
    `/api/admin/task-workspace/live/tasks/${taskId}/detail`,
  );
}

export function summarizeAdminTaskWorkspacePublishPreview(
  publishPreview: TaskWorkspacePublishPreview | null | undefined,
) {
  const issues = publishPreview?.issues ?? [];

  return {
    blockedRowCount: publishPreview?.hard_blocked_count ?? 0,
    blockerCount: publishPreview?.blocker_count ?? 0,
    changedRowCount: publishPreview?.change_count ?? 0,
    confirmationRowCount: publishPreview?.confirmation_required_count ?? 0,
    gateStatus: publishPreview?.publish_gate_status ?? "ready",
    globalBlockerCount: publishPreview?.global_blocker_count ?? 0,
    globalBlockerCodes: publishPreview?.global_blocker_codes ?? [],
    hasGlobalBlockers: publishPreview?.has_global_blockers ?? false,
    issueCount: issues.length,
    publishableRowCount: publishPreview?.publishable_count ?? 0,
    queuedRowCount: publishPreview?.queued_without_confirmation_count ?? 0,
    warningCount: publishPreview?.warning_count ?? 0,
  };
}

export function resolveAdminTaskWorkspacePublishGate(
  publishPreview: TaskWorkspacePublishPreview | null | undefined,
): {
  blockerCount: number;
  status: AdminTaskWorkspacePublishGateStatus;
} {
  const summary = summarizeAdminTaskWorkspacePublishPreview(publishPreview);
  const blockerCount = Math.max(
    summary.blockerCount,
    summary.blockedRowCount + summary.globalBlockerCount,
  );
  return {
    blockerCount,
    status: publishPreview?.publish_gate_status ?? "ready",
  };
}

export function resolveAdminTaskWorkspacePublishStatusViewModel(
  publishPreview: TaskWorkspacePublishPreview | null | undefined,
): AdminTaskWorkspacePublishStatusViewModel {
  const summary = summarizeAdminTaskWorkspacePublishPreview(publishPreview);
  const gate = resolveAdminTaskWorkspacePublishGate(publishPreview);

  switch (gate.status) {
    case "blocked":
      return {
        clickTarget: summary.issueCount > 0 ? "draft_issues" : "planner_review",
        label: `Blocked (${gate.blockerCount})`,
        tone: "blocked",
      };
    case "requires_confirmation":
      return {
        clickTarget: "planner_review",
        label: `Confirm (${summary.confirmationRowCount})`,
        tone: "warning",
      };
    case "partially_publishable":
      return {
        clickTarget: "planner_review",
        label: `Partial (${summary.queuedRowCount})`,
        tone: "warning",
      };
    case "ready":
    default:
      if (summary.warningCount > 0) {
        return {
          clickTarget: summary.issueCount > 0 ? "draft_issues" : "planner_review",
          label: `Warnings (${summary.warningCount})`,
          tone: "warning",
        };
      }
      return {
        clickTarget: null,
        label: "Ready",
        tone: "ready",
      };
  }
}

function buildQueryString(params?: Record<string, unknown>) {
  const searchParams = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      searchParams.set(key, String(value));
    }
  });
  const query = searchParams.toString();
  return query ? `?${query}` : "";
}

function contextQuery(params?: AdminWorkspaceContextParams) {
  if (params?.mode === "preview") {
    requirePreviewBlockId(params, "Admin workspace context");
  }
  return buildQueryString({
    accepted_version_id: params?.accepted_version_id ?? undefined,
    block_id: params?.block_id,
    mode: params?.mode,
    working_draft: params?.working_draft,
    working_draft_id: params?.working_draft_id ?? undefined,
    working_draft_token: params?.working_draft_token ?? undefined,
  });
}

function requirePreviewBlockId(
  params: { block_id?: string | null },
  operation: string,
): string {
  if (!params.block_id) {
    throw new Error(`${operation} requires block_id in preview mode.`);
  }
  return params.block_id;
}

function requireAdminWorkspaceContext(
  context: AdminWorkspaceContextParams | undefined,
  operation: string,
): AdminWorkspaceContextParams {
  if (!context?.mode) {
    throw new Error(`${operation} requires workspace context.`);
  }
  if (context.mode === "preview") {
    requirePreviewBlockId(context, operation);
  }
  return context;
}

export function isAdminWorkspacePreviewWorkingDraftContext(
  context: AdminWorkspaceContextParams | undefined,
): context is AdminWorkspacePreviewWorkingDraftContext {
  return Boolean(
    context?.mode === "preview" &&
      context.block_id &&
      context.accepted_version_id == null &&
      context.working_draft === true &&
      context.working_draft_id &&
      context.working_draft_token,
  );
}

function requireAdminWorkspacePreviewWorkingDraftContext(
  context: AdminWorkspaceContextParams | undefined,
  operation: string,
): AdminWorkspacePreviewWorkingDraftContext {
  if (context?.mode !== "preview") {
    throw new Error(`${operation} requires actionable preview working-draft context.`);
  }
  const blockId = requirePreviewBlockId(context, operation);
  if (context.working_draft !== true) {
    throw new Error(`${operation} requires working_draft=true preview context.`);
  }
  if (context.accepted_version_id != null) {
    throw new Error(`${operation} requires working-draft context without accepted_version_id.`);
  }
  if (!context.working_draft_id) {
    throw new Error(`${operation} requires working_draft_id in preview working-draft context.`);
  }
  if (!context.working_draft_token) {
    throw new Error(`${operation} requires working_draft_token in preview working-draft context.`);
  }
  return {
    block_id: blockId,
    mode: "preview",
    working_draft: true,
    working_draft_id: context.working_draft_id,
    working_draft_token: context.working_draft_token,
  };
}

function requirePreviewTaskDetailContext(
  context: AdminWorkspaceTaskDetailParams | undefined,
): AdminWorkspaceTaskDetailPreviewParams {
  if (context?.mode !== "preview") {
    throw new Error("Task detail requires preview mode context.");
  }
  const blockId = requirePreviewBlockId(context, "Task detail");
  if (!context.case_id) {
    throw new Error("Task detail requires case_id in preview mode.");
  }
  if (!context.task_key) {
    throw new Error("Task detail requires task_key in preview mode.");
  }
  return {
    accepted_version_id: context.accepted_version_id,
    block_id: blockId,
    case_id: context.case_id,
    mode: "preview",
    plan_selection: context.plan_selection,
    task_key: context.task_key,
  };
}

export async function listUsers() {
  return apiFetch<UserSummary[]>("/api/admin/users");
}

export async function createUser(payload: CreateUserPayload) {
  return apiFetch<UserSummary>("/api/admin/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateUser(userId: string, payload: UpdateUserPayload) {
  return apiFetch<UserSummary>(`/api/admin/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function resetUserPassword(
  userId: string,
  payload: ResetUserPasswordPayload,
) {
  return apiFetch<void>(`/api/admin/users/${userId}/reset-password`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function triggerUserPasswordReset(userId: string) {
  return apiFetch<void>(`/api/admin/users/${userId}/trigger-password-reset`, {
    method: "POST",
  });
}

export async function listBlocks() {
  return apiFetch<BlockSummary[]>("/api/admin/blocks");
}

export async function saveBlock(payload: SaveBlockPayload) {
  return apiFetch<BlockSummary>("/api/admin/blocks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getBlockIntakeHistory(blockId: string) {
  return apiFetch<BlockIntakeAuditHistoryResponse>(
    `/api/admin/blocks/${blockId}/intake-history`,
  );
}

export async function listAdminWorkspaceCases(
  params?: AdminWorkspaceCaseListParams,
) {
  if (params?.mode === "preview") {
    const blockId = requirePreviewBlockId(params, "Case list");
    const {
      accepted_version_id,
      block_id,
      mode: _mode,
      plan_selection,
      ...previewParams
    } = params as AdminWorkspacePreviewCaseListParams;
    return apiFetch<AdminWorkspaceCaseListResult>(
      `/api/admin/task-workspace/preview/blocks/${blockId}/cases${buildQueryString(
        {
          ...previewParams,
          ...previewSourceQueryParams({ accepted_version_id, plan_selection }),
        },
      )}`,
    );
  }
  const { mode: _mode, ...liveParams } = params ?? {};
  return apiFetch<AdminWorkspaceCaseListResult>(
    `/api/admin/cases${buildQueryString(liveParams)}`,
  );
}

export async function getAdminWorkspaceCaseDetail(
  caseId: string,
  context?: AdminWorkspaceContextParams,
) {
  if (context?.mode === "preview") {
    const blockId = requirePreviewBlockId(context, "Case detail");
    return apiFetch<AdminWorkspaceCaseDetailResult>(
      `/api/admin/task-workspace/preview/blocks/${blockId}/cases/${caseId}${buildQueryString(
        previewSourceQueryParams(context),
      )}`,
    );
  }
  return apiFetch<AdminWorkspaceCaseDetailResult>(
    `/api/admin/cases/${caseId}${contextQuery(context)}`,
  );
}

export async function listAdminWorkspaceTasks(params?: AdminWorkspaceTaskListParams) {
  return apiFetch<AdminWorkspaceTaskListResult>(
    `/api/admin/task-workspace/live/tasks${buildQueryString(params)}`,
  );
}

export async function getAdminAssignmentPlan(
  blockId: string,
  selection?: AdminAssignmentPlanQuerySelection | string | null,
) {
  const source = normalizeAdminAssignmentPlanQuerySelection(selection);
  return apiFetch<AdminAssignmentPlanResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}${buildQueryString({
      accepted_version_id: source.accepted_version_id,
      plan_selection: source.plan_selection,
    })}`,
  );
}

export async function ensureAdminAssignmentPlanWorkingDraft(
  blockId: string,
): Promise<AdminAssignmentPlanMutationResponse> {
  return apiFetch<AdminAssignmentPlanMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft`,
    {
      method: "PUT",
    },
  );
}

export async function recomputeAdminAssignmentPlanWorkingDraft(
  blockId: string,
  payload: RecomputeAdminAssignmentPlanPayload,
): Promise<AdminAssignmentPlanMutationResponse> {
  return apiFetch<AdminAssignmentPlanMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/recompute`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function resetAdminAssignmentPlanWorkingDraft(
  blockId: string,
  payload?: ResetAdminAssignmentPlanPayload,
): Promise<AdminAssignmentPlanMutationResponse> {
  return apiFetch<AdminAssignmentPlanMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/reset`,
    {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    },
  );
}

export async function saveAdminAssignmentPlanVersion(
  blockId: string,
  payload: SaveAdminAssignmentPlanPayload,
): Promise<AdminAssignmentPlanMutationResponse> {
  return apiFetch<AdminAssignmentPlanMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function restoreAdminAssignmentPlanVersion(
  blockId: string,
  acceptedVersionId: string,
): Promise<AdminAssignmentPlanMutationResponse> {
  return apiFetch<AdminAssignmentPlanMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions/${acceptedVersionId}/restore`,
    {
      method: "POST",
    },
  );
}

export async function publishAdminAssignmentPlanVersion(
  blockId: string,
  acceptedVersionId: string,
  payload?: AdminAssignmentPlanPublishPayload,
): Promise<AdminAssignmentPlanPublishMutationResponse> {
  return apiFetch<AdminAssignmentPlanPublishMutationResult>(
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions/${acceptedVersionId}/publish`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    },
  );
}

export async function getAdminDashboard() {
  return apiFetch<AdminDashboardSummary>("/api/admin/dashboard/summary");
}

export async function getAdminDashboardAnalytics() {
  return apiFetch<AdminDashboardAnalyticsResponse>(
    "/api/admin/dashboard/analytics",
  );
}

export async function getRuntimeSettings() {
  return apiFetch<RuntimeSettingsResponse>("/api/admin/operations/runtime-settings");
}

export async function getStudyProgressOverview(params?: StudyProgressOverviewParams) {
  const searchParams = new URLSearchParams();
  if (params?.case_scope) {
    searchParams.set("case_scope", params.case_scope);
  }
  for (const userId of params?.owner_user_ids ?? []) {
    searchParams.append("owner_user_ids", userId);
  }
  const query = searchParams.toString();
  return apiFetch<StudyProgressOverviewResponse>(
    `/api/admin/dashboard/progress${query ? `?${query}` : ""}`,
  );
}

export async function getCompletedCasesByRater() {
  return apiFetch<CompletedCasesByRaterReportResponse>(
    "/api/admin/dashboard/completed-cases-by-rater",
  );
}

export async function getPendingCasesByRater() {
  return apiFetch<PendingCasesByRaterReportResponse>(
    "/api/admin/dashboard/pending-cases-by-rater",
  );
}

export async function getStudyClock() {
  return apiFetch<StudyClockResponse>("/api/admin/operations/study-clock");
}

export async function getAnesAIntakeControl() {
  return apiFetch<AnesAIntakeControlResponse>("/api/admin/operations/anes-a-intake");
}

export async function updateStudyClock(payload: {
  override_utc: string;
  reason?: string;
}) {
  return apiFetch<StudyClockResponse>("/api/admin/operations/study-clock", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function advanceStudyClock(payload: {
  minutes: number;
  reason?: string;
}) {
  return apiFetch<StudyClockResponse>("/api/admin/operations/study-clock/advance", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function resetStudyClock(payload?: { reason?: string }) {
  return apiFetch<StudyClockResponse>("/api/admin/operations/study-clock/reset", {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export async function updateRuntimeSettings(payload: UpdateRuntimeSettingsPayload) {
  return apiFetch<RuntimeSettingsResponse>("/api/admin/operations/runtime-settings", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function updateAnesAIntakeControl(
  payload: UpdateAnesAIntakeControlPayload,
) {
  return apiFetch<AnesAIntakeControlResponse>(
    "/api/admin/operations/anes-a-intake",
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

export async function testRuntimePath(path: string) {
  return apiFetch<{ ok: boolean; detail: string }>(
    "/api/admin/operations/runtime-settings/test-path",
    {
      method: "POST",
      body: JSON.stringify({ path }),
    },
  );
}

export async function listNotifications() {
  return apiFetch<AdminNotificationSummary[]>("/api/admin/operations/notifications");
}

export async function markNotificationRead(notificationId: string) {
  return apiFetch<AdminNotificationSummary>(
    `/api/admin/operations/notifications/${notificationId}/read`,
    {
      method: "POST",
    },
  );
}

export async function dismissNotification(notificationId: string) {
  return apiFetch<AdminNotificationSummary>(
    `/api/admin/operations/notifications/${notificationId}/dismiss`,
    {
      method: "POST",
    },
  );
}

export async function bulkReadNotifications(ids: string[]) {
  return apiFetch<NotificationBulkActionResponse>(
    "/api/admin/operations/notifications/bulk-read",
    {
      method: "POST",
      body: JSON.stringify({ ids }),
    },
  );
}

export async function bulkDismissNotifications(ids: string[]) {
  return apiFetch<NotificationBulkActionResponse>(
    "/api/admin/operations/notifications/bulk-dismiss",
    {
      method: "POST",
      body: JSON.stringify({ ids }),
    },
  );
}

export async function releaseTask(
  target: ReleaseCommandTarget,
  reason: string,
  timerSnapshot?: TaskTimerSnapshot,
) {
  return apiFetch<AdminWorkspaceTaskMutationResult>(
    `/api/admin/task-workspace/live/tasks/${target.task_id}/release`,
    {
      method: "POST",
      body: JSON.stringify({
        target,
        reason,
        ...(timerSnapshot ? { timer_snapshot: timerSnapshot } : {}),
      }),
    },
  );
}

function releasePreviewTargetPayload(target: ReleasePreviewTarget): ReleasePreviewTarget {
  return {
    assignee_user_id: target.assignee_user_id,
    assignment_decision_id: target.assignment_decision_id,
    task_id: target.task_id,
    task_uuid: target.task_uuid,
    task_work_artifact_id: target.task_work_artifact_id,
    role: target.role,
  };
}

export async function previewBulkRelease(targets: ReleasePreviewTarget[]) {
  return apiFetch<AdminWorkspaceBulkReleasePreviewEnvelopeResult>(
    "/api/admin/task-workspace/live/tasks/release/preview",
    {
      method: "POST",
      body: JSON.stringify({
        targets: targets.map(releasePreviewTargetPayload),
      }),
    },
  ).then((response) => response.preview);
}

export async function releaseBulkTasks(
  targets: ReleaseCommandTarget[],
  reason: string,
) {
  return apiFetch<AdminWorkspaceTaskMutationResult>(
    "/api/admin/task-workspace/live/tasks/release",
    {
      method: "POST",
      body: JSON.stringify({
        targets,
        reason,
      }),
    },
  );
}

export async function previewReleaseTask(target: ReleasePreviewTarget) {
  return apiFetch<AdminWorkspaceTaskPreviewEnvelopeResult>(
    `/api/admin/task-workspace/live/tasks/${target.task_id}/release/preview`,
    {
      method: "POST",
      body: JSON.stringify({ target: releasePreviewTargetPayload(target) }),
    },
  ).then((response) => response.preview);
}

export async function createCorrection(
  taskId: string,
  payload: CreateCorrectionPayload,
) {
  return apiFetch<CorrectionResult>(
    `/api/admin/cases/corrections/${taskId}`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function requestRaterCorrection(
  taskId: string,
  reason: string,
) {
  return apiFetch<RaterCorrectionMutationResponse>(
    `/api/admin/task-workspace/live/tasks/${taskId}/rater-correction`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

export async function cancelRaterCorrection(
  taskId: string,
  reason: string,
) {
  return apiFetch<RaterCorrectionMutationResponse>(
    `/api/admin/task-workspace/live/tasks/${taskId}/rater-correction/cancel`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

export async function previewAnesAStepReopen(
  taskId: string,
  payload: AnesAStepReopenPreviewRequest = {},
) {
  return apiFetch<AnesAStepReopenPreviewResult>(
    `/api/admin/task-workspace/live/tasks/${taskId}/anes-a-step-reopen/preview`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function reopenAnesAStep(
  taskId: string,
  payload: AnesAStepReopenRequest,
) {
  return apiFetch<AnesAStepReopenMutationResult>(
    `/api/admin/task-workspace/live/tasks/${taskId}/anes-a-step-reopen`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function resolveAdminWorkspaceReviewerAssignmentConcern(
  taskId: string,
  decision: "release" | "override_keep",
  reason: string,
  timerSnapshot?: TaskTimerSnapshot,
) {
  return apiFetch<AdminWorkspaceTaskMutationResult>(
    `/api/admin/task-workspace/live/tasks/${taskId}/assignment-concerns/current/resolve`,
    {
      method: "POST",
      body: JSON.stringify({
        decision,
        reason,
        ...(timerSnapshot ? { timer_snapshot: timerSnapshot } : {}),
      }),
    },
  );
}

export async function listAdminTaskRestrictions(params: {
  case_uuid: string;
  task_key: string;
  status?: TaskRestrictionStatus;
}) {
  return apiFetch<AdminTaskRestrictionListResponse>(
    `/api/admin/task-workspace/restrictions${buildQueryString({
      case_uuid: params.case_uuid,
      task_key: params.task_key,
      status: params.status ?? "active",
    })}`,
  );
}

export async function createAdminTaskRestriction(taskId: string, payload: {
  restricted_user_id: string;
  reason_note?: string;
  reason_code?: TaskRestrictionReasonCode;
  conflict_resolution?: AdminTaskRestrictionConflictAction;
  release_target?: ReleaseCommandTarget | null;
}, context: AdminWorkspacePreviewWorkingDraftContext) {
  if (
    payload.conflict_resolution !== undefined &&
    !isAdminTaskRestrictionConflictAction(payload.conflict_resolution)
  ) {
    throw new Error("Create task restriction received an invalid conflict_resolution.");
  }
  if (payload.conflict_resolution === "release_and_block" && !payload.release_target) {
    throw new Error("Create task restriction requires release_target for release_and_block.");
  }
  if (payload.conflict_resolution !== "release_and_block" && payload.release_target) {
    throw new Error("Create task restriction release_target is only valid for release_and_block.");
  }
  const workspaceContext = requireAdminWorkspacePreviewWorkingDraftContext(
    context,
    "Create task restriction",
  );
  return apiFetch<AdminTaskRestrictionMutationResponse>(
    `/api/admin/task-workspace/live/tasks/${taskId}/restrictions${contextQuery(workspaceContext)}`,
    {
      method: "POST",
      body: JSON.stringify({
        restricted_user_id: payload.restricted_user_id,
        reason_note: payload.reason_note ?? "",
        reason_code: payload.reason_code ?? "other",
        ...(payload.conflict_resolution
          ? { conflict_resolution: payload.conflict_resolution }
          : {}),
        ...(payload.release_target ? { release_target: payload.release_target } : {}),
      }),
    },
  );
}

export async function resolveAdminTaskRestriction(
  taskId: string,
  restrictionId: string,
  resolutionNote: string,
  context: AdminWorkspacePreviewWorkingDraftContext,
) {
  const workspaceContext = requireAdminWorkspacePreviewWorkingDraftContext(
    context,
    "Resolve task restriction",
  );
  return apiFetch<AdminTaskRestrictionMutationResponse>(
    `/api/admin/task-workspace/live/tasks/${taskId}/restrictions/${restrictionId}/resolve${contextQuery(workspaceContext)}`,
    {
      method: "POST",
      body: JSON.stringify({ resolution_note: resolutionNote }),
    },
  );
}

export async function addAdminWorkspaceCaseParticipant(
  caseId: string,
  userId: string,
  context: AdminWorkspaceContextParams,
) {
  const workspaceContext = requireAdminWorkspaceContext(context, "Add case participant");
  return apiFetch<AdminWorkspaceCaseMutationResult>(
    `/api/admin/task-workspace/cases/${caseId}/participants${contextQuery(workspaceContext)}`,
    {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    },
  );
}

export async function removeAdminWorkspaceCaseParticipant(
  caseId: string,
  participantUserId: string,
  reason: string,
  context: AdminWorkspaceContextParams,
) {
  const workspaceContext = requireAdminWorkspaceContext(context, "Remove case participant");
  return apiFetch<AdminWorkspaceCaseMutationResult>(
    `/api/admin/task-workspace/cases/${caseId}/participants/${participantUserId}/remove${contextQuery(
      workspaceContext,
    )}`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

export async function createAdminWorkspaceExposureFreshAssignment(
  caseId: string,
  reviewerUserId: string,
  reason: string,
  context: AdminWorkspaceContextParams,
) {
  const workspaceContext = requireAdminWorkspaceContext(
    context,
    "Fresh exposure assignment",
  );
  return apiFetch<AdminWorkspaceCaseMutationResult>(
    `/api/admin/task-workspace/cases/${caseId}/exposure-blocks/${reviewerUserId}/fresh-assignment${contextQuery(
      workspaceContext,
    )}`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}

export async function reinstateAdminWorkspaceExposurePriorWork(
  caseId: string,
  reviewerUserId: string,
  reason: string,
  context: AdminWorkspaceContextParams,
) {
  const workspaceContext = requireAdminWorkspaceContext(
    context,
    "Reinstate exposure prior work",
  );
  return apiFetch<AdminWorkspaceCaseMutationResult>(
    `/api/admin/task-workspace/cases/${caseId}/exposure-blocks/${reviewerUserId}/reinstate-prior-work${contextQuery(
      workspaceContext,
    )}`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
  );
}
