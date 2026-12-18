"""Reviewer assignment concern status transitions and timeline events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    Case,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernEvent,
    ReviewerAssignmentConcernEventType,
    ReviewerAssignmentConcernKind,
    ReviewerAssignmentConcernStatus,
    SystemEventType,
    Task,
    TaskEventType,
)
from study_app.services.events import log_system_event, log_task_event
from study_app.services.reviewer_assignment_concern_queries import OPEN_CONCERN_STATUSES
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.sqltypes import sql_attr

_STATUS_EVENT_TYPE: dict[
    ReviewerAssignmentConcernStatus,
    ReviewerAssignmentConcernEventType,
] = {
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN: (
        ReviewerAssignmentConcernEventType.ESCALATED_TO_ADMIN
    ),
    ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN: (
        ReviewerAssignmentConcernEventType.REVIEWER_CONFIRMED_CONCERN
    ),
    ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE: (
        ReviewerAssignmentConcernEventType.REVIEWER_REAFFIRMED_ELIGIBLE
    ),
    ReviewerAssignmentConcernStatus.ADMIN_RELEASED_TASK: (
        ReviewerAssignmentConcernEventType.ADMIN_RELEASED_TASK
    ),
    ReviewerAssignmentConcernStatus.ADMIN_OVERRIDDEN_KEEP: (
        ReviewerAssignmentConcernEventType.ADMIN_OVERRIDDEN_KEEP
    ),
    ReviewerAssignmentConcernStatus.SOURCE_REMOVED: (
        ReviewerAssignmentConcernEventType.SOURCE_REMOVED
    ),
    ReviewerAssignmentConcernStatus.SUPERSEDED: ReviewerAssignmentConcernEventType.SUPERSEDED,
}


def _record_concern_event(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern,
    event_type: ReviewerAssignmentConcernEventType,
    actor_user_id: UUID | None,
    occurred_at: datetime,
    from_status: ReviewerAssignmentConcernStatus | None,
    to_status: ReviewerAssignmentConcernStatus | None,
    reason: str | None = None,
    payload: dict[str, object] | None = None,
) -> ReviewerAssignmentConcernEvent:
    event = ReviewerAssignmentConcernEvent(
        concern_id=concern.id,
        event_type=event_type,
        actor_user_id=actor_user_id,
        occurred_at=occurred_at,
        from_status=from_status,
        to_status=to_status,
        reason=reason,
        payload_json=payload or {},
    )
    session.add(event)
    return event


def create_or_replace_assignment_concern_record(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern | None,
    task: Task,
    case: Case,
    kind: ReviewerAssignmentConcernKind = ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT,
    reviewer_user_id: UUID,
    participant_user_id: UUID | None,
    assignment_decision_id: UUID,
    task_work_artifact_id: UUID,
    actor_user_id: UUID | None,
    opened_at: datetime,
    response_due_at: datetime | None,
    resolution_reason: str | None = None,
) -> ReviewerAssignmentConcern:
    superseded_concern = (
        concern
        if concern is not None
        and concern.status
        in {
            ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
            ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        }
        else None
    )
    if superseded_concern is not None:
        superseded_concern.status = ReviewerAssignmentConcernStatus.SUPERSEDED
        superseded_concern.resolved_at = opened_at
        superseded_concern.resolved_by_user_id = actor_user_id
        superseded_concern.resolution_reason = (
            "Assignment concern was replaced by a newer active concern."
        )
        superseded_concern.superseded_at = opened_at
        superseded_concern.updated_at = opened_at
        session.add(superseded_concern)
        session.flush([superseded_concern])
        _record_concern_event(
            session,
            concern=superseded_concern,
            event_type=ReviewerAssignmentConcernEventType.SUPERSEDED,
            actor_user_id=actor_user_id,
            occurred_at=opened_at,
            from_status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
            if superseded_concern.escalated_at
            else ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
            to_status=ReviewerAssignmentConcernStatus.SUPERSEDED,
            reason=superseded_concern.resolution_reason,
            payload={"replacement": "new_assignment_concern"},
        )

    concern = ReviewerAssignmentConcern(
        created_at=opened_at,
        updated_at=opened_at,
        kind=kind,
        task_id=task.id,
        case_id=case.id,
        assignment_decision_id=assignment_decision_id,
        task_work_artifact_id=task_work_artifact_id,
        reviewer_user_id=reviewer_user_id,
        participant_user_id=participant_user_id,
        source_user_id=participant_user_id,
        opened_by_user_id=actor_user_id,
        opened_at=opened_at,
        response_due_at=response_due_at,
        status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        resolution_reason=resolution_reason,
    )
    session.add(concern)
    if superseded_concern is not None:
        session.flush([concern])
        superseded_concern.superseded_by_concern_id = concern.id
        session.add(superseded_concern)
    else:
        session.flush([concern])
    payload = {"participant_user_id": str(participant_user_id)}
    _record_concern_event(
        session,
        concern=concern,
        event_type=ReviewerAssignmentConcernEventType.OPENED,
        actor_user_id=actor_user_id,
        occurred_at=opened_at,
        from_status=None,
        to_status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        reason=resolution_reason,
        payload=payload,
    )
    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.ASSIGNMENT_CONCERN_CREATED,
        actor_user_id=actor_user_id,
        payload=payload,
        occurred_at=opened_at,
    )
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENT_CONCERN_CREATED,
        actor_user_id=actor_user_id,
        case_id=case.id,
        task_id=task.id,
        block_id=case.block_id,
        payload=payload,
        occurred_at=opened_at,
    )
    refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return concern


def resolve_assignment_concern_record(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern,
    status: ReviewerAssignmentConcernStatus,
    resolved_at: datetime,
    actor_user_id: UUID | None,
    reason: str,
    decision: str,
    task: Task | None,
    case: Case | None,
    payload: dict[str, object] | None = None,
    refresh_query_summary: bool = True,
) -> ReviewerAssignmentConcern:
    previous_status = concern.status
    concern.status = status
    concern.resolved_at = resolved_at
    concern.resolved_by_user_id = actor_user_id
    concern.resolution_reason = reason
    if status == ReviewerAssignmentConcernStatus.SUPERSEDED:
        concern.superseded_at = resolved_at
    concern.updated_at = resolved_at
    session.add(concern)

    event_payload = {"decision": decision, **(payload or {})}
    _record_concern_event(
        session,
        concern=concern,
        event_type=_STATUS_EVENT_TYPE.get(
            status,
            ReviewerAssignmentConcernEventType.SUPERSEDED,
        ),
        actor_user_id=actor_user_id,
        occurred_at=resolved_at,
        from_status=previous_status,
        to_status=status,
        reason=reason,
        payload=event_payload,
    )
    if task is not None:
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.ASSIGNMENT_CONCERN_RESOLVED,
            actor_user_id=actor_user_id,
            payload=event_payload,
            occurred_at=resolved_at,
        )
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENT_CONCERN_RESOLVED,
        actor_user_id=actor_user_id,
        case_id=concern.case_id,
        task_id=concern.task_id,
        block_id=case.block_id if case is not None else None,
        payload=event_payload,
        occurred_at=resolved_at,
    )
    if refresh_query_summary:
        refresh_secondary_workflow_query_summary_for_tasks(session, (concern.task_id,))
    return concern


def record_terminal_assignment_concern(
    session: Session,
    *,
    task: Task,
    case: Case,
    kind: ReviewerAssignmentConcernKind,
    status: ReviewerAssignmentConcernStatus,
    reviewer_user_id: UUID,
    participant_user_id: UUID | None,
    assignment_decision_id: UUID,
    task_work_artifact_id: UUID,
    actor_user_id: UUID | None,
    occurred_at: datetime,
    reason: str,
    decision: str,
    payload: dict[str, object] | None = None,
) -> ReviewerAssignmentConcern:
    concern = ReviewerAssignmentConcern(
        created_at=occurred_at,
        updated_at=occurred_at,
        kind=kind,
        status=status,
        task_id=task.id,
        case_id=case.id,
        assignment_decision_id=assignment_decision_id,
        task_work_artifact_id=task_work_artifact_id,
        reviewer_user_id=reviewer_user_id,
        participant_user_id=participant_user_id,
        source_user_id=participant_user_id,
        opened_by_user_id=actor_user_id,
        opened_at=occurred_at,
        response_due_at=occurred_at,
        resolved_at=occurred_at,
        resolved_by_user_id=actor_user_id,
        resolution_reason=reason,
    )
    session.add(concern)
    session.flush([concern])
    event_payload = {"decision": decision, **(payload or {})}
    _record_concern_event(
        session,
        concern=concern,
        event_type=_STATUS_EVENT_TYPE[status],
        actor_user_id=actor_user_id,
        occurred_at=occurred_at,
        from_status=None,
        to_status=status,
        reason=reason,
        payload=event_payload,
    )
    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.ASSIGNMENT_CONCERN_RESOLVED,
        actor_user_id=actor_user_id,
        payload=event_payload,
        occurred_at=occurred_at,
    )
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENT_CONCERN_RESOLVED,
        actor_user_id=actor_user_id,
        case_id=case.id,
        task_id=task.id,
        block_id=case.block_id,
        payload=event_payload,
        occurred_at=occurred_at,
    )
    refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return concern


def escalate_assignment_concern_record(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern,
    escalated_at: datetime,
    task: Task | None,
    case: Case | None,
    actor_user_id: UUID | None = None,
    reason: str | None = None,
    payload: dict[str, object] | None = None,
) -> ReviewerAssignmentConcern:
    previous_status = concern.status
    concern.status = ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
    concern.escalated_at = escalated_at
    concern.updated_at = escalated_at
    session.add(concern)
    event_payload = payload or {}
    _record_concern_event(
        session,
        concern=concern,
        event_type=ReviewerAssignmentConcernEventType.ESCALATED_TO_ADMIN,
        actor_user_id=actor_user_id,
        occurred_at=escalated_at,
        from_status=previous_status,
        to_status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        reason=reason,
        payload=event_payload,
    )

    if task is not None:
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.ASSIGNMENT_CONCERN_ESCALATED,
            actor_user_id=actor_user_id,
            payload=event_payload,
            occurred_at=escalated_at,
        )
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENT_CONCERN_ESCALATED,
        actor_user_id=actor_user_id,
        case_id=concern.case_id,
        task_id=concern.task_id,
        block_id=case.block_id if case is not None else None,
        payload=event_payload,
        occurred_at=escalated_at,
    )
    refresh_secondary_workflow_query_summary_for_tasks(session, (concern.task_id,))
    return concern


def supersede_active_reviewer_assignment_concerns_for_ownership(
    session: Session,
    *,
    task: Task | None,
    case: Case | None,
    assignment_decision_id: UUID,
    task_work_artifact_id: UUID,
    superseded_at: datetime,
    actor_user_id: UUID | None,
    reason: str,
) -> list[ReviewerAssignmentConcern]:
    concerns = list(
        session.exec(
            select(ReviewerAssignmentConcern)
            .where(
                ReviewerAssignmentConcern.assignment_decision_id == assignment_decision_id,
                ReviewerAssignmentConcern.task_work_artifact_id == task_work_artifact_id,
                sql_attr(ReviewerAssignmentConcern.status).in_(tuple(OPEN_CONCERN_STATUSES)),
            )
            .with_for_update()
        ).all()
    )
    resolved: list[ReviewerAssignmentConcern] = []
    for concern in concerns:
        resolved.append(
            resolve_assignment_concern_record(
                session,
                concern=concern,
                status=ReviewerAssignmentConcernStatus.SUPERSEDED,
                resolved_at=superseded_at,
                actor_user_id=actor_user_id,
                reason=reason,
                decision="ownership_superseded",
                task=task,
                case=case,
                payload={
                    "assignment_decision_id": str(assignment_decision_id),
                    "task_work_artifact_id": str(task_work_artifact_id),
                },
                refresh_query_summary=False,
            )
        )
    refresh_secondary_workflow_query_summary_for_tasks(
        session,
        {concern.task_id for concern in resolved},
    )
    return resolved
