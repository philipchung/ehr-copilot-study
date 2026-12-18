"""Shared task reset helpers for reassignment workflows."""

from __future__ import annotations

from sqlmodel import Session
from study_app.models import (
    AssignmentDecision,
    StudyRole,
    Task,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import (
    prepare_task_for_ownership_queue,
    release_task_ownership_for_queue,
)


def reset_secondary_task_ownership_for_reassignment_queue(
    session: Session,
    *,
    task: Task,
) -> None:
    if task.role == StudyRole.A:
        return
    now = study_now(session)
    if task.current_assignment_decision_id is not None:
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        if (
            assignment is not None
            and assignment.ownership_ended_at is None
            and assignment.released_at is None
        ):
            release_task_ownership_for_queue(
                session,
                task=task,
                assignment=assignment,
                reason="reassignment_reset",
                timer_snapshot=None,
                occurred_at=now,
                actor_user_id=None,
            )
            return
    prepare_task_for_ownership_queue(session, task=task, occurred_at=now)


def reset_secondary_task_for_reassignment(session: Session, *, task: Task) -> None:
    reset_secondary_task_ownership_for_reassignment_queue(session, task=task)
