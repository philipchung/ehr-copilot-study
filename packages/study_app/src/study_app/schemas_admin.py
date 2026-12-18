"""Admin, planner, release, explorer, and analytics schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from study_app.models import (
    AssignmentQueueReason,
    BlockStatus,
    CaseStatus,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
    TaskStatus,
    TaskStep,
)
from study_app.schemas_operations import (
    AdminTaskCompletionSeries,
    AdminWorkflowCaseProgressPoint,
    BlockSummary,
)
from study_app.schemas_shared import APIModel, RequiredReason
from study_app.schemas_workflow import AnesAIntakeStatus, TaskTimerSnapshot
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryWorkflowReleaseKind,
    SecondaryWorkflowReleaseReasonCode,
)


class BlockPreviewCaseRow(APIModel):
    case_id: str
    case_display_name: str
    status: CaseStatus
    subset_selected: bool | None = None
    surgical_specialty: str
    anes_a_user_id: str
    anes_a_display_name: str | None = None


class BlockPreviewUnassignableCaseRow(APIModel):
    case_id: str
    case_display_name: str
    subset_selected: bool | None = None
    surgical_specialty: str
    unassignable_roles: list[str] = Field(default_factory=list)


class BlockPreviewCandidateUser(APIModel):
    user_id: str
    username: str
    display_name: str | None = None


class BlockPreviewPredictedAssignmentRow(APIModel):
    case_id: str
    case_display_name: str
    subset_selected: bool | None = None
    surgical_specialty: str
    already_assigned_roles: list[str] = Field(default_factory=list)
    candidate_map: dict[str, list[BlockPreviewCandidateUser]] = Field(default_factory=dict)


class BlockPreviewResponse(APIModel):
    block_id: str
    generated_at: datetime | None = None
    generated_by_user_id: UUID | None = None
    generated_by_display_name: str | None = None
    source_block_updated_at: datetime | None = None
    is_stale: bool = False
    finalized_case_count: int
    subset_by_specialty: dict[str, int]
    subset_by_anes_a: dict[str, int]
    warnings: list[str]
    finalized_cases: list[BlockPreviewCaseRow] = Field(default_factory=list)
    unassignable_cases: list[BlockPreviewUnassignableCaseRow] = Field(default_factory=list)
    predicted_assignments: list[BlockPreviewPredictedAssignmentRow] = Field(default_factory=list)


class AssignmentPreviewCandidateUser(APIModel):
    user_id: UUID
    username: str
    display_name: str | None = None
    excluded: bool = False


class AdminTaskRestrictionSummary(APIModel):
    id: UUID
    case_uuid: UUID
    block_id: UUID | None = None
    role: StudyRole
    task_key: str
    restricted_user_id: UUID
    restricted_display_name: str | None = None
    restricted_username: str | None = None
    status: TaskRestrictionStatus
    source: TaskRestrictionSource
    reason_code: TaskRestrictionReasonCode
    reason_note: str
    created_by_user_id: UUID | None = None
    created_by_display_name: str | None = None
    created_at: datetime
    resolved_by_user_id: UUID | None = None
    resolved_by_display_name: str | None = None
    resolved_at: datetime | None = None
    resolution_note: str = ""


class AssignmentPreviewTaskRow(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    procedure_date: date
    surgical_specialty: str
    procedure_name: str
    case_status: CaseStatus
    subset_selected: bool | None = None
    task_key: str
    label: str
    role: StudyRole | None = None
    task_id: str | None = None
    task_uuid: UUID | None = None
    workstream_id: str | None = None
    workflow_step_id: str | None = None
    current_assignee_user_id: UUID | None = None
    current_assignee_display_name: str | None = None
    planned_assignee_user_id: UUID | None = None
    planned_assignee_display_name: str | None = None
    status: str
    task_stage: str | None = None
    task_step: str | None = None
    due_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    immutable: bool = False
    informational_only: bool = False
    is_changed_from_current: bool = False
    is_unassignable: bool = False
    candidate_count: int = 0
    candidate_users: list[AssignmentPreviewCandidateUser] = Field(default_factory=list)
    restriction_blocked_user_ids: list[UUID] = Field(default_factory=list)
    active_restrictions: list[AdminTaskRestrictionSummary] = Field(default_factory=list)
    active_restriction_count: int = 0


class AssignmentPreviewDraftSummary(APIModel):
    id: UUID
    block_id: UUID
    review_token: str
    base_accepted_version_id: UUID | None = None
    source_preview_snapshot_id: UUID | None = None
    source_preview_generated_at: datetime | None = None
    source_block_updated_at: datetime | None = None
    generated_at: datetime
    generated_by_user_id: UUID | None = None
    generated_by_display_name: str | None = None
    is_current_with_preview: bool = True
    exclusions_json: dict[str, dict[str, list[UUID]]] = Field(default_factory=dict)
    planner_inputs_json: dict[str, Any] = Field(default_factory=dict)
    planned_assignments_json: dict[str, Any] = Field(default_factory=dict)


class BlockPlanningAcceptedVersionSummary(APIModel):
    id: UUID
    block_id: UUID
    version_number: int
    base_accepted_version_id: UUID | None = None
    source_preview_snapshot_id: UUID | None = None
    source_preview_generated_at: datetime | None = None
    source_block_updated_at: datetime | None = None
    exclusions_json: dict[str, dict[str, list[UUID]]] = Field(default_factory=dict)
    planner_inputs_json: dict[str, Any] = Field(default_factory=dict)
    planned_assignments_json: dict[str, Any] = Field(default_factory=dict)
    accepted_at: datetime
    accepted_by_user_id: UUID | None = None
    accepted_by_display_name: str | None = None
    published_at: datetime | None = None
    published_by_user_id: UUID | None = None
    published_by_display_name: str | None = None
    is_live: bool = False
    is_stale: bool = False
    has_current_scoring_weights: bool = True


class TaskWorkspacePublishImpactRow(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    role: StudyRole
    task_key: str
    task_id: str | None = None
    task_uuid: UUID | None = None
    current_assignment_decision_id: UUID | None = None
    ownership_resolution_failed: bool = False
    ownership_resolution_issue: str | None = None
    current_assignee_user_id: UUID | None = None
    current_assignee_display_name: str | None = None
    planned_assignee_user_id: UUID | None = None
    planned_assignee_display_name: str | None = None
    change_type: str
    force_release_required: bool = False
    force_release_required_task_ids: list[str] = Field(default_factory=list)
    force_release_confirmation_key: str | None = None
    apply_policy: Literal[
        "publish",
        "publish_with_confirmation",
        "queue",
        "blocked",
        "unchanged",
    ] = "unchanged"
    policy_reason_code: Literal[
        "no_change",
        "planned_assignment",
        "planned_reassign",
        "planned_release",
        "started_work_confirmation_required",
        "task_locked_or_submitted",
        "blocked_by_restriction",
        "blocked_by_reviewer_exposure",
        "blocked_by_ineligible_reviewer",
        "no_planned_assignee",
        "accepted_version_stale",
        "ownership_resolution_failed",
    ] = "no_change"
    requires_confirmation: bool = False
    will_queue: bool = False
    will_publish: bool = False


class TaskWorkspacePublishIssueRowRef(APIModel):
    case_id: str
    case_uuid: UUID
    role: StudyRole
    task_key: str
    task_id: str | None = None
    task_uuid: UUID | None = None
    current_assignment_decision_id: UUID | None = None
    force_release_confirmation_key: str | None = None


class TaskWorkspacePublishIssue(APIModel):
    code: str
    severity: Literal["warning", "blocker"]
    title: str
    detail: str
    action_label: str | None = None
    affected_case_ids: list[str] = Field(default_factory=list)
    affected_task_ids: list[str] = Field(default_factory=list)
    affected_roles: list[StudyRole] = Field(default_factory=list)
    affected_rows: list[TaskWorkspacePublishIssueRowRef] = Field(default_factory=list)
    row_scoped: bool = False


class TaskWorkspacePublishPreview(APIModel):
    accepted_version_id: UUID
    accepted_version_number: int
    live_version_id: UUID | None = None
    live_version_number: int | None = None
    has_changes: bool = False
    change_count: int = 0
    unchanged_count: int = 0
    assign_count: int = 0
    reassign_count: int = 0
    release_count: int = 0
    unassignable_count: int = 0
    queued_count: int = 0
    force_release_required_count: int = 0
    publishable_count: int = 0
    confirmation_required_count: int = 0
    hard_blocked_count: int = 0
    queued_without_confirmation_count: int = 0
    publish_gate_status: Literal[
        "ready",
        "requires_confirmation",
        "partially_publishable",
        "blocked",
    ] = "ready"
    has_global_blockers: bool = False
    global_blocker_count: int = 0
    global_blocker_codes: list[str] = Field(default_factory=list)
    warning_count: int = 0
    blocker_count: int = 0
    issues: list[TaskWorkspacePublishIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    force_release_required_task_ids: list[str] = Field(default_factory=list)
    force_release_required_confirmation_keys: list[str] = Field(default_factory=list)
    impact_rows: list[TaskWorkspacePublishImpactRow] = Field(default_factory=list)


class AssignmentPreviewResponse(APIModel):
    block: BlockSummary
    preview: BlockPreviewResponse | None = None
    draft: AssignmentPreviewDraftSummary | None = None
    accepted_versions: list[BlockPlanningAcceptedVersionSummary] = Field(default_factory=list)
    selected_accepted_version: BlockPlanningAcceptedVersionSummary | None = None
    live_version: BlockPlanningAcceptedVersionSummary | None = None
    publish_preview: TaskWorkspacePublishPreview | None = None
    task_rows: list[AssignmentPreviewTaskRow] = Field(default_factory=list)


class AssignmentPreviewRecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignmentPreviewResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted_version_id: UUID | None = None


class AssignmentPreviewAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewed_working_draft_id: UUID
    reviewed_working_draft_token: str


class AssignmentPreviewPublishResponse(APIModel):
    accepted_version_id: UUID
    live_version_id: UUID | None = None
    published_count: int
    queued_count: int = 0
    force_released_task_ids: list[str] = Field(default_factory=list)
    force_released_confirmation_keys: list[str] = Field(default_factory=list)


class CorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_final_version: int = Field(ge=0)
    reason: RequiredReason
    supersedes_final_id: UUID | None = None
    plan_text: str
    form_json: dict[str, Any] = Field(default_factory=dict)
    questionnaire_json: dict[str, Any] = Field(default_factory=dict)


class CorrectionResponse(APIModel):
    final_version: int


class RaterCorrectionOpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: RequiredReason


class RaterCorrectionMutationResponse(APIModel):
    status: str
    task_uuid: UUID
    correction_request_id: UUID | None = None
    task_work_artifact_id: UUID | None = None
    final_version: int | None = None


class ReleasePreviewTarget(APIModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str
    task_uuid: UUID
    role: Literal[StudyRole.B, StudyRole.C, StudyRole.D]
    assignment_decision_id: UUID
    task_work_artifact_id: UUID
    assignee_user_id: UUID


class ReleaseCommandTarget(ReleasePreviewTarget):
    authority_key: str = Field(min_length=1)


class ReleasePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: ReleasePreviewTarget


class ReleasePreviewTaskSummary(APIModel):
    task_id: str
    task_uuid: UUID
    case_id: str
    case_uuid: UUID
    case_display_name: str
    workstream_id: str
    workflow_step_id: str
    role: StudyRole
    assignee_user_id: UUID | None
    assignee_display_name: str | None
    status: TaskStatus
    task_step: TaskStep
    due_at: datetime | None


class ReleasePreviewAssignmentSummary(APIModel):
    assignment_id: UUID
    case_id: str
    case_uuid: UUID
    case_display_name: str
    role: StudyRole
    assigned_user_id: UUID
    assigned_display_name: str | None
    published_at: datetime | None
    released_at: datetime | None


class SecondaryWorkflowRestrictionEffects(APIModel):
    model_config = ConfigDict(extra="forbid")

    will_ensure_restrictions: bool
    ensure_count: int
    create_new_count: int
    reuse_existing_count: int
    restricted_user_ids: list[UUID] = Field(default_factory=list)


class SecondaryWorkflowReleaseAction(APIModel):
    model_config = ConfigDict(extra="forbid")

    kind: SecondaryWorkflowReleaseKind
    task_id: str | None = None
    task_uuid: UUID | None = None
    role: StudyRole
    assignment_decision_id: UUID | None = None
    task_work_artifact_id: UUID | None = None
    assignee_user_id: UUID | None = None
    authority_key: str | None = None
    reason_code: SecondaryWorkflowReleaseReasonCode | None = None
    reason: str | None = None
    restriction_effects: SecondaryWorkflowRestrictionEffects | SkipJsonSchema[None] = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )


class ReleaseTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: ReleaseCommandTarget
    reason: RequiredReason
    timer_snapshot: TaskTimerSnapshot | None = None


class ReleasePreviewResponse(APIModel):
    model_config = ConfigDict(extra="forbid")

    release_action: SecondaryWorkflowReleaseAction
    command_target: ReleaseCommandTarget
    target_task: ReleasePreviewTaskSummary
    affected_tasks: list[ReleasePreviewTaskSummary] = Field(default_factory=list)
    affected_assignments: list[ReleasePreviewAssignmentSummary] = Field(default_factory=list)
    affected_task_count: int
    affected_assignment_count: int
    restriction_effects: SecondaryWorkflowRestrictionEffects
    started_work: bool = False
    requires_destructive_confirmation: bool = False


class AdminCaseTaskCellSummary(APIModel):
    role: StudyRole
    task_id: str | None = None
    task_uuid: UUID | None = None
    assignee_user_id: UUID | None = None
    assignee_display_name: str | None = None
    status: TaskStatus | None = None
    task_stage: str | None = None
    task_step: TaskStep | None = None
    work_kind: str = "standard"
    correction_request_id: UUID | None = None
    due_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    draft_present: bool = False
    draft_assignee_user_id: UUID | None = None
    draft_assignee_display_name: str | None = None
    draft_status: str | None = None
    draft_task_stage: str | None = None
    draft_candidate_count: int = 0
    draft_unassignable: bool = False


class AdminCaseRow(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    block_id: UUID | None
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
    anes_a_user_id: UUID
    anes_a_display_name: str | None = None
    anes_a_workflow: AdminCaseTaskCellSummary = Field(
        default_factory=lambda: AdminCaseTaskCellSummary(role=StudyRole.A)
    )
    anes_b_evaluation: AdminCaseTaskCellSummary = Field(
        default_factory=lambda: AdminCaseTaskCellSummary(role=StudyRole.B)
    )
    anes_c_evaluation: AdminCaseTaskCellSummary = Field(
        default_factory=lambda: AdminCaseTaskCellSummary(role=StudyRole.C)
    )
    anes_d_evaluation: AdminCaseTaskCellSummary = Field(
        default_factory=lambda: AdminCaseTaskCellSummary(role=StudyRole.D)
    )


class AdminFilterOption(APIModel):
    value: str
    label: str


class BlockReadinessSummary(APIModel):
    total_cases: int = 0
    anes_a_workflow_complete_count: int = 0
    subset_decided_count: int = 0
    anes_a_evaluation_complete_count: int = 0
    preview_ready_count: int = 0
    preview_blocked_count: int = 0
    preview_generated_at: datetime | None = None
    preview_is_stale: bool = False


class BlockReadinessCaseRow(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    procedure_date: date
    surgical_specialty: str
    procedure_name: str
    case_status: CaseStatus
    subset_selected: bool | None = None
    anes_a_workflow_ready: bool = False
    anes_a_evaluation_ready: bool = False
    preview_ready: bool = False
    blocking_reason: str | None = None


class BlockReadinessResponse(APIModel):
    block: BlockSummary
    summary: BlockReadinessSummary
    case_rows: list[BlockReadinessCaseRow] = Field(default_factory=list)


class BlockIntakeAuditEntry(APIModel):
    id: UUID
    occurred_at: datetime
    event_type: str
    intake_enabled: bool
    source: str | None = None
    reason: str | None = None
    actor_user_id: UUID | None = None
    actor_display_name: str | None = None


class BlockIntakeAuditHistoryResponse(APIModel):
    block: BlockSummary
    items: list[BlockIntakeAuditEntry] = Field(default_factory=list)


class AdminTaskWorkspaceTaskRow(APIModel):
    task_id: str
    task_uuid: UUID
    case_id: str
    case_uuid: UUID
    case_display_name: str
    workstream_id: str
    workflow_step_id: str
    block_id: UUID | None = None
    block_label: str | None = None
    assignment_block_id: UUID | None = None
    assignment_block_label: str | None = None
    accrual_block_id: UUID | None = None
    accrual_block_label: str | None = None
    index_accrued_at: datetime | None = None
    is_carry_forward: bool = False
    subset_selected: bool | None = None
    role: StudyRole
    assignee_user_id: UUID | None = None
    assignee_display_name: str | None = None
    status: TaskStatus
    task_stage: str
    task_step: TaskStep
    due_at: datetime | None = None
    opened_at: datetime | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    locked_at: datetime | None = None
    case_status: CaseStatus
    participant_count: int = 0
    assignment_attention_state: str = "clear"
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | None = None
    in_admin_queue: bool = False
    queue_reason: AssignmentQueueReason | None = None
    queue_entered_at: datetime | None = None
    has_protocol_deviation: bool = False
    lifecycle: Any | None = None


class AdminTaskWorkspaceSummary(APIModel):
    open_count: int = 0
    locked_count: int = 0
    needs_reassignment_count: int = 0
    overdue_count: int = 0


class AdminTaskWorkspaceMatrixCell(APIModel):
    rater_user_id: UUID
    rater_display_name: str
    role: StudyRole
    total_count: int = 0
    assigned_count: int = 0
    in_progress_count: int = 0
    completed_count: int = 0
    needs_reassignment_count: int = 0
    overdue_count: int = 0


class AdminTaskWorkspaceRaterSummary(APIModel):
    user_id: UUID
    display_name: str
    total_count: int = 0
    assigned_count: int = 0
    in_progress_count: int = 0
    completed_count: int = 0
    needs_reassignment_count: int = 0
    overdue_count: int = 0


class AdminTaskWorkspaceTaskSummary(APIModel):
    role: StudyRole
    label: str
    total_count: int = 0
    assigned_count: int = 0
    in_progress_count: int = 0
    completed_count: int = 0
    needs_reassignment_count: int = 0
    overdue_count: int = 0


class AdminTaskWorkspaceFilterOptions(APIModel):
    blocks: list[AdminFilterOption] = Field(default_factory=list)
    raters: list[AdminFilterOption] = Field(default_factory=list)
    statuses: list[AdminFilterOption] = Field(default_factory=list)
    task_stages: list[AdminFilterOption] = Field(default_factory=list)
    roles: list[AdminFilterOption] = Field(default_factory=list)
    assignment_attention_states: list[AdminFilterOption] = Field(default_factory=list)


class AdminTaskWorkspacePageResponse(APIModel):
    summary: AdminTaskWorkspaceSummary
    items: list[AdminTaskWorkspaceTaskRow] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    matrix_cells: list[AdminTaskWorkspaceMatrixCell] = Field(default_factory=list)
    rater_summaries: list[AdminTaskWorkspaceRaterSummary] = Field(default_factory=list)
    task_summaries: list[AdminTaskWorkspaceTaskSummary] = Field(default_factory=list)
    filter_options: AdminTaskWorkspaceFilterOptions = Field(
        default_factory=AdminTaskWorkspaceFilterOptions
    )


class AdminCaseExplorerFilterOptions(APIModel):
    blocks: list[AdminFilterOption] = Field(default_factory=list)
    block_phases: list[AdminFilterOption] = Field(default_factory=list)
    specialties: list[AdminFilterOption] = Field(default_factory=list)
    case_statuses: list[AdminFilterOption] = Field(default_factory=list)
    task_statuses_by_role: dict[str, list[AdminFilterOption]] = Field(default_factory=dict)
    assignees_by_role: dict[str, list[AdminFilterOption]] = Field(default_factory=dict)


class AdminCaseExplorerStageCount(APIModel):
    key: str
    label: str
    count: int


class AdminCaseExplorerBlockContext(APIModel):
    block_id: UUID
    display_label: str
    start_at: datetime
    end_at: datetime
    phase: BlockStatus
    phase_key: str
    phase_label: str


class AdminCaseExplorerSummary(APIModel):
    total_cases: int = 0
    subset_cases: int = 0
    task_stage_counts: list[AdminCaseExplorerStageCount] = Field(default_factory=list)
    block_context: AdminCaseExplorerBlockContext | None = None


class AdminCaseExplorerPageResponse(APIModel):
    items: list[AdminCaseRow] = Field(default_factory=list)
    total: int
    page: int
    page_size: int
    summary: AdminCaseExplorerSummary = Field(default_factory=AdminCaseExplorerSummary)
    filter_options: AdminCaseExplorerFilterOptions = Field(
        default_factory=AdminCaseExplorerFilterOptions
    )


class AdminDashboardAnalyticsResponse(APIModel):
    completed_task_series: AdminTaskCompletionSeries
    workflow_case_progress: list[AdminWorkflowCaseProgressPoint] = Field(default_factory=list)


class BulkReleasePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: list[ReleasePreviewTarget] = Field(min_length=1)


class BulkReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: list[ReleaseCommandTarget] = Field(min_length=1)
    reason: RequiredReason


class BulkReleasePreviewResponse(APIModel):
    model_config = ConfigDict(extra="forbid")

    release_actions: list[SecondaryWorkflowReleaseAction] = Field(default_factory=list)
    command_targets: list[ReleaseCommandTarget] = Field(default_factory=list)
    affected_tasks: list[ReleasePreviewTaskSummary] = Field(default_factory=list)
    affected_assignments: list[ReleasePreviewAssignmentSummary] = Field(default_factory=list)
    affected_task_count: int
    affected_assignment_count: int
    restriction_effects: SecondaryWorkflowRestrictionEffects
    started_work: bool = False
    requires_destructive_confirmation: bool = False


class AdminCaseTimelineEvent(APIModel):
    id: str
    source: str
    event_type: str
    occurred_at: datetime
    actor_user_id: UUID | None = None
    actor_display_name: str | None = None
    role: StudyRole | None = None
    title: str
    details: list[str] = Field(default_factory=list)


class AdminCaseTimelineResponse(APIModel):
    case_id: str
    case_uuid: UUID
    case_display_name: str
    events: list[AdminCaseTimelineEvent] = Field(default_factory=list)


class AdminDashboardIntakeAuditSummary(APIModel):
    event_type: str
    occurred_at: datetime
    actor_user_id: UUID | None = None
    actor_display_name: str | None = None
    source: str | None = None
    reason: str | None = None


class AdminDashboardAssignmentPreviewStatus(APIModel):
    generated_at: datetime | None = None
    is_stale: bool = False
    ready_count: int = 0
    blocked_count: int = 0


class AdminDashboardFutureAutoCreatedIntakeDefault(APIModel):
    intake_enabled: bool = False


class AdminDashboardPhaseFocus(APIModel):
    current_phase_1_block: BlockSummary | None = None
    assignment_preview_block: BlockSummary | None = None
    phase_2_focus_block: BlockSummary | None = None
    current_phase_1_intake_audit: AdminDashboardIntakeAuditSummary | None = None
    assignment_preview_status: AdminDashboardAssignmentPreviewStatus | None = None
    future_auto_created_block_intake_default: AdminDashboardFutureAutoCreatedIntakeDefault = Field(
        default_factory=AdminDashboardFutureAutoCreatedIntakeDefault
    )


class AdminDashboardSummary(APIModel):
    anes_a_intake: AnesAIntakeStatus = Field(default_factory=AnesAIntakeStatus)
    overview: dict[str, Any]
    operations: dict[str, Any]
    completion: dict[str, Any]
    data_quality: dict[str, Any]
    export_health: dict[str, Any]
    phase_focus: AdminDashboardPhaseFocus = Field(default_factory=AdminDashboardPhaseFocus)


__all__ = [
    "AdminCaseExplorerBlockContext",
    "AdminCaseExplorerFilterOptions",
    "AdminCaseExplorerPageResponse",
    "AdminCaseExplorerStageCount",
    "AdminCaseExplorerSummary",
    "AdminCaseRow",
    "AdminCaseTaskCellSummary",
    "AdminCaseTimelineEvent",
    "AdminCaseTimelineResponse",
    "AdminDashboardAnalyticsResponse",
    "AdminDashboardAssignmentPreviewStatus",
    "AdminDashboardFutureAutoCreatedIntakeDefault",
    "AdminDashboardIntakeAuditSummary",
    "AdminDashboardPhaseFocus",
    "AdminDashboardSummary",
    "AdminFilterOption",
    "AdminTaskWorkspaceFilterOptions",
    "AdminTaskWorkspaceMatrixCell",
    "AdminTaskWorkspacePageResponse",
    "AdminTaskWorkspaceRaterSummary",
    "AdminTaskWorkspaceSummary",
    "AdminTaskWorkspaceTaskRow",
    "AdminTaskWorkspaceTaskSummary",
    "AssignmentPreviewCandidateUser",
    "AssignmentPreviewDraftSummary",
    "AssignmentPreviewRecomputeRequest",
    "AssignmentPreviewResponse",
    "AssignmentPreviewTaskRow",
    "BlockPreviewCandidateUser",
    "BlockPreviewCaseRow",
    "BlockPreviewPredictedAssignmentRow",
    "BlockPreviewResponse",
    "BlockPreviewUnassignableCaseRow",
    "BlockIntakeAuditEntry",
    "BlockIntakeAuditHistoryResponse",
    "BlockReadinessCaseRow",
    "BlockReadinessResponse",
    "BlockReadinessSummary",
    "BulkReleasePreviewRequest",
    "BulkReleasePreviewResponse",
    "BulkReleaseRequest",
    "CorrectionRequest",
    "CorrectionResponse",
    "ReleaseCommandTarget",
    "ReleasePreviewAssignmentSummary",
    "ReleasePreviewRequest",
    "ReleasePreviewResponse",
    "ReleasePreviewTaskSummary",
    "ReleasePreviewTarget",
    "ReleaseTaskRequest",
    "SecondaryWorkflowRestrictionEffects",
]
