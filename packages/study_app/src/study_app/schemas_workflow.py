"""Workflow, case, and task schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from study_app.models import (
    AssignmentOwnershipEndReason,
    BlockStatus,
    CaseClassification,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    StudyRole,
    TaskEventType,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskTimingEvidenceContract,
    TaskWorkArtifactStatus,
    TerminalWorkflowCommandStatus,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_EFFICIENCY_QUESTIONNAIRE,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
    APIModel,
    RequiredReason,
    TextEntry,
    _strip_string,
)
from study_app.specialties import validate_canonical_surgical_specialty


class CaseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rater_service: RaterService
    patient_mrn: str
    patient_first_name: str
    patient_last_name: str
    patient_dob: date
    procedure_date: date
    case_classification: CaseClassification
    surgical_specialty: str
    procedure_name: str
    participant_user_ids: list[UUID] = Field(default_factory=list)

    @field_validator(
        "patient_mrn",
        "patient_first_name",
        "patient_last_name",
        "surgical_specialty",
        "procedure_name",
        mode="before",
    )
    @classmethod
    def strip_text_fields(cls, value: str) -> str:
        return _strip_string(value)

    @field_validator("surgical_specialty")
    @classmethod
    def validate_surgical_specialty(cls, value: str) -> str:
        return validate_canonical_surgical_specialty(value)

    @field_validator(
        "patient_mrn",
        "patient_first_name",
        "patient_last_name",
        "procedure_name",
    )
    @classmethod
    def validate_required_text_fields(cls, value: str) -> str:
        if not value:
            raise ValueError("This field is required.")
        return value


class CaseSummary(APIModel):
    id: str
    case_id: str
    case_uuid: UUID
    case_display_name: str
    block_id: UUID | None
    assignment_block_id: UUID | None
    accrual_block_id: UUID | None
    index_accrued_at: datetime
    anes_a_user_id: UUID
    rater_service: RaterService
    patient_mrn: str
    patient_first_name: str
    patient_last_name: str
    procedure_date: date
    surgical_specialty: str
    procedure_name: str
    status: CaseStatus
    subset_selected: bool | None
    subset_locked_at: datetime | None
    anes_a_workflow_task_id: str | None = None
    anes_a_workflow_task_uuid: UUID | None = None


class DuplicateCaseExistingCaseSummary(APIModel):
    id: str
    case_id: str
    case_uuid: UUID
    case_display_name: str
    rater_service: RaterService
    procedure_date: date
    surgical_specialty: str
    status: CaseStatus
    anes_a_display_name: str | None = None
    can_open: bool = False


class DuplicateCaseConflictResponse(APIModel):
    detail: str
    code: str = "duplicate_case"
    existing_case: DuplicateCaseExistingCaseSummary


class CaseParticipantValidationErrorResponse(APIModel):
    detail: str


class AnesAIntakeBlockSummary(APIModel):
    id: UUID
    block_id: str
    display_label: str
    start_at: datetime
    end_at: datetime
    phase: BlockStatus
    intake_enabled: bool


class AnesAIntakeStatus(APIModel):
    is_open: bool = False
    current_block: AnesAIntakeBlockSummary | None = None
    reason: Literal[
        "open",
        "no_current_block",
        "admin_paused",
        "goal_reached",
        "awaiting_admin_resume",
    ] = "no_current_block"
    completed_case_count: int = 0
    goal_case_count: int = 0
    goal_pause_goal_case_count: int | None = None
    resume_allowed: bool = False
    message: str = "Anes-A intake is closed."


class AnesAIntakeBlockedResponse(APIModel):
    detail: str
    code: str = "anes_a_intake_closed"
    intake: AnesAIntakeStatus = Field(default_factory=AnesAIntakeStatus)


class NewCaseContextResponse(APIModel):
    anes_a_intake: AnesAIntakeStatus = Field(default_factory=AnesAIntakeStatus)
    specialty_counts: dict[str, int] = Field(default_factory=dict)
    last_anes_a_case_created_at: datetime | None = None
    last_anes_a_case_created_at_local_display: str | None = None
    show_repeat_anes_a_case_reminder: bool = False


class TaskEditLeaseIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_device_id: str = Field(min_length=1, max_length=128)
    client_session_id: str = Field(min_length=1, max_length=128)
    tab_instance_id: str = Field(min_length=1, max_length=128)
    task_work_artifact_id: UUID
    lease_generation: int | None = Field(default=None, ge=1)

    @field_validator(
        "client_device_id",
        "client_session_id",
        "tab_instance_id",
        mode="before",
    )
    @classmethod
    def strip_identity_fields(cls, value: str) -> str:
        return _strip_string(value)


class DraftSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_identity: TaskEditLeaseIdentity
    draft_version: int
    base_final_version: int
    plan_text: str = ""
    form_json: dict[str, Any] = Field(default_factory=dict)
    questionnaire_json: dict[str, Any] = Field(default_factory=dict)


class TaskTimerSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_elapsed_seconds: int = Field(default=0, ge=0)
    system_active_seconds: int = Field(default=0, ge=0)


ReviewerEligibilityDecision = Literal[
    "attested_eligible",
    "declined_prior_care",
    "declined_insufficient_expertise",
]


ReviewerAssignmentConcernRespondDecision = Literal["confirm_concern", "reaffirm_eligible"]


TerminalWorkflowCommandDecision = (
    ReviewerEligibilityDecision | ReviewerAssignmentConcernRespondDecision
)

TerminalWorkflowCommandRecoveryHint = Literal[
    "server_running",
    "retry_same_command",
    "retry_same_command_after_stale",
    "terminal",
    "failed",
    "abandoned",
]


TerminalWorkflowCommandType = Literal[
    "ANES_A_INITIAL_PLAN_COMPLETE",
    "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
    "ANES_A_UPDATED_PLAN_COMPLETE",
    "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
    "ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
    "ANES_C_REVIEWER_ELIGIBILITY_DECISION",
    "ANES_C_ASSIGNMENT_CONCERN_RESPONSE",
    "ANES_D_REVIEWER_ELIGIBILITY_DECISION",
    "ANES_D_ASSIGNMENT_CONCERN_RESPONSE",
    "TASK_PLAN_COMPLETE",
    "TASK_SUBMIT",
]


TerminalWorkflowTimerEventType = Literal[
    TaskEventType.TASK_STARTED,
    TaskEventType.TASK_RESUMED,
    TaskEventType.TASK_PAUSED,
    TaskEventType.TASK_HEARTBEAT,
    TaskEventType.QUESTIONNAIRE_STARTED,
]

MalformedTimerDiagnosticEventType = Literal[
    TaskEventType.TASK_STARTED,
    TaskEventType.TASK_RESUMED,
    TaskEventType.TASK_PAUSED,
    TaskEventType.TASK_HEARTBEAT,
    TaskEventType.QUESTIONNAIRE_STARTED,
    TaskEventType.PLAN_COMPLETED,
]


MalformedTimerDiagnosticCode = Literal[
    "missing_timer_events",
    "missing_task_started",
    "missing_plan_completed",
    "timer_event_identity_missing",
    "timer_event_provenance_missing",
    "timer_event_timestamp_invalid",
    "timer_event_artifact_mismatch",
    "timer_event_lifecycle_invalid",
    "timer_event_queue_corrupt",
    "timer_flush_failed",
]
TimingDegradationReason = Literal[
    "malformed_same_scope_timer_evidence",
    "timer_flush_failed",
]


class MalformedTimerDiagnostic(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: MalformedTimerDiagnosticCode
    event_type: str | None = Field(default=None, max_length=64)
    client_event_id: str | None = Field(default=None, max_length=128)
    client_sequence: int | None = Field(default=None, ge=0)

    @field_validator("event_type", "client_event_id", mode="before")
    @classmethod
    def strip_optional_diagnostic_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _strip_string(value)
        return stripped or None

    @field_validator("client_sequence", mode="before")
    @classmethod
    def reject_boolean_client_sequence(cls, value: int | None) -> int | None:
        if isinstance(value, bool):
            return None
        return value


class TerminalWorkflowTimerEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: TerminalWorkflowTimerEventType
    task_work_artifact_id: UUID
    raw_elapsed_seconds: int = Field(default=0, ge=0)
    system_active_seconds: int = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    activity_id: UUID | None = Field(
        default=None,
        description=(
            "Legacy UUID timer identity. New client-authored timer events must include "
            "activity_id or client_event_id; duplicate retries may be accepted before "
            "new-event validation."
        ),
    )
    client_event_id: str | None = Field(
        default=None,
        max_length=128,
        description=(
            "Canonical client timer event identity. Required for new client-authored "
            "timer events unless activity_id is present."
        ),
    )
    client_id: str | None = Field(
        default=None,
        max_length=128,
        description="Client device identity required for new client-authored timer events.",
    )
    client_session_id: str | None = Field(
        default=None,
        max_length=128,
        description="Client session identity required for new client-authored timer events.",
    )
    client_sequence: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Per-client timer event sequence required for new client-authored timer events."
        ),
    )
    client_occurred_at: datetime | None = Field(
        default=None,
        description="Client occurrence timestamp required for new client-authored timer events.",
    )
    client_sent_at: datetime | None = Field(
        default=None,
        description="Attempt send timestamp; ignored for timer idempotency matching.",
    )

    @field_validator("client_event_id", "client_id", "client_session_id", mode="before")
    @classmethod
    def strip_optional_client_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _strip_string(value)
        return stripped or None


class TerminalWorkflowCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = Field(min_length=1, max_length=128)
    command_type: TerminalWorkflowCommandType
    lease_identity: TaskEditLeaseIdentity
    expected_task_work_artifact_id: UUID
    expected_final_version: int = Field(ge=0)
    expected_draft_version: int | None = Field(default=None, ge=0)
    form_json: dict[str, Any] = Field(default_factory=dict)
    plan_text: str = ""
    questionnaire_json: dict[str, Any] = Field(default_factory=dict)
    decision: TerminalWorkflowCommandDecision | None = None
    reason: str | None = None
    self_reported_inactive_seconds: int = Field(default=0, ge=0)
    timer_events: list[TerminalWorkflowTimerEvent] = Field(default_factory=list)
    timer_snapshot: TaskTimerSnapshot | None = None
    timing_evidence_degraded: bool = False
    timing_degradation_reason: TimingDegradationReason | None = None
    malformed_timer_diagnostics: list[MalformedTimerDiagnostic] = Field(
        default_factory=list,
        max_length=20,
    )

    @field_validator("command_id", mode="before")
    @classmethod
    def strip_command_id(cls, value: str) -> str:
        return _strip_string(value)


class TerminalWorkflowCommandAbandonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: TerminalWorkflowCommandRequest
    abandon_reason: str | None = Field(default=None, max_length=160)

    @field_validator("abandon_reason", mode="before")
    @classmethod
    def strip_abandon_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _strip_string(value)
        return stripped or None


class TerminalWorkflowCommandResponse(APIModel):
    id: UUID | None = None
    task_id: str
    task_uuid: UUID
    actor_user_id: UUID
    command_id: str
    command_type: str
    status: TerminalWorkflowCommandStatus
    received_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    result_json: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    server_now: datetime | None = None
    recovery_hint: TerminalWorkflowCommandRecoveryHint | None = None
    retry_after_seconds: int | None = Field(default=None, ge=0)
    stale_after: datetime | None = None


class TaskSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_identity: TaskEditLeaseIdentity
    draft_version: int
    base_final_version: int
    plan_text: str
    form_json: dict[str, Any] = Field(default_factory=dict)
    questionnaire_json: dict[str, Any] = Field(default_factory=dict)
    self_reported_inactive_seconds: int = Field(default=0, ge=0)
    timer_snapshot: TaskTimerSnapshot | None = None


class TaskSummary(APIModel):
    id: str
    task_id: str
    task_uuid: UUID
    case_id: str
    case_uuid: UUID
    role: StudyRole
    assignee_user_id: UUID | None
    status: TaskStatus
    due_at: datetime | None
    current_work_artifact_id: UUID | None = None
    current_assignment_decision_id: UUID | None = None
    current_work_kind: str = "standard"
    current_correction_request_id: UUID | None = None
    source_anes_a_final_id: UUID | None = None
    ownership_time_seconds: int = 0


class TaskWorkArtifactTimingEvidenceSummary(APIModel):
    contract: TaskTimingEvidenceContract = TaskTimingEvidenceContract.STRICT
    status: Literal["not_required", "not_evaluated", "satisfied", "missing", "degraded"] = (
        "not_evaluated"
    )
    requirement: str = "none"
    has_client_authored_task_started: bool = False
    source: Literal[
        "none",
        "strict",
        "legacy_exported_server_start_v1",
        "legacy_server_start_accepted_v1",
        "degraded_issue",
    ] = "none"
    reason_code: str | None = None
    assigned_at: datetime | None = None
    reason: str | None = None
    legacy_timing_export_run_id: UUID | None = None
    legacy_timing_exported_at: datetime | None = None
    legacy_timing_accepted_at: datetime | None = None
    legacy_timing_accepted_by_user_id: UUID | None = None
    legacy_timing_acceptance_source: str | None = None
    legacy_timing_acceptance_reason: str | None = None


class TaskWorkArtifactSummary(APIModel):
    id: UUID
    task_id: str
    task_uuid: UUID
    owner_user_id: UUID
    owner_display_name: str | None = None
    work_kind: str = "standard"
    correction_request_id: UUID | None = None
    status: TaskWorkArtifactStatus
    current_assignment_id: UUID | None = None
    created_by_assignment_id: UUID | None = None
    resumed_from_artifact_id: UUID | None = None
    task_step: TaskStep
    timer_state: TaskTimerState = TaskTimerState.NOT_STARTED
    timing_evidence: TaskWorkArtifactTimingEvidenceSummary
    draft_version: int
    final_version: int
    opened_at: datetime | None = None
    elapsed_timer_anchor_at: datetime | None = None
    started_at: datetime | None = None
    plan_completed_at: datetime | None = None
    manual_chart_review_completed_at: datetime | None = None
    initial_plan_completed_at: datetime | None = None
    chat_ehr_chart_review_completed_at: datetime | None = None
    updated_plan_completed_at: datetime | None = None
    questionnaire_started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    raw_elapsed_seconds: int = 0
    system_active_seconds: int = 0
    self_reported_inactive_seconds: int = 0
    adjusted_active_seconds: int = 0
    milestone_timings_json: dict[str, Any] = Field(default_factory=dict)
    initial_plan_raw_elapsed_seconds: int = 0
    initial_plan_active_seconds: int = 0
    plan_completion_raw_elapsed_seconds: int = 0
    plan_completion_active_seconds: int = 0
    last_resumed_at: datetime | None = None
    last_released_at: datetime | None = None


class TaskEditLeaseAcquireRequest(TaskEditLeaseIdentity):
    pass


class TaskEditLeaseCheckRequest(TaskEditLeaseIdentity):
    pass


class TaskEditLeaseRenewRequest(TaskEditLeaseIdentity):
    pass


class TaskEditLeaseReleaseRequest(TaskEditLeaseIdentity):
    lease_acquired_at: datetime | None = None


class TaskEditLeaseTakeoverRequest(TaskEditLeaseIdentity):
    takeover_reason: str | None = Field(default=None, max_length=500)

    @field_validator("takeover_reason", mode="before")
    @classmethod
    def strip_takeover_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _strip_string(value)
        return stripped or None


class TaskEditLeaseSummary(APIModel):
    id: UUID
    task_uuid: UUID
    task_work_artifact_id: UUID
    lease_generation: int
    owner_user_id: UUID
    client_device_id: str
    client_session_id: str
    tab_instance_id: str
    acquired_at: datetime
    renewed_at: datetime
    expires_at: datetime
    is_expired: bool
    is_current_owner: bool = False
    takeover_count: int = 0
    last_takeover_at: datetime | None = None
    last_takeover_by_user_id: UUID | None = None
    last_takeover_from_user_id: UUID | None = None
    last_takeover_from_client_device_id: str | None = None
    last_takeover_from_client_session_id: str | None = None
    last_takeover_from_tab_instance_id: str | None = None
    last_takeover_reason: str | None = None


class TaskEditLeaseResponse(APIModel):
    task_id: str
    task_uuid: UUID
    task_work_artifact_id: UUID
    ttl_seconds: int
    server_now: datetime
    lease: TaskEditLeaseSummary | None = None


class TaskOwnershipSegmentSummary(APIModel):
    assignment_decision_id: UUID
    task_id: str | None = None
    task_uuid: UUID | None = None
    task_work_artifact_id: UUID | None = None
    owner_user_id: UUID
    owner_display_name: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    end_reason: AssignmentOwnershipEndReason | None = None
    released_at: datetime | None = None
    published_at: datetime | None = None


class TaskDraftSummary(APIModel):
    id: UUID
    task_id: str
    task_uuid: UUID
    task_work_artifact_id: UUID | None = None
    draft_version: int
    base_final_version: int
    plan_text: str
    form_json: dict[str, Any]
    questionnaire_json: dict[str, Any]
    last_autosaved_at: datetime


class TaskDraftResponse(APIModel):
    task: TaskSummary
    draft: TaskDraftSummary | None = None


class TaskFinalSummary(APIModel):
    id: UUID
    task_id: str
    task_uuid: UUID
    task_work_artifact_id: UUID | None = None
    final_version: int
    supersedes_final_id: UUID | None
    submitted_by_user_id: UUID
    plan_text: str
    form_json: dict[str, Any]
    questionnaire_json: dict[str, Any]
    submitted_at: datetime
    lock_reason: str


class TaskDraftSaveResponse(APIModel):
    task: TaskSummary
    draft: TaskDraftSummary


class TaskWorkMutationResponse(APIModel):
    task: TaskSummary
    current_work_artifact: TaskWorkArtifactSummary
    draft: TaskDraftSummary | None = None
    latest_final: TaskFinalSummary | None = None


class AssignmentSummary(APIModel):
    id: UUID
    case_id: str
    case_uuid: UUID
    case_display_name: str
    role: StudyRole
    assigned_user_id: UUID
    assigned_display_name: str
    task_id: str | None = None
    task_uuid: UUID | None = None
    task_work_artifact_id: UUID | None = None
    decided_by_user_id: UUID | None
    decided_at: datetime
    published_at: datetime | None
    released_at: datetime | None
    ownership_ended_at: datetime | None = None
    ownership_end_reason: AssignmentOwnershipEndReason | None = None
    replaces_assignment_id: UUID | None
    override_reason: str | None
    reviewer_eligibility_status: ReviewerEligibilityStatus
    reviewer_eligibility_recorded_at: datetime | None
    reviewer_eligibility_recorded_by_user_id: UUID | None
    reviewer_eligibility_note: str | None
    score_json: dict[str, Any]


class ReviewerEligibilityResponse(APIModel):
    reviewer_eligibility_status: ReviewerEligibilityStatus
    task_released: bool = False


class CaseParticipantSummary(APIModel):
    user_id: UUID
    username: str
    display_name: str
    added_at: datetime
    added_by_user_id: UUID | None = None
    added_by_display_name: str | None = None


class AssignmentConcernImpactedTaskSummary(APIModel):
    task_id: str
    task_uuid: UUID
    workstream_id: str
    workflow_step_id: str
    role: StudyRole
    assignee_user_id: UUID | None = None
    assignee_display_name: str | None = None
    status: TaskStatus
    task_step: TaskStep
    opened_at: datetime | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | None = None


class ReviewerAssignmentConcernSummary(APIModel):
    id: UUID
    task_id: str
    task_uuid: UUID
    case_id: str
    case_uuid: UUID
    reviewer_user_id: UUID
    reviewer_display_name: str | None = None
    participant_user_id: UUID | None = None
    participant_display_name: str | None = None
    opened_by_user_id: UUID | None = None
    opened_by_display_name: str | None = None
    status: ReviewerAssignmentConcernStatus
    opened_at: datetime
    response_due_at: datetime | None = None
    escalated_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_by_user_id: UUID | None = None
    resolved_by_display_name: str | None = None
    resolution_reason: str | None = None


class CaseParticipantsResponse(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    case_owner_user_id: UUID
    participants: list[CaseParticipantSummary] = Field(default_factory=list)
    impacted_tasks: list[AssignmentConcernImpactedTaskSummary] = Field(default_factory=list)
    active_assignment_concerns: list[ReviewerAssignmentConcernSummary] = Field(default_factory=list)
    protocol_deviation_count: int = 0


class CaseParticipantAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class CaseParticipantRemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: RequiredReason


class ReviewerAssignmentConcernAdminResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["release", "override_keep"]
    reason: RequiredReason
    timer_snapshot: TaskTimerSnapshot | None = None


class ReviewerAssignmentConcernAdminOverridePendingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = None


class ReviewerAssignmentConcernActionResponse(APIModel):
    concern: ReviewerAssignmentConcernSummary | None = None
    task_released: bool = False


class CaseArtifactSummary(APIModel):
    manual_chart_review: dict[str, Any] | None = None
    chat_ehr_chart_review_raw_text: str
    chat_ehr_chart_review_structured: dict[str, Any]
    study_prompt_text: str


class StudyPromptTemplateResponse(APIModel):
    prompt_template: str


class UnderageCaseBlockedResponse(APIModel):
    detail: str
    code: str = "underage_case_blocked"
    age_years: float


class WorkflowStepDescriptor(APIModel):
    key: str
    label: str
    workstream_id: str
    workflow_step_id: str
    can_view: bool
    can_edit: bool
    is_complete: bool
    is_current: bool


class TaskWorkflowMetadata(APIModel):
    is_admin_view: bool
    is_assignee: bool
    can_edit: bool
    reviewer_attestation_required: bool = False
    reviewer_eligibility_status: ReviewerEligibilityStatus | None = None
    questionnaire_kind: str
    source_panels: list[str]
    steps: list[WorkflowStepDescriptor] = Field(default_factory=list)


class TaskContextResponse(APIModel):
    task: TaskSummary
    case: CaseSummary
    case_artifact: CaseArtifactSummary
    current_work_artifact: TaskWorkArtifactSummary | None = None
    ownership_segments: list[TaskOwnershipSegmentSummary] = Field(default_factory=list)
    ownership_time_seconds: int = 0
    draft: TaskDraftSummary | None
    latest_final: TaskFinalSummary | None
    final_history: list[TaskFinalSummary] = Field(default_factory=list)
    assignment_history: list[AssignmentSummary] = Field(default_factory=list)
    workflow: TaskWorkflowMetadata
    assignment_concern: ReviewerAssignmentConcernSummary | None = None
    source_anes_a_final_id: UUID | None = None
    source_anes_a_submitted_at: datetime | None = None
    source_anes_a_resolution_status: str | None = None


ClientTaskActivityEventType = Literal[
    TaskEventType.TASK_STARTED,
    TaskEventType.TASK_RESUMED,
    TaskEventType.TASK_PAUSED,
    TaskEventType.TASK_HEARTBEAT,
    TaskEventType.QUESTIONNAIRE_STARTED,
]


class TaskActivityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_identity: TaskEditLeaseIdentity
    event_type: ClientTaskActivityEventType
    task_work_artifact_id: UUID
    raw_elapsed_seconds: int = Field(default=0, ge=0)
    system_active_seconds: int = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    activity_id: UUID | None = Field(
        default=None,
        description=(
            "Legacy UUID timer identity. New client-authored timer events must include "
            "activity_id or client_event_id; duplicate retries may be accepted before "
            "new-event validation."
        ),
    )
    client_event_id: str | None = Field(
        default=None,
        max_length=128,
        description=(
            "Canonical client timer event identity. Required for new client-authored "
            "timer events unless activity_id is present."
        ),
    )
    client_id: str | None = Field(
        default=None,
        max_length=128,
        description="Client device identity required for new client-authored timer events.",
    )
    client_session_id: str | None = Field(
        default=None,
        max_length=128,
        description="Client session identity required for new client-authored timer events.",
    )
    client_sequence: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Per-client timer event sequence required for new client-authored timer events."
        ),
    )
    client_occurred_at: datetime | None = Field(
        default=None,
        description="Client occurrence timestamp required for new client-authored timer events.",
    )
    client_sent_at: datetime | None = Field(
        default=None,
        description="Attempt send timestamp; ignored for timer idempotency matching.",
    )

    @field_validator("client_event_id", "client_id", "client_session_id", mode="before")
    @classmethod
    def strip_optional_client_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = _strip_string(value)
        return stripped or None


__all__ = [
    "AnesAIntakeBlockedResponse",
    "AnesAIntakeBlockSummary",
    "AnesAIntakeStatus",
    "AssignmentSummary",
    "CaseArtifactSummary",
    "CaseCreateRequest",
    "CaseParticipantAddRequest",
    "CaseParticipantRemoveRequest",
    "CaseParticipantSummary",
    "CaseParticipantsResponse",
    "CaseSummary",
    "DraftSaveRequest",
    "DuplicateCaseConflictResponse",
    "DuplicateCaseExistingCaseSummary",
    "DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD",
    "DEFAULT_EFFICIENCY_QUESTIONNAIRE",
    "DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD",
    "DEFAULT_UTILITY_QUESTIONNAIRE",
    "NewCaseContextResponse",
    "ReviewerAssignmentConcernActionResponse",
    "ReviewerAssignmentConcernAdminResolveRequest",
    "ReviewerAssignmentConcernSummary",
    "ReviewerAssignmentConcernRespondDecision",
    "AssignmentConcernImpactedTaskSummary",
    "ReviewerEligibilityDecision",
    "ReviewerEligibilityResponse",
    "TaskActivityRequest",
    "TaskEditLeaseCheckRequest",
    "MalformedTimerDiagnostic",
    "MalformedTimerDiagnosticCode",
    "TerminalWorkflowCommandAbandonRequest",
    "TerminalWorkflowCommandRecoveryHint",
    "TerminalWorkflowCommandRequest",
    "TerminalWorkflowCommandResponse",
    "TerminalWorkflowCommandDecision",
    "TerminalWorkflowCommandType",
    "TerminalWorkflowTimerEvent",
    "TaskContextResponse",
    "TaskDraftResponse",
    "TaskDraftSaveResponse",
    "TaskSubmitRequest",
    "TaskDraftSummary",
    "TaskFinalSummary",
    "TaskSummary",
    "TaskTimerSnapshot",
    "TaskWorkMutationResponse",
    "TaskWorkArtifactTimingEvidenceSummary",
    "TaskWorkflowMetadata",
    "TextEntry",
    "UnderageCaseBlockedResponse",
    "WorkflowStepDescriptor",
]
