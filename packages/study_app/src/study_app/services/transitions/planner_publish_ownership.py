"""Ownership transitions for planner publish execution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlmodel import Session, select
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
)
from study_app.services.assignment_resolution import (
    TaskOwnershipSnapshot,
    require_current_secondary_task_ownership,
)
from study_app.services.block_timing import reviewer_task_due_at
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    refresh_secondary_workflow_query_summary_for_keys,
)
from study_app.services.source_anes_a_final import stamp_source_anes_a_final_if_enabled
from study_app.services.task_ownership import (
    ensure_task_for_ownership_queue,
    release_task_ownership_for_queue,
    task_work_artifact_lock,
)
from study_app.services.task_reassignment import reset_secondary_task_for_reassignment
from study_app.services.task_work_context import open_task_work_context


@dataclass(frozen=True)
class PlannerPublishOwnershipResult:
    task: Task
    assignment: AssignmentDecision


def ensure_planner_queue_task(
    session: Session,
    *,
    task: Task | None,
    case: Case,
    role: StudyRole,
    occurred_at: datetime,
) -> Task:
    queued_task = ensure_task_for_ownership_queue(
        session,
        task=task,
        case_id=case.id,
        role=role,
        occurred_at=occurred_at,
    )
    session.flush()
    return queued_task


def _resolve_planner_queue_task_from_assignment(
    session: Session,
    *,
    task: Task | None,
    case: Case,
    role: StudyRole,
    active_assignment: AssignmentDecision,
) -> Task:
    assignment_task_id = getattr(active_assignment, "task_id", None)
    if assignment_task_id is None:
        raise DomainInvariantError("Planner queue assignment is missing its task.")

    if task is None:
        if not hasattr(session, "get"):
            raise DomainInvariantError("Planner queue assignment task cannot be resolved.")
        task = session.get(Task, assignment_task_id)
        if task is None:
            raise DomainInvariantError("Planner queue assignment task is missing.")
    elif task.id != assignment_task_id:
        raise DomainInvariantError("Planner queue assignment does not match queue task.")

    if task.case_id != case.id or StudyRole(str(task.role)) != role:
        raise DomainInvariantError("Planner queue assignment task scope is inconsistent.")
    if active_assignment.case_id != case.id or StudyRole(str(active_assignment.role)) != role:
        raise DomainInvariantError("Planner queue assignment scope is inconsistent.")

    artifact_id = getattr(active_assignment, "task_work_artifact_id", None)
    if artifact_id is None:
        raise DomainInvariantError("Planner queue assignment is missing its work artifact.")
    if (
        not hasattr(session, "get")
        and getattr(task, "current_work_artifact_id", None) != artifact_id
    ):
        raise DomainInvariantError("Planner queue assignment artifact does not match queue task.")
    if not hasattr(session, "get"):
        return task

    artifact = session.get(TaskWorkArtifact, artifact_id)
    if artifact is None:
        raise DomainInvariantError("Planner queue assignment work artifact is missing.")
    if artifact.task_id != assignment_task_id or artifact.task_id != task.id:
        raise DomainInvariantError("Planner queue assignment artifact does not match task.")
    if artifact.case_id != case.id or StudyRole(str(artifact.role)) != role:
        raise DomainInvariantError("Planner queue assignment artifact scope is inconsistent.")
    if artifact.owner_user_id != active_assignment.assigned_user_id:
        raise DomainInvariantError("Planner queue assignment artifact owner is inconsistent.")
    return task


def _locked_current_task_for_publish(
    session: Session,
    *,
    task: Task,
) -> Task:
    if not hasattr(session, "exec"):
        return task
    statement = (
        select(Task)
        .where(Task.id == task.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    locked_task = session.exec(statement).first()
    if locked_task is None:
        raise DomainInvariantError("Planner publish assignment task is missing.")
    return locked_task


def _require_current_planner_assignment_ownership(
    session: Session,
    *,
    task: Task | None,
    case: Case,
    role: StudyRole,
    active_assignment: AssignmentDecision,
) -> TaskOwnershipSnapshot:
    task = _resolve_planner_queue_task_from_assignment(
        session,
        task=task,
        case=case,
        role=role,
        active_assignment=active_assignment,
    )
    with task_work_artifact_lock(session, task=task):
        task = _locked_current_task_for_publish(session, task=task)
        snapshot = require_current_secondary_task_ownership(
            session,
            task=task,
            for_update=True,
        )
        if snapshot.assignment is None or snapshot.assignment.id != active_assignment.id:
            raise DomainInvariantError("Planner publish assignment no longer owns the task.")
        return snapshot


def release_planner_assignment_to_queue(
    session: Session,
    *,
    task: Task | None,
    case: Case,
    role: StudyRole,
    active_assignment: AssignmentDecision | None,
    reason: str,
    occurred_at: datetime,
    release_active_assignment: bool,
    update_task_for_queue: bool,
) -> Task:
    summary_refresh_needed = False
    if release_active_assignment and active_assignment is not None:
        ownership_snapshot = _require_current_planner_assignment_ownership(
            session,
            task=task,
            case=case,
            role=role,
            active_assignment=active_assignment,
        )
        task = ownership_snapshot.task
        assignment = ownership_snapshot.assignment
        if assignment is None:
            raise DomainInvariantError("Planner publish assignment no longer owns the task.")
        release_task_ownership_for_queue(
            session,
            task=task,
            assignment=assignment,
            reason=reason,
            timer_snapshot=None,
            occurred_at=occurred_at,
            actor_user_id=None,
        )
        summary_refresh_needed = True
    if update_task_for_queue or task is None:
        task = ensure_planner_queue_task(
            session,
            task=task,
            case=case,
            role=role,
            occurred_at=occurred_at,
        )
        summary_refresh_needed = True
    if summary_refresh_needed:
        refresh_secondary_workflow_query_summary_for_keys(
            session,
            (SecondaryRoleSlotKey(case_id=case.id, role=role),),
        )
    return task


def latest_released_assignment(
    assignments_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]],
    *,
    case_id: UUID,
    role_value: str,
) -> AssignmentDecision | None:
    released = [
        assignment
        for assignment in assignments_by_case_role.get((case_id, role_value), [])
        if assignment.released_at is not None
    ]
    if not released:
        return None
    released.sort(
        key=lambda assignment: assignment.released_at or assignment.decided_at,
        reverse=True,
    )
    return released[0]


def publish_planner_assignment_ownership(
    session: Session,
    *,
    case: Case,
    role: StudyRole,
    publish_block_id: UUID,
    planned_user_id: UUID,
    task: Task | None,
    current_user_id: UUID | None,
    active_assignment: AssignmentDecision | None,
    previous_assignment: AssignmentDecision | None,
    accepted_version_id: UUID,
    accepted_version_number: int,
    actor_user_id: UUID | None,
    occurred_at: datetime,
    resume_existing_artifact: bool = True,
) -> PlannerPublishOwnershipResult:
    if active_assignment is not None:
        ownership_snapshot = _require_current_planner_assignment_ownership(
            session,
            task=task,
            case=case,
            role=role,
            active_assignment=active_assignment,
        )
        task = ownership_snapshot.task
        active_assignment = ownership_snapshot.assignment
        if active_assignment is None:
            raise DomainInvariantError("Planner publish assignment no longer owns the task.")
        release_task_ownership_for_queue(
            session,
            task=task,
            assignment=active_assignment,
            reason="planner_publish",
            timer_snapshot=None,
            occurred_at=occurred_at,
            actor_user_id=actor_user_id,
        )
        session.flush()

    if task is None:
        task = Task(
            case_id=case.id,
            role=role,
            assignee_user_id=planned_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=occurred_at,
            updated_at=occurred_at,
            due_at=reviewer_task_due_at(occurred_at),
        )
        session.add(task)
        session.flush([task])
    elif current_user_id != planned_user_id:
        reset_secondary_task_for_reassignment(session, task=task)
    stamp_source_anes_a_final_if_enabled(session, task=task)

    def create_assignment(task_work_artifact_id: UUID) -> AssignmentDecision:
        return AssignmentDecision(
            case_id=case.id,
            role=role,
            assigned_user_id=planned_user_id,
            task_id=task.id,
            task_work_artifact_id=task_work_artifact_id,
            assignment_block_id=publish_block_id,
            decided_by_user_id=actor_user_id,
            score_json={
                "accepted_version_id": str(accepted_version_id),
                "accepted_version_number": accepted_version_number,
            },
            created_at=occurred_at,
            updated_at=occurred_at,
            decided_at=occurred_at,
            published_at=occurred_at,
            replaces_assignment_id=previous_assignment.id if previous_assignment else None,
            override_reason="planner_publish",
        )

    work_context = open_task_work_context(
        session,
        task=task,
        owner_user_id=planned_user_id,
        assignment_factory=create_assignment,
        attribution_block_id=publish_block_id,
        due_at=reviewer_task_due_at(occurred_at),
        occurred_at=occurred_at,
        resume_existing_artifact=resume_existing_artifact,
    )
    if work_context.assignment is None:
        raise RuntimeError("Planner publish did not create an assignment.")
    refresh_secondary_workflow_query_summary_for_keys(
        session,
        (SecondaryRoleSlotKey(case_id=case.id, role=role),),
    )
    return PlannerPublishOwnershipResult(task=task, assignment=work_context.assignment)
