export type * from "./types";

import { ApiError, apiFetch, type ApiFetchOptions } from "./client";
import type { paths } from "./types";
import {
  ActiveRaterOption,
  AnesAIntakeBlockedResponse,
  AnesAIntakeStatus,
  CaseSummary,
  CaseParticipantsResponse,
  NewCaseContextResponse,
  RaterDashboardResponse,
  StudyPromptTemplateResponse,
  TaskEditLeaseResponse,
  TaskContextResponse,
  TaskSummary,
} from "./types";
import type {
  AcquireTaskEditLeasePayload,
  AddCaseParticipantPayload,
  CheckTaskEditLeasePayload,
  CreateCasePayload,
  RecordTaskActivityPayload,
  ReleaseTaskEditLeasePayload,
  RemoveCaseParticipantPayload,
  RenewTaskEditLeasePayload,
  SaveTaskDraftPayload,
  TakeoverTaskEditLeasePayload,
  TaskEditLeaseIdentityPayload,
  WorkflowCommandAbandonPayload,
  WorkflowCommandPayload,
  WorkflowCommandStatus,
} from "./requestTypes";

type JsonResponse<T> = T extends { content: { "application/json": infer Body } } ? Body : never;

type TaskDraftSaveResult = JsonResponse<
  paths["/api/tasks/{task_id}/draft"]["post"]["responses"][200]
>;
type TaskActivityResult = JsonResponse<
  paths["/api/tasks/{task_id}/activity"]["post"]["responses"][200]
>;

type UnknownRecord = Record<string, unknown>;
type WorkflowCommandRequestOptions = Pick<
  ApiFetchOptions,
  "operationLabel" | "reliabilityPolicy" | "signal" | "timeoutMs"
>;

const WORKFLOW_DRAFT_SAVE_TIMEOUT_MS = 15_000;
const WORKFLOW_TIMER_EVENT_TIMEOUT_MS = 15_000;
const WORKFLOW_LEASE_TIMEOUT_MS = 8_000;

export type IntakeGateState = {
  blockLabel: string | null;
  code: string | null;
  completedCaseCount: number | null;
  detail: string;
  endAt: string | null;
  goalCaseCount: number | null;
  goalPauseGoalCaseCount: number | null;
  reason: string | null;
  resumeAllowed: boolean | null;
  startAt: string | null;
  title: string;
  updatedAt: string | null;
};

type GoalAwareAnesAIntakeStatus = AnesAIntakeStatus & {
  completed_case_count?: number;
  goal_case_count?: number;
  goal_pause_goal_case_count?: number | null;
  message?: string;
  reason?:
    | "open"
    | "no_current_block"
    | "admin_paused"
    | "goal_reached"
    | "awaiting_admin_resume";
  resume_allowed?: boolean;
};

function asRecord(value: unknown): UnknownRecord | null {
  return value && typeof value === "object" ? (value as UnknownRecord) : null;
}

function isAnesAIntakeBlockedResponse(value: unknown): value is AnesAIntakeBlockedResponse {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    (candidate.code === "anes_a_intake_closed" ||
      candidate.code === "anes_a_goal_reached") &&
    "intake" in candidate
  );
}

function intakeGateTitle(reason: GoalAwareAnesAIntakeStatus["reason"]) {
  if (reason === "goal_reached") {
    return "Anes-A Accrual Goal Reached";
  }
  if (reason === "awaiting_admin_resume") {
    return "Admin Resume Required for Anes-A Intake";
  }
  return "New Cases Creation Blocked";
}

export function intakeGateStateFromStatus(
  status: AnesAIntakeStatus | null | undefined,
): IntakeGateState | null {
  if (!status || status.is_open) {
    return null;
  }
  const goalAwareStatus = status as GoalAwareAnesAIntakeStatus;
  const block = goalAwareStatus.current_block;
  const blockLabel = block?.display_label ?? null;
  const detail =
    goalAwareStatus.message?.trim() ||
    "Admin has blocked the ability to add new cases to the current block. Please reach out to study admin for questions.";
  return {
    blockLabel,
    code:
      goalAwareStatus.reason === "goal_reached"
        ? "anes_a_goal_reached"
        : "anes_a_intake_closed",
    completedCaseCount: goalAwareStatus.completed_case_count ?? null,
    detail,
    endAt: block?.end_at ?? null,
    goalCaseCount: goalAwareStatus.goal_case_count ?? null,
    goalPauseGoalCaseCount: goalAwareStatus.goal_pause_goal_case_count ?? null,
    reason: goalAwareStatus.reason ?? null,
    resumeAllowed: goalAwareStatus.resume_allowed ?? null,
    startAt: block?.start_at ?? null,
    title: intakeGateTitle(goalAwareStatus.reason),
    updatedAt: null,
  };
}

