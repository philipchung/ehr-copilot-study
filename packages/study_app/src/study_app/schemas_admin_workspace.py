"""Admin workspace and assignment plan API schemas."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from study_app.models import (
    AdminCaseActionStatus,
    AdminTaskActionStatus,
    AssignmentQueueReason,
    BlockStatus,
    CaseStatus,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    TaskAssignmentExposureOverrideMode,
    TaskAssignmentExposureOverrideSource,
    TaskAssignmentExposureOverrideStatus,
    TaskRestrictionReasonCode,
    TaskStatus,
    TaskStep,
)
from study_app.schemas_admin import (
    AdminCaseExplorerFilterOptions,
    AdminCaseExplorerSummary,
    AdminCaseTimelineResponse,
    AdminTaskRestrictionSummary,
    AdminTaskWorkspaceFilterOptions,
    AdminTaskWorkspaceMatrixCell,
    AdminTaskWorkspaceRaterSummary,
    AdminTaskWorkspaceSummary,
    AdminTaskWorkspaceTaskSummary,
    AssignmentPreviewCandidateUser,
    AssignmentPreviewDraftSummary,
    AssignmentPreviewPublishResponse,
    AssignmentPreviewTaskRow,
    BlockPlanningAcceptedVersionSummary,
    BlockPreviewResponse,
    BulkReleasePreviewResponse,
    ReleaseCommandTarget,
    ReleasePreviewResponse,
    SecondaryWorkflowReleaseAction,
    SecondaryWorkflowRestrictionEffects,
    TaskWorkspacePublishPreview,
)
from study_app.schemas_auth import ActiveRaterOption
from study_app.schemas_operations import BlockSummary
from study_app.schemas_shared import APIModel, RequiredReason
from study_app.schemas_workflow import (
    AssignmentSummary,
    CaseParticipantsResponse,
    TaskOwnershipSegmentSummary,
    TaskWorkArtifactSummary,
)
from study_app.services.secondary_workflow_lifecycle import (
    FindingSummaryStatus,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
)

AdminWorkspaceMode = Literal["live", "preview"]
AdminCasesWorkspace = Literal["browse", "planner"]
AdminWorkspacePreviewSource = Literal["working_draft", "latest_saved", "accepted_version"]
AdminWorkspaceTaskStage = Literal[
    "assigned",
    "manual_chart_review",
    "initial_plan",
    "chat_ehr_chart_review",
    "updated_plan",
    "plan",
    "utility_questionnaire",
    "efficiency_questionnaire",
    "submitted",
]
AdminWorkspaceDueState = Literal["overdue", "scheduled", "missing"]
AdminWorkspaceSubmittedState = Literal["submitted", "locked_only", "missing"]
AdminWorkspaceTaskCompletionState = Literal["completed", "pending"]
AdminWorkspaceLiveTaskRole = Literal["B", "C", "D"]
AdminWorkspaceCaseSortKey = Literal[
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
]
AdminWorkspaceTaskSortKey = Literal[
    "case_id",
    "block_label",
    "assignee_display_name",
    "status",
    "task_stage",
    "due_at",
    "submitted_at",
    "locked_at",
]
AdminWorkspaceSortDirection = Literal["asc", "desc"]
AdminWorkspaceSubsetState = Literal["all", "pending", "yes", "no"]
AdminWorkspaceWorkflowProgress = Literal["assigned", "completed"]
AdminWorkspaceCaseLifecycleActionBucket = Literal["no_action", "action_required", "multiple"]
AdminWorkspaceCaseLifecyclePublicActionStatus = Literal[
    "none",
    "needs_reassignment",
    "assignment_concern_escalated",
    "protocol_deviation",
    "multiple",
]
TaskRestrictionConflictChoice = Literal["block_only", "release_and_block", "cancel"]


class AdminWorkspaceContextQuery(BaseModel):
    mode: AdminWorkspaceMode = "live"
    block_id: UUID | None = None
    accepted_version_id: UUID | None = None
    working_draft: bool = False
    working_draft_id: UUID | None = None
    working_draft_token: str | None = None

    @model_validator(mode="after")
    def validate_preview_context(self) -> AdminWorkspaceContextQuery:
        if self.mode == "preview" and self.block_id is None:
            raise ValueError("block_id is required when mode=preview")
        if self.mode != "preview" and self.accepted_version_id is not None:
            raise ValueError("accepted_version_id is only valid when mode=preview")
        if self.mode != "preview" and (
            self.working_draft or self.working_draft_id is not None or self.working_draft_token
        ):
            raise ValueError("working draft context is only valid when mode=preview")
        return self


class AdminWorkspaceRequiredContextQuery(AdminWorkspaceContextQuery):
    mode: AdminWorkspaceMode


class AdminWorkspaceRestrictionMutationMode(StrEnum):
    preview = "preview"


class AdminWorkspaceRestrictionMutationContextQuery(BaseModel):
    mode: AdminWorkspaceRestrictionMutationMode
    block_id: UUID
    working_draft: bool = Field(json_schema_extra={"const": True})
    working_draft_id: UUID
    working_draft_token: str


class AdminWorkspaceCaseListQuery(AdminWorkspaceContextQuery):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=50)
    case_id: str | None = None
    search: str | None = None
    block_phase: BlockStatus | None = None
    admin_action: (
        AdminCaseActionStatus | Literal["action_required", "no_action", "multiple"] | None
    ) = None
    subset_state: AdminWorkspaceSubsetState | None = None
    case_status: CaseStatus | None = None
    specialty: str | None = None
    a_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    b_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    c_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    d_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    a_assignee: UUID | Literal["unassigned"] | None = None
    b_assignee: UUID | Literal["unassigned"] | None = None
    c_assignee: UUID | Literal["unassigned"] | None = None
    d_assignee: UUID | Literal["unassigned"] | None = None
    sort_key: AdminWorkspaceCaseSortKey = "procedure_date"
    sort_direction: AdminWorkspaceSortDirection = "desc"
    workflow_role: StudyRole | None = None
    workflow_progress: AdminWorkspaceWorkflowProgress | None = None


class AdminWorkspaceTaskListQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=50)
    block_id: UUID | None = None
    case_id: str | None = None
    admin_queue: Literal["yes", "no"] | None = None
    subset_state: AdminWorkspaceSubsetState | None = None
    role: AdminWorkspaceLiveTaskRole | None = None
    rater_user_id: UUID | None = None
    live_task_status: TaskStatus | None = None
    completion_state: AdminWorkspaceTaskCompletionState | None = None
    task_stage: AdminWorkspaceTaskStage | None = None
    due_state: AdminWorkspaceDueState | None = None
    submitted_state: AdminWorkspaceSubmittedState | None = None
    assignment_attention_state: (
        Literal[
            "clear",
            "protocol_deviation",
            "pending_reviewer_response",
            "escalated_to_admin",
        ]
        | None
    ) = None
    admin_action: AdminTaskActionStatus | Literal["action_required", "no_action"] | None = None
    sort_key: AdminWorkspaceTaskSortKey = "locked_at"
    sort_direction: AdminWorkspaceSortDirection = "desc"


class AdminWorkspaceContextMetadata(APIModel):
    mode: AdminWorkspaceMode
    workspace: AdminCasesWorkspace | None = None
    block_id: UUID | None = None
    accepted_version_id: UUID | None = None
    plan_selection: AdminWorkspacePreviewSource | None = None
    preview_source: AdminWorkspacePreviewSource | None = None


class AdminTaskRestrictionListResponse(APIModel):
    restrictions: list[AdminTaskRestrictionSummary] = Field(default_factory=list)


class AdminTaskAssignmentExposureOverrideSummary(APIModel):
    id: UUID
    case_uuid: UUID
    block_id: UUID | None = None
    role: StudyRole
    task_key: str
    evaluator_user_id: UUID
    evaluator_display_name: str | None = None
    evaluator_username: str | None = None
    exposure_source: TaskAssignmentExposureOverrideSource
    mode: TaskAssignmentExposureOverrideMode
    status: TaskAssignmentExposureOverrideStatus
    reason: str
    created_by_user_id: UUID | None = None
    created_by_display_name: str | None = None
    created_at: datetime
    applied_by_user_id: UUID | None = None
    applied_by_display_name: str | None = None
    applied_at: datetime | None = None
    resolved_by_user_id: UUID | None = None
    resolved_by_display_name: str | None = None
    resolved_at: datetime | None = None
    resolution_note: str = ""
    target_task_id: UUID | None = None
    target_assignment_decision_id: UUID | None = None
    source_assignment_decision_id: UUID | None = None
    source_task_work_artifact_id: UUID | None = None
    metadata_json: dict[str, object] = Field(default_factory=dict)


class AdminTaskAssignmentExposureOverrideListResponse(APIModel):
    exposure_overrides: list[AdminTaskAssignmentExposureOverrideSummary] = Field(
        default_factory=list
    )


class GenericErrorResponse(APIModel):
    detail: str


class AdminTaskAssignmentExposureOverrideCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluator_user_id: UUID
    mode: TaskAssignmentExposureOverrideMode
    reason: str

    @model_validator(mode="after")
    def require_reason(self):
        if not self.reason.strip():
            raise ValueError("reason is required.")
        return self


class AdminTaskAssignmentExposureOverrideResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_note: str = ""


class AdminWorkspaceExposureOverrideCaseActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str

    @model_validator(mode="after")
    def require_reason(self):
        if not self.reason.strip():
            raise ValueError("reason is required.")
        return self


class AdminTaskAssignmentExposureOverrideMutationResponse(APIModel):
    exposure_override: AdminTaskAssignmentExposureOverrideSummary
    refresh_hint: AdminWorkspaceRefreshHint


class AdminTaskScopedRestrictionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restricted_user_id: UUID
    reason_note: str = ""
    reason_code: TaskRestrictionReasonCode = TaskRestrictionReasonCode.OTHER
    conflict_resolution: Literal["block_only", "release_and_block"] | None = None
    release_target: ReleaseCommandTarget | None = None

    @model_validator(mode="after")
    def require_release_target_for_release_and_block(self):
        if self.conflict_resolution == "release_and_block" and self.release_target is None:
            raise ValueError("release_target is required for release_and_block.")
        if self.conflict_resolution != "release_and_block" and self.release_target is not None:
            raise ValueError("release_target is only valid for release_and_block.")
        return self


class AdminTaskRestrictionResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_note: str = ""


class AdminTaskRestrictionMutationResponse(APIModel):
    restriction: AdminTaskRestrictionSummary
    refresh_hint: AdminWorkspaceRefreshHint
    assignment_plan: AdminAssignmentPlan | None = None


class TaskRestrictionConflictPreview(APIModel):
    case_uuid: UUID
    case_id: str
    task_key: str
    task_uuid: UUID | None = None
    task_id: str | None = None
    restricted_user_id: UUID
    restricted_display_name: str | None = None
    current_assignee_user_id: UUID | None = None
    current_assignee_display_name: str | None = None
    current_assignment_decision_id: UUID | None = None
    release_target: ReleaseCommandTarget | None = None
    detail: str
    choices: list[TaskRestrictionConflictChoice] = Field(
        default_factory=lambda: ["block_only", "cancel"]
    )

    @model_validator(mode="after")
    def remove_release_choice_without_release_target(self):
        if self.release_target is None:
            self.choices = [choice for choice in self.choices if choice != "release_and_block"]
        return self


class TaskRestrictionConflictResponse(APIModel):
    detail: str
    conflict_preview: TaskRestrictionConflictPreview


class AdminWorkspaceTaskState(APIModel):
    task_id: str | None = None
    task_uuid: UUID | None = None
    workstream_id: str | None = None
    workflow_step_id: str | None = None
    assignee_user_id: UUID | None = None
    assignee_display_name: str | None = None
    status: TaskStatus | str | None = None
    task_stage: AdminWorkspaceTaskStage | str | None = None
    task_step: TaskStep | str | None = None
    work_kind: str = "standard"
    correction_request_id: UUID | None = None
    due_at: datetime | None = None
    opened_at: datetime | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    current_work_artifact_id: UUID | None = None
    current_assignment_decision_id: UUID | None = None
    ownership_time_seconds: int = 0
    candidate_count: int = 0
    unassignable: bool = False
    informational_only: bool = False


class AdminWorkspaceTaskCard(APIModel):
    role: StudyRole
    current: AdminWorkspaceTaskState | None = None
    planned: AdminWorkspaceTaskState | None = None


class AdminWorkspaceDetailTaskCard(APIModel):
    role: StudyRole
    current: AdminWorkspaceTaskState | None = None
    planned: AdminWorkspaceTaskState | None = None


class SecondaryWorkflowFinding(APIModel):
    model_config = ConfigDict(extra="forbid")

    code: SecondaryWorkflowFindingCode
    category: SecondaryWorkflowFindingCategory
    severity: SecondaryWorkflowFindingSeverity
    owner: SecondaryWorkflowFindingOwner
    repairability: SecondaryWorkflowFindingRepairability
    entity_ids: dict[str, UUID] = Field(default_factory=dict)
    context: dict[str, str | int | UUID | None] = Field(default_factory=dict)


class SecondaryWorkflowFindingSummary(APIModel):
    model_config = ConfigDict(extra="forbid")

    status: FindingSummaryStatus
    primary_code: SecondaryWorkflowFindingCode | None = None
    categories: list[SecondaryWorkflowFindingCategory] = Field(default_factory=list)


class SecondaryWorkflowLifecyclePayload(APIModel):
    model_config = ConfigDict(extra="forbid")

    release_action: SecondaryWorkflowReleaseAction
    findings: list[SecondaryWorkflowFinding] = Field(default_factory=list)
    finding_summary: SecondaryWorkflowFindingSummary


class AdminWorkspaceCaseLifecycleSummary(APIModel):
    model_config = ConfigDict(extra="forbid")

    public_action_status: AdminWorkspaceCaseLifecyclePublicActionStatus = "none"
    public_action_bucket: AdminWorkspaceCaseLifecycleActionBucket = "no_action"
    visible_reasons: list[str] = Field(default_factory=list)
    finding_summary: SecondaryWorkflowFindingSummary = Field(
        default_factory=lambda: SecondaryWorkflowFindingSummary(
            status="none",
            primary_code=None,
            categories=[],
        )
    )
    public_lifecycle_issue_status: Literal["none", "visible"] = "none"
    has_visible_lifecycle_finding: bool = False
    has_visible_lifecycle_action: bool = False
    has_visible_needs_reassignment: bool = False
    has_visible_assignment_concern_escalated: bool = False
    has_visible_protocol_deviation: bool = False
    has_visible_blocking_integrity: bool = False
    has_visible_lifecycle_issue: bool = False


class AdminWorkspaceCaseListItem(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    block_id: UUID | None = None
    block_label: str | None = None
    block_phase: BlockStatus | None = None
    assignment_block_id: UUID | None = None
    assignment_block_label: str | None = None
    accrual_block_id: UUID | None = None
    accrual_block_label: str | None = None
    index_accrued_at: datetime | None = None
    is_carry_forward: bool = False
    patient_mrn: str
    patient_age_years_at_accrual: float | None = None
    procedure_date: date
    surgical_specialty: str
    procedure_name: str
    case_status: CaseStatus
    subset_selected: bool | None = None
    subset_locked_at: datetime | None = None
    lifecycle_summary: AdminWorkspaceCaseLifecycleSummary = Field(
        default_factory=AdminWorkspaceCaseLifecycleSummary
    )
    owner_user_id: UUID
    owner_display_name: str | None = None
    task_cards: list[AdminWorkspaceTaskCard] = Field(default_factory=list)


class AdminWorkspaceDetailCaseItem(AdminWorkspaceCaseListItem):
    task_cards: list[AdminWorkspaceDetailTaskCard] = Field(default_factory=list)


class AdminWorkspaceCaseListResponse(APIModel):
    context: AdminWorkspaceContextMetadata
    items: list[AdminWorkspaceCaseListItem] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    summary: AdminCaseExplorerSummary = Field(default_factory=AdminCaseExplorerSummary)
    filter_options: AdminCaseExplorerFilterOptions = Field(
        default_factory=AdminCaseExplorerFilterOptions
    )


class AdminWorkspaceAdditionalRestrictionBlockedEvaluator(APIModel):
    restricted_user_id: UUID
    restricted_display_name: str | None = None
    restricted_username: str | None = None
    roles: list[StudyRole] = Field(default_factory=list)
    task_keys: list[str] = Field(default_factory=list)
    restrictions: list[AdminTaskRestrictionSummary] = Field(default_factory=list)
    restriction_count: int = 0


class AdminWorkspacePriorReviewWorkExposureEvidence(APIModel):
    exposed_user_id: UUID
    role: StudyRole | str
    task_key: str
    source: Literal["assignment", "artifact_owner"]
    assignment_decision_id: UUID | None = None
    task_id: UUID | None = None
    task_work_artifact_id: UUID | None = None
    task_work_artifact_status: str | None = None
    task_step: str | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    updated_at: datetime | None = None
    work_state: Literal[
        "completed_locked",
        "started_incomplete",
        "assignment_only",
        "unknown",
    ] = "unknown"
    work_state_label: str | None = None


class AdminWorkspaceExposureActionAvailability(APIModel):
    available: bool
    disabled_reason: str | None = None
    role: StudyRole | None = None
    task_key: str | None = None
    task_id: UUID | None = None
    preserved_work_artifact_id: UUID | None = None


class AdminWorkspaceExposureBlockedEvaluator(APIModel):
    evaluator_user_id: UUID
    evaluator_display_name: str | None = None
    evaluator_username: str | None = None
    exposure_source: TaskAssignmentExposureOverrideSource = (
        TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK
    )
    roles: list[StudyRole] = Field(default_factory=list)
    task_keys: list[str] = Field(default_factory=list)
    evidence: list[AdminWorkspacePriorReviewWorkExposureEvidence] = Field(default_factory=list)
    evidence_count: int = 0
    active_overrides: list[AdminTaskAssignmentExposureOverrideSummary] = Field(default_factory=list)
    active_override_count: int = 0
    fresh_assignment_action: AdminWorkspaceExposureActionAvailability = Field(
        default_factory=lambda: AdminWorkspaceExposureActionAvailability(available=False)
    )
    reinstate_prior_work_action: AdminWorkspaceExposureActionAvailability = Field(
        default_factory=lambda: AdminWorkspaceExposureActionAvailability(available=False)
    )


class AdminWorkspaceExposureBlockedEvaluatorListResponse(APIModel):
    exposure_blocked_evaluators: list[AdminWorkspaceExposureBlockedEvaluator] = Field(
        default_factory=list
    )


class AdminWorkspaceCaseDetail(APIModel):
    context: AdminWorkspaceContextMetadata
    case: AdminWorkspaceDetailCaseItem
    task_details: list[AdminWorkspaceTaskDetail] = Field(default_factory=list)
    participants: CaseParticipantsResponse
    available_participant_raters: list[ActiveRaterOption] = Field(default_factory=list)
    additional_restriction_blocked_evaluators: list[
        AdminWorkspaceAdditionalRestrictionBlockedEvaluator
    ] = Field(default_factory=list)
    exposure_blocked_evaluators: list[AdminWorkspaceExposureBlockedEvaluator] = Field(
        default_factory=list
    )
    assignment_history: list[AssignmentSummary] = Field(default_factory=list)
    timeline: AdminCaseTimelineResponse


class AdminWorkspaceTaskDetail(APIModel):
    context: AdminWorkspaceContextMetadata
    case: AdminWorkspaceDetailCaseItem
    task_key: str
    label: str
    role: StudyRole
    current: AdminWorkspaceTaskState | None = None
    planned: AdminWorkspaceTaskState | None = None
    current_work_artifact: TaskWorkArtifactSummary | None = None
    ownership_segments: list[TaskOwnershipSegmentSummary] = Field(default_factory=list)
    ownership_time_seconds: int = 0
    candidate_users: list[AssignmentPreviewCandidateUser] = Field(default_factory=list)
    active_restrictions: list[AdminTaskRestrictionSummary] = Field(default_factory=list)
    active_restriction_count: int = 0
    restriction_blocked_user_ids: list[UUID] = Field(default_factory=list)
    exposure_blocked_user_ids: list[UUID] = Field(default_factory=list)
    active_exposure_overrides: list[AdminTaskAssignmentExposureOverrideSummary] = Field(
        default_factory=list
    )
    active_exposure_override_count: int = 0
    assignment_attention_state: str = "clear"
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | None = None
    has_protocol_deviation: bool = False
    in_admin_queue: bool = False
    queue_reason: AssignmentQueueReason | None = None
    queue_entered_at: datetime | None = None
    immutable: bool = False
    informational_only: bool = False
    lifecycle: SecondaryWorkflowLifecyclePayload | None = None
    live_lifecycle: SecondaryWorkflowLifecyclePayload | None = None


class AdminWorkspaceTaskListItem(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    block_id: UUID | None = None
    block_label: str | None = None
    assignment_block_id: UUID | None = None
    assignment_block_label: str | None = None
    accrual_block_id: UUID | None = None
    accrual_block_label: str | None = None
    index_accrued_at: datetime | None = None
    is_carry_forward: bool = False
    subset_selected: bool | None = None
    case_status: CaseStatus
    role: StudyRole
    current: AdminWorkspaceTaskState
    participant_count: int = 0
    assignment_attention_state: str = "clear"
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | None = None
    in_admin_queue: bool = False
    queue_reason: AssignmentQueueReason | None = None
    queue_entered_at: datetime | None = None
    has_protocol_deviation: bool = False
    lifecycle: SecondaryWorkflowLifecyclePayload | None = None


class AdminWorkspaceTaskListAggregates(APIModel):
    matrix_cells: list[AdminTaskWorkspaceMatrixCell] = Field(default_factory=list)
    rater_summaries: list[AdminTaskWorkspaceRaterSummary] = Field(default_factory=list)
    task_summaries: list[AdminTaskWorkspaceTaskSummary] = Field(default_factory=list)


class AdminWorkspaceTaskListResponse(APIModel):
    items: list[AdminWorkspaceTaskListItem] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    summary: AdminTaskWorkspaceSummary = Field(default_factory=AdminTaskWorkspaceSummary)
    aggregates: AdminWorkspaceTaskListAggregates = Field(
        default_factory=AdminWorkspaceTaskListAggregates
    )
    filter_options: AdminTaskWorkspaceFilterOptions = Field(
        default_factory=AdminTaskWorkspaceFilterOptions
    )


class AdminAssignmentPlan(APIModel):
    context: AdminWorkspaceContextMetadata
    block: BlockSummary
    preview: BlockPreviewResponse | None = None
    working_draft: AssignmentPreviewDraftSummary | None = None
    accepted_versions: list[BlockPlanningAcceptedVersionSummary] = Field(default_factory=list)
    selected_accepted_version: BlockPlanningAcceptedVersionSummary | None = None
    live_version: BlockPlanningAcceptedVersionSummary | None = None
    publish_preview: TaskWorkspacePublishPreview | None = None
    task_rows: list[AssignmentPreviewTaskRow] = Field(default_factory=list)
    initialized: bool = True


class AdminWorkspaceRefreshHint(APIModel):
    affected_case_ids: list[str] = Field(default_factory=list)
    affected_task_ids: list[str] = Field(default_factory=list)
    affected_block_ids: list[str] = Field(default_factory=list)
    invalidate_case_lists: bool = False
    invalidate_task_lists: bool = False
    invalidate_planner: bool = False


class AdminWorkspaceCaseMutationResponse(APIModel):
    case_detail: AdminWorkspaceCaseDetail
    refresh_hint: AdminWorkspaceRefreshHint
    assignment_plan: AdminAssignmentPlan | None = None


class AdminWorkspaceTaskMutationResponse(APIModel):
    status: str
    affected_task_count: int = 0
    refresh_hint: AdminWorkspaceRefreshHint


class AnesAStepReopenTarget(APIModel):
    target_step: TaskStep
    label: str
    cleared_milestones: list[str] = Field(default_factory=list)


class AnesAStepReopenPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_task_work_artifact_id: UUID | None = None
    expected_draft_version: int | None = Field(default=None, ge=0)


class AnesAStepReopenPreviewResponse(APIModel):
    eligible: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    case_id: str
    case_uuid: UUID
    task_id: str
    task_uuid: UUID
    task_work_artifact_id: UUID | None = None
    current_step: TaskStep | None = None
    current_step_label: str | None = None
    targets: list[AnesAStepReopenTarget] = Field(default_factory=list)
    latest_draft_version: int | None = None
    latest_draft_id: UUID | None = None
    assignee_user_id: UUID | None = None
    assignee_display_name: str | None = None
    preserved_content_summary: list[str] = Field(default_factory=list)


class AnesAStepReopenRequest(AnesAStepReopenPreviewRequest):
    target_step: TaskStep
    reason: RequiredReason


class AnesAStepReopenMutationResponse(APIModel):
    status: str
    case_id: str
    case_uuid: UUID
    task_id: str
    task_uuid: UUID
    task_work_artifact_id: UUID
    from_step: TaskStep
    target_step: TaskStep
    previous_draft_version: int
    new_draft_version: int
    new_draft_id: UUID
    cleared_milestones: list[str] = Field(default_factory=list)
    refresh_hint: AdminWorkspaceRefreshHint


class AdminWorkspaceTaskPreviewEnvelope(APIModel):
    preview: ReleasePreviewResponse


class AdminWorkspaceBulkReleasePreviewEnvelope(APIModel):
    preview: BulkReleasePreviewResponse


class AdminAssignmentPlanPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_force_release_confirmation_keys: list[str] = Field(default_factory=list)


class AdminAssignmentPlanMutationResponse(APIModel):
    assignment_plan: AdminAssignmentPlan
    refresh_hint: AdminWorkspaceRefreshHint


class AdminAssignmentPlanPublishMutationResponse(APIModel):
    publish: AssignmentPreviewPublishResponse
    assignment_plan: AdminAssignmentPlan
    refresh_hint: AdminWorkspaceRefreshHint


__all__ = [
    "AdminAssignmentPlan",
    "AdminAssignmentPlanMutationResponse",
    "AdminAssignmentPlanPublishMutationResponse",
    "AdminAssignmentPlanPublishRequest",
    "AdminTaskAssignmentExposureOverrideCreateRequest",
    "AdminTaskAssignmentExposureOverrideListResponse",
    "AdminTaskAssignmentExposureOverrideMutationResponse",
    "AdminTaskAssignmentExposureOverrideResolveRequest",
    "AdminTaskAssignmentExposureOverrideSummary",
    "AdminWorkspaceExposureOverrideCaseActionRequest",
    "AdminWorkspaceBulkReleasePreviewEnvelope",
    "AdminWorkspaceAdditionalRestrictionBlockedEvaluator",
    "AdminWorkspaceCaseDetail",
    "AdminWorkspaceCaseLifecycleSummary",
    "AdminWorkspaceCaseListItem",
    "AdminWorkspaceCaseListQuery",
    "AdminWorkspaceCaseListResponse",
    "AdminWorkspaceCaseMutationResponse",
    "AdminWorkspaceContextMetadata",
    "AdminWorkspaceContextQuery",
    "AdminWorkspaceRequiredContextQuery",
    "AdminWorkspaceExposureBlockedEvaluator",
    "AdminWorkspaceExposureActionAvailability",
    "AdminWorkspaceExposureBlockedEvaluatorListResponse",
    "AdminWorkspacePriorReviewWorkExposureEvidence",
    "AdminWorkspaceRefreshHint",
    "AdminWorkspaceTaskCard",
    "AdminWorkspaceTaskDetail",
    "AdminWorkspaceTaskListAggregates",
    "AdminWorkspaceTaskListItem",
    "AdminWorkspaceLiveTaskRole",
    "AdminWorkspaceTaskListQuery",
    "AdminWorkspaceTaskListResponse",
    "AdminWorkspaceTaskMutationResponse",
    "AdminWorkspaceTaskPreviewEnvelope",
    "AdminWorkspaceTaskState",
    "AnesAStepReopenMutationResponse",
    "AnesAStepReopenPreviewRequest",
    "AnesAStepReopenPreviewResponse",
    "AnesAStepReopenRequest",
    "AnesAStepReopenTarget",
    "GenericErrorResponse",
    "SecondaryWorkflowFinding",
    "SecondaryWorkflowFindingSummary",
    "SecondaryWorkflowLifecyclePayload",
    "SecondaryWorkflowReleaseAction",
    "SecondaryWorkflowRestrictionEffects",
    "TaskRestrictionConflictPreview",
    "TaskRestrictionConflictResponse",
]
