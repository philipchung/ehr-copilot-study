"""Canonical active assignment resolution for secondary reviewer tasks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlmodel import Session, select
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    StudyRole,
    Task,
    TaskWorkArtifact,
)
from study_app.services.task_work_artifact_status import (
    RESUMABLE_ARTIFACT_STATUSES,
    task_work_artifact_status_matches_task,
)
from study_app.sqltypes import sql_attr

OwnershipResolutionSource = Literal["current_pointer", "task_id", "none"]
ActiveAssignmentResolutionSource = OwnershipResolutionSource
FORCE_RELEASE_CONFIRMATION_KEY_PREFIX = "task_ownership_v1"
PRESERVED_ARTIFACT_FORCE_RELEASE_CONFIRMATION_KEY_PREFIX = "task_preserved_artifact_v1"


@dataclass(frozen=True)
class TaskOwnershipSnapshot:
    task: Task
    assignment: AssignmentDecision | None
    artifact: TaskWorkArtifact | None
    released_user_id: UUID | None
    source: OwnershipResolutionSource
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActiveAssignmentResolution:
    assignment: AssignmentDecision | None
    source: OwnershipResolutionSource
    issues: tuple[str, ...] = ()


def force_release_confirmation_key_for_snapshot(
    snapshot: TaskOwnershipSnapshot,
) -> str | None:
    assignment = snapshot.assignment
    if assignment is None:
        return None
    return (
        f"{FORCE_RELEASE_CONFIRMATION_KEY_PREFIX}:"
        f"{snapshot.task.id}:"
        f"{assignment.id}:"
        f"{assignment.task_work_artifact_id}"
    )


def force_release_confirmation_key_for_preserved_artifact(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
) -> str:
    if artifact.task_id != task.id:
        raise DomainInvariantError("Preserved task artifact does not belong to this task.")
    if artifact.case_id != task.case_id:
        raise DomainInvariantError("Preserved task artifact does not match task case.")
    if StudyRole(str(artifact.role)) != StudyRole(str(task.role)):
        raise DomainInvariantError("Preserved task artifact does not match task role.")
    assignment_id = (
        artifact.current_assignment_id
        or artifact.created_by_assignment_id
        or artifact.resumed_from_artifact_id
        or "none"
    )
    return (
        f"{PRESERVED_ARTIFACT_FORCE_RELEASE_CONFIRMATION_KEY_PREFIX}:"
        f"{task.id}:"
        f"{artifact.id}:"
        f"{assignment_id}"
    )


def _active_assignment_by_id(
    session: Session,
    *,
    assignment_id,
    for_update: bool,
) -> AssignmentDecision | None:
    statement = select(AssignmentDecision).where(AssignmentDecision.id == assignment_id)
    if for_update:
        statement = statement.with_for_update()
    statement = statement.execution_options(populate_existing=True)
    return session.exec(statement).first()


def _work_artifact_by_id(
    session: Session,
    *,
    artifact_id,
    for_update: bool,
) -> TaskWorkArtifact | None:
    statement = select(TaskWorkArtifact).where(TaskWorkArtifact.id == artifact_id)
    if for_update:
        statement = statement.with_for_update()
    statement = statement.execution_options(populate_existing=True)
    return session.exec(statement).first()


def _active_assignments_by_task_id(
    session: Session,
    *,
    task: Task,
    for_update: bool,
) -> list[AssignmentDecision]:
    statement = (
        select(AssignmentDecision)
        .where(
            AssignmentDecision.task_id == task.id,
            sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
        )
        .order_by(sql_attr(AssignmentDecision.decided_at).desc())
    )
    if for_update:
        statement = statement.with_for_update()
    statement = statement.execution_options(populate_existing=True)
    return list(session.exec(statement).all())


def _active_assignment_count_for_task_id(
    session: Session,
    *,
    task: Task,
    for_update: bool,
) -> int:
    return len(
        _active_assignments_by_task_id(
            session,
            task=task,
            for_update=for_update,
        )
    )


def _raise_if_strict(strict: bool, message: str) -> None:
    if strict:
        raise DomainInvariantError(message)


def _coerce_role_for_audit(
    value,
    *,
    issue: str,
    message: str,
    issues: list[str],
    strict: bool,
) -> StudyRole | None:
    try:
        return value if isinstance(value, StudyRole) else StudyRole(str(value))
    except ValueError:
        issues.append(issue)
        _raise_if_strict(strict, message)
        return None


def _validate_assignment_scope(
    assignment: AssignmentDecision,
    *,
    task: Task,
    role: StudyRole,
    issues: list[str],
    strict: bool,
) -> None:
    if assignment.ownership_ended_at is not None:
        issues.append("active_assignment_ended")
        _raise_if_strict(strict, "Active task assignment has already ended.")
    if assignment.case_id != task.case_id:
        issues.append("active_assignment_case_mismatch")
        _raise_if_strict(strict, "Active task assignment does not match task case.")
    assignment_role = _coerce_role_for_audit(
        assignment.role,
        issue="active_assignment_invalid_role",
        message="Active task assignment has an invalid role.",
        issues=issues,
        strict=strict,
    )
    if assignment_role is not None and assignment_role != role:
        issues.append("active_assignment_role_mismatch")
        _raise_if_strict(strict, "Active task assignment does not match task role.")
    if assignment.task_id != task.id:
        issues.append("active_assignment_task_mismatch")
        _raise_if_strict(strict, "Active task assignment does not point to this task.")
    if task.assignee_user_id is not None and assignment.assigned_user_id != task.assignee_user_id:
        issues.append("active_assignment_assignee_mismatch")
        _raise_if_strict(strict, "Active task assignment does not match task assignee.")


def _validate_artifact_scope(
    artifact: TaskWorkArtifact | None,
    *,
    task: Task,
    assignment: AssignmentDecision | None,
    role: StudyRole,
    issues: list[str],
    strict: bool,
) -> None:
    if artifact is None:
        return
    if artifact.task_id != task.id:
        issues.append("current_artifact_task_mismatch")
        _raise_if_strict(strict, "Current task artifact does not point to this task.")
    if artifact.case_id != task.case_id:
        issues.append("current_artifact_case_mismatch")
        _raise_if_strict(strict, "Current task artifact does not match task case.")
    artifact_role = _coerce_role_for_audit(
        artifact.role,
        issue="current_artifact_invalid_role",
        message="Current task artifact has an invalid role.",
        issues=issues,
        strict=strict,
    )
    if artifact_role is not None and artifact_role != role:
        issues.append("current_artifact_role_mismatch")
        _raise_if_strict(strict, "Current task artifact does not match task role.")
    if task.assignee_user_id is not None and artifact.owner_user_id != task.assignee_user_id:
        issues.append("current_artifact_owner_mismatch")
        _raise_if_strict(strict, "Current task artifact does not match task assignee.")
    if assignment is not None:
        if artifact.current_assignment_id is None:
            issues.append("current_artifact_assignment_missing")
            _raise_if_strict(
                strict,
                "Current task artifact is missing its active assignment pointer.",
            )
        elif artifact.current_assignment_id != assignment.id:
            issues.append("current_artifact_assignment_mismatch")
            _raise_if_strict(
                strict,
                "Current task artifact does not match active task assignment.",
            )


def _artifact_status_matches_task(task: Task, artifact: TaskWorkArtifact) -> bool:
    try:
        return task_work_artifact_status_matches_task(
            task_status=task.status,
            artifact_status=artifact.status,
        )
    except ValueError:
        return False


def _resolve_current_artifact_for_ownership(
    session: Session,
    *,
    task: Task,
    issues: list[str],
    strict: bool,
) -> TaskWorkArtifact | None:
    if task.current_work_artifact_id is not None:
        artifact = _work_artifact_by_id(
            session,
            artifact_id=task.current_work_artifact_id,
            for_update=False,
        )
        if artifact is None:
            issues.append("current_artifact_missing")
            _raise_if_strict(strict, "Task current work artifact is missing.")
            return None
        if task.assignee_user_id is None:
            issues.append("unassigned_task_has_current_artifact")
            _raise_if_strict(strict, "Unassigned task has a current work artifact.")
        if artifact.task_id != task.id:
            issues.append("current_artifact_task_mismatch")
            _raise_if_strict(strict, "Current task artifact does not point to this task.")
        if artifact.case_id != task.case_id:
            issues.append("current_artifact_case_mismatch")
            _raise_if_strict(strict, "Current task artifact does not match task case.")
        artifact_role = _coerce_role_for_audit(
            artifact.role,
            issue="current_artifact_invalid_role",
            message="Current task artifact has an invalid role.",
            issues=issues,
            strict=strict,
        )
        task_role = _coerce_role_for_audit(
            task.role,
            issue="task_invalid_role",
            message="Task has an invalid role.",
            issues=issues,
            strict=strict,
        )
        if artifact_role is not None and task_role is not None and artifact_role != task_role:
            issues.append("current_artifact_role_mismatch")
            _raise_if_strict(strict, "Current task artifact does not match task role.")
        if task.assignee_user_id is not None and artifact.owner_user_id != task.assignee_user_id:
            issues.append("current_artifact_owner_mismatch")
            _raise_if_strict(strict, "Current task artifact does not match task assignee.")
        if not _artifact_status_matches_task(task, artifact):
            issues.append("current_artifact_status_mismatch")
            _raise_if_strict(strict, "Current task artifact status does not match task state.")
        return artifact

    if task.assignee_user_id is None:
        return None
    fallback_statement = (
        select(TaskWorkArtifact)
        .where(
            TaskWorkArtifact.task_id == task.id,
            TaskWorkArtifact.case_id == task.case_id,
            TaskWorkArtifact.role == task.role,
            TaskWorkArtifact.owner_user_id == task.assignee_user_id,
            sql_attr(TaskWorkArtifact.status).in_(RESUMABLE_ARTIFACT_STATUSES),
        )
        .order_by(sql_attr(TaskWorkArtifact.updated_at).desc())
        .execution_options(populate_existing=True)
    )
    fallback = session.exec(fallback_statement).first()
    if fallback is not None:
        issues.append("assigned_task_missing_current_artifact_pointer")
        _raise_if_strict(strict, "Assigned task is missing its current work artifact pointer.")
    return fallback


def resolve_live_current_task_ownership(
    session: Session,
    *,
    task: Task,
    for_update: bool = False,
) -> TaskOwnershipSnapshot:
    role = StudyRole(str(task.role))
    if role == StudyRole.A:
        return TaskOwnershipSnapshot(
            task=task,
            assignment=None,
            artifact=None,
            released_user_id=None,
            source="none",
        )

    issues: list[str] = []
    if task.assignee_user_id is None:
        if task.current_assignment_decision_id is not None:
            issues.append("unassigned_task_has_current_assignment")
            raise DomainInvariantError("Unassigned task has a current assignment pointer.")
        if task.current_work_artifact_id is not None:
            issues.append("unassigned_task_has_current_artifact")
            raise DomainInvariantError("Unassigned task has a current work artifact pointer.")
        return TaskOwnershipSnapshot(
            task=task,
            assignment=None,
            artifact=None,
            released_user_id=None,
            source="none",
            issues=tuple(issues),
        )

    if task.current_assignment_decision_id is None:
        issues.append("assigned_task_missing_current_assignment_pointer")
        raise DomainInvariantError("Task current assignment pointer is missing.")
    if task.current_work_artifact_id is None:
        issues.append("assigned_task_missing_current_artifact_pointer")
        raise DomainInvariantError("Assigned task is missing its current work artifact pointer.")

    assignment = _active_assignment_by_id(
        session,
        assignment_id=task.current_assignment_decision_id,
        for_update=for_update,
    )
    if assignment is None:
        issues.append("task_current_assignment_missing")
        raise DomainInvariantError("Task current assignment is missing.")
    _validate_assignment_scope(
        assignment,
        task=task,
        role=role,
        issues=issues,
        strict=True,
    )
    if _active_assignment_count_for_task_id(session, task=task, for_update=for_update) > 1:
        issues.append("duplicate_active_assignments_by_task")
        raise DomainInvariantError("Task has multiple active assignments.")

    artifact = _work_artifact_by_id(
        session,
        artifact_id=task.current_work_artifact_id,
        for_update=for_update,
    )
    if artifact is None:
        issues.append("current_artifact_missing")
        raise DomainInvariantError("Task current work artifact is missing.")
    _validate_artifact_scope(
        artifact,
        task=task,
        assignment=assignment,
        role=role,
        issues=issues,
        strict=True,
    )

    if assignment.task_work_artifact_id != artifact.id:
        issues.append("active_assignment_artifact_mismatch")
        raise DomainInvariantError("Active task assignment does not match current task artifact.")
    if artifact.current_assignment_id != assignment.id:
        issues.append("current_artifact_assignment_mismatch")
        raise DomainInvariantError("Current task artifact does not match active task assignment.")
    if assignment.assigned_user_id != task.assignee_user_id:
        issues.append("active_assignment_assignee_mismatch")
        raise DomainInvariantError("Active task assignment does not match task assignee.")
    if artifact.owner_user_id != task.assignee_user_id:
        issues.append("current_artifact_owner_mismatch")
        raise DomainInvariantError("Current task artifact does not match task assignee.")
    if not _artifact_status_matches_task(task, artifact):
        issues.append("current_artifact_status_mismatch")
        raise DomainInvariantError("Current task artifact status does not match task state.")

    return TaskOwnershipSnapshot(
        task=task,
        assignment=assignment,
        artifact=artifact,
        released_user_id=assignment.assigned_user_id,
        source="current_pointer",
        issues=tuple(issues),
    )


def inspect_current_task_ownership_for_audit(
    session: Session,
    *,
    task: Task,
    for_update: bool = False,
    strict: bool = False,
) -> TaskOwnershipSnapshot:
    """Inspect ownership drift, including task-id and artifact fallback discovery."""
    role = StudyRole(str(task.role))
    if role == StudyRole.A:
        return TaskOwnershipSnapshot(
            task=task,
            assignment=None,
            artifact=None,
            released_user_id=None,
            source="none",
        )

    issues: list[str] = []
    pointer_assignment = None
    if task.current_assignment_decision_id is not None:
        pointer_assignment = _active_assignment_by_id(
            session,
            assignment_id=task.current_assignment_decision_id,
            for_update=for_update,
        )
        if pointer_assignment is None:
            issues.append("task_current_assignment_missing")
            _raise_if_strict(strict, "Task current assignment is missing.")
        elif pointer_assignment.ownership_ended_at is not None:
            issues.append("task_current_assignment_ended")
            _raise_if_strict(strict, "Task current assignment has already ended.")
            pointer_assignment = None
        else:
            _validate_assignment_scope(
                pointer_assignment,
                task=task,
                role=role,
                issues=issues,
                strict=strict,
            )

    task_assignments = _active_assignments_by_task_id(
        session,
        task=task,
        for_update=for_update,
    )
    if len(task_assignments) > 1:
        issues.append("duplicate_active_assignments_by_task")
        _raise_if_strict(strict, "Task has multiple active assignments.")

    task_assignment = task_assignments[0] if task_assignments else None
    if task_assignment is not None:
        _validate_assignment_scope(
            task_assignment,
            task=task,
            role=role,
            issues=issues,
            strict=strict,
        )

    assignment = pointer_assignment or task_assignment
    source: OwnershipResolutionSource = "none"
    if pointer_assignment is not None:
        source = "current_pointer"
    elif task_assignment is not None:
        source = "task_id"

    if (
        pointer_assignment is not None
        and task_assignment is not None
        and pointer_assignment.id != task_assignment.id
    ):
        issues.append("current_assignment_mismatch")
        _raise_if_strict(
            strict,
            "Task current assignment does not match active task-linked assignment.",
        )

    if task.assignee_user_id is not None:
        if assignment is None:
            issues.append("assigned_task_missing_active_assignment")
            _raise_if_strict(strict, "Assigned task is missing an active assignment.")
    elif assignment is not None:
        issues.append("unassigned_task_has_active_assignment")
        _raise_if_strict(strict, "Unassigned task has an active assignment.")

    artifact = _resolve_current_artifact_for_ownership(
        session,
        task=task,
        issues=issues,
        strict=strict,
    )
    _validate_artifact_scope(
        artifact,
        task=task,
        assignment=assignment,
        role=role,
        issues=issues,
        strict=strict,
    )

    released_user_id = assignment.assigned_user_id if assignment is not None else None
    return TaskOwnershipSnapshot(
        task=task,
        assignment=assignment,
        artifact=artifact,
        released_user_id=released_user_id,
        source=source,
        issues=tuple(issues),
    )


def require_current_secondary_task_ownership(
    session: Session,
    *,
    task: Task,
    for_update: bool = False,
) -> TaskOwnershipSnapshot:
    snapshot = resolve_live_current_task_ownership(
        session,
        task=task,
        for_update=for_update,
    )
    if StudyRole(str(task.role)) == StudyRole.A:
        return snapshot
    if task.assignee_user_id is None:
        return snapshot
    if task.current_assignment_decision_id is None:
        raise DomainInvariantError("Task current assignment pointer is missing.")
    if snapshot.source != "current_pointer":
        raise DomainInvariantError("Task current assignment was not resolved from its pointer.")
    return snapshot


def resolve_releasable_task_ownership(
    session: Session,
    *,
    task: Task,
    for_update: bool = False,
) -> TaskOwnershipSnapshot:
    snapshot = require_current_secondary_task_ownership(
        session,
        task=task,
        for_update=for_update,
    )
    if StudyRole(str(task.role)) == StudyRole.A:
        return snapshot
    if task.assignee_user_id is None:
        raise DomainInvariantError("Task is not assigned.")
    if snapshot.assignment is None:
        raise DomainInvariantError("Assigned task is missing an active assignment.")
    if snapshot.assignment.assigned_user_id != task.assignee_user_id:
        raise DomainInvariantError("Active task assignment does not match task assignee.")
    return snapshot


def inspect_active_secondary_assignment_for_audit(
    session: Session,
    *,
    task: Task,
    for_update: bool = False,
    strict: bool = True,
) -> ActiveAssignmentResolution:
    """Inspect active secondary assignment drift, including task-id fallback."""
    snapshot = inspect_current_task_ownership_for_audit(
        session,
        task=task,
        for_update=for_update,
        strict=strict,
    )
    return ActiveAssignmentResolution(
        assignment=snapshot.assignment,
        source=snapshot.source,
        issues=snapshot.issues,
    )
