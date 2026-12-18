import type {
  AssignmentPreviewAcceptRequest,
  AssignmentPreviewRecomputeRequest,
  AssignmentPreviewResetRequest,
  BlockCreateOrUpdateRequest,
  AnesAIntakeControlUpdateRequest,
  CaseCreateRequest,
  CaseParticipantAddRequest,
  CaseParticipantRemoveRequest,
  CorrectionRequest,
  DraftSaveRequest,
  ReviewerAssignmentConcernAdminResolveRequest,
  PasswordResetRequest,
  RuntimeSettingsUpdateRequest,
  TaskActivityRequest,
  TaskEditLeaseAcquireRequest,
  TaskEditLeaseCheckRequest,
  TaskEditLeaseIdentity,
  TaskEditLeaseReleaseRequest,
  TaskEditLeaseRenewRequest,
  TaskEditLeaseTakeoverRequest,
  TerminalWorkflowCommandAbandonRequest,
  TerminalWorkflowCommandRequest,
  TerminalWorkflowCommandResponse,
  UserCreateRequest,
  UserUpdateRequest,
} from "./types";

export type CreateUserPayload = UserCreateRequest;
export type UpdateUserPayload = UserUpdateRequest;
export type ResetUserPasswordPayload = PasswordResetRequest;
export type SaveBlockPayload = BlockCreateOrUpdateRequest;
export type UpdateAnesAIntakeControlPayload = AnesAIntakeControlUpdateRequest;
export type RecomputeAdminAssignmentPlanPayload = AssignmentPreviewRecomputeRequest;
export type SaveAdminAssignmentPlanPayload = AssignmentPreviewAcceptRequest;
export type ResetAdminAssignmentPlanPayload = AssignmentPreviewResetRequest;
export type RecomputeTaskWorkspacePreviewPayload = RecomputeAdminAssignmentPlanPayload;
export type AcceptTaskWorkspacePreviewPayload = SaveAdminAssignmentPlanPayload;
export type ResetTaskWorkspacePreviewPayload = ResetAdminAssignmentPlanPayload;
export type UpdateRuntimeSettingsPayload = Omit<
  RuntimeSettingsUpdateRequest,
  "expected_updated_at"
> & {
  expected_updated_at: string;
};
export type SaveTaskDraftPayload = DraftSaveRequest;
export type RecordTaskActivityPayload = TaskActivityRequest;
export type TaskEditLeaseIdentityPayload = TaskEditLeaseIdentity;
export type WorkflowCommandType = TerminalWorkflowCommandRequest["command_type"];
export type WorkflowCommandDecision = NonNullable<TerminalWorkflowCommandRequest["decision"]>;
export type WorkflowCommandPayload = Omit<
  TerminalWorkflowCommandRequest,
  | "malformed_timer_diagnostics"
  | "timer_events"
  | "timer_snapshot"
  | "timing_degradation_reason"
  | "timing_evidence_degraded"
> & {
  malformed_timer_diagnostics?: TerminalWorkflowCommandRequest["malformed_timer_diagnostics"];
  timer_events?: TerminalWorkflowCommandRequest["timer_events"];
  timer_snapshot?: TerminalWorkflowCommandRequest["timer_snapshot"];
  timing_degradation_reason?: TerminalWorkflowCommandRequest["timing_degradation_reason"];
  timing_evidence_degraded?: TerminalWorkflowCommandRequest["timing_evidence_degraded"];
};
export type WorkflowCommandAbandonPayload = Omit<
  TerminalWorkflowCommandAbandonRequest,
  "command"
> & {
  command: WorkflowCommandPayload;
};
export type WorkflowCommandStatus = TerminalWorkflowCommandResponse & {
  detail?: string;
  error?: unknown;
  result?: unknown;
  [key: string]: unknown;
};
export type AcquireTaskEditLeasePayload = TaskEditLeaseAcquireRequest;
export type CheckTaskEditLeasePayload = TaskEditLeaseCheckRequest;
export type RenewTaskEditLeasePayload = TaskEditLeaseRenewRequest;
export type ReleaseTaskEditLeasePayload = TaskEditLeaseReleaseRequest;
export type TakeoverTaskEditLeasePayload = TaskEditLeaseTakeoverRequest;
export type CreateCorrectionPayload = CorrectionRequest;
export type CreateCasePayload = CaseCreateRequest;
export type AddCaseParticipantPayload = CaseParticipantAddRequest;
export type RemoveCaseParticipantPayload = CaseParticipantRemoveRequest;
export type AdminResolveReviewerAssignmentConcernPayload =
  ReviewerAssignmentConcernAdminResolveRequest;
