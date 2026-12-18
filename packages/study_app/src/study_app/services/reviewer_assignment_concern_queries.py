"""Reviewer assignment concern query helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.models import ReviewerAssignmentConcern, ReviewerAssignmentConcernStatus, Task
from study_app.sqltypes import sql_attr

OPEN_CONCERN_STATUSES = {
    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
}


def active_assignment_concern_for_task(
    session: Session,
    *,
    task_id: UUID,
    task: Task | None = None,
    for_update: bool = False,
) -> ReviewerAssignmentConcern | None:
    task = task or session.get(Task, task_id)
    base_statement = select(ReviewerAssignmentConcern).where(
        sql_attr(ReviewerAssignmentConcern.task_id) == task_id,
        sql_attr(ReviewerAssignmentConcern.status).in_(tuple(OPEN_CONCERN_STATUSES)),
    )
    if task is not None:
        if task.current_assignment_decision_id is None or task.current_work_artifact_id is None:
            return None
        current_statement = base_statement.where(
            sql_attr(ReviewerAssignmentConcern.assignment_decision_id)
            == task.current_assignment_decision_id,
            sql_attr(ReviewerAssignmentConcern.task_work_artifact_id)
            == task.current_work_artifact_id,
        ).order_by(
            desc(sql_attr(ReviewerAssignmentConcern.opened_at)),
            desc(sql_attr(ReviewerAssignmentConcern.id)),
        )
        if for_update:
            current_statement = current_statement.with_for_update()
        return session.exec(current_statement).first()
    statement = base_statement.order_by(
        desc(sql_attr(ReviewerAssignmentConcern.opened_at)),
        desc(sql_attr(ReviewerAssignmentConcern.id)),
    )
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def assignment_concern_matches_current_task_ownership(
    concern: ReviewerAssignmentConcern,
    *,
    task: Task,
) -> bool:
    return (
        task.current_assignment_decision_id is not None
        and task.current_work_artifact_id is not None
        and concern.assignment_decision_id == task.current_assignment_decision_id
        and concern.task_work_artifact_id == task.current_work_artifact_id
    )


def assignment_concern_by_id(
    session: Session,
    *,
    concern_id: UUID,
    for_update: bool = False,
) -> ReviewerAssignmentConcern | None:
    statement = select(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.id == concern_id)
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()