export function extractIntakeGateState(payload: unknown): IntakeGateState | null {
  const root = asRecord(payload);
  if (!root) {
    return null;
  }
  if ("anes_a_intake" in root) {
    return intakeGateStateFromStatus(root.anes_a_intake as AnesAIntakeStatus | null | undefined);
  }
  return null;
}

export function extractIntakeGateStateFromError(error: unknown): IntakeGateState | null {
  if (error instanceof ApiError) {
    if (isAnesAIntakeBlockedResponse(error.body)) {
      const mapped = intakeGateStateFromStatus(error.body.intake);
      return {
        blockLabel: mapped?.blockLabel ?? error.body.intake.current_block?.display_label ?? null,
        code: error.body.code,
        completedCaseCount: mapped?.completedCaseCount ?? null,
        detail: error.body.detail,
        endAt: mapped?.endAt ?? error.body.intake.current_block?.end_at ?? null,
        goalCaseCount: mapped?.goalCaseCount ?? null,
        goalPauseGoalCaseCount: mapped?.goalPauseGoalCaseCount ?? null,
        reason: mapped?.reason ?? null,
        resumeAllowed: mapped?.resumeAllowed ?? null,
        startAt: mapped?.startAt ?? error.body.intake.current_block?.start_at ?? null,
        title: mapped?.title ?? "New Cases Creation Blocked",
        updatedAt: null,
      };
    }
    return null;
  }
  return extractIntakeGateState(error);
}

export async function listCases() {
  return apiFetch<CaseSummary[]>("/api/cases");
}

export async function listTasks(allTasks = false) {
  const suffix = allTasks ? "?all_tasks=true" : "";
  return apiFetch<TaskSummary[]>(`/api/tasks${suffix}`);
}

export async function getMyDashboard(blockId?: string | null) {
  const params = new URLSearchParams();
  if (blockId) {
    params.set("block_id", blockId);
  }
  const query = params.toString();
  return apiFetch<RaterDashboardResponse>(`/api/me/dashboard${query ? `?${query}` : ""}`);
}

export async function getNewCaseContext(
  clientTimezone?: string | null,
  procedureDate?: string | null,
) {
  const params = new URLSearchParams();
  if (clientTimezone) {
    params.set("client_timezone", clientTimezone);
  }
  if (procedureDate) {
    params.set("procedure_date", procedureDate);
  }
  const query = params.toString();
  return apiFetch<NewCaseContextResponse>(
    `/api/me/new-case-context${query ? `?${query}` : ""}`,
  );
}

export async function getStudyPromptTemplate() {
  return apiFetch<StudyPromptTemplateResponse>("/api/me/study-prompt-template");
}

export async function getTaskContext(
  taskId: string,
  options: { signal?: AbortSignal } = {},
) {
  return apiFetch<TaskContextResponse>(`/api/tasks/${taskId}/context`, {
    signal: options.signal,
  });
}

export async function saveTaskDraft(
  taskId: string,
  payload: SaveTaskDraftPayload,
  options: { signal?: AbortSignal } = {},
) {
  return apiFetch<TaskDraftSaveResult>(
    `/api/tasks/${taskId}/draft`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      signal: options.signal,
      timeoutMs: WORKFLOW_DRAFT_SAVE_TIMEOUT_MS,
      operationLabel: "Draft save",
    },
  );
}

export async function submitWorkflowCommand(
  taskId: string,
  payload: WorkflowCommandPayload,
  options: WorkflowCommandRequestOptions = {},
) {
  return apiFetch<WorkflowCommandStatus>(
    `/api/tasks/${taskId}/workflow-command`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      operationLabel: options.operationLabel,
      reliabilityPolicy: options.reliabilityPolicy,
      signal: options.signal,
      timeoutMs: options.timeoutMs,
    },
  );
}

export async function getWorkflowCommandStatus(
  taskId: string,
  commandId: string,
  options: WorkflowCommandRequestOptions = {},
) {
  return apiFetch<WorkflowCommandStatus>(
    `/api/tasks/${taskId}/workflow-command/${encodeURIComponent(commandId)}`,
    {
      operationLabel: options.operationLabel,
      reliabilityPolicy: options.reliabilityPolicy,
      signal: options.signal,
      timeoutMs: options.timeoutMs,
    },
  );
}

