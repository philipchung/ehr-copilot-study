"""Operations, blocks, reporting, runtime, and export schemas."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from study_app.constants import DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
from study_app.models import (
    BlockStatus,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    JobStatus,
    NotificationSeverity,
    RuntimeSettings,
    StudyRole,
    TaskStatus,
    TaskStep,
)
from study_app.schemas_shared import APIModel, OptionalReason, RequiredReason
from study_app.schemas_workflow import AnesAIntakeStatus


class BlockCreateOrUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str
    display_label: str
    start_at: datetime
    end_at: datetime
    close_grace_minutes: int = DEFAULT_BLOCK_CLOSE_GRACE_MINUTES


class AnesAIntakeControlUpdateRequest(BaseModel):
    intake_enabled: bool
    reason: RequiredReason


class AdminTaskActionCounts(APIModel):
    needs_reassignment: int = 0
    assignment_concern_escalated: int = 0
    protocol_deviation: int = 0


class BlockSummary(APIModel):
    id: UUID
    block_id: str
    display_label: str
    start_at: datetime
    end_at: datetime
    intake_enabled: bool
    close_grace_minutes: int
    phase: BlockStatus
    preview_generated_at: datetime | None = None
    preview_is_stale: bool = False
    preview_finalized_case_count: int = 0
    preview_unassignable_count: int = 0
    preview_warning_count: int = 0
    preview_source_block_updated_at: datetime | None = None
    accepted_version_count: int = 0
    latest_accepted_at: datetime | None = None
    live_version_published_at: datetime | None = None
    has_unpublished_accepted_version: bool = False
    live_view_available: bool = False
    draft_view_available: bool = False
    default_view_mode: str = "live"
    live_admin_intervention_count: int = 0
    live_admin_action_counts: AdminTaskActionCounts = Field(default_factory=AdminTaskActionCounts)


class AnesAIntakeControlResponse(APIModel):
    intake_enabled: bool
    current_block: BlockSummary | None = None
    anes_a_intake: AnesAIntakeStatus = Field(default_factory=AnesAIntakeStatus)
    future_auto_created_blocks_intake_enabled: bool
    runtime_updated_at: datetime


class AdminTaskCompletionSeriesBucket(APIModel):
    label: str
    start_at: datetime | None = None
    end_at: datetime | None = None
    block_id: UUID | None = None
    tasks: dict[str, int] = Field(default_factory=dict)
    total: int = 0


class AdminTaskCompletionSeries(APIModel):
    daily_28d: list[AdminTaskCompletionSeriesBucket] = Field(default_factory=list)
    by_block_8: list[AdminTaskCompletionSeriesBucket] = Field(default_factory=list)


class StudyProgressTaskCompletionSeries(APIModel):
    daily: list[AdminTaskCompletionSeriesBucket] = Field(default_factory=list)
    by_block_8: list[AdminTaskCompletionSeriesBucket] = Field(default_factory=list)


class AdminWorkflowCaseProgressPoint(APIModel):
    workflow_role: StudyRole
    component_label: str
    workflow_label: str
    assigned_count: int
    completed_count: int


class RaterSpecialtyCountsByBlockBucket(APIModel):
    block_id: UUID
    label: str
    start_at: datetime
    end_at: datetime
    specialty_counts: dict[str, int] = Field(default_factory=dict)
    total: int = 0


class StudyProgressSnapshot(APIModel):
    total_case_count: int
    phase_1_completed_case_count: int
    phase_1_in_progress_case_count: int
    phase_2_completed_case_count: int
    phase_2_in_progress_case_count: int


class StudyProgressStatusBucket(APIModel):
    key: str
    label: str
    count: int


class StudyProgressRow(APIModel):
    key: str
    label: str
    subtitle: str
    completed_case_count: int
    goal_case_count: int
    status_buckets: list[StudyProgressStatusBucket] = Field(default_factory=list)


class StudyProgressSpecialtyDistribution(APIModel):
    specialty_counts: dict[str, int] = Field(default_factory=dict)
    specialty_counts_by_block: list[RaterSpecialtyCountsByBlockBucket] = Field(default_factory=list)


class StudyProgressSpecialtyDistributionModes(APIModel):
    all_cases: StudyProgressSpecialtyDistribution = Field(
        default_factory=StudyProgressSpecialtyDistribution
    )
    subset_cases: StudyProgressSpecialtyDistribution = Field(
        default_factory=StudyProgressSpecialtyDistribution
    )


class StudyProgressOverviewResponse(APIModel):
    study_snapshot: StudyProgressSnapshot
    completed_task_series: StudyProgressTaskCompletionSeries
    anes_a_workflow_progress: StudyProgressRow
    study_component_progress: list[StudyProgressRow] = Field(default_factory=list)
    specialty_distribution: StudyProgressSpecialtyDistributionModes = Field(
        default_factory=StudyProgressSpecialtyDistributionModes
    )


class CompletedCasesByRaterRow(APIModel):
    user_id: UUID
    username: str | None = None
    display_name: str | None = None
    anes_a_completed_case_count: int = 0
    anes_b_completed_case_count: int = 0
    anes_c_completed_case_count: int = 0
    anes_d_completed_case_count: int = 0
    total_completed_case_count: int = 0
    anes_a_correction_count: int = 0
    anes_b_correction_count: int = 0
    anes_c_correction_count: int = 0
    anes_d_correction_count: int = 0
    total_correction_count: int = 0


class CompletedCasesByRaterReportResponse(APIModel):
    rows: list[CompletedCasesByRaterRow] = Field(default_factory=list)


class PendingCasesByRaterRow(APIModel):
    user_id: UUID
    username: str | None = None
    display_name: str | None = None
    anes_a_pending_case_count: int = 0
    anes_b_pending_case_count: int = 0
    anes_c_pending_case_count: int = 0
    anes_d_pending_case_count: int = 0
    total_pending_case_count: int = 0


class PendingCasesByRaterReportResponse(APIModel):
    rows: list[PendingCasesByRaterRow] = Field(default_factory=list)


class RaterDashboardCount(APIModel):
    completed: int
    pending: int
    overdue: int


class RaterDashboardCountSet(APIModel):
    A: RaterDashboardCount
    B: RaterDashboardCount
    C: RaterDashboardCount
    D: RaterDashboardCount
    total: RaterDashboardCount


class RaterDashboardBlockRow(APIModel):
    id: UUID
    block_id: str
    display_label: str
    start_at: datetime
    end_at: datetime
    intake_enabled: bool
    phase: BlockStatus
    is_current_block: bool = False
    pending_correction_count: int = 0
    counts: RaterDashboardCountSet


class RaterDashboardTaskItem(APIModel):
    task_id: str
    task_uuid: UUID
    case_id: str
    case_uuid: UUID
    case_display_name: str
    subset_selected: bool | None
    workstream_id: str
    workflow_step_id: str
    role: StudyRole
    status: TaskStatus
    task_step: TaskStep
    work_kind: str = "standard"
    correction_request_id: UUID | None = None


class RaterPersonalGoalProgressItem(APIModel):
    workflow_role: StudyRole
    label: str
    completed_case_count: int
    goal_case_count: int
    remaining_case_count: int
    goal_met: bool
    is_disabled: bool = False


class RaterPersonalGoalProgressSummary(APIModel):
    roles: list[RaterPersonalGoalProgressItem] = Field(default_factory=list)
    total_completed_case_count: int
    total_goal_case_count: int
    total_remaining_case_count: int
    total_goal_met: bool


class RaterDashboardResponse(APIModel):
    anes_a_intake: AnesAIntakeStatus = Field(default_factory=AnesAIntakeStatus)
    selected_block_id: UUID | None = None
    personal_goal_progress: RaterPersonalGoalProgressSummary
    blocks: list[RaterDashboardBlockRow] = Field(default_factory=list)
    overall_totals: RaterDashboardCountSet
    pending_tasks: list[RaterDashboardTaskItem] = Field(default_factory=list)
    completed_tasks: list[RaterDashboardTaskItem] = Field(default_factory=list)


class JobSummary(APIModel):
    id: UUID
    job_type: str
    status: JobStatus
    scheduled_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_text: str | None


class RaterStatusEmailQueueResponse(APIModel):
    delivery_count: int
    created_count: int
    existing_count: int
    reactivated_count: int
    job: JobSummary | None = None


class ExportRunSummary(APIModel):
    id: UUID
    export_type: str
    status: ExportRunStatus
    persistence_target: ExportRunPersistenceTarget
    artifact_path: str | None
    content_hash: str
    size_bytes: int
    previous_export_run_id: UUID | None
    created_at: datetime
    error_text: str | None = None


class ExportRunPageResponse(APIModel):
    items: list[ExportRunSummary]
    total: int
    page: int
    page_size: int


OperationsFeedOutputStatus = Literal["succeeded", "skipped", "failed"]
OperationsFeedStatus = Literal["pending", "running", "succeeded", "skipped", "failed"]


class OperationsFeedOutput(APIModel):
    id: UUID
    output_type: str
    status: OperationsFeedOutputStatus
    persistence_target: ExportRunPersistenceTarget
    artifact_path: str | None = None
    content_hash: str | None = None
    size_bytes: int | None = None
    previous_output_id: UUID | None = None
    error_text: str | None = None


class OperationsFeedItem(APIModel):
    row_key: str
    id: UUID
    job_type: str
    status: OperationsFeedStatus
    occurred_at: datetime
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    source: str | None = None
    error_text: str | None = None
    payload_json: dict[str, Any] | None = None
    outputs: list[OperationsFeedOutput] = Field(default_factory=list)
    output_count: int = 0
    output_summary: str | None = None
    is_legacy: bool = False


class OperationsFeedFilterOptions(APIModel):
    job_types: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class OperationsFeedPageResponse(APIModel):
    items: list[OperationsFeedItem]
    total: int
    page: int
    page_size: int
    filter_options: OperationsFeedFilterOptions = Field(default_factory=OperationsFeedFilterOptions)


class RuntimeSettingsSummary(APIModel):
    id: UUID
    scheduler_enabled: bool
    auto_overdue_scan_enabled: bool
    auto_nightly_exports_enabled: bool
    auto_pg_dump_enabled: bool
    auto_rater_status_emails_enabled: bool
    study_goal_email_notifications_enabled: bool
    overdue_scan_interval_minutes: int
    nightly_exports_time_local: str
    nightly_pg_dump_time_local: str
    primary_export_dir: str | None
    secondary_export_dir: str | None
    backup_dir: str | None
    secondary_backup_dir: str | None
    effective_primary_export_dir: str
    effective_secondary_export_dir: str | None
    effective_backup_dir: str
    effective_secondary_backup_dir: str | None
    json_export_enabled: bool
    jsonl_export_enabled: bool
    csv_export_enabled: bool
    parquet_export_enabled: bool
    pg_dump_enabled: bool
    rater_correction_ui_enabled: bool
    rater_correction_open_enabled: bool
    component_1_goal_cases: int
    component_2_goal_cases: int
    component_3_goal_cases: int
    component_4_goal_cases: int
    personal_goal_anes_a_cases: int
    personal_goal_anes_b_cases: int
    personal_goal_anes_c_cases: int
    personal_goal_anes_d_cases: int
    anes_a_goal_pause_goal_cases: int | None
    updated_at: datetime


def _validate_runtime_local_clock(value: str) -> str:
    if len(value) != 5 or value[2] != ":":
        raise ValueError("Time must use HH:MM format.")
    hour_text, minute_text = value.split(":", 1)
    if not (hour_text.isdigit() and minute_text.isdigit()):
        raise ValueError("Time must use HH:MM format.")
    hour = int(hour_text)
    minute = int(minute_text)
    if hour not in range(24) or minute not in range(60):
        raise ValueError("Time must be a valid 24-hour clock value.")
    return f"{hour:02d}:{minute:02d}"


def _normalize_runtime_settings_path(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    candidate = Path(trimmed).expanduser()
    if not candidate.is_absolute():
        raise ValueError("Path must be absolute.")
    return str(candidate)


def _sanitize_runtime_local_clock(value: str | None, *, field_name: str) -> str:
    fallback = str(RuntimeSettings.model_fields[field_name].default)
    if value is None:
        return fallback
    try:
        return _validate_runtime_local_clock(value)
    except (TypeError, ValueError):
        return fallback


class RuntimeSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduler_enabled: bool | None = None
    auto_overdue_scan_enabled: bool | None = None
    auto_nightly_exports_enabled: bool | None = None
    auto_pg_dump_enabled: bool | None = None
    auto_rater_status_emails_enabled: bool | None = None
    study_goal_email_notifications_enabled: bool | None = None
    overdue_scan_interval_minutes: int | None = Field(default=None, ge=5)
    nightly_exports_time_local: str | None = None
    nightly_pg_dump_time_local: str | None = None
    primary_export_dir: str | None = None
    backup_dir: str | None = None
    secondary_export_dir: str | None = None
    secondary_backup_dir: str | None = None
    json_export_enabled: bool | None = None
    jsonl_export_enabled: bool | None = None
    csv_export_enabled: bool | None = None
    parquet_export_enabled: bool | None = None
    pg_dump_enabled: bool | None = None
    component_1_goal_cases: int | None = Field(default=None, ge=1)
    component_2_goal_cases: int | None = Field(default=None, ge=1)
    component_3_goal_cases: int | None = Field(default=None, ge=1)
    component_4_goal_cases: int | None = Field(default=None, ge=1)
    personal_goal_anes_a_cases: int | None = Field(default=None, ge=0)
    personal_goal_anes_b_cases: int | None = Field(default=None, ge=0)
    personal_goal_anes_c_cases: int | None = Field(default=None, ge=0)
    personal_goal_anes_d_cases: int | None = Field(default=None, ge=0)
    expected_updated_at: datetime
    reason: OptionalReason = None

    @field_validator(
        "scheduler_enabled",
        "auto_overdue_scan_enabled",
        "auto_nightly_exports_enabled",
        "auto_pg_dump_enabled",
        "auto_rater_status_emails_enabled",
        "study_goal_email_notifications_enabled",
        "overdue_scan_interval_minutes",
        "nightly_exports_time_local",
        "nightly_pg_dump_time_local",
        "json_export_enabled",
        "jsonl_export_enabled",
        "csv_export_enabled",
        "parquet_export_enabled",
        "pg_dump_enabled",
        "component_1_goal_cases",
        "component_2_goal_cases",
        "component_3_goal_cases",
        "component_4_goal_cases",
        "personal_goal_anes_a_cases",
        "personal_goal_anes_b_cases",
        "personal_goal_anes_c_cases",
        "personal_goal_anes_d_cases",
        "expected_updated_at",
        mode="before",
    )
    @classmethod
    def reject_explicit_null_for_non_nullable_fields(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Field may not be null; omit it to leave unchanged.")
        return value

    @field_validator("nightly_exports_time_local", "nightly_pg_dump_time_local")
    @classmethod
    def validate_runtime_local_clock(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_runtime_local_clock(value)

    @field_validator(
        "primary_export_dir",
        "backup_dir",
        "secondary_export_dir",
        "secondary_backup_dir",
        mode="before",
    )
    @classmethod
    def validate_runtime_settings_paths(cls, value: str | None) -> str | None:
        return _normalize_runtime_settings_path(value)


class ScheduledOperationStatusSummary(APIModel):
    job_type: str
    label: str
    enabled: bool
    last_status: str | None
    last_run_at: datetime | None
    last_error: str | None
    next_run_at: datetime | None


class RuntimeSettingsResponse(APIModel):
    settings: RuntimeSettingsSummary
    operations: list[ScheduledOperationStatusSummary] = Field(default_factory=list)


class StudyClockSummary(APIModel):
    available: bool
    active: bool
    timezone: str
    real_now_utc: datetime
    effective_now_utc: datetime
    override_utc: datetime | None
    last_changed_at_real_utc: datetime | None
    last_changed_by_user_id: UUID | None
    last_changed_by_display_name: str | None


class StudyClockReconciliationSummary(APIModel):
    closed_blocks: int = 0
    created_blocks: int = 0
    warned_tasks: int = 0
    escalated_tasks: int = 0
    escalated_assignment_concerns: int = 0


class StudyClockResponse(APIModel):
    clock: StudyClockSummary
    reconciliation: StudyClockReconciliationSummary = Field(
        default_factory=StudyClockReconciliationSummary
    )


class StudyClockUpdateRequest(BaseModel):
    override_utc: datetime
    reason: OptionalReason = None


class StudyClockAdvanceRequest(BaseModel):
    minutes: int = Field(gt=0)
    reason: OptionalReason = None


class StudyClockResetRequest(BaseModel):
    reason: OptionalReason = None


class PathWriteTestRequest(BaseModel):
    path: str


class PathWriteTestResponse(APIModel):
    ok: bool
    detail: str


class AdminNotificationSummary(APIModel):
    id: UUID
    severity: NotificationSeverity
    category: str
    fingerprint: str | None
    title: str
    message: str
    action_path: str | None
    entity_type: str | None
    entity_id: str | None
    occurrence_count: int
    last_occurred_at: datetime
    created_at: datetime
    read_at: datetime | None
    dismissed_at: datetime | None


class NotificationBulkActionRequest(BaseModel):
    ids: list[UUID] = Field(default_factory=list)


class NotificationBulkActionResponse(APIModel):
    updated_count: int
    ids: list[UUID] = Field(default_factory=list)


def build_runtime_settings_summary(
    runtime: RuntimeSettings,
    *,
    effective_primary_export_dir: str,
    effective_secondary_export_dir: str | None,
    effective_backup_dir: str,
    effective_secondary_backup_dir: str | None,
    rater_correction_ui_enabled: bool = False,
    rater_correction_open_enabled: bool = False,
) -> RuntimeSettingsSummary:
    return RuntimeSettingsSummary(
        id=runtime.id,
        scheduler_enabled=runtime.scheduler_enabled,
        auto_overdue_scan_enabled=runtime.auto_overdue_scan_enabled,
        auto_nightly_exports_enabled=runtime.auto_nightly_exports_enabled,
        auto_pg_dump_enabled=runtime.auto_pg_dump_enabled,
        auto_rater_status_emails_enabled=runtime.auto_rater_status_emails_enabled,
        study_goal_email_notifications_enabled=runtime.study_goal_email_notifications_enabled,
        overdue_scan_interval_minutes=runtime.overdue_scan_interval_minutes,
        nightly_exports_time_local=_sanitize_runtime_local_clock(
            runtime.nightly_exports_time_local,
            field_name="nightly_exports_time_local",
        ),
        nightly_pg_dump_time_local=_sanitize_runtime_local_clock(
            runtime.nightly_pg_dump_time_local,
            field_name="nightly_pg_dump_time_local",
        ),
        primary_export_dir=runtime.primary_export_dir or None,
        secondary_export_dir=runtime.secondary_export_dir,
        backup_dir=runtime.backup_dir or None,
        secondary_backup_dir=runtime.secondary_backup_dir,
        effective_primary_export_dir=effective_primary_export_dir,
        effective_secondary_export_dir=effective_secondary_export_dir,
        effective_backup_dir=effective_backup_dir,
        effective_secondary_backup_dir=effective_secondary_backup_dir,
        json_export_enabled=runtime.json_export_enabled,
        jsonl_export_enabled=runtime.jsonl_export_enabled,
        csv_export_enabled=runtime.csv_export_enabled,
        parquet_export_enabled=runtime.parquet_export_enabled,
        pg_dump_enabled=runtime.pg_dump_enabled,
        rater_correction_ui_enabled=rater_correction_ui_enabled,
        rater_correction_open_enabled=rater_correction_open_enabled,
        component_1_goal_cases=runtime.component_1_goal_cases,
        component_2_goal_cases=runtime.component_2_goal_cases,
        component_3_goal_cases=runtime.component_3_goal_cases,
        component_4_goal_cases=runtime.component_4_goal_cases,
        personal_goal_anes_a_cases=runtime.personal_goal_anes_a_cases,
        personal_goal_anes_b_cases=runtime.personal_goal_anes_b_cases,
        personal_goal_anes_c_cases=runtime.personal_goal_anes_c_cases,
        personal_goal_anes_d_cases=runtime.personal_goal_anes_d_cases,
        anes_a_goal_pause_goal_cases=runtime.anes_a_goal_pause_goal_cases,
        updated_at=runtime.updated_at,
    )


__all__ = [
    "AdminNotificationSummary",
    "AdminTaskCompletionSeries",
    "AdminTaskCompletionSeriesBucket",
    "AdminWorkflowCaseProgressPoint",
    "AnesAIntakeControlResponse",
    "AnesAIntakeControlUpdateRequest",
    "BlockCreateOrUpdateRequest",
    "BlockSummary",
    "CompletedCasesByRaterReportResponse",
    "CompletedCasesByRaterRow",
    "ExportRunPageResponse",
    "ExportRunSummary",
    "JobSummary",
    "NotificationBulkActionRequest",
    "NotificationBulkActionResponse",
    "OperationsFeedFilterOptions",
    "OperationsFeedItem",
    "OperationsFeedOutput",
    "OperationsFeedPageResponse",
    "PendingCasesByRaterReportResponse",
    "PendingCasesByRaterRow",
    "PathWriteTestRequest",
    "PathWriteTestResponse",
    "RaterDashboardBlockRow",
    "RaterDashboardCount",
    "RaterDashboardCountSet",
    "RaterStatusEmailQueueResponse",
    "RaterPersonalGoalProgressItem",
    "RaterPersonalGoalProgressSummary",
    "RaterDashboardResponse",
    "RaterDashboardTaskItem",
    "RaterSpecialtyCountsByBlockBucket",
    "RuntimeSettingsResponse",
    "RuntimeSettingsSummary",
    "RuntimeSettingsUpdateRequest",
    "ScheduledOperationStatusSummary",
    "StudyClockAdvanceRequest",
    "StudyClockReconciliationSummary",
    "StudyClockResetRequest",
    "StudyClockResponse",
    "StudyClockSummary",
    "StudyClockUpdateRequest",
    "StudyProgressOverviewResponse",
    "StudyProgressRow",
    "StudyProgressSnapshot",
    "StudyProgressSpecialtyDistribution",
    "StudyProgressSpecialtyDistributionModes",
    "StudyProgressStatusBucket",
    "StudyProgressTaskCompletionSeries",
    "build_runtime_settings_summary",
]
