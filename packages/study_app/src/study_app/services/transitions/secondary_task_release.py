"""Centralized release-to-reassignment transitions for Anes-B/C/D tasks."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal, TypeVar
from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, select
from study_app.db import advisory_lock, stable_advisory_lock_key
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    Case,
    CaseParticipant,
    NotificationSeverity,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    StudyRole,
    SystemEventType,
    Task,
    TaskAssignmentRestriction,
    TaskEventType,
    TaskReleaseEligibilityReasonCode,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.schemas_workflow import TaskEditLeaseIdentity, TaskTimerSnapshot
from study_app.services.assignment_queue import upsert_assignment_queue_item
from study_app.services.assignment_resolution import require_current_secondary_task_ownership
from study_app.services.assignments import _role_lock_key
from study_app.services.block_planner_shared import (
    PLANNER_EVALUATOR_ROLES,
    block_planner_mutation_lock_key,
)
from study_app.services.case_participants import upsert_case_participant_record
from study_app.services.events import log_system_event
from study_app.services.notifications import build_admin_cases_action_path, create_notification
from study_app.services.reviewer_assignment_concern_queries import (
    OPEN_CONCERN_STATUSES,
    active_assignment_concern_for_task,
    assignment_concern_by_id,
    assignment_concern_matches_current_task_ownership,
)
from study_app.services.reviewer_assignment_concern_transitions import (
    resolve_assignment_concern_record,
)
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_edit_leases import (
    require_admitted_task_edit_lease,
    require_owned_task_edit_lease,
)
from study_app.services.task_ownership import release_task_ownership_for_queue
from study_app.services.task_restrictions import create_task_restriction
from study_app.services.task_state_helpers import task_is_locked_or_submitted
from study_app.services.task_timer_events import (
    closeout_artifact_timing_from_events,
    record_artifact_timing_event,
)
from study_app.services.task_work_artifact_status import task_work_artifact_status_matches_task
from study_app.services.task_work_context import require_assignment_task_work_context
from study_app.services.workflow_common import sync_case_state
from study_app.sqltypes import sql_attr

LeaseValidationMode = Literal["live", "admitted"]


class SecondaryTaskReleaseReason(StrEnum):
    REVIEWER_PRIOR_CARE_DECLINE = "reviewer_prior_care_decline"
    REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE = "reviewer_insufficient_expertise_decline"
    REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN = "reviewer_confirmed_assignment_concern"
    ADMIN_ASSIGNMENT_CONCERN_RELEASE = "admin_assignment_concern_release"
    ADMIN_GENERIC_RELEASE = "admin_generic_release"
    ADMIN_RESTRICTION_RELEASE_AND_BLOCK = "admin_restriction_release_and_block"
    PARTICIPANT_CONFLICT_UNSTARTED = "participant_conflict_unstarted"


@dataclass(frozen=True)
class SecondaryTaskReleasePolicy:
    queue_reason: AssignmentQueueReason
    assignment_eligibility_status: ReviewerEligibilityStatus | None
    concern_resolution_status: ReviewerAssignmentConcernStatus | None
    restriction_source: TaskRestrictionSource | None
    restriction_reason_code: TaskRestrictionReasonCode | None
    create_restriction_by_default: bool
    add_released_user_as_case_participant: bool
    notification_category: str
    reviewer_initiated: bool
    requires_active_concern: bool
    forbids_active_concern: bool
    supports_create_restriction: bool


@dataclass(frozen=True)
class SecondaryTaskReleaseResult:
    task: Task
    case: Case
    assignment: AssignmentDecision | None
    released_user_id: UUID | None
    queue_item: AssignmentQueueItem | None
    restriction: TaskAssignmentRestriction | None
    concern: ReviewerAssignmentConcern | None
    participant: CaseParticipant | None
    occurred_at: datetime


@dataclass(frozen=True)
class SecondaryTaskReleaseEffects:
    queue_reason: AssignmentQueueReason
    will_queue: bool
    will_release_assignment: bool
    will_clear_task_assignee: bool
    will_clear_due_at: bool
    will_create_restriction: bool
    restriction_source: TaskRestrictionSource | None
    restriction_reason_code: TaskRestrictionReasonCode | None
    restricted_user_id: UUID | None
    will_add_case_participant: bool
    participant_user_id: UUID | None
    concern_resolution_status: ReviewerAssignmentConcernStatus | None


@dataclass(frozen=True)
class SecondaryTaskReleasePlan:
    candidate: SecondaryReleaseCandidate
    effects: SecondaryTaskReleaseEffects


@dataclass(frozen=True)
class SecondaryTaskReleaseEligibility:
    eligible: bool
    reason: str | None = None
    reason_code: TaskReleaseEligibilityReasonCode | None = None


@dataclass(frozen=True)
class SecondaryTaskReleaseEligibilityInput:
    """Preloaded release eligibility inputs for one secondary task."""

    task: Task
    case: Case | None
    current_artifact: TaskWorkArtifact | None
    current_read_artifact: TaskWorkArtifact | None
    assignment: AssignmentDecision | None
    active_assignment_count: int
    active_concern: ReviewerAssignmentConcern | None


@dataclass(frozen=True)
class SecondaryTaskReleaseRequest:
    task: Task
    reason_kind: SecondaryTaskReleaseReason | str
    reason_note: str
    lease_identity: TaskEditLeaseIdentity | None = None
    timer_snapshot: TaskTimerSnapshot | None = None
    concern: ReviewerAssignmentConcern | None = None
    create_restriction: bool | None = None
    restricted_user_id: UUID | None = None
    notification_message: str | None = None
    event_metadata: dict[str, Any] | None = None
    lease_validation_mode: LeaseValidationMode = "live"


@dataclass(frozen=True)
class SecondaryReleaseCandidate:
    task: Task
    case: Case
    role: StudyRole
    policy: SecondaryTaskReleasePolicy
    reason_kind: SecondaryTaskReleaseReason
    reason_note: str
    assignment: AssignmentDecision
    concern: ReviewerAssignmentConcern | None
    create_restriction: bool | None
    restricted_user_id: UUID | None
    notification_message: str | None
    event_metadata: dict[str, Any]


POLICIES: dict[SecondaryTaskReleaseReason, SecondaryTaskReleasePolicy] = {
    SecondaryTaskReleaseReason.REVIEWER_PRIOR_CARE_DECLINE: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
        assignment_eligibility_status=ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
        concern_resolution_status=None,
        restriction_source=TaskRestrictionSource.ASSIGNMENT_CONCERN_RESOLUTION,
        restriction_reason_code=TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP,
        create_restriction_by_default=True,
        add_released_user_as_case_participant=True,
        notification_category="assignment_concern",
        reviewer_initiated=True,
        requires_active_concern=False,
        forbids_active_concern=True,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED,
        assignment_eligibility_status=ReviewerEligibilityStatus.DECLINED_INSUFFICIENT_EXPERTISE,
        concern_resolution_status=None,
        restriction_source=TaskRestrictionSource.ASSIGNMENT_CONCERN_RESOLUTION,
        restriction_reason_code=TaskRestrictionReasonCode.COVERAGE_DECISION,
        create_restriction_by_default=True,
        add_released_user_as_case_participant=False,
        notification_category="reassignment",
        reviewer_initiated=True,
        requires_active_concern=False,
        forbids_active_concern=True,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
        assignment_eligibility_status=ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
        concern_resolution_status=ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN,
        restriction_source=TaskRestrictionSource.ASSIGNMENT_CONCERN_RESOLUTION,
        restriction_reason_code=TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP,
        create_restriction_by_default=True,
        add_released_user_as_case_participant=False,
        notification_category="assignment_concern",
        reviewer_initiated=True,
        requires_active_concern=True,
        forbids_active_concern=False,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
        assignment_eligibility_status=None,
        concern_resolution_status=ReviewerAssignmentConcernStatus.ADMIN_RELEASED_TASK,
        restriction_source=TaskRestrictionSource.ASSIGNMENT_CONCERN_RESOLUTION,
        restriction_reason_code=TaskRestrictionReasonCode.ASSIGNMENT_CONCERN_CONFLICT,
        create_restriction_by_default=False,
        add_released_user_as_case_participant=False,
        notification_category="assignment_concern",
        reviewer_initiated=False,
        requires_active_concern=True,
        forbids_active_concern=False,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FROM_LIVE,
        assignment_eligibility_status=None,
        concern_resolution_status=None,
        restriction_source=TaskRestrictionSource.MANUAL_ADMIN,
        restriction_reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
        create_restriction_by_default=False,
        add_released_user_as_case_participant=False,
        notification_category="reassignment",
        reviewer_initiated=False,
        requires_active_concern=False,
        forbids_active_concern=True,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.ADMIN_RESTRICTION_RELEASE_AND_BLOCK: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FROM_LIVE,
        assignment_eligibility_status=None,
        concern_resolution_status=None,
        restriction_source=TaskRestrictionSource.MANUAL_ADMIN,
        restriction_reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
        create_restriction_by_default=True,
        add_released_user_as_case_participant=False,
        notification_category="reassignment",
        reviewer_initiated=False,
        requires_active_concern=False,
        forbids_active_concern=True,
        supports_create_restriction=True,
    ),
    SecondaryTaskReleaseReason.PARTICIPANT_CONFLICT_UNSTARTED: SecondaryTaskReleasePolicy(
        queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
        assignment_eligibility_status=None,
        concern_resolution_status=None,
        restriction_source=None,
        restriction_reason_code=None,
        create_restriction_by_default=False,
        add_released_user_as_case_participant=False,
        notification_category="assignment_concern",
        reviewer_initiated=False,
        requires_active_concern=False,
        forbids_active_concern=False,
        supports_create_restriction=False,
    ),
}


OPEN_RELEASE_STATUSES = {
    TaskStatus.TASK_ASSIGNED,
    TaskStatus.TASK_IN_PROGRESS,
    TaskStatus.TASK_OVERDUE_WARNING,
    TaskStatus.TASK_OVERDUE_ESCALATED,
}

SECONDARY_TASK_RELEASE_LOCK_NAMESPACE = "secondary-task-release"
_RELEASE_ELIGIBILITY_REASON_CODE_ATTR = "release_eligibility_reason_code"
_ACTIVE_CONCERN_UNSET = object()
_ReleaseErrorT = TypeVar("_ReleaseErrorT", bound=Exception)


def _eligibility_reason_code(
    error: Exception,
    *,
    fallback: TaskReleaseEligibilityReasonCode,
) -> TaskReleaseEligibilityReasonCode:
    reason_code = getattr(error, _RELEASE_ELIGIBILITY_REASON_CODE_ATTR, None)
    if isinstance(reason_code, TaskReleaseEligibilityReasonCode):
        return reason_code
    if isinstance(reason_code, str):
        return TaskReleaseEligibilityReasonCode(reason_code)
    return fallback


def _with_eligibility_reason_code(
    error: _ReleaseErrorT,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> _ReleaseErrorT:
    setattr(error, _RELEASE_ELIGIBILITY_REASON_CODE_ATTR, reason_code)
    return error


def _release_bad_request(
    message: str,
    *,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> DomainBadRequestError:
    return _with_eligibility_reason_code(
        DomainBadRequestError(message),
        reason_code,
    )


def _release_conflict(
    message: str,
    *,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> DomainConflictError:
    return _with_eligibility_reason_code(
        DomainConflictError(message),
        reason_code,
    )


def _release_invariant(
    message: str,
    *,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> DomainInvariantError:
    return _with_eligibility_reason_code(
        DomainInvariantError(message),
        reason_code,
    )


def _release_permission_error(
    message: str,
    *,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> PermissionError:
    return _with_eligibility_reason_code(
        PermissionError(message),
        reason_code,
    )


def _release_ineligible(
    reason: str,
    reason_code: TaskReleaseEligibilityReasonCode,
) -> SecondaryTaskReleaseEligibility:
    return SecondaryTaskReleaseEligibility(
        eligible=False,
        reason=reason,
        reason_code=reason_code,
    )


def _raise_release_eligibility_failure(
    eligibility: SecondaryTaskReleaseEligibility,
) -> None:
    if eligibility.eligible:
        return
    message = eligibility.reason or "Task is not eligible for release."
    reason_code = eligibility.reason_code or TaskReleaseEligibilityReasonCode.CONFLICT
    if reason_code == TaskReleaseEligibilityReasonCode.PERMISSION_DENIED:
        raise _release_permission_error(message, reason_code=reason_code)
    if reason_code in {
        TaskReleaseEligibilityReasonCode.BAD_REQUEST,
        TaskReleaseEligibilityReasonCode.REASON_REQUIRED,
        TaskReleaseEligibilityReasonCode.UNSUPPORTED_REASON,
    }:
        raise _release_bad_request(message, reason_code=reason_code)
    if reason_code in {
        TaskReleaseEligibilityReasonCode.CASE_MISSING,
        TaskReleaseEligibilityReasonCode.INVARIANT,
        TaskReleaseEligibilityReasonCode.OWNERSHIP_INCONSISTENT,
        TaskReleaseEligibilityReasonCode.ASSIGNMENT_MISSING,
        TaskReleaseEligibilityReasonCode.ASSIGNEE_MISSING,
        TaskReleaseEligibilityReasonCode.TASK_MISSING,
        TaskReleaseEligibilityReasonCode.RESTRICTION_PLAN_INCOMPLETE,
    }:
        raise _release_invariant(message, reason_code=reason_code)
    raise _release_conflict(message, reason_code=reason_code)


def _require_reason(reason_note: str) -> str:
    try:
        return str(normalize_required_reason(reason_note))
    except ValueError as exc:
        raise _release_bad_request(
            "Reason is required.",
            reason_code=TaskReleaseEligibilityReasonCode.REASON_REQUIRED,
        ) from exc


def _coerce_reason_kind(
    reason_kind: SecondaryTaskReleaseReason | str,
) -> SecondaryTaskReleaseReason:
    try:
        return (
            reason_kind
            if isinstance(reason_kind, SecondaryTaskReleaseReason)
            else SecondaryTaskReleaseReason(str(reason_kind))
        )
    except ValueError as exc:
        raise _release_bad_request(
            "Unsupported secondary task release reason.",
            reason_code=TaskReleaseEligibilityReasonCode.UNSUPPORTED_REASON,
        ) from exc


def _release_lock_key(*, case: Case, role: StudyRole) -> int:
    return stable_advisory_lock_key(SECONDARY_TASK_RELEASE_LOCK_NAMESPACE, case.id, role.value)


def _current_read_artifact_for_input(
    task: Task,
    artifact: TaskWorkArtifact | None,
) -> TaskWorkArtifact | None:
    if artifact is None:
        return None
    return (
        artifact
        if artifact.task_id == task.id
        and artifact.case_id == task.case_id
        and str(artifact.role) == str(task.role)
        else None
    )


def release_eligibility_input_from_preloaded(
    *,
    task: Task,
    case: Case | None,
    artifact: TaskWorkArtifact | None,
    assignment: AssignmentDecision | None,
    active_assignment_count: int,
    active_concern: ReviewerAssignmentConcern | None,
) -> SecondaryTaskReleaseEligibilityInput:
    return SecondaryTaskReleaseEligibilityInput(
        task=task,
        case=case,
        current_artifact=artifact,
        current_read_artifact=_current_read_artifact_for_input(task, artifact),
        assignment=assignment,
        active_assignment_count=active_assignment_count,
        active_concern=active_concern,
    )


def _release_eligibility_input_from_session(
    session: Session,
    *,
    task: Task,
    case: Case | None,
    active_concern: ReviewerAssignmentConcern | None | object = _ACTIVE_CONCERN_UNSET,
) -> SecondaryTaskReleaseEligibilityInput:
    artifact = (
        session.get(TaskWorkArtifact, task.current_work_artifact_id)
        if task.current_work_artifact_id is not None
        else None
    )
    assignment = (
        session.get(AssignmentDecision, task.current_assignment_decision_id)
        if task.current_assignment_decision_id is not None
        else None
    )
    active_assignment_count = (
        session.exec(
            select(func.count())
            .select_from(AssignmentDecision)
            .where(
                sql_attr(AssignmentDecision.task_id) == task.id,
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
        ).one()
        if task.id is not None
        else 0
    )
    resolved_active_concern = active_concern
    if active_concern is _ACTIVE_CONCERN_UNSET:
        resolved_active_concern = active_assignment_concern_for_task(
            session,
            task_id=task.id,
            task=task,
            for_update=False,
        )
    return release_eligibility_input_from_preloaded(
        task=task,
        case=case,
        artifact=artifact,
        assignment=assignment,
        active_assignment_count=int(active_assignment_count),
        active_concern=(
            resolved_active_concern
            if isinstance(resolved_active_concern, ReviewerAssignmentConcern)
            else None
        ),
    )


def evaluate_secondary_release_eligibility(
    release_input: SecondaryTaskReleaseEligibilityInput,
    *,
    policy: SecondaryTaskReleasePolicy,
    reason_kind: SecondaryTaskReleaseReason,
    actor: User | None = None,
    create_restriction: bool | None = False,
    check_active_concern_policy: bool = True,
    check_ownership: bool = True,
) -> SecondaryTaskReleaseEligibility:
    task = release_input.task
    if create_restriction is True and not policy.supports_create_restriction:
        return _release_ineligible(
            "This release reason does not support creating assignment restrictions.",
            TaskReleaseEligibilityReasonCode.BAD_REQUEST,
        )
    if release_input.case is None:
        return _release_ineligible(
            "Case not found for task release.",
            TaskReleaseEligibilityReasonCode.CASE_MISSING,
        )
    try:
        role = StudyRole(str(task.role))
    except ValueError:
        return _release_ineligible(
            "Task has an invalid role.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if role == StudyRole.A:
        return _release_ineligible(
            "Secondary task release supports only Anes-B/C/D tasks.",
            TaskReleaseEligibilityReasonCode.UNSUPPORTED_ROLE,
        )
    if task_is_locked_or_submitted(task, artifact=release_input.current_read_artifact):
        return _release_ineligible(
            "Completed or submitted tasks cannot be released for reassignment.",
            TaskReleaseEligibilityReasonCode.TASK_TERMINAL,
        )
    if task.status not in OPEN_RELEASE_STATUSES:
        return _release_ineligible(
            "This task is not currently assigned and cannot be released.",
            TaskReleaseEligibilityReasonCode.TASK_NOT_ASSIGNED,
        )
    if policy.reviewer_initiated:
        if actor is None:
            return _release_ineligible(
                "Reviewer-initiated release requires an actor.",
                TaskReleaseEligibilityReasonCode.ACTOR_REQUIRED,
            )
        if task.assignee_user_id != actor.id:
            return _release_ineligible(
                "Only the assigned reviewer may release this task.",
                TaskReleaseEligibilityReasonCode.PERMISSION_DENIED,
            )
    active_concern = release_input.active_concern
    if check_active_concern_policy:
        if (
            active_concern is not None
            and reason_kind == SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE
            and active_concern.status != ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
        ):
            return _release_ineligible(
                "Only escalated assignment concerns may be released by admin.",
                TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_NOT_ESCALATED,
            )
        if policy.requires_active_concern and active_concern is None:
            return _release_ineligible(
                "No active assignment concern was found for this task.",
                TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_REQUIRED,
            )
        if policy.forbids_active_concern and active_concern is not None:
            return _release_ineligible(
                "Resolve the active assignment concern before releasing this task.",
                TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_ACTIVE,
            )
    if not check_ownership:
        return SecondaryTaskReleaseEligibility(eligible=True)
    return _release_eligibility_from_ownership_input(
        release_input,
        role=role,
        actor=actor,
        reviewer_initiated=policy.reviewer_initiated,
    )


def _release_eligibility_from_ownership_input(
    release_input: SecondaryTaskReleaseEligibilityInput,
    *,
    role: StudyRole,
    actor: User | None,
    reviewer_initiated: bool,
) -> SecondaryTaskReleaseEligibility:
    task = release_input.task
    artifact = release_input.current_artifact
    if task.assignee_user_id is None:
        if task.current_assignment_decision_id is not None:
            return _release_ineligible(
                "Unassigned task has a current assignment pointer.",
                TaskReleaseEligibilityReasonCode.INVARIANT,
            )
        if task.current_work_artifact_id is not None:
            return _release_ineligible(
                "Unassigned task has a current work artifact pointer.",
                TaskReleaseEligibilityReasonCode.INVARIANT,
            )
        return _release_ineligible(
            "Current task assignment is missing.",
            TaskReleaseEligibilityReasonCode.ASSIGNMENT_MISSING,
        )
    if task.current_assignment_decision_id is None:
        return _release_ineligible(
            "Task current assignment pointer is missing.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if task.current_work_artifact_id is None:
        return _release_ineligible(
            "Assigned task is missing its current work artifact pointer.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    assignment = release_input.assignment
    if assignment is None:
        return _release_ineligible(
            "Task current assignment is missing.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment.ownership_ended_at is not None:
        return _release_ineligible(
            "Active task assignment has already ended.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment.case_id != task.case_id:
        return _release_ineligible(
            "Active task assignment does not match task case.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    try:
        assignment_role = StudyRole(str(assignment.role))
    except ValueError:
        return _release_ineligible(
            "Active task assignment has an invalid role.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment_role != role:
        return _release_ineligible(
            "Active task assignment does not match task role.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment.task_id != task.id:
        return _release_ineligible(
            "Active task assignment does not point to this task.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment.assigned_user_id != task.assignee_user_id:
        return _release_ineligible(
            "Active task assignment does not match task assignee.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if release_input.active_assignment_count > 1:
        return _release_ineligible(
            "Task has multiple active assignments.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact is None:
        return _release_ineligible(
            "Task current work artifact is missing.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact.task_id != task.id:
        return _release_ineligible(
            "Current task artifact does not point to this task.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact.case_id != task.case_id:
        return _release_ineligible(
            "Current task artifact does not match task case.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    try:
        artifact_role = StudyRole(str(artifact.role))
    except ValueError:
        return _release_ineligible(
            "Current task artifact has an invalid role.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact_role != role:
        return _release_ineligible(
            "Current task artifact does not match task role.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact.owner_user_id != task.assignee_user_id:
        return _release_ineligible(
            "Current task artifact does not match task assignee.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact.current_assignment_id is None:
        return _release_ineligible(
            "Current task artifact is missing its active assignment pointer.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if artifact.current_assignment_id != assignment.id:
        return _release_ineligible(
            "Current task artifact does not match active task assignment.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if assignment.task_work_artifact_id != artifact.id:
        return _release_ineligible(
            "Active task assignment does not match current task artifact.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    try:
        artifact_status_matches = task_work_artifact_status_matches_task(
            task_status=task.status,
            artifact_status=artifact.status,
        )
    except ValueError:
        artifact_status_matches = False
    if not artifact_status_matches:
        return _release_ineligible(
            "Current task artifact status does not match task state.",
            TaskReleaseEligibilityReasonCode.INVARIANT,
        )
    if reviewer_initiated and actor is not None and assignment.assigned_user_id != actor.id:
        return _release_ineligible(
            "Only the assigned reviewer may release this task.",
            TaskReleaseEligibilityReasonCode.PERMISSION_DENIED,
        )
    return SecondaryTaskReleaseEligibility(eligible=True)


def _resolve_release_concern(
    session: Session,
    *,
    task: Task,
    actor: User | None,
    policy: SecondaryTaskReleasePolicy,
    reason_kind: SecondaryTaskReleaseReason,
    concern: ReviewerAssignmentConcern | None,
    for_update: bool,
) -> ReviewerAssignmentConcern | None:
    active_concern = None
    if concern is not None:
        active_concern = assignment_concern_by_id(
            session,
            concern_id=concern.id,
            for_update=for_update,
        )
        if active_concern is None:
            raise _release_conflict(
                "Assignment concern was not found.",
                reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_MISSING,
            )
        if active_concern.task_id != task.id or active_concern.case_id != task.case_id:
            raise _release_conflict(
                "Assignment concern does not belong to this task.",
                reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_MISMATCH,
            )
        if active_concern.status not in OPEN_CONCERN_STATUSES:
            raise _release_conflict(
                "Assignment concern has already been resolved.",
                reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_RESOLVED,
            )
        if not assignment_concern_matches_current_task_ownership(
            active_concern,
            task=task,
        ):
            raise _release_conflict(
                "Assignment concern is no longer active for this task.",
                reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_INACTIVE,
            )
    else:
        active_concern = active_assignment_concern_for_task(
            session,
            task_id=task.id,
            task=task,
            for_update=for_update,
        )

    if active_concern is not None and policy.reviewer_initiated:
        if actor is None:
            raise _release_conflict(
                "Reviewer-initiated release requires an actor.",
                reason_code=TaskReleaseEligibilityReasonCode.ACTOR_REQUIRED,
            )
        if active_concern.reviewer_user_id != actor.id:
            raise _release_permission_error(
                "Only the concerned reviewer may release this task.",
                reason_code=TaskReleaseEligibilityReasonCode.PERMISSION_DENIED,
            )
    if (
        active_concern is not None
        and reason_kind == SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE
        and active_concern.status != ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
    ):
        raise _release_conflict(
            "Only escalated assignment concerns may be released by admin.",
            reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_NOT_ESCALATED,
        )
    return active_concern


def _restriction_reason_code(
    *,
    policy: SecondaryTaskReleasePolicy,
    event_metadata: dict[str, Any],
) -> TaskRestrictionReasonCode | None:
    raw_code = event_metadata.get("restriction_reason_code")
    if raw_code is None:
        return policy.restriction_reason_code
    return (
        raw_code
        if isinstance(raw_code, TaskRestrictionReasonCode)
        else TaskRestrictionReasonCode(str(raw_code))
    )


def _notification_message(
    *,
    actor: User | None,
    task: Task,
    reason_kind: SecondaryTaskReleaseReason,
    reason_note: str,
    notification_message: str | None,
) -> str:
    if notification_message:
        return notification_message
    actor_name = actor.display_name if actor is not None else "System"
    role = StudyRole(str(task.role)).value
    if reason_kind == SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE:
        return f"{actor_name} skipped this {role} task due to insufficient expertise."
    if reason_kind in {
        SecondaryTaskReleaseReason.REVIEWER_PRIOR_CARE_DECLINE,
        SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN,
    }:
        return f"{actor_name} skipped this {role} task due to prior patient care."
    return reason_note


def _assignment_override_reason(reason_kind: SecondaryTaskReleaseReason) -> str:
    return {
        SecondaryTaskReleaseReason.REVIEWER_PRIOR_CARE_DECLINE: "reviewer_prior_patient_care",
        SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE: (
            "reviewer_insufficient_expertise"
        ),
        SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN: (
            "reviewer_confirmed_prior_participation"
        ),
        SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE: (
            "admin_resolved_assignment_concern_release"
        ),
        SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE: "admin_generic_release",
        SecondaryTaskReleaseReason.ADMIN_RESTRICTION_RELEASE_AND_BLOCK: (
            "admin_restriction_release_and_block"
        ),
        SecondaryTaskReleaseReason.PARTICIPANT_CONFLICT_UNSTARTED: (
            "case_participant_conflict_unstarted"
        ),
    }[reason_kind]


def _assignment_concern_resolution_payload(
    reason_kind: SecondaryTaskReleaseReason,
) -> tuple[str, dict[str, object]]:
    if reason_kind == SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE:
        return "release", {"admin_resolution": True}
    return "confirm_concern", {}


def build_secondary_release_plan(
    candidate: SecondaryReleaseCandidate,
    *,
    create_restriction: bool | None = None,
    restricted_user_id: UUID | None = None,
) -> SecondaryTaskReleasePlan:
    policy = candidate.policy
    should_create_restriction = (
        policy.create_restriction_by_default
        if create_restriction is None and candidate.create_restriction is None
        else (
            create_restriction if create_restriction is not None else candidate.create_restriction
        )
    )
    if should_create_restriction is True and not policy.supports_create_restriction:
        raise _release_bad_request(
            "This release reason does not support creating assignment restrictions.",
            reason_code=TaskReleaseEligibilityReasonCode.BAD_REQUEST,
        )
    restriction_user_id = (
        restricted_user_id or candidate.restricted_user_id or candidate.task.assignee_user_id
    )
    reason_code = _restriction_reason_code(
        policy=policy,
        event_metadata=candidate.event_metadata,
    )
    will_create_restriction = (
        bool(should_create_restriction)
        and restriction_user_id is not None
        and policy.restriction_source is not None
        and reason_code is not None
    )
    released_user_id = candidate.task.assignee_user_id
    return SecondaryTaskReleasePlan(
        candidate=candidate,
        effects=SecondaryTaskReleaseEffects(
            queue_reason=policy.queue_reason,
            will_queue=candidate.case.block_id is not None,
            will_release_assignment=True,
            will_clear_task_assignee=True,
            will_clear_due_at=True,
            will_create_restriction=will_create_restriction,
            restriction_source=policy.restriction_source if will_create_restriction else None,
            restriction_reason_code=reason_code if will_create_restriction else None,
            restricted_user_id=restriction_user_id if will_create_restriction else None,
            will_add_case_participant=(
                policy.add_released_user_as_case_participant and released_user_id is not None
            ),
            participant_user_id=(
                released_user_id
                if policy.add_released_user_as_case_participant and released_user_id is not None
                else None
            ),
            concern_resolution_status=policy.concern_resolution_status,
        ),
    )


def validate_secondary_release_candidate(
    session: Session,
    *,
    task: Task,
    actor: User | None,
    reason_kind: SecondaryTaskReleaseReason,
    reason_note: str,
    concern: ReviewerAssignmentConcern | None = None,
    create_restriction: bool | None = None,
    restricted_user_id: UUID | None = None,
    notification_message: str | None = None,
    event_metadata: dict[str, Any] | None = None,
    for_update: bool = False,
) -> SecondaryReleaseCandidate:
    normalized_reason_kind = _coerce_reason_kind(reason_kind)
    policy = POLICIES[normalized_reason_kind]
    normalized_reason_note = _require_reason(reason_note)
    metadata = event_metadata or {}
    case = session.get(Case, task.case_id)
    release_input = _release_eligibility_input_from_session(
        session,
        task=task,
        case=case,
        active_concern=None,
    )
    eligibility = evaluate_secondary_release_eligibility(
        release_input,
        policy=policy,
        reason_kind=normalized_reason_kind,
        actor=actor,
        create_restriction=create_restriction,
        check_active_concern_policy=False,
        check_ownership=False,
    )
    _raise_release_eligibility_failure(eligibility)
    if case is None:
        raise _release_invariant(
            "Case not found for task release.",
            reason_code=TaskReleaseEligibilityReasonCode.CASE_MISSING,
        )
    role = StudyRole(str(task.role))

    active_concern = _resolve_release_concern(
        session,
        task=task,
        actor=actor,
        policy=policy,
        reason_kind=normalized_reason_kind,
        concern=concern,
        for_update=for_update,
    )
    release_input = _release_eligibility_input_from_session(
        session,
        task=task,
        case=case,
        active_concern=active_concern,
    )
    eligibility = evaluate_secondary_release_eligibility(
        release_input,
        policy=policy,
        reason_kind=normalized_reason_kind,
        actor=actor,
        create_restriction=create_restriction,
        check_ownership=False,
    )
    _raise_release_eligibility_failure(eligibility)

    ownership = require_current_secondary_task_ownership(
        session,
        task=task,
        for_update=for_update,
    )
    if ownership.issues:
        raise _release_invariant(
            "Current task ownership is inconsistent: " + ", ".join(ownership.issues),
            reason_code=TaskReleaseEligibilityReasonCode.OWNERSHIP_INCONSISTENT,
        )
    assignment = ownership.assignment
    if assignment is None:
        raise _release_invariant(
            "Current task assignment is missing.",
            reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_MISSING,
        )
    if task.assignee_user_id is None:
        raise _release_invariant(
            "Assigned task is missing an assignee.",
            reason_code=TaskReleaseEligibilityReasonCode.ASSIGNEE_MISSING,
        )
    if policy.reviewer_initiated:
        if actor is not None and assignment.assigned_user_id != actor.id:
            raise _release_permission_error(
                "Only the assigned reviewer may release this task.",
                reason_code=TaskReleaseEligibilityReasonCode.PERMISSION_DENIED,
            )

    return SecondaryReleaseCandidate(
        task=task,
        case=case,
        role=role,
        policy=policy,
        reason_kind=normalized_reason_kind,
        reason_note=normalized_reason_note,
        assignment=assignment,
        concern=active_concern,
        create_restriction=create_restriction,
        restricted_user_id=restricted_user_id,
        notification_message=notification_message,
        event_metadata=metadata,
    )


def inspect_secondary_release_eligibility(
    session: Session,
    *,
    task: Task,
    reason_kind: SecondaryTaskReleaseReason = SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
    create_restriction: bool | None = False,
) -> SecondaryTaskReleaseEligibility:
    """Inspect release eligibility without applying release side effects."""

    no_autoflush = session.no_autoflush if hasattr(session, "no_autoflush") else nullcontext()
    try:
        with no_autoflush:
            normalized_reason_kind = _coerce_reason_kind(reason_kind)
            policy = POLICIES[normalized_reason_kind]
            release_input = _release_eligibility_input_from_session(
                session,
                task=task,
                case=session.get(Case, task.case_id),
            )
            return evaluate_secondary_release_eligibility(
                release_input,
                policy=policy,
                reason_kind=normalized_reason_kind,
                actor=None,
                create_restriction=create_restriction,
            )
    except DomainBadRequestError as exc:
        return SecondaryTaskReleaseEligibility(
            eligible=False,
            reason=str(exc),
            reason_code=_eligibility_reason_code(
                exc,
                fallback=TaskReleaseEligibilityReasonCode.BAD_REQUEST,
            ),
        )
    except DomainConflictError as exc:
        return SecondaryTaskReleaseEligibility(
            eligible=False,
            reason=str(exc),
            reason_code=_eligibility_reason_code(
                exc,
                fallback=TaskReleaseEligibilityReasonCode.CONFLICT,
            ),
        )
    except DomainInvariantError as exc:
        return SecondaryTaskReleaseEligibility(
            eligible=False,
            reason=str(exc),
            reason_code=_eligibility_reason_code(
                exc,
                fallback=TaskReleaseEligibilityReasonCode.INVARIANT,
            ),
        )
    except PermissionError as exc:
        return SecondaryTaskReleaseEligibility(
            eligible=False,
            reason=str(exc),
            reason_code=_eligibility_reason_code(
                exc,
                fallback=TaskReleaseEligibilityReasonCode.PERMISSION_DENIED,
            ),
        )


def _candidate_from_request(
    session: Session,
    *,
    request: SecondaryTaskReleaseRequest,
    actor: User | None,
    for_update: bool,
) -> SecondaryReleaseCandidate:
    locked_task = session.get(Task, request.task.id)
    if locked_task is None:
        raise _release_invariant(
            "Task not found for release.",
            reason_code=TaskReleaseEligibilityReasonCode.TASK_MISSING,
        )
    session.refresh(locked_task)
    return validate_secondary_release_candidate(
        session,
        task=locked_task,
        actor=actor,
        reason_kind=_coerce_reason_kind(request.reason_kind),
        reason_note=request.reason_note,
        concern=request.concern,
        create_restriction=request.create_restriction,
        restricted_user_id=request.restricted_user_id,
        notification_message=request.notification_message,
        event_metadata=request.event_metadata,
        for_update=for_update,
    )


def _acquire_release_locks(
    session: Session,
    *,
    requests: Sequence[SecondaryTaskReleaseRequest],
) -> ExitStack:
    stack = ExitStack()
    block_roles: dict[UUID, set[StudyRole]] = {}
    release_lock_keys: set[int] = set()
    for request in requests:
        task = session.get(Task, request.task.id)
        if task is None:
            raise _release_invariant(
                "Task not found for release.",
                reason_code=TaskReleaseEligibilityReasonCode.TASK_MISSING,
            )
        case = session.get(Case, task.case_id)
        if case is None:
            raise _release_invariant(
                "Case not found for task release.",
                reason_code=TaskReleaseEligibilityReasonCode.CASE_MISSING,
            )
        role = StudyRole(str(task.role))
        release_lock_keys.add(_release_lock_key(case=case, role=role))
        if case.block_id is not None:
            block_id = UUID(str(case.block_id))
            block_roles.setdefault(block_id, set()).add(role)

    sorted_block_ids = list(block_roles.keys())
    sorted_block_ids.sort(key=str)
    for block_id in sorted_block_ids:
        stack.enter_context(advisory_lock(session, block_planner_mutation_lock_key(block_id)))
    for block_id in sorted_block_ids:
        roles = block_roles[block_id]
        for role in PLANNER_EVALUATOR_ROLES:
            if role in roles:
                stack.enter_context(advisory_lock(session, _role_lock_key(block_id, role)))
    for lock_key in sorted(release_lock_keys):
        stack.enter_context(advisory_lock(session, lock_key))
    return stack


def _apply_release_candidate(
    session: Session,
    *,
    candidate: SecondaryReleaseCandidate,
    actor: User | None,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
) -> SecondaryTaskReleaseResult:
    task = candidate.task
    case = candidate.case
    policy = candidate.policy
    release_plan = build_secondary_release_plan(candidate)
    effects = release_plan.effects
    assignment = candidate.assignment
    active_concern = candidate.concern
    released_user_id = task.assignee_user_id
    if policy.assignment_eligibility_status is not None:
        assignment.reviewer_eligibility_status = policy.assignment_eligibility_status
        assignment.reviewer_eligibility_recorded_at = occurred_at
        assignment.reviewer_eligibility_recorded_by_user_id = (
            actor.id if actor is not None else None
        )
        assignment.reviewer_eligibility_note = candidate.reason_note
        session.add(assignment)
    if policy.concern_resolution_status is not None:
        if active_concern is None:
            raise _release_conflict(
                "No active assignment concern was found for this task.",
                reason_code=TaskReleaseEligibilityReasonCode.ASSIGNMENT_CONCERN_REQUIRED,
            )
        decision, concern_payload = _assignment_concern_resolution_payload(candidate.reason_kind)
        resolve_assignment_concern_record(
            session,
            concern=active_concern,
            status=policy.concern_resolution_status,
            resolved_at=occurred_at,
            actor_user_id=actor.id if actor is not None else None,
            reason=candidate.reason_note,
            decision=decision,
            task=task,
            case=case,
            payload=concern_payload,
            refresh_query_summary=False,
        )

    participant = None
    if policy.add_released_user_as_case_participant:
        participant_user = session.get(User, released_user_id)
        if participant_user is not None and actor is not None:
            participant, _created = upsert_case_participant_record(
                session,
                case=case,
                participant_user=participant_user,
                actor=actor,
            )

    work = require_assignment_task_work_context(
        session,
        task=task,
        assignment=assignment,
        actor=actor if policy.reviewer_initiated else None,
    )
    work_artifact = work.artifact
    snapshot = timer_snapshot or TaskTimerSnapshot(
        raw_elapsed_seconds=work_artifact.raw_elapsed_seconds,
        system_active_seconds=work_artifact.system_active_seconds,
    )
    if actor is not None:
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=work_artifact,
            event_type=TaskEventType.TASK_PAUSED,
            actor_user_id=actor.id,
            payload={
                "raw_elapsed_seconds": snapshot.raw_elapsed_seconds,
                "system_active_seconds": snapshot.system_active_seconds,
                "metadata": {"reason": "task_reassigned"},
            },
            occurred_at=occurred_at,
        )
    released_assignment = release_task_ownership_for_queue(
        session,
        task=task,
        assignment=assignment,
        actor_user_id=actor.id if actor is not None else None,
        timer_snapshot=snapshot,
        occurred_at=occurred_at,
        reason=_assignment_override_reason(candidate.reason_kind),
    )

    queue_item = None
    if case.block_id is not None:
        queue_item = upsert_assignment_queue_item(
            session,
            case_id=case.id,
            block_id=case.block_id,
            role=task.role,
            task_id=task.id,
            reason=policy.queue_reason,
            source_assignment_decision_id=released_assignment.id,
            metadata={
                "release_reason": candidate.reason_kind.value,
                "reason_note": candidate.reason_note,
                **candidate.event_metadata,
            },
        )

    restriction = None
    if effects.will_create_restriction:
        if (
            effects.restricted_user_id is None
            or effects.restriction_source is None
            or effects.restriction_reason_code is None
        ):
            raise _release_invariant(
                "Release restriction plan is incomplete.",
                reason_code=TaskReleaseEligibilityReasonCode.RESTRICTION_PLAN_INCOMPLETE,
            )
        restriction = create_task_restriction(
            session,
            case=case,
            role=task.role,
            restricted_user_id=effects.restricted_user_id,
            actor_user_id=actor.id if actor is not None else None,
            source=effects.restriction_source,
            reason_note=candidate.reason_note,
            reason_code=effects.restriction_reason_code,
        )

    record_artifact_timing_event(
        session,
        task_id=task.id,
        work_item=work_artifact,
        event_type=TaskEventType.TASK_RELEASED,
        actor_user_id=actor.id if actor is not None else None,
        payload={
            "reason": candidate.reason_kind.value,
            "reason_note": candidate.reason_note,
            **candidate.event_metadata,
        },
        occurred_at=occurred_at,
    )
    log_system_event(
        session,
        event_type=SystemEventType.TASK_RELEASED,
        actor_user_id=actor.id if actor is not None else None,
        case_id=case.id,
        task_id=task.id,
        block_id=case.block_id,
        payload={
            "task_id": str(task.id),
            "reason": candidate.reason_kind.value,
            "reason_note": candidate.reason_note,
            **candidate.event_metadata,
        },
        occurred_at=occurred_at,
    )
    create_notification(
        session,
        severity=NotificationSeverity.WARNING,
        category=policy.notification_category,
        fingerprint=f"secondary-release-{candidate.reason_kind.value}-{task.id}",
        title=f"Task {StudyRole(str(task.role)).value} released for reassignment",
        message=_notification_message(
            actor=actor,
            task=task,
            reason_kind=candidate.reason_kind,
            reason_note=candidate.reason_note,
            notification_message=candidate.notification_message,
        ),
        action_path=build_admin_cases_action_path(
            session,
            task_id=task.id,
            case_id=case.id,
            mode="live",
        ),
        entity_type="task",
        entity_id=str(task.id),
        created_by_user_id=actor.id if actor is not None else None,
    )
    session.flush()
    closeout_artifact_timing_from_events(
        session,
        task_id=task.id,
        work_item=work_artifact,
    )
    return SecondaryTaskReleaseResult(
        task=task,
        case=case,
        assignment=released_assignment,
        released_user_id=released_user_id,
        queue_item=queue_item,
        restriction=restriction,
        concern=active_concern,
        participant=participant,
        occurred_at=occurred_at,
    )


def _require_release_edit_lease(
    session: Session,
    *,
    candidate: SecondaryReleaseCandidate,
    request: SecondaryTaskReleaseRequest,
    actor: User | None,
) -> None:
    if not candidate.policy.reviewer_initiated:
        return
    if actor is None:
        raise _release_permission_error(
            "Reviewer-initiated release requires an actor.",
            reason_code=TaskReleaseEligibilityReasonCode.ACTOR_REQUIRED,
        )
    if request.lease_identity is None:
        raise _release_bad_request(
            "Task edit lease identity is required to release this task.",
            reason_code=TaskReleaseEligibilityReasonCode.BAD_REQUEST,
        )
    if request.lease_validation_mode == "admitted":
        require_admitted_task_edit_lease(
            session,
            task=candidate.task,
            actor=actor,
            identity=request.lease_identity,
        )
    else:
        require_owned_task_edit_lease(
            session,
            task=candidate.task,
            actor=actor,
            identity=request.lease_identity,
        )


def release_secondary_tasks(
    session: Session,
    *,
    requests: Sequence[SecondaryTaskReleaseRequest],
    actor: User | None,
    locked_candidate_validator: Callable[[Sequence[SecondaryReleaseCandidate]], None] | None = None,
) -> list[SecondaryTaskReleaseResult]:
    if not requests:
        return []
    seen_task_ids: set[UUID] = set()
    for request in requests:
        if request.task.id in seen_task_ids:
            raise _release_bad_request(
                "Duplicate task selected for release.",
                reason_code=TaskReleaseEligibilityReasonCode.DUPLICATE_TASK,
            )
        seen_task_ids.add(request.task.id)
        _require_reason(request.reason_note)
        _coerce_reason_kind(request.reason_kind)

    with _acquire_release_locks(session, requests=requests):
        candidates = [
            _candidate_from_request(
                session,
                request=request,
                actor=actor,
                for_update=True,
            )
            for request in requests
        ]
        if locked_candidate_validator is not None:
            locked_candidate_validator(candidates)
        for candidate, request in zip(candidates, requests, strict=True):
            _require_release_edit_lease(
                session,
                candidate=candidate,
                request=request,
                actor=actor,
            )
        occurred_at = study_now(session)
        results = [
            _apply_release_candidate(
                session,
                candidate=candidate,
                actor=actor,
                timer_snapshot=request.timer_snapshot,
                occurred_at=occurred_at,
            )
            for candidate, request in zip(candidates, requests, strict=True)
        ]

        if any(result.case.block_id is not None for result in results):
            from study_app.services.block_planner import refresh_working_draft_assignments

            refreshed: set[tuple[UUID, StudyRole]] = set()
            for result in results:
                if result.case.block_id is None:
                    continue
                role = StudyRole(str(result.task.role))
                refresh_key = (result.case.id, role)
                if refresh_key in refreshed:
                    continue
                refreshed.add(refresh_key)
                refresh_working_draft_assignments(
                    session,
                    case=result.case,
                    role=role,
                    actor_user_id=actor.id if actor is not None else None,
                )

        for result in results:
            sync_case_state(session, case=result.case)
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (result.task.id for result in results),
        )
        return results


def release_secondary_task(
    session: Session,
    *,
    task: Task,
    actor: User | None,
    reason_kind: SecondaryTaskReleaseReason,
    reason_note: str,
    lease_identity: TaskEditLeaseIdentity | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    concern: ReviewerAssignmentConcern | None = None,
    create_restriction: bool | None = None,
    restricted_user_id: UUID | None = None,
    notification_message: str | None = None,
    event_metadata: dict[str, Any] | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> SecondaryTaskReleaseResult:
    return release_secondary_tasks(
        session,
        requests=[
            SecondaryTaskReleaseRequest(
                task=task,
                reason_kind=reason_kind,
                reason_note=reason_note,
                lease_identity=lease_identity,
                timer_snapshot=timer_snapshot,
                concern=concern,
                create_restriction=create_restriction,
                restricted_user_id=restricted_user_id,
                notification_message=notification_message,
                event_metadata=event_metadata,
                lease_validation_mode=lease_validation_mode,
            )
        ],
        actor=actor,
    )[0]
