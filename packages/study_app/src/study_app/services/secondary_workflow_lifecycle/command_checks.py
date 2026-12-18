"""Command precondition checks for secondary workflow mutations."""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session
from study_app.auth.policies import has_user_role
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    StudyRole,
    Task,
    TaskStatus,
    User,
    UserRole,
)
from study_app.services.assignment_resolution import require_current_secondary_task_ownership
from study_app.services.reviewer_assignment_concern_queries import (
    active_assignment_concern_for_task,
)
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
    task_is_locked_or_submitted,
)

TERMINAL_REVIEWER_ELIGIBILITY_TASK_STATUSES = {
    TaskStatus.TASK_LOCKED,
    TaskStatus.TASK_SUPERSEDED,
}


@dataclass(frozen=True)
class ReviewerEligibilityCommandCheck:
    assignment: AssignmentDecision
    active_concern: ReviewerAssignmentConcern | None


def _task_is_terminal_for_reviewer_eligibility(session: Session, *, task: Task) -> bool:
    artifact = current_work_artifact_for_task_read(session, task=task)
    return bool(
        task.status in TERMINAL_REVIEWER_ELIGIBILITY_TASK_STATUSES
        or task_is_locked_or_submitted(task, artifact=artifact)
    )


def _active_assignment_for_reviewer_eligibility(
    session: Session,
    *,
    task: Task,
) -> AssignmentDecision:
    if _task_is_terminal_for_reviewer_eligibility(session, task=task):
        raise DomainConflictError("Reviewer eligibility can no longer be recorded for this task.")
    if task.assignee_user_id is None:
        raise DomainConflictError("Reviewer eligibility can no longer be recorded for this task.")

    assignment = require_current_secondary_task_ownership(session, task=task).assignment
    if assignment is None:
        raise DomainConflictError("Reviewer eligibility can no longer be recorded for this task.")
    return assignment


def require_reviewer_eligibility_command(
    session: Session,
    *,
    task: Task,
    actor: User,
    decision: ReviewerEligibilityStatus,
) -> ReviewerEligibilityCommandCheck:
    if task.role == StudyRole.A:
        raise DomainConflictError("Reviewer eligibility applies only to Anes-B/C/D tasks.")

    assignment = _active_assignment_for_reviewer_eligibility(session, task=task)
    if assignment.assigned_user_id != actor.id:
        raise PermissionError("Only the assigned reviewer may record reviewer eligibility.")
    if task.assignee_user_id != actor.id:
        raise PermissionError("Only the assignee may record reviewer eligibility.")

    active_concern = active_assignment_concern_for_task(
        session,
        task_id=task.id,
        task=task,
    )
    if decision == ReviewerEligibilityStatus.ATTESTED_ELIGIBLE and active_concern is not None:
        raise DomainConflictError(
            "Resolve the active assignment concern before attesting reviewer eligibility."
        )
    return ReviewerEligibilityCommandCheck(
        assignment=assignment,
        active_concern=active_concern,
    )


def require_reviewer_assignment_concern_response(
    session: Session,
    *,
    task: Task,
    actor: User,
) -> ReviewerAssignmentConcern:
    concern = active_assignment_concern_for_task(session, task_id=task.id, task=task)
    if concern is None:
        raise DomainConflictError("No active assignment concern was found for this task.")
    if concern.status != ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE:
        raise DomainConflictError(
            "This assignment concern is no longer awaiting reviewer response."
        )
    if task.assignee_user_id != actor.id or concern.reviewer_user_id != actor.id:
        raise PermissionError("Only the assigned reviewer may respond to this assignment concern.")
    return concern


def require_admin_pending_assignment_concern_override(
    session: Session,
    *,
    task: Task,
    actor: User,
    for_update: bool = False,
) -> ReviewerAssignmentConcern:
    if not has_user_role(session, actor.id, UserRole.ADMIN):
        raise PermissionError("Only admins may take over pending assignment concerns.")
    concern = active_assignment_concern_for_task(
        session,
        task_id=task.id,
        task=task,
        for_update=for_update,
    )
    if concern is None:
        raise DomainConflictError("No active assignment concern was found for this task.")
    if concern.status != ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE:
        raise DomainConflictError(
            "Only pending reviewer assignment concerns may be taken over by an admin."
        )
    return concern


def require_admin_escalated_assignment_concern_resolution(
    session: Session,
    *,
    task: Task,
    actor: User,
    for_update: bool = False,
) -> ReviewerAssignmentConcern:
    if not has_user_role(session, actor.id, UserRole.ADMIN):
        raise PermissionError("Only admins may resolve escalated assignment concerns.")
    concern = active_assignment_concern_for_task(
        session,
        task_id=task.id,
        task=task,
        for_update=for_update,
    )
    if concern is None:
        raise DomainConflictError("No active assignment concern was found for this task.")
    if concern.status != ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN:
        raise DomainConflictError("Only escalated assignment concerns may be resolved by an admin.")
    return concern
