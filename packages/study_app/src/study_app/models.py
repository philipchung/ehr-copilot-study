"""SQLModel entities and enums for the study app."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    FetchedValue,
    Index,
    MetaData,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import registry
from sqlalchemy.types import JSON, BigInteger, Date, DateTime, Integer, String, Text
from sqlmodel import Field, SQLModel

from study_app.constants import (
    DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
    DEFAULT_COMPONENT_1_GOAL_CASES,
    DEFAULT_COMPONENT_2_GOAL_CASES,
    DEFAULT_COMPONENT_3_GOAL_CASES,
    DEFAULT_COMPONENT_4_GOAL_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_A_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_B_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_C_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_D_CASES,
)


def utcnow() -> datetime:
    return datetime.now(UTC)


study_app_registry = registry(metadata=MetaData())


class StudyAppModel(SQLModel, registry=study_app_registry):
    pass


def _require_constructed_field(value: Any, *, model_name: str, field_name: str) -> None:
    if value is None:
        raise ValueError(f"{model_name}.{field_name} is required.")


class UserRole(StrEnum):
    RATER = "rater"
    ADMIN = "admin"


class StudyRole(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class RaterService(StrEnum):
    OR = "OR"
    INPATIENT_PREOP_SERVICE = "inpatient_preop_service"


class BlockStatus(StrEnum):
    PHASE_1_ACTIVE = "phase_1_active"
    PHASE_2_QUEUE = "phase_2_queue"
    PHASE_2_ACTIVE = "phase_2_active"
    COMPLETE = "complete"


class CaseStatus(StrEnum):
    CASE_PHASE_1_ACTIVE = "case_phase_1_active"
    CASE_PHASE_1_READY = "case_phase_1_ready"
    CASE_PHASE_2_ACTIVE = "case_phase_2_active"
    CASE_COMPLETE = "case_complete"
    CASE_VOID = "case_void"


class CaseClassification(StrEnum):
    OUTPATIENT_ELECTIVE = "outpatient_elective"
    INPATIENT_URGENT = "inpatient_urgent"


class TaskStatus(StrEnum):
    TASK_ASSIGNED = "task_assigned"
    TASK_IN_PROGRESS = "task_in_progress"
    TASK_OVERDUE_WARNING = "task_overdue_warning"
    TASK_OVERDUE_ESCALATED = "task_overdue_escalated"
    TASK_NEEDS_REASSIGNMENT = "task_needs_reassignment"
    TASK_LOCKED = "task_locked"
    TASK_SUPERSEDED = "task_superseded"


class TaskReleaseEligibilityReasonCode(StrEnum):
    BAD_REQUEST = "bad_request"
    CONFLICT = "conflict"
    INVARIANT = "invariant"
    PERMISSION_DENIED = "permission_denied"
    REASON_REQUIRED = "reason_required"
    UNSUPPORTED_REASON = "unsupported_reason"
    UNSUPPORTED_ROLE = "unsupported_role"
    TASK_TERMINAL = "task_terminal"
    TASK_NOT_ASSIGNED = "task_not_assigned"
    ASSIGNMENT_CONCERN_MISSING = "assignment_concern_missing"
    ASSIGNMENT_CONCERN_MISMATCH = "assignment_concern_mismatch"
    ASSIGNMENT_CONCERN_RESOLVED = "assignment_concern_resolved"
    ASSIGNMENT_CONCERN_INACTIVE = "assignment_concern_inactive"
    ACTOR_REQUIRED = "actor_required"
    ASSIGNMENT_CONCERN_NOT_ESCALATED = "assignment_concern_not_escalated"
    CASE_MISSING = "case_missing"
    ASSIGNMENT_CONCERN_REQUIRED = "assignment_concern_required"
    ASSIGNMENT_CONCERN_ACTIVE = "assignment_concern_active"
    OWNERSHIP_INCONSISTENT = "ownership_inconsistent"
    ASSIGNMENT_MISSING = "assignment_missing"
    ASSIGNEE_MISSING = "assignee_missing"
    TASK_MISSING = "task_missing"
    RESTRICTION_PLAN_INCOMPLETE = "restriction_plan_incomplete"
    DUPLICATE_TASK = "duplicate_task"


class TaskStep(StrEnum):
    TASK_STARTED = "task_started"
    MANUAL_CHART_REVIEW = "manual_chart_review"
    INITIAL_PLAN = "initial_plan"
    CHAT_EHR_CHART_REVIEW = "chat_ehr_chart_review"
    UPDATED_PLAN = "updated_plan"
    PLAN = "plan"
    UTILITY_QUESTIONNAIRE = "utility_questionnaire"
    EFFICIENCY_QUESTIONNAIRE = "efficiency_questionnaire"
    SUBMITTED = "submitted"


class TaskWorkArtifactStatus(StrEnum):
    ACTIVE = "active"
    RELEASED = "released"
    SUBMITTED = "submitted"
    LOCKED = "locked"
    ABANDONED = "abandoned"
    SUPERSEDED = "superseded"


class TaskWorkKind(StrEnum):
    STANDARD = "standard"
    RATER_CORRECTION = "rater_correction"


class TaskCorrectionStatus(StrEnum):
    OPEN = "correction_open"
    SUBMITTED = "correction_submitted"
    CANCELED = "correction_canceled"


class TaskTimerState(StrEnum):
    NOT_STARTED = "not_started"
    RUNNING = "running"
    PAUSED = "paused"


class TaskTimingEvidenceContract(StrEnum):
    STRICT = "strict"
    LEGACY_EXPORTED_SERVER_START_V1 = "legacy_exported_server_start_v1"
    LEGACY_SERVER_START_ACCEPTED_V1 = "legacy_server_start_accepted_v1"


class TerminalWorkflowCommandStatus(StrEnum):
    RECEIVED = "received"
    RUNNING = "running"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"
    ABANDONED = "abandoned"


class AssignmentOwnershipEndReason(StrEnum):
    RELEASED = "released"
    SUBMITTED = "submitted"
    LOCKED = "locked"
    SUPERSEDED = "superseded"
    VOIDED = "voided"
    ADMIN_CORRECTION = "admin_correction"


class AssignmentKind(StrEnum):
    STANDARD = "standard"
    RATER_CORRECTION = "rater_correction"


class WorkflowStepKey(StrEnum):
    MANUAL_CHART_REVIEW = "manual_chart_review"
    INITIAL_PLAN = "initial_plan"
    CHAT_EHR_CHART_REVIEW = "chat_ehr_chart_review"
    UPDATED_PLAN = "updated_plan"
    PLAN = "plan"
    UTILITY_QUESTIONNAIRE = "utility_questionnaire"
    EFFICIENCY_QUESTIONNAIRE = "efficiency_questionnaire"
    SUBMITTED = "submitted"


class AdminTaskActionStatus(StrEnum):
    NONE = "none"
    NEEDS_REASSIGNMENT = "needs_reassignment"
    ASSIGNMENT_CONCERN_ESCALATED = "assignment_concern_escalated"
    PROTOCOL_DEVIATION = "protocol_deviation"


class AdminCaseActionStatus(StrEnum):
    NONE = "none"
    NEEDS_REASSIGNMENT = "needs_reassignment"
    ASSIGNMENT_CONCERN_ESCALATED = "assignment_concern_escalated"
    PROTOCOL_DEVIATION = "protocol_deviation"
    MULTIPLE = "multiple"


class ReviewerEligibilityStatus(StrEnum):
    PENDING = "pending"
    ATTESTED_ELIGIBLE = "attested_eligible"
    DECLINED_PRIOR_CARE = "declined_prior_care"
    DECLINED_INSUFFICIENT_EXPERTISE = "declined_insufficient_expertise"


class ReviewerAssignmentConcernKind(StrEnum):
    PRIOR_CARE_CONFLICT = "prior_care_conflict"
    INSUFFICIENT_EXPERTISE = "insufficient_expertise"


class ReviewerAssignmentConcernStatus(StrEnum):
    PENDING_REVIEWER_RESPONSE = "pending_reviewer_response"
    ESCALATED_TO_ADMIN = "escalated_to_admin"
    REVIEWER_CONFIRMED_CONCERN = "reviewer_confirmed_concern"
    REVIEWER_REAFFIRMED_ELIGIBLE = "reviewer_reaffirmed_eligible"
    ADMIN_RELEASED_TASK = "admin_released_task"
    ADMIN_OVERRIDDEN_KEEP = "admin_overrode_keep"
    SOURCE_REMOVED = "source_removed"
    SUPERSEDED = "superseded"


class ReviewerAssignmentConcernEventType(StrEnum):
    OPENED = "opened"
    ESCALATED_TO_ADMIN = "escalated_to_admin"
    REVIEWER_CONFIRMED_CONCERN = "reviewer_confirmed_concern"
    REVIEWER_REAFFIRMED_ELIGIBLE = "reviewer_reaffirmed_eligible"
    ADMIN_RELEASED_TASK = "admin_released_task"
    ADMIN_OVERRIDDEN_KEEP = "admin_overrode_keep"
    SOURCE_REMOVED = "source_removed"
    SUPERSEDED = "superseded"


class AssignmentQueueStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class AssignmentQueueReason(StrEnum):
    AUTO_PUBLISH_UNASSIGNED = "auto_publish_unassigned"
    RELEASED_FROM_LIVE = "released_from_live"
    RELEASED_FOR_REVIEWER_EXPOSURE = "released_for_reviewer_exposure"
    INSUFFICIENT_EXPERTISE_RELEASED = "insufficient_expertise_released"
    INELIGIBLE_REVIEWER = "ineligible_reviewer"
    MANUAL_EXCLUSION_PENDING = "manual_exclusion_pending"
    STARTED_TASK_OVERRIDE_REQUIRED = "started_task_override_required"


class TaskRestrictionStatus(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    EXPIRED = "expired"


class TaskRestrictionSource(StrEnum):
    MANUAL_ADMIN = "manual_admin"
    ASSIGNMENT_CONCERN_RESOLUTION = "assignment_concern_resolution"
    SYSTEM_DERIVED = "system_derived"


class TaskRestrictionReasonCode(StrEnum):
    ASSIGNMENT_CONCERN_CONFLICT = "assignment_concern_conflict"
    PRIOR_CARE_RELATIONSHIP = "prior_care_relationship"
    ADMIN_OVERRIDE = "admin_override"
    COVERAGE_DECISION = "coverage_decision"
    OTHER = "other"


class TaskAssignmentExposureOverrideMode(StrEnum):
    FRESH_ASSIGNMENT = "fresh_assignment"
    REINSTATE_PRIOR_ASSIGNMENT = "reinstate_prior_assignment"


class TaskAssignmentExposureOverrideStatus(StrEnum):
    ACTIVE = "active"
    APPLIED = "applied"
    RESOLVED = "resolved"


class TaskAssignmentExposureOverrideSource(StrEnum):
    PRIOR_REVIEW_WORK = "prior_review_work"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RaterStatusEmailDeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class StudyGoalEmailDeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class ExportRunStatus(StrEnum):
    CREATED = "created"
    SKIPPED = "skipped"
    FAILED = "failed"


class ExportRunPersistenceTarget(StrEnum):
    PRIMARY = "primary"
    MIRROR = "mirror"


class NotificationSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class CaseEventType(StrEnum):
    CASE_CREATED = "CASE_CREATED"
    MANUAL_CHART_REVIEW_COMPLETED = "MANUAL_CHART_REVIEW_COMPLETED"
    INITIAL_PLAN_COMPLETED = "INITIAL_PLAN_COMPLETED"
    CHAT_EHR_CHART_REVIEW_COMPLETED = "CHAT_EHR_CHART_REVIEW_COMPLETED"
    SUBSET_DECIDED = "SUBSET_DECIDED"
    CASE_ROLLED_TO_NEXT_BLOCK = "CASE_ROLLED_TO_NEXT_BLOCK"
    CASE_VOIDED = "CASE_VOIDED"
    PARTICIPANT_ADDED = "PARTICIPANT_ADDED"
    SOURCE_REMOVED = "SOURCE_REMOVED"
    PROTOCOL_DEVIATION_RECORDED = "PROTOCOL_DEVIATION_RECORDED"


class TaskEventType(StrEnum):
    TASK_OPENED = "TASK_OPENED"
    TASK_STARTED = "TASK_STARTED"
    TASK_PAUSED = "TASK_PAUSED"
    TASK_RESUMED = "TASK_RESUMED"
    TASK_HEARTBEAT = "TASK_HEARTBEAT"
    REVIEWER_ELIGIBILITY_RECORDED = "REVIEWER_ELIGIBILITY_RECORDED"
    PLAN_COMPLETED = "PLAN_COMPLETED"
    QUESTIONNAIRE_STARTED = "QUESTIONNAIRE_STARTED"
    QUESTIONNAIRE_SUBMITTED = "QUESTIONNAIRE_SUBMITTED"
    TASK_LOCKED = "TASK_LOCKED"
    TASK_RELEASED = "TASK_RELEASED"
    TASK_REASSIGNED = "TASK_REASSIGNED"
    TASK_REOPENED = "TASK_REOPENED"
    ASSIGNMENT_CONCERN_CREATED = "ASSIGNMENT_CONCERN_CREATED"
    ASSIGNMENT_CONCERN_ESCALATED = "ASSIGNMENT_CONCERN_ESCALATED"
    ASSIGNMENT_CONCERN_RESOLVED = "ASSIGNMENT_CONCERN_RESOLVED"
    INTEGRITY_REPAIR_APPLIED = "INTEGRITY_REPAIR_APPLIED"


class SystemEventType(StrEnum):
    BLOCK_PREVIEW_GENERATED = "BLOCK_PREVIEW_GENERATED"
    BLOCK_CLOSE_APPROVED = "BLOCK_CLOSE_APPROVED"
    BLOCK_INTAKE_OPENED = "BLOCK_INTAKE_OPENED"
    BLOCK_INTAKE_CLOSED = "BLOCK_INTAKE_CLOSED"
    ASSIGNMENT_VERSION_ACCEPTED = "ASSIGNMENT_VERSION_ACCEPTED"
    ASSIGNMENTS_PUBLISHED = "ASSIGNMENTS_PUBLISHED"
    SUBSET_OVERRIDE = "SUBSET_OVERRIDE"
    TASK_CORRECTION_CREATED = "TASK_CORRECTION_CREATED"
    TASK_RELEASED = "TASK_RELEASED"
    USER_UPDATED = "USER_UPDATED"
    PASSWORD_RESET_ISSUED = "PASSWORD_RESET_ISSUED"
    PASSWORD_RESET_REQUESTED = "PASSWORD_RESET_REQUESTED"
    PASSWORD_RESET_LINK_SENT = "PASSWORD_RESET_LINK_SENT"
    PASSWORD_RESET_COMPLETED = "PASSWORD_RESET_COMPLETED"
    RUNTIME_SETTINGS_UPDATED = "RUNTIME_SETTINGS_UPDATED"
    CASE_PARTICIPANT_UPDATED = "CASE_PARTICIPANT_UPDATED"
    ASSIGNMENT_CONCERN_CREATED = "ASSIGNMENT_CONCERN_CREATED"
    ASSIGNMENT_CONCERN_ESCALATED = "ASSIGNMENT_CONCERN_ESCALATED"
    ASSIGNMENT_CONCERN_RESOLVED = "ASSIGNMENT_CONCERN_RESOLVED"
    PROTOCOL_DEVIATION_RECORDED = "PROTOCOL_DEVIATION_RECORDED"
    TASK_RESTRICTION_CREATED = "TASK_RESTRICTION_CREATED"
    TASK_RESTRICTION_RESOLVED = "TASK_RESTRICTION_RESOLVED"
    SYNC_ISSUE_REPORTED = "SYNC_ISSUE_REPORTED"
    LOCAL_COPY_DISCARD_DIAGNOSTIC = "LOCAL_COPY_DISCARD_DIAGNOSTIC"
    STUDY_CLOCK_UPDATED = "STUDY_CLOCK_UPDATED"
    INTEGRITY_REPAIR_APPLIED = "INTEGRITY_REPAIR_APPLIED"


class TimestampedModel(StudyAppModel):
    created_at: datetime = Field(
        default_factory=utcnow,
        nullable=False,
        sa_type=cast(Any, DateTime(timezone=True)),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        nullable=False,
        sa_type=cast(Any, DateTime(timezone=True)),
    )


class User(TimestampedModel, table=True):
    __tablename__ = "users"
    __table_args__ = (
        Index(
            "ix_users_email_lower_unique",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
        CheckConstraint("username = lower(username)", name="ck_users_username_lowercase"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    username: str = Field(sa_column=Column(String(80), unique=True, nullable=False))
    email: str = Field(sa_column=Column(String(255), nullable=False))
    display_name: str = Field(sa_column=Column(String(120), nullable=False))
    display_timezone: str | None = Field(
        default=None,
        sa_column=Column(String(120), nullable=True),
    )
    password_hash: str = Field(sa_column=Column(String(512), nullable=False))
    is_active: bool = Field(default=True, nullable=False)
    force_password_reset: bool = Field(default=True, nullable=False)


class UserRoleLink(StudyAppModel, table=True):
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False)
    role: UserRole = Field(sa_column=Column(String(20), nullable=False))


class UserRoleEligibility(StudyAppModel, table=True):
    __tablename__ = "user_role_eligibility"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False, unique=True)
    active_secondary_review_pool: bool = Field(default=False)


class UserNotificationPreference(TimestampedModel, table=True):
    __tablename__ = "user_notification_preferences"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False, unique=True)
    weekly_rater_status_email_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": text("true")}
    )
    updated_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class SessionToken(StudyAppModel, table=True):
    __tablename__ = "sessions"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False)
    token_hash: str = Field(sa_column=Column(String(128), unique=True, nullable=False))
    issued_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    expires_at: datetime = Field(
        default_factory=lambda: utcnow() + timedelta(hours=12),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_seen_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    revoked_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class PasswordResetToken(StudyAppModel, table=True):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        Index("ix_password_reset_tokens_user_id", "user_id"),
        Index("ix_password_reset_tokens_token_hash", "token_hash", unique=True),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False)
    token_hash: str = Field(sa_column=Column(String(128), nullable=False))
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    used_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    issued_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class StudyBlock(TimestampedModel, table=True):
    __tablename__ = "study_blocks"
    __table_args__ = (Index("ux_study_blocks_start_end", "start_at", "end_at", unique=True),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    block_id: str = Field(sa_column=Column(String(80), unique=True, nullable=False))
    display_label: str = Field(sa_column=Column(String(120), nullable=False))
    start_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    end_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    intake_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": text("true")}
    )
    close_grace_minutes: int = Field(default=DEFAULT_BLOCK_CLOSE_GRACE_MINUTES, nullable=False)
    phase: BlockStatus = Field(
        default=BlockStatus.PHASE_1_ACTIVE,
        sa_column=Column("phase", String(32), nullable=False),
    )


class BlockPreviewSnapshot(TimestampedModel, table=True):
    __tablename__ = "block_preview_snapshots"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    block_id: UUID = Field(foreign_key="study_blocks.id", nullable=False, unique=True)
    payload_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    generated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    generated_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    source_block_updated_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )


class BlockPlanningDraft(TimestampedModel, table=True):
    __tablename__ = "block_planning_drafts"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    block_id: UUID = Field(foreign_key="study_blocks.id", nullable=False, unique=True)
    base_accepted_version_id: UUID | None = Field(
        default=None, foreign_key="block_planning_accepted_versions.id"
    )
    source_preview_snapshot_id: UUID | None = Field(
        default=None, foreign_key="block_preview_snapshots.id"
    )
    source_preview_generated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    source_block_updated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    exclusions_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    planner_inputs_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    planned_assignments_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    generated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    generated_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class BlockPlanningAcceptedVersion(TimestampedModel, table=True):
    __tablename__ = "block_planning_accepted_versions"
    __table_args__ = (
        UniqueConstraint(
            "block_id",
            "version_number",
            name="uq_block_planning_accepted_versions_block_version",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    block_id: UUID = Field(foreign_key="study_blocks.id", nullable=False)
    version_number: int = Field(nullable=False)
    base_accepted_version_id: UUID | None = Field(
        default=None, foreign_key="block_planning_accepted_versions.id"
    )
    source_preview_snapshot_id: UUID | None = Field(
        default=None, foreign_key="block_preview_snapshots.id"
    )
    source_preview_generated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    source_block_updated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    exclusions_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    planner_inputs_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    planned_assignments_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    accepted_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    accepted_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    published_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    published_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class AssignmentQueueItem(TimestampedModel, table=True):
    __tablename__ = "assignment_queue_items"
    __table_args__ = (
        Index("ix_assignment_queue_items_block_id_status", "block_id", "status"),
        Index("ix_assignment_queue_items_task_id_status", "task_id", "status"),
        Index("ix_assignment_queue_items_case_role_status", "case_id", "role", "status"),
        Index(
            "uq_assignment_queue_items_open_case_role",
            "case_id",
            "role",
            unique=True,
            sqlite_where=text("status = 'open'"),
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID | None = Field(default=None, foreign_key="tasks.id")
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    block_id: UUID = Field(foreign_key="study_blocks.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    status: AssignmentQueueStatus = Field(
        default=AssignmentQueueStatus.OPEN,
        sa_column=Column(String(32), nullable=False),
    )
    reason: AssignmentQueueReason = Field(sa_column=Column(String(64), nullable=False))
    source_assignment_decision_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    source_snapshot_id: UUID | None = Field(
        default=None,
        foreign_key="block_planning_accepted_versions.id",
    )
    resolved_by_snapshot_id: UUID | None = Field(
        default=None,
        foreign_key="block_planning_accepted_versions.id",
    )
    metadata_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    opened_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    resolved_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class TaskAssignmentRestriction(TimestampedModel, table=True):
    __tablename__ = "task_assignment_restrictions"
    __table_args__ = (
        Index(
            "ix_task_assignment_restrictions_case_task_status",
            "case_id",
            "task_key",
            "status",
        ),
        Index(
            "ix_task_assignment_restrictions_block_status",
            "block_id",
            "status",
        ),
        Index(
            "ix_task_assignment_restrictions_restricted_user_status",
            "restricted_user_id",
            "status",
        ),
        Index(
            "ix_task_assignment_restrictions_active_unique",
            "case_id",
            "task_key",
            "restricted_user_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id")
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    task_key: str = Field(sa_column=Column(String(64), nullable=False))
    restricted_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    status: TaskRestrictionStatus = Field(
        default=TaskRestrictionStatus.ACTIVE,
        sa_column=Column(String(32), nullable=False),
    )
    source: TaskRestrictionSource = Field(
        sa_column=Column(String(32), nullable=False),
    )
    reason_code: TaskRestrictionReasonCode = Field(
        default=TaskRestrictionReasonCode.OTHER,
        sa_column=Column(String(64), nullable=False),
    )
    reason_note: str = Field(default="", sa_column=Column(Text, nullable=False))
    created_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    resolved_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    resolved_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    resolution_note: str = Field(default="", sa_column=Column(Text, nullable=False))


class TaskAssignmentExposureOverride(TimestampedModel, table=True):
    __tablename__ = "task_assignment_exposure_overrides"
    __table_args__ = (
        Index(
            "ix_task_assignment_exposure_overrides_case_task_status",
            "case_id",
            "task_key",
            "status",
        ),
        Index(
            "ix_task_assignment_exposure_overrides_block_status",
            "block_id",
            "status",
        ),
        Index(
            "ix_task_assignment_exposure_overrides_evaluator_status",
            "evaluator_user_id",
            "status",
        ),
        Index(
            "ix_task_assignment_exposure_overrides_active_unique",
            "case_id",
            "task_key",
            "evaluator_user_id",
            "exposure_source",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id")
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    task_key: str = Field(sa_column=Column(String(64), nullable=False))
    evaluator_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    exposure_source: TaskAssignmentExposureOverrideSource = Field(
        default=TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
        sa_column=Column(String(64), nullable=False),
    )
    mode: TaskAssignmentExposureOverrideMode = Field(
        sa_column=Column(String(64), nullable=False),
    )
    status: TaskAssignmentExposureOverrideStatus = Field(
        default=TaskAssignmentExposureOverrideStatus.ACTIVE,
        sa_column=Column(String(32), nullable=False),
    )
    reason: str = Field(sa_column=Column(Text, nullable=False))
    created_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    applied_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    applied_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    resolved_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    resolved_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    resolution_note: str = Field(default="", sa_column=Column(Text, nullable=False))
    target_task_id: UUID | None = Field(default=None, foreign_key="tasks.id")
    target_assignment_decision_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    source_assignment_decision_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    source_task_work_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
    )
    metadata_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )


class Case(TimestampedModel, table=True):
    __tablename__ = "cases"
    __table_args__ = (
        CheckConstraint("public_id_root <= 16777215", name="ck_cases_public_id_root_max"),
        CheckConstraint(
            "case_classification IN ('outpatient_elective', 'inpatient_urgent')",
            name="ck_cases_case_classification",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    public_id_root: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            unique=True,
            nullable=False,
            index=True,
            server_default=FetchedValue(),
        ),
    )
    block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id")
    accrual_block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id")
    anes_a_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    rater_service: RaterService = Field(sa_column=Column(String(64), nullable=False))
    patient_mrn: str = Field(sa_column=Column(String(64), nullable=False))
    patient_first_name: str = Field(default="", sa_column=Column(String(120), nullable=False))
    patient_last_name: str = Field(default="", sa_column=Column(String(120), nullable=False))
    patient_dob: date | None = Field(default=None, sa_column=Column(Date))
    index_accrued_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    procedure_date: date = Field(sa_column=Column(Date, nullable=False))
    case_classification: CaseClassification = Field(
        sa_column=Column(String(32), nullable=False),
    )
    surgical_specialty: str = Field(sa_column=Column(String(120), nullable=False))
    procedure_name: str = Field(sa_column=Column(Text, nullable=False))
    case_identity_key: str | None = Field(
        default=None,
        sa_column=Column(String(255), unique=True, index=True),
    )
    status: CaseStatus = Field(
        default=CaseStatus.CASE_PHASE_1_ACTIVE, sa_column=Column(String(40), nullable=False)
    )
    subset_selected: bool | None = Field(default=None)
    subset_locked_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


class CaseParticipant(TimestampedModel, table=True):
    __tablename__ = "case_participants"
    __table_args__ = (UniqueConstraint("case_id", "user_id", name="uq_case_participant"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    user_id: UUID = Field(foreign_key="users.id", nullable=False)
    added_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    added_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    removed_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    removed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    removal_reason: str | None = Field(default=None, sa_column=Column(Text))


class CaseArtifact(TimestampedModel, table=True):
    __tablename__ = "case_artifacts"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False, unique=True)
    manual_chart_review_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    chat_ehr_chart_review_raw_text: str = Field(default="", sa_column=Column(Text, nullable=False))
    chat_ehr_chart_review_structured_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    study_prompt_text: str = Field(default="", sa_column=Column(Text, nullable=False))


class Task(TimestampedModel, table=True):
    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("case_id", "role", name="uq_task_case_role"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    assignee_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    current_work_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
    )
    current_assignment_decision_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    source_anes_a_final_id: UUID | None = Field(
        index=True, default=None, foreign_key="task_finals.id"
    )
    status: TaskStatus = Field(
        default=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        sa_column=Column(String(40), nullable=False),
    )
    due_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class SecondaryWorkflowQuerySummary(StudyAppModel, table=True):
    __tablename__ = "secondary_workflow_query_summaries"
    __table_args__ = (
        UniqueConstraint(
            "case_id",
            "role",
            name="uq_swqs_case_role",
        ),
        Index("ix_swqs_task_uuid", "task_uuid"),
        Index("ix_swqs_case_id", "case_id"),
        Index(
            "ix_swqs_public_action_case",
            "public_admin_action_status",
            "case_id",
        ),
        Index(
            "ix_swqs_role_public_action",
            "role",
            "public_admin_action_status",
        ),
        Index(
            "ix_swqs_visible_lifecycle_action",
            "case_id",
            sqlite_where=text("has_visible_lifecycle_action = 1"),
            postgresql_where=text("has_visible_lifecycle_action"),
        ),
        Index(
            "ix_swqs_visible_needs_reassignment",
            "case_id",
            sqlite_where=text("has_visible_needs_reassignment = 1"),
            postgresql_where=text("has_visible_needs_reassignment"),
        ),
        Index(
            "ix_swqs_visible_assignment_concern_escalated",
            "case_id",
            sqlite_where=text("has_visible_assignment_concern_escalated = 1"),
            postgresql_where=text("has_visible_assignment_concern_escalated"),
        ),
        Index(
            "ix_swqs_visible_protocol_deviation",
            "case_id",
            sqlite_where=text("has_visible_protocol_deviation = 1"),
            postgresql_where=text("has_visible_protocol_deviation"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    task_uuid: UUID | None = Field(default=None, foreign_key="tasks.id")
    visible_finding_status: str = Field(
        default="none",
        sa_column=Column(String(32), nullable=False),
    )
    visible_primary_finding_code: str | None = Field(
        default=None,
        sa_column=Column(String(80), nullable=True),
    )
    visible_finding_categories: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False),
    )
    public_admin_action_status: str = Field(
        default="none",
        sa_column=Column(String(48), nullable=False),
    )
    public_lifecycle_issue_status: str = Field(
        default="none",
        sa_column=Column(String(16), nullable=False),
    )
    has_visible_lifecycle_finding: bool = Field(default=False, nullable=False)
    has_visible_lifecycle_action: bool = Field(default=False, nullable=False)
    has_visible_needs_reassignment: bool = Field(default=False, nullable=False)
    has_visible_assignment_concern_escalated: bool = Field(default=False, nullable=False)
    has_visible_protocol_deviation: bool = Field(default=False, nullable=False)
    has_visible_blocking_integrity: bool = Field(default=False, nullable=False)
    has_visible_lifecycle_issue: bool = Field(default=False, nullable=False)
    internal_finding_status: str = Field(
        default="none",
        sa_column=Column(String(32), nullable=False),
    )
    internal_primary_finding_code: str | None = Field(
        default=None,
        sa_column=Column(String(80), nullable=True),
    )
    internal_finding_categories: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False),
    )
    internal_admin_action_status: str = Field(
        default="none",
        sa_column=Column(String(48), nullable=False),
    )
    internal_lifecycle_issue_status: str = Field(
        default="none",
        sa_column=Column(String(16), nullable=False),
    )
    has_internal_lifecycle_finding: bool = Field(default=False, nullable=False)
    has_internal_lifecycle_action: bool = Field(default=False, nullable=False)
    has_internal_needs_reassignment: bool = Field(default=False, nullable=False)
    has_internal_assignment_concern_escalated: bool = Field(default=False, nullable=False)
    has_internal_protocol_deviation: bool = Field(default=False, nullable=False)
    has_internal_blocking_integrity: bool = Field(default=False, nullable=False)
    has_internal_pending_reviewer_concern: bool = Field(default=False, nullable=False)
    has_internal_lifecycle_issue: bool = Field(default=False, nullable=False)
    visible_admin_action_sort_priority: int = Field(default=100, nullable=False)
    refreshed_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    summary_schema_version: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default=text("1")),
    )


class TaskWorkArtifact(TimestampedModel, table=True):
    __tablename__ = "task_work_artifacts"
    __table_args__ = (
        CheckConstraint(
            "raw_elapsed_seconds >= 0 "
            "AND system_active_seconds >= 0 "
            "AND self_reported_inactive_seconds >= 0 "
            "AND adjusted_active_seconds >= 0 "
            "AND initial_plan_raw_elapsed_seconds >= 0 "
            "AND initial_plan_active_seconds >= 0 "
            "AND plan_completion_raw_elapsed_seconds >= 0 "
            "AND plan_completion_active_seconds >= 0",
            name="ck_task_work_artifacts_timer_counters_nonnegative",
        ),
        Index(
            "ix_task_work_artifacts_task_owner_status",
            "task_id",
            "owner_user_id",
            "status",
        ),
        Index(
            "ix_task_work_artifacts_current_assignment",
            "current_assignment_id",
        ),
        Index(
            "ix_task_work_artifacts_one_active_task",
            "task_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
    )

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        _require_constructed_field(
            self.attribution_block_id,
            model_name="TaskWorkArtifact",
            field_name="attribution_block_id",
        )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    owner_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    status: TaskWorkArtifactStatus = Field(
        default=TaskWorkArtifactStatus.ACTIVE,
        sa_column=Column(String(32), nullable=False),
    )
    current_assignment_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    work_kind: TaskWorkKind = Field(
        default=TaskWorkKind.STANDARD,
        sa_column=Column(String(32), nullable=False, server_default="standard"),
    )
    correction_request_id: UUID | None = Field(
        index=True,
        default=None,
        foreign_key="task_correction_requests.id",
    )
    attribution_block_id: UUID = Field(
        foreign_key="study_blocks.id",
        index=True,
        nullable=False,
    )
    created_by_assignment_id: UUID | None = Field(
        default=None,
        foreign_key="assignment_decisions.id",
    )
    resumed_from_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
    )
    task_step: TaskStep = Field(
        default=TaskStep.TASK_STARTED,
        sa_column=Column("task_step", String(80), nullable=False),
    )
    timer_state: TaskTimerState = Field(
        default=TaskTimerState.NOT_STARTED,
        sa_column=Column(String(32), nullable=False),
    )
    timing_evidence_contract: TaskTimingEvidenceContract = Field(
        default=TaskTimingEvidenceContract.STRICT,
        sa_column=Column(String(64), nullable=False, server_default="strict"),
    )
    assigned_at: datetime | None = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    reason: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    legacy_timing_export_run_id: UUID | None = Field(
        default=None,
        foreign_key="export_runs.id",
    )
    legacy_timing_exported_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    legacy_timing_accepted_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    legacy_timing_accepted_by_user_id: UUID | None = Field(
        default=None,
        foreign_key="users.id",
    )
    legacy_timing_acceptance_source: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    legacy_timing_acceptance_reason: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    opened_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    elapsed_timer_anchor_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    plan_completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    manual_chart_review_completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    initial_plan_completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    chat_ehr_chart_review_completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    updated_plan_completed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    questionnaire_started_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    submitted_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    locked_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    draft_version: int = Field(default=0, nullable=False)
    final_version: int = Field(default=0, nullable=False)
    raw_elapsed_seconds: int = Field(default=0, nullable=False)
    system_active_seconds: int = Field(default=0, nullable=False)
    self_reported_inactive_seconds: int = Field(default=0, nullable=False)
    adjusted_active_seconds: int = Field(default=0, nullable=False)
    milestone_timings_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    initial_plan_raw_elapsed_seconds: int = Field(default=0, nullable=False)
    initial_plan_active_seconds: int = Field(default=0, nullable=False)
    plan_completion_raw_elapsed_seconds: int = Field(default=0, nullable=False)
    plan_completion_active_seconds: int = Field(default=0, nullable=False)
    last_resumed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_released_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


class TaskWorkEditLease(TimestampedModel, table=True):
    __tablename__ = "task_work_edit_leases"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "task_work_artifact_id",
            name="uq_task_work_edit_leases_task_artifact",
        ),
        Index("ix_task_work_edit_leases_expires_at", "expires_at"),
        Index(
            "ix_task_work_edit_leases_owner",
            "owner_user_id",
            "client_device_id",
            "client_session_id",
            "tab_instance_id",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    owner_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    client_device_id: str = Field(sa_column=Column(String(128), nullable=False))
    client_session_id: str = Field(sa_column=Column(String(128), nullable=False))
    tab_instance_id: str = Field(sa_column=Column(String(128), nullable=False))
    lease_generation: int = Field(default=1, nullable=False)
    acquired_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    renewed_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    takeover_count: int = Field(default=0, nullable=False)
    last_takeover_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    last_takeover_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    last_takeover_from_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    last_takeover_from_client_device_id: str | None = Field(
        default=None,
        sa_column=Column(String(128)),
    )
    last_takeover_from_client_session_id: str | None = Field(
        default=None,
        sa_column=Column(String(128)),
    )
    last_takeover_from_tab_instance_id: str | None = Field(
        default=None,
        sa_column=Column(String(128)),
    )
    last_takeover_reason: str | None = Field(default=None, sa_column=Column(Text))


class TaskDraft(TimestampedModel, table=True):
    __tablename__ = "task_drafts"
    __table_args__ = (
        UniqueConstraint(
            "task_work_artifact_id",
            "draft_version",
            name="uq_task_draft_artifact_version",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    draft_version: int = Field(nullable=False)
    base_final_version: int = Field(default=0, nullable=False)
    plan_text: str = Field(default="", sa_column=Column(Text, nullable=False))
    form_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    questionnaire_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    last_autosaved_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True))
    )
    editor_user_id: UUID = Field(foreign_key="users.id", nullable=False)


class TaskFinal(TimestampedModel, table=True):
    __tablename__ = "task_finals"
    __table_args__ = (
        UniqueConstraint(
            "task_work_artifact_id",
            "final_version",
            name="uq_task_final_artifact_version",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    final_version: int = Field(nullable=False)
    supersedes_final_id: UUID | None = Field(default=None, foreign_key="task_finals.id")
    correction_request_id: UUID | None = Field(
        index=True,
        default=None,
        foreign_key="task_correction_requests.id",
    )
    submitted_by_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    plan_text: str = Field(default="", sa_column=Column(Text, nullable=False))
    form_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    questionnaire_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    submitted_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True))
    )
    lock_reason: str = Field(default="submitted", sa_column=Column(String(120), nullable=False))


class TaskCorrectionRequest(TimestampedModel, table=True):
    __tablename__ = "task_correction_requests"
    __table_args__ = (
        CheckConstraint("sequence >= 1", name="ck_task_correction_requests_sequence_positive"),
        Index(
            "ix_task_correction_requests_task_sequence",
            "task_id",
            "sequence",
            unique=True,
        ),
        Index(
            "ix_task_correction_requests_one_open_task",
            "task_id",
            unique=True,
            sqlite_where=text("status = 'correction_open'"),
            postgresql_where=text("status = 'correction_open'"),
        ),
        Index("ix_task_correction_requests_status", "status"),
        Index("ix_task_correction_requests_assigned_to", "assigned_to_user_id", "status"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    status: TaskCorrectionStatus = Field(
        default=TaskCorrectionStatus.OPEN,
        sa_column=Column(String(32), nullable=False),
    )
    sequence: int = Field(nullable=False)
    requested_by_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    assigned_to_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    base_final_id: UUID = Field(foreign_key="task_finals.id", nullable=False)
    base_artifact_id: UUID = Field(foreign_key="task_work_artifacts.id", nullable=False)
    correction_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
    )
    submitted_final_id: UUID | None = Field(default=None, foreign_key="task_finals.id")
    effective_planning_block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id")
    reason: str = Field(sa_column=Column(Text, nullable=False))
    instructions: str | None = Field(default=None, sa_column=Column(Text))
    opened_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    submitted_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    canceled_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    canceled_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    cancel_reason: str | None = Field(default=None, sa_column=Column(Text))


class TerminalWorkflowCommand(TimestampedModel, table=True):
    __tablename__ = "terminal_workflow_commands"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "actor_user_id",
            "command_id",
            name="uq_terminal_workflow_commands_task_actor_command",
        ),
        Index("ix_terminal_workflow_commands_task_status", "task_id", "status"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    actor_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    command_id: str = Field(sa_column=Column(String(128), nullable=False))
    command_type: str = Field(sa_column=Column(String(80), nullable=False))
    material_schema_version: int = Field(default=1, nullable=False)
    request_material_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    request_fingerprint: str = Field(sa_column=Column(String(64), nullable=False))
    status: TerminalWorkflowCommandStatus = Field(
        default=TerminalWorkflowCommandStatus.RECEIVED,
        sa_column=Column(String(32), nullable=False),
    )
    lease_identity_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    expected_task_work_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
        nullable=True,
    )
    expected_final_version: int = Field(nullable=False)
    expected_draft_version: int | None = Field(default=None, nullable=True)
    form_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    questionnaire_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    plan_text: str = Field(default="", sa_column=Column(Text, nullable=False))
    timer_events_json: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    timer_snapshot_json: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    result_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    execution_generation: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    error_code: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    error_message: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    received_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    lease_validated_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    completed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class TaskTimingEvidenceIssue(StudyAppModel, table=True):
    __tablename__ = "task_timing_evidence_issues"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "actor_user_id",
            "command_id",
            "timing_phase",
            name="uq_task_timing_evidence_issues_command_phase",
        ),
        Index(
            "ix_task_timing_evidence_issues_artifact_phase",
            "task_work_artifact_id",
            "timing_phase",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    actor_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    command_id: str = Field(sa_column=Column(String(128), nullable=False))
    command_type: str = Field(sa_column=Column(String(80), nullable=False))
    timing_phase: str = Field(sa_column=Column(String(80), nullable=False))
    reason: str = Field(sa_column=Column(String(160), nullable=False))
    diagnostic_counts_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    diagnostics_json: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class SubsetDecision(TimestampedModel, table=True):
    __tablename__ = "subset_decisions"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False, unique=True)
    selected: bool = Field(nullable=False)
    algorithm_snapshot_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    decided_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    decided_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    override_reason: str | None = Field(default=None, sa_column=Column(Text))


class AssignmentDecision(TimestampedModel, table=True):
    __tablename__ = "assignment_decisions"
    __table_args__ = (
        Index(
            "ix_assignment_decisions_one_active_case_role",
            "case_id",
            "role",
            unique=True,
            sqlite_where=text("ownership_ended_at IS NULL"),
            postgresql_where=text("ownership_ended_at IS NULL"),
        ),
    )

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        _require_constructed_field(
            self.assignment_block_id,
            model_name="AssignmentDecision",
            field_name="assignment_block_id",
        )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    role: StudyRole = Field(sa_column=Column(String(4), nullable=False))
    assigned_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    assignment_kind: AssignmentKind = Field(
        default=AssignmentKind.STANDARD,
        sa_column=Column(String(32), index=True, nullable=False, server_default="standard"),
    )
    assignment_block_id: UUID = Field(
        foreign_key="study_blocks.id",
        index=True,
        nullable=False,
    )
    decided_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    decided_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    score_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    reviewer_eligibility_status: ReviewerEligibilityStatus = Field(
        default=ReviewerEligibilityStatus.PENDING,
        sa_column=Column(String(32), nullable=False),
    )
    reviewer_eligibility_recorded_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    reviewer_eligibility_recorded_by_user_id: UUID | None = Field(
        default=None,
        foreign_key="users.id",
    )
    reviewer_eligibility_note: str | None = Field(default=None, sa_column=Column(Text))
    published_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    released_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    ownership_ended_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    ownership_end_reason: AssignmentOwnershipEndReason | None = Field(
        default=None,
        sa_column=Column(String(32)),
    )
    replaces_assignment_id: UUID | None = Field(default=None, foreign_key="assignment_decisions.id")
    override_reason: str | None = Field(default=None, sa_column=Column(Text))


class ReviewerAssignmentConcern(TimestampedModel, table=True):
    __tablename__ = "reviewer_assignment_concerns"
    __table_args__ = (
        Index(
            "ix_reviewer_assignment_concerns_one_open_artifact",
            "task_work_artifact_id",
            unique=True,
            sqlite_where=text("status IN ('pending_reviewer_response', 'escalated_to_admin')"),
            postgresql_where=text("status IN ('pending_reviewer_response', 'escalated_to_admin')"),
        ),
        Index(
            "ix_reviewer_assignment_concerns_task_status_opened",
            "task_id",
            "status",
            "opened_at",
        ),
        Index(
            "ix_reviewer_assignment_concerns_case_participant_status",
            "case_id",
            "participant_user_id",
            "status",
        ),
        Index(
            "ix_reviewer_assignment_concerns_assignment_artifact_status",
            "assignment_decision_id",
            "task_work_artifact_id",
            "status",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    kind: ReviewerAssignmentConcernKind = Field(
        default=ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT,
        sa_column=Column(String(64), nullable=False),
    )
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    assignment_decision_id: UUID = Field(
        foreign_key="assignment_decisions.id",
        nullable=False,
    )
    task_work_artifact_id: UUID = Field(
        foreign_key="task_work_artifacts.id",
        nullable=False,
    )
    reviewer_user_id: UUID = Field(foreign_key="users.id", nullable=False)
    participant_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    source_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    opened_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    superseded_by_concern_id: UUID | None = Field(
        default=None,
        foreign_key="reviewer_assignment_concerns.id",
    )
    status: ReviewerAssignmentConcernStatus = Field(
        default=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        sa_column=Column(String(48), nullable=False),
    )
    opened_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    response_due_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    escalated_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    resolved_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    superseded_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    resolved_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    resolution_reason: str | None = Field(default=None, sa_column=Column(Text))


class ReviewerAssignmentConcernEvent(TimestampedModel, table=True):
    __tablename__ = "reviewer_assignment_concern_events"
    __table_args__ = (
        Index(
            "ix_reviewer_assignment_concern_events_concern_occurred",
            "concern_id",
            "occurred_at",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    concern_id: UUID = Field(foreign_key="reviewer_assignment_concerns.id", nullable=False)
    event_type: ReviewerAssignmentConcernEventType = Field(
        sa_column=Column(String(64), nullable=False),
    )
    actor_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    occurred_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    from_status: ReviewerAssignmentConcernStatus | None = Field(
        default=None,
        sa_column=Column(String(48)),
    )
    to_status: ReviewerAssignmentConcernStatus | None = Field(
        default=None,
        sa_column=Column(String(48)),
    )
    reason: str | None = Field(default=None, sa_column=Column(Text))
    payload_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )


class CaseEvent(StudyAppModel, table=True):
    __tablename__ = "case_events"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    case_id: UUID = Field(foreign_key="cases.id", nullable=False)
    event_type: CaseEventType = Field(sa_column=Column(String(64), nullable=False))
    actor_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    occurred_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    payload_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )


class TaskEvent(StudyAppModel, table=True):
    __tablename__ = "task_events"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "task_work_artifact_id",
            "actor_user_id",
            "activity_id",
            name="uq_task_events_scope_activity_id",
        ),
        UniqueConstraint(
            "task_id",
            "task_work_artifact_id",
            "actor_user_id",
            "client_event_id",
            name="uq_task_events_scope_client_event_id",
        ),
        Index("ix_task_events_task_client_sequence", "task_id", "client_id", "client_sequence"),
        Index("ix_task_events_task_work_artifact_id", "task_work_artifact_id"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    task_id: UUID = Field(foreign_key="tasks.id", nullable=False)
    task_work_artifact_id: UUID | None = Field(
        default=None,
        foreign_key="task_work_artifacts.id",
        nullable=True,
    )
    event_type: TaskEventType = Field(sa_column=Column(String(64), nullable=False))
    actor_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    activity_id: UUID | None = Field(default=None, nullable=True)
    client_event_id: str | None = Field(
        default=None,
        sa_column=Column(String(128), nullable=True),
    )
    client_id: str | None = Field(default=None, sa_column=Column(String(128), nullable=True))
    client_session_id: str | None = Field(
        default=None,
        sa_column=Column(String(128), nullable=True),
    )
    client_sequence: int | None = Field(default=None, nullable=True)
    client_occurred_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    client_sent_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    server_received_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    occurred_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    payload_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )


class SystemEvent(StudyAppModel, table=True):
    __tablename__ = "system_events"
    __table_args__ = (
        Index(
            "ix_system_events_protocol_deviation_case",
            "case_id",
            sqlite_where=text("event_type = 'PROTOCOL_DEVIATION_RECORDED' AND case_id IS NOT NULL"),
            postgresql_where=text(
                "event_type = 'PROTOCOL_DEVIATION_RECORDED' AND case_id IS NOT NULL"
            ),
        ),
        Index(
            "ix_system_events_protocol_deviation_task_case",
            "task_id",
            "case_id",
            sqlite_where=text(
                "event_type = 'PROTOCOL_DEVIATION_RECORDED' "
                "AND task_id IS NOT NULL AND case_id IS NOT NULL"
            ),
            postgresql_where=text(
                "event_type = 'PROTOCOL_DEVIATION_RECORDED' "
                "AND task_id IS NOT NULL AND case_id IS NOT NULL"
            ),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    event_type: SystemEventType = Field(sa_column=Column(String(64), nullable=False))
    actor_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    case_id: UUID | None = Field(default=None, foreign_key="cases.id", index=True)
    task_id: UUID | None = Field(default=None, foreign_key="tasks.id", index=True)
    block_id: UUID | None = Field(default=None, foreign_key="study_blocks.id", index=True)
    occurred_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True)))
    payload_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )


class BackgroundJob(TimestampedModel, table=True):
    __tablename__ = "background_jobs"
    __table_args__ = (
        Index(
            "uq_background_jobs_active_job_type",
            "job_type",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
            sqlite_where=text("status IN ('pending', 'running')"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    job_type: str = Field(sa_column=Column(String(120), nullable=False))
    status: JobStatus = Field(
        default=JobStatus.PENDING, sa_column=Column(String(32), nullable=False)
    )
    source: str | None = Field(default=None, sa_column=Column(String(80), index=True))
    payload_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    scheduled_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True))
    )
    started_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    finished_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    lease_owner: str | None = Field(default=None, sa_column=Column(String(120)))
    lease_expires_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    lease_heartbeat_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    error_text: str | None = Field(default=None, sa_column=Column(Text))


class ExportRun(TimestampedModel, table=True):
    __tablename__ = "export_runs"
    __table_args__ = (
        Index(
            "ux_export_runs_background_job_type",
            "background_job_id",
            "export_type",
            "persistence_target",
            unique=True,
            sqlite_where=text("background_job_id IS NOT NULL"),
            postgresql_where=text("background_job_id IS NOT NULL"),
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    export_type: str = Field(sa_column=Column(String(80), nullable=False))
    status: ExportRunStatus = Field(
        default=ExportRunStatus.CREATED,
        sa_column=Column(String(32), nullable=False),
    )
    persistence_target: ExportRunPersistenceTarget = Field(
        default=ExportRunPersistenceTarget.PRIMARY,
        sa_column=Column(String(16), server_default="primary", nullable=False),
    )
    artifact_path: str | None = Field(default=None, sa_column=Column(String(512)))
    content_hash: str = Field(sa_column=Column(String(128), nullable=False))
    size_bytes: int = Field(default=0, nullable=False)
    background_job_id: UUID | None = Field(
        default=None,
        foreign_key="background_jobs.id",
        index=True,
    )
    previous_export_run_id: UUID | None = Field(default=None, foreign_key="export_runs.id")
    error_text: str | None = Field(default=None, sa_column=Column(Text))


class RuntimeSettings(TimestampedModel, table=True):
    __tablename__ = "runtime_settings"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    settings_key: str = Field(
        default="default",
        sa_column=Column(String(32), nullable=False, unique=True),
    )
    scheduler_enabled: bool = Field(default=True, nullable=False)
    auto_overdue_scan_enabled: bool = Field(default=True, nullable=False)
    auto_nightly_exports_enabled: bool = Field(default=True, nullable=False)
    auto_pg_dump_enabled: bool = Field(default=True, nullable=False)
    auto_rater_status_emails_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": text("true")}
    )
    study_goal_email_notifications_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": text("true")}
    )
    overdue_scan_interval_minutes: int = Field(default=60, nullable=False)
    nightly_exports_time_local: str = Field(
        default="02:00", sa_column=Column(String(8), nullable=False)
    )
    nightly_pg_dump_time_local: str = Field(
        default="02:15", sa_column=Column(String(8), nullable=False)
    )
    primary_export_dir: str | None = Field(default=None, sa_column=Column(String(1024)))
    backup_dir: str | None = Field(default=None, sa_column=Column(String(1024)))
    secondary_export_dir: str | None = Field(default=None, sa_column=Column(String(1024)))
    secondary_backup_dir: str | None = Field(default=None, sa_column=Column(String(1024)))
    json_export_enabled: bool = Field(default=True, nullable=False)
    jsonl_export_enabled: bool = Field(default=True, nullable=False)
    csv_export_enabled: bool = Field(default=True, nullable=False)
    parquet_export_enabled: bool = Field(default=True, nullable=False)
    pg_dump_enabled: bool = Field(default=True, nullable=False)
    component_1_goal_cases: int = Field(
        default=DEFAULT_COMPONENT_1_GOAL_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_COMPONENT_1_GOAL_CASES)},
    )
    component_2_goal_cases: int = Field(
        default=DEFAULT_COMPONENT_2_GOAL_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_COMPONENT_2_GOAL_CASES)},
    )
    component_3_goal_cases: int = Field(
        default=DEFAULT_COMPONENT_3_GOAL_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_COMPONENT_3_GOAL_CASES)},
    )
    component_4_goal_cases: int = Field(
        default=DEFAULT_COMPONENT_4_GOAL_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_COMPONENT_4_GOAL_CASES)},
    )
    anes_a_goal_pause_goal_cases: int | None = Field(default=None, nullable=True)
    personal_goal_anes_a_cases: int = Field(
        default=DEFAULT_PERSONAL_GOAL_ANES_A_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_PERSONAL_GOAL_ANES_A_CASES)},
    )
    personal_goal_anes_b_cases: int = Field(
        default=DEFAULT_PERSONAL_GOAL_ANES_B_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_PERSONAL_GOAL_ANES_B_CASES)},
    )
    personal_goal_anes_c_cases: int = Field(
        default=DEFAULT_PERSONAL_GOAL_ANES_C_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_PERSONAL_GOAL_ANES_C_CASES)},
    )
    personal_goal_anes_d_cases: int = Field(
        default=DEFAULT_PERSONAL_GOAL_ANES_D_CASES,
        nullable=False,
        sa_column_kwargs={"server_default": str(DEFAULT_PERSONAL_GOAL_ANES_D_CASES)},
    )
    future_auto_created_blocks_intake_enabled: bool = Field(
        default=True, nullable=False, sa_column_kwargs={"server_default": text("true")}
    )
    study_time_override_utc: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    study_time_changed_at_real_utc: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    study_time_changed_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    updated_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class StudyGoalMilestone(TimestampedModel, table=True):
    __tablename__ = "study_goal_milestones"
    __table_args__ = (
        UniqueConstraint(
            "goal_key",
            "goal_value",
            name="uq_study_goal_milestones_goal_key_value",
        ),
        Index("ix_study_goal_milestones_reached_at", "reached_at"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    goal_key: str = Field(sa_column=Column(String(80), nullable=False))
    goal_value: int = Field(nullable=False)
    reached_count: int = Field(nullable=False)
    progress_snapshot_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    reached_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    detected_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    trigger_source: str = Field(sa_column=Column(String(80), nullable=False))
    actor_user_id: UUID | None = Field(default=None, foreign_key="users.id")


class StudyGoalEmailDelivery(TimestampedModel, table=True):
    __tablename__ = "study_goal_email_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "milestone_id",
            "normalized_recipient_email",
            name="uq_study_goal_email_delivery_milestone_recipient",
        ),
        Index("ix_study_goal_email_deliveries_status_due", "status", "next_attempt_at"),
        Index("ix_study_goal_email_deliveries_milestone", "milestone_id"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    milestone_id: UUID = Field(foreign_key="study_goal_milestones.id", nullable=False)
    recipient_email: str = Field(sa_column=Column(String(255), nullable=False))
    normalized_recipient_email: str = Field(sa_column=Column(String(255), nullable=False))
    status: StudyGoalEmailDeliveryStatus = Field(
        default=StudyGoalEmailDeliveryStatus.PENDING,
        sa_column=Column(String(32), nullable=False),
    )
    attempt_count: int = Field(default=0, nullable=False)
    last_attempt_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True)),
    )
    next_attempt_at: datetime | None = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True)),
    )
    sent_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    subject: str = Field(sa_column=Column(String(255), nullable=False))
    text_body: str = Field(sa_column=Column(Text, nullable=False))
    error_text: str | None = Field(default=None, sa_column=Column(Text))


class RaterStatusEmailDelivery(TimestampedModel, table=True):
    __tablename__ = "rater_status_email_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "period_start_local",
            "period_end_local_exclusive",
            name="uq_rater_status_email_delivery_user_period",
        ),
        Index("ix_rater_status_email_deliveries_status_due", "status", "next_attempt_at"),
        Index("ix_rater_status_email_deliveries_user", "user_id"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", nullable=False)
    period_start_local: date = Field(sa_column=Column(Date, nullable=False))
    period_end_local_exclusive: date = Field(sa_column=Column(Date, nullable=False))
    timezone: str = Field(sa_column=Column(String(120), nullable=False))
    status: RaterStatusEmailDeliveryStatus = Field(
        default=RaterStatusEmailDeliveryStatus.PENDING,
        sa_column=Column(String(32), nullable=False),
    )
    not_before: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    attempt_count: int = Field(default=0, nullable=False)
    last_attempt_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    next_attempt_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    sent_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    subject: str | None = Field(default=None, sa_column=Column(String(255)))
    text_body: str | None = Field(default=None, sa_column=Column(Text))
    error_text: str | None = Field(default=None, sa_column=Column(Text))
    trigger_sources_json: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False),
    )


class AdminNotification(TimestampedModel, table=True):
    __tablename__ = "admin_notifications"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    severity: NotificationSeverity = Field(sa_column=Column(String(16), nullable=False))
    category: str = Field(sa_column=Column(String(64), nullable=False))
    fingerprint: str | None = Field(default=None, sa_column=Column(String(255)))
    title: str = Field(sa_column=Column(String(255), nullable=False))
    message: str = Field(sa_column=Column(Text, nullable=False))
    action_path: str | None = Field(default=None, sa_column=Column(String(512)))
    entity_type: str | None = Field(default=None, sa_column=Column(String(64)))
    entity_id: str | None = Field(default=None, sa_column=Column(String(128)))
    created_by_user_id: UUID | None = Field(default=None, foreign_key="users.id")
    occurrence_count: int = Field(default=1, nullable=False)
    last_occurred_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    read_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    dismissed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class AuthLoginAttempt(StudyAppModel, table=True):
    __tablename__ = "auth_login_attempts"
    __table_args__ = (Index("ix_auth_login_attempts_key_occurred_at", "key", "occurred_at"),)

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    key: str = Field(sa_column=Column(String(120), nullable=False))
    occurred_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