export async function abandonWorkflowCommand(
  taskId: string,
  commandId: string,
  payload: WorkflowCommandAbandonPayload,
  options: WorkflowCommandRequestOptions = {},
) {
  return apiFetch<WorkflowCommandStatus>(
    `/api/tasks/${taskId}/workflow-command/${encodeURIComponent(commandId)}/abandon`,
    {
      method: "POST",
      body: JSON.stringify(payload),
      operationLabel: options.operationLabel,
      reliabilityPolicy: options.reliabilityPolicy,
      signal: options.signal,
      timeoutMs: options.timeoutMs,
    },
  );
}

export async function recordTaskActivity(
  taskId: string,
  payload: RecordTaskActivityPayload,
  options: { signal?: AbortSignal } = {},
) {
  return apiFetch<TaskActivityResult>(`/api/tasks/${taskId}/activity`, {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options.signal,
    timeoutMs: WORKFLOW_TIMER_EVENT_TIMEOUT_MS,
    operationLabel: "Timer activity sync",
  });
}

export async function acquireTaskEditLease(
  taskId: string,
  payload: AcquireTaskEditLeasePayload,
  options: { signal?: AbortSignal } = {},
) {
  return apiFetch<TaskEditLeaseResponse>(`/api/tasks/${taskId}/edit-lease/acquire`, {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options.signal,
    timeoutMs: WORKFLOW_LEASE_TIMEOUT_MS,
    operationLabel: "Edit lease acquire",
  });
}

export async function checkTaskEditLease(
  taskId: string,
  payload: CheckTaskEditLeasePayload,
) {
  return apiFetch<TaskEditLeaseResponse>(`/api/tasks/${taskId}/edit-lease/check`, {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: WORKFLOW_LEASE_TIMEOUT_MS,
    operationLabel: "Edit lease check",
  });
}

export async function renewTaskEditLease(
  taskId: string,
  payload: RenewTaskEditLeasePayload,
) {
  return apiFetch<TaskEditLeaseResponse>(`/api/tasks/${taskId}/edit-lease/renew`, {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: WORKFLOW_LEASE_TIMEOUT_MS,
    operationLabel: "Edit lease renewal",
  });
}

export async function releaseTaskEditLease(
  taskId: string,
  payload: ReleaseTaskEditLeasePayload,
  options: { signal?: AbortSignal } = {},
) {
  return apiFetch<TaskEditLeaseResponse>(`/api/tasks/${taskId}/edit-lease/release`, {
    method: "POST",
    body: JSON.stringify(payload),
    signal: options.signal,
    timeoutMs: WORKFLOW_LEASE_TIMEOUT_MS,
    operationLabel: "Edit lease release",
  });
}

export async function takeoverTaskEditLease(
  taskId: string,
  payload: TakeoverTaskEditLeasePayload,
) {
  return apiFetch<TaskEditLeaseResponse>(`/api/tasks/${taskId}/edit-lease/takeover`, {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: WORKFLOW_LEASE_TIMEOUT_MS,
    operationLabel: "Edit lease takeover",
  });
}

export async function createCase(payload: CreateCasePayload) {
  return apiFetch<CaseSummary>("/api/cases", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getCase(caseId: string) {
  return apiFetch<CaseSummary>(`/api/cases/${caseId}`);
}

export async function getCaseParticipants(caseId: string) {
  return apiFetch<CaseParticipantsResponse>(`/api/cases/${caseId}/participants`);
}

export async function addCaseParticipant(caseId: string, userId: string) {
  const payload: AddCaseParticipantPayload = { user_id: userId };
  return apiFetch<CaseParticipantsResponse>(`/api/cases/${caseId}/participants`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeCaseParticipant(
  caseId: string,
  participantUserId: string,
  reason: string,
) {
  const payload: RemoveCaseParticipantPayload = { reason };
  return apiFetch<CaseParticipantsResponse>(
    `/api/cases/${caseId}/participants/${participantUserId}/remove`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function listActiveRaters() {
  return apiFetch<ActiveRaterOption[]>("/api/users/active-raters");
}

export async function deleteCase(caseId: string) {
  return apiFetch<void>(`/api/cases/${caseId}`, {
    method: "DELETE",
  });
}
