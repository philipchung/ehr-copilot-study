"""Task work mutation boundary.

TaskWorkArtifact is the canonical mutable work record. Task stores routing,
status, and current-pointer state for live mutations.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlmodel import Session
from study_app.domain_errors import DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_workflow import TaskEditLeaseIdentity, TaskTimerSnapshot
from study_app.services.task_ownership import (
    close_task_ownership,
    ensure_task_work_artifact,
    open_task_ownership,
    resolve_task_work_attribution_block_id,
    task_work_artifact_lock,
)
from study_app.services.task_work_artifact_status import (
    TERMINAL_ARTIFACT_STATUSES,
    task_work_artifact_status_matches_task,
)

WRITABLE_TASK_STATUSES = {
    TaskStatus.TASK_ASSIGNED,
    TaskStatus.TASK_IN_PROGRESS,
    TaskStatus.TASK_OVERDUE_WARNING,
    TaskStatus.TASK_OVERDUE_ESCALATED,
}
SECONDARY_REVIEWER_ROLES = {StudyRole.B, StudyRole.C, StudyRole.D}


@dataclass(frozen=True)
class TaskWorkContext:
    task: Task
    artifact: TaskWorkArtifact
    actor: User | None
    assignment: AssignmentDecision | None = None
    edit_lease_identity: TaskEditLeaseIdentity | None = None

    @property
    def actor_id(self) -> UUID | None:
        return self.actor.id if self.actor is not None else None

    def project(
        self,
        session: Session,
        *,
        task_status: TaskStatus | None = None,
        clear_current_assignment: bool = False,
        occurred_at: datetime | None = None,
    ) -> None:
        with self.mutation(session) as context:
            if self.artifact.task_id != self.task.id:
                raise DomainInvariantError("Task work artifact does not belong to this task.")
            if self.artifact.case_id != self.task.case_id:
                raise DomainInvariantError("Task work artifact does not match task case.")
            if str(self.artifact.role) != str(self.task.role):
                raise DomainInvariantError("Task work artifact does not match task role.")
            self.task.current_work_artifact_id = self.artifact.id
            if task_status is not None:
                self.task.status = task_status
            if clear_current_assignment:
                _assert_no_active_ownership_for_pointer_clear(session, work=self)
                self.task.current_assignment_decision_id = None
            if occurred_at is not None:
                self.task.updated_at = occurred_at
            session.add(self.task)
            session.add(self.artifact)
            context.validate()

    def require_edit_lease_identity(self, identity: TaskEditLeaseIdentity) -> None:
        if self.edit_lease_identity is None:
            raise DomainConflictError("Task edit lease is required.")
        if self.edit_lease_identity != identity:
            raise DomainConflictError(
                "Task edit lease identity does not match the validated work context."
            )

    def close_for_submission(
        self,
        session: Session,
        *,
        timer_snapshot: TaskTimerSnapshot | None,
        occurred_at: datetime,
    ) -> TaskTimerSnapshot:
        with self.mutation(session, require_active=True, validate_on_exit=False):
            snapshot = timer_snapshot or TaskTimerSnapshot(
                raw_elapsed_seconds=self.artifact.raw_elapsed_seconds,
                system_active_seconds=self.artifact.system_active_seconds,
            )
            close_task_ownership(
                session,
                task=self.task,
                end_reason=AssignmentOwnershipEndReason.SUBMITTED,
                timer_snapshot=snapshot,
                occurred_at=occurred_at,
                actor_user_id=self.actor_id,
            )
            _validate_context_current(
                task=self.task,
                artifact=self.artifact,
                assignment=None,
                require_active=False,
            )
            return snapshot

    def mutation(
        self,
        session: Session,
        *,
        require_active: bool = False,
        validate_on_exit: bool = True,
    ) -> _LockedTaskWorkMutation:
        """Validate and serialize mutations against this task work context.

        PostgreSQL advisory locks are transaction-scoped, so callers that
        obtained this context through the require helpers already hold the
        database lock until commit. This scope makes that mutation boundary
        explicit and revalidates the current database state before and after
        the write block.
        """

        return _LockedTaskWorkMutation(
            session=session,
            work=self,
            require_active=require_active,
            validate_on_exit=validate_on_exit,
        )

    def locked_current_mutation(
        self,
        session: Session,
        *,
        require_active: bool = False,
    ) -> _LockedTaskWorkMutation:
        return self.mutation(session, require_active=require_active)


@dataclass(frozen=True)
class TaskWorkReadContext:
    task: Task
    artifact: TaskWorkArtifact
    assignment: AssignmentDecision | None = None


@dataclass
class _LockedTaskWorkMutation:
    session: Session
    work: TaskWorkContext
    require_active: bool = False
    validate_on_exit: bool = True

    def __enter__(self) -> _LockedTaskWorkMutation:
        self._lock = task_work_artifact_lock(self.session, task=self.work.task)
        self._lock.__enter__()
        try:
            self._validate_current_database_state(require_active=self.require_active)
        except BaseException as exc:
            self._lock.__exit__(type(exc), exc, exc.__traceback__)
            raise
        return self

    def __exit__(self, exc_type, exc, traceback) -> bool:
        if exc_type is None and self.validate_on_exit:
            try:
                self.session.flush()
                self._validate_current_database_state(require_active=False)
            except BaseException as validation_exc:
                self._lock.__exit__(
                    type(validation_exc),
                    validation_exc,
                    validation_exc.__traceback__,
                )
                raise
        return bool(self._lock.__exit__(exc_type, exc, traceback))

    def validate(self, *, require_active: bool | None = None) -> None:
        _validate_context_current(
            task=self.work.task,
            artifact=self.work.artifact,
            assignment=self.work.assignment,
            require_active=self.require_active if require_active is None else require_active,
        )

    def _validate_current_database_state(self, *, require_active: bool) -> None:
        state = _load_current_database_state(self.session, work=self.work)
        _validate_context_current(
            task=state.task,
            artifact=state.artifact,
            assignment=state.assignment,
            require_active=require_active,
        )


@dataclass(frozen=True)
class _TaskCurrentState:
    id: UUID
    case_id: UUID
    role: StudyRole
    assignee_user_id: UUID | None
    current_work_artifact_id: UUID | None
    current_assignment_decision_id: UUID | None


@dataclass(frozen=True)
class _ArtifactCurrentState:
    id: UUID
    task_id: UUID
    case_id: UUID
    role: StudyRole
    owner_user_id: UUID
    status: TaskWorkArtifactStatus
    current_assignment_id: UUID | None


@dataclass(frozen=True)
class _AssignmentCurrentState:
    id: UUID
    task_id: UUID | None
    task_work_artifact_id: UUID
    case_id: UUID
    role: StudyRole
    assigned_user_id: UUID
    released_at: datetime | None
    ownership_ended_at: datetime | None


@dataclass(frozen=True)
class _CurrentDatabaseState:
    task: _TaskCurrentState
    artifact: _ArtifactCurrentState
    assignment: _AssignmentCurrentState | None


_TaskContextState = Task | _TaskCurrentState
_ArtifactContextState = TaskWorkArtifact | _ArtifactCurrentState
_AssignmentContextState = AssignmentDecision | _AssignmentCurrentState


def _load_current_database_state(
    session: Session,
    *,
    work: TaskWorkContext,
) -> _CurrentDatabaseState:
    with session.no_autoflush:
        select_any = cast(Any, select)
        task_row = session.exec(
            select_any(
                Task.id,
                Task.case_id,
                Task.role,
                Task.assignee_user_id,
                Task.current_work_artifact_id,
                Task.current_assignment_decision_id,
            ).where(Task.id == work.task.id)
        ).one_or_none()
        if task_row is None:
            raise DomainInvariantError("Task is missing.")
        artifact_row = session.exec(
            select_any(
                TaskWorkArtifact.id,
                TaskWorkArtifact.task_id,
                TaskWorkArtifact.case_id,
                TaskWorkArtifact.role,
                TaskWorkArtifact.owner_user_id,
                TaskWorkArtifact.status,
                TaskWorkArtifact.current_assignment_id,
            ).where(TaskWorkArtifact.id == work.artifact.id)
        ).one_or_none()
        if artifact_row is None:
            raise DomainInvariantError("Task current work artifact is missing.")
        assignment = None
        if work.assignment is not None:
            assignment_row = session.exec(
                select_any(
                    AssignmentDecision.id,
                    AssignmentDecision.task_id,
                    AssignmentDecision.task_work_artifact_id,
                    AssignmentDecision.case_id,
                    AssignmentDecision.role,
                    AssignmentDecision.assigned_user_id,
                    AssignmentDecision.released_at,
                    AssignmentDecision.ownership_ended_at,
                ).where(AssignmentDecision.id == work.assignment.id)
            ).one_or_none()
            if assignment_row is None:
                raise DomainInvariantError("Task current assignment is missing.")
            assignment = _AssignmentCurrentState(*assignment_row)
    return _CurrentDatabaseState(
        task=_TaskCurrentState(*task_row),
        artifact=_ArtifactCurrentState(*artifact_row),
        assignment=assignment,
    )


def current_task_work_read_context(
    session: Session,
    *,
    task: Task,
) -> TaskWorkReadContext | None:
    if not hasattr(session, "no_autoflush"):
        return None
    with session.no_autoflush:
        if task.current_work_artifact_id is None:
            if task.assignee_user_id is None:
                return None
            raise DomainInvariantError(
                "Assigned task is missing its current work artifact pointer."
            )
        artifact = _current_artifact_by_pointer(session, task=task)
        validate_task_work_artifact_scope_for_task(
            task=task,
            artifact=artifact,
            owner_user_id=task.assignee_user_id,
        )
        artifact_status = TaskWorkArtifactStatus(str(artifact.status))
        assignment = (
            _current_assignment_for_active_work(session, task=task, artifact=artifact)
            if artifact_status == TaskWorkArtifactStatus.ACTIVE
            else None
        )
        _validate_context_current(task=task, artifact=artifact, assignment=assignment)
        return TaskWorkReadContext(task=task, artifact=artifact, assignment=assignment)


def require_current_task_work_read_context(
    session: Session,
    *,
    task: Task,
    missing_message: str = "Task current work artifact is missing.",
) -> TaskWorkReadContext:
    context = current_task_work_read_context(session, task=task)
    if context is None:
        raise DomainInvariantError(missing_message)
    return context


def resolve_task_work_read_context(
    session: Session,
    *,
    task: Task,
    read_context: TaskWorkReadContext | None = None,
) -> TaskWorkReadContext | None:
    if read_context is None:
        return current_task_work_read_context(session, task=task)
    if read_context.task.id != task.id:
        raise DomainInvariantError("Task work read context does not match task.")
    validate_task_work_artifact_scope_for_task(task=task, artifact=read_context.artifact)
    _validate_context_current(
        task=task,
        artifact=read_context.artifact,
        assignment=read_context.assignment,
    )
    return read_context


def require_task_work_read_context(
    session: Session,
    *,
    task: Task,
    read_context: TaskWorkReadContext | None = None,
    missing_message: str = "Task current work artifact is missing.",
) -> TaskWorkReadContext:
    context = resolve_task_work_read_context(session, task=task, read_context=read_context)
    if context is None:
        raise DomainInvariantError(missing_message)
    return context


def validate_task_work_artifact_scope_for_task(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID | None = None,
    validate_current_status: bool = True,
) -> None:
    _validate_artifact_scope(task=task, artifact=artifact)
    if owner_user_id is not None and artifact.owner_user_id != owner_user_id:
        raise DomainInvariantError("Task work artifact does not match task owner.")
    if validate_current_status and not task_work_artifact_status_matches_task(
        task_status=task.status,
        artifact_status=artifact.status,
    ):
        raise DomainInvariantError("Task work artifact status does not match task state.")


def require_task_work_context(
    session: Session,
    *,
    task: Task,
    actor: User,
    permission_message: str,
    locked_message: str,
) -> TaskWorkContext:
    with task_work_artifact_lock(session, task=task):
        _refresh_entity(session, task)
        if task.assignee_user_id != actor.id:
            raise PermissionError(permission_message)
        if TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED:
            raise DomainConflictError(locked_message)
        if TaskStatus(str(task.status)) not in WRITABLE_TASK_STATUSES:
            raise DomainConflictError("Task is not writable.")
        artifact = _current_artifact_by_pointer(session, task=task)
        _refresh_entity(session, artifact)
        _validate_active_artifact(task=task, actor=actor, artifact=artifact)
        assignment = _current_assignment_for_active_work(session, task=task, artifact=artifact)
        return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=assignment)


def require_assignment_task_work_context(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision,
    actor: User | None = None,
) -> TaskWorkContext:
    with task_work_artifact_lock(session, task=task):
        _refresh_entity(session, task)
        artifact = _current_artifact_by_pointer(session, task=task)
        _refresh_entity(session, artifact)
        if TaskWorkArtifactStatus(str(artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
            raise DomainInvariantError("Task current work artifact is not active.")
        _validate_artifact_scope(task=task, artifact=artifact)
        _validate_assignment(task=task, artifact=artifact, assignment=assignment)
        if task.current_assignment_decision_id != assignment.id:
            raise DomainInvariantError("Task current assignment pointer does not match assignment.")
        if artifact.current_assignment_id != assignment.id:
            raise DomainInvariantError(
                "Task work artifact current assignment does not match assignment."
            )
        if task.assignee_user_id != assignment.assigned_user_id:
            raise DomainInvariantError("Task current assignment does not match task assignee.")
        if artifact.owner_user_id != assignment.assigned_user_id:
            raise DomainInvariantError(
                "Task work artifact does not match current assignment owner."
            )
        if actor is not None and task.assignee_user_id != actor.id:
            raise PermissionError("Only the assignee may mutate this task work.")
        return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=assignment)


def require_terminal_task_work_context(
    session: Session,
    *,
    task: Task,
    actor: User | None = None,
) -> TaskWorkContext:
    with task_work_artifact_lock(session, task=task):
        _refresh_entity(session, task)
        artifact = _current_artifact_by_pointer(session, task=task)
        _refresh_entity(session, artifact)
        _validate_artifact_scope(task=task, artifact=artifact)
        if TaskStatus(str(task.status)) != TaskStatus.TASK_LOCKED:
            raise DomainConflictError("Task correction requires a completed task.")
        if TaskWorkArtifactStatus(str(artifact.status)) not in TERMINAL_ARTIFACT_STATUSES:
            raise DomainConflictError("Task correction requires a terminal task artifact.")
        _validate_context_current(task=task, artifact=artifact, assignment=None)
        return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=None)


def open_task_work_context(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    assignment: AssignmentDecision | None = None,
    assignment_factory: Callable[[UUID], AssignmentDecision] | None = None,
    attribution_block_id: UUID | None = None,
    due_at: datetime | None,
    occurred_at: datetime,
    actor: User | None = None,
    resume_existing_artifact: bool = True,
) -> TaskWorkContext:
    artifact = open_task_ownership(
        session,
        task=task,
        owner_user_id=owner_user_id,
        assignment=assignment,
        assignment_factory=assignment_factory,
        attribution_block_id=attribution_block_id,
        due_at=due_at,
        occurred_at=occurred_at,
        resume_existing_artifact=resume_existing_artifact,
    )
    if assignment is None and artifact.current_assignment_id is not None:
        assignment = session.get(AssignmentDecision, artifact.current_assignment_id)
    if assignment is None:
        raise DomainInvariantError("Opening task work context requires an assignment.")
    return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=assignment)


def open_primary_task_work_context(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    occurred_at: datetime,
    actor: User | None = None,
) -> TaskWorkContext:
    _ = occurred_at
    _refresh_entity(session, task)
    if StudyRole(str(task.role)) != StudyRole.A:
        raise DomainConflictError("Primary task work context is only valid for Anes-A tasks.")
    artifact = (
        session.get(TaskWorkArtifact, task.current_work_artifact_id)
        if task.current_work_artifact_id is not None
        else None
    )
    if task.current_work_artifact_id is not None and artifact is None:
        raise DomainInvariantError("Task current work artifact is missing.")
    if artifact is None:
        from study_app.models import Case

        case = session.get(Case, task.case_id)
        if case is None:
            raise DomainInvariantError("Primary task work context is missing its case.")
        attribution_block_id = case.accrual_block_id or case.block_id
        if attribution_block_id is None:
            raise DomainInvariantError("Primary task work context requires a case block.")
        artifact = ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=owner_user_id,
            assignment=None,
            attribution_block_id=attribution_block_id,
        )
    else:
        _refresh_entity(session, artifact)
        if artifact.attribution_block_id is None:
            artifact.attribution_block_id = resolve_task_work_attribution_block_id(
                session,
                task=task,
                assignment=None,
                attribution_block_id=None,
            )
            session.add(artifact)
    _validate_artifact_scope(task=task, artifact=artifact)
    if artifact.owner_user_id != owner_user_id:
        raise DomainInvariantError("Task work artifact does not match primary task owner.")
    return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=None)


def _current_artifact_by_pointer(session: Session, *, task: Task) -> TaskWorkArtifact:
    artifact_id = task.current_work_artifact_id
    if artifact_id is None:
        raise DomainInvariantError("Task current work artifact pointer is missing.")
    artifact = session.get(TaskWorkArtifact, artifact_id)
    if artifact is None:
        raise DomainInvariantError("Task current work artifact is missing.")
    return artifact


def _refresh_entity(session: Session, entity: object | None) -> None:
    if entity is None or not hasattr(session, "refresh"):
        return
    session.refresh(entity)


def _validate_artifact_scope(
    *,
    task: _TaskContextState,
    artifact: _ArtifactContextState,
) -> None:
    if artifact.task_id != task.id:
        raise DomainInvariantError("Task work artifact does not belong to this task.")
    if artifact.case_id != task.case_id:
        raise DomainInvariantError("Task work artifact does not match task case.")
    if StudyRole(str(artifact.role)) != StudyRole(str(task.role)):
        raise DomainInvariantError("Task work artifact does not match task role.")


def _validate_active_artifact(
    *,
    task: Task,
    actor: User,
    artifact: TaskWorkArtifact,
) -> None:
    _validate_artifact_scope(task=task, artifact=artifact)
    if artifact.owner_user_id != actor.id or artifact.owner_user_id != task.assignee_user_id:
        raise DomainInvariantError("Task work artifact does not match task owner.")
    if TaskWorkArtifactStatus(str(artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        raise DomainInvariantError("Task current work artifact is not active.")


def _validate_context_current(
    *,
    task: _TaskContextState,
    artifact: _ArtifactContextState,
    assignment: _AssignmentContextState | None,
    require_active: bool = False,
) -> None:
    _validate_artifact_scope(task=task, artifact=artifact)
    if task.current_work_artifact_id != artifact.id:
        raise DomainInvariantError("Task current work artifact pointer does not match context.")
    artifact_status = TaskWorkArtifactStatus(str(artifact.status))
    if require_active and artifact_status != TaskWorkArtifactStatus.ACTIVE:
        raise DomainInvariantError("Task work context is no longer active.")
    if artifact_status == TaskWorkArtifactStatus.ACTIVE:
        _validate_active_context_current(task=task, artifact=artifact, assignment=assignment)
        return
    _validate_terminal_context_current(task=task, artifact=artifact, assignment=assignment)


def _validate_active_context_current(
    *,
    task: _TaskContextState,
    artifact: _ArtifactContextState,
    assignment: _AssignmentContextState | None,
) -> None:
    if StudyRole(str(task.role)) not in SECONDARY_REVIEWER_ROLES:
        if assignment is not None:
            raise DomainInvariantError("Primary task work context must not include an assignment.")
        if (
            artifact.current_assignment_id is not None
            or task.current_assignment_decision_id is not None
        ):
            raise DomainInvariantError("Primary task work must not point to an assignment.")
        if task.assignee_user_id != artifact.owner_user_id:
            raise DomainInvariantError("Task work artifact does not match task owner.")
        return
    if assignment is None:
        raise DomainInvariantError("Secondary task work context is missing an assignment.")
    if task.current_assignment_decision_id != assignment.id:
        raise DomainInvariantError("Task current assignment pointer does not match context.")
    if artifact.current_assignment_id != assignment.id:
        raise DomainInvariantError("Task work artifact current assignment does not match context.")
    _validate_assignment(task=task, artifact=artifact, assignment=assignment)
    if assignment.assigned_user_id != task.assignee_user_id:
        raise DomainInvariantError("Task current assignment does not match task assignee.")
    if artifact.owner_user_id != assignment.assigned_user_id:
        raise DomainInvariantError("Task work artifact does not match current assignment owner.")


def _validate_terminal_context_current(
    *,
    task: _TaskContextState,
    artifact: _ArtifactContextState,
    assignment: _AssignmentContextState | None,
) -> None:
    if (
        task.current_assignment_decision_id is not None
        or artifact.current_assignment_id is not None
    ):
        raise DomainInvariantError("Terminal task work context must not point to an assignment.")
    if assignment is not None:
        if assignment.ownership_ended_at is None and assignment.released_at is None:
            raise DomainInvariantError(
                "Terminal task work context must not point to an active assignment."
            )
        if assignment.task_id != task.id:
            raise DomainInvariantError("Terminal assignment does not point to this task.")
        if assignment.task_work_artifact_id != artifact.id:
            raise DomainInvariantError("Terminal assignment does not point to this artifact.")
        if assignment.case_id != task.case_id:
            raise DomainInvariantError("Terminal assignment does not match task case.")
        if StudyRole(str(assignment.role)) != StudyRole(str(task.role)):
            raise DomainInvariantError("Terminal assignment does not match task role.")
        if assignment.assigned_user_id != artifact.owner_user_id:
            raise DomainInvariantError("Terminal assignment does not match artifact owner.")
    if task.assignee_user_id is not None and task.assignee_user_id != artifact.owner_user_id:
        raise DomainInvariantError("Terminal task work artifact does not match task owner.")


def _current_assignment_for_active_work(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
) -> AssignmentDecision | None:
    if StudyRole(str(task.role)) not in SECONDARY_REVIEWER_ROLES:
        if (
            artifact.current_assignment_id is not None
            or task.current_assignment_decision_id is not None
        ):
            raise DomainInvariantError("Primary task work must not point to an assignment.")
        return None
    assignment_id = task.current_assignment_decision_id
    if assignment_id is None:
        raise DomainInvariantError("Task current assignment pointer is missing.")
    if artifact.current_assignment_id != assignment_id:
        raise DomainInvariantError("Task work artifact does not match current assignment.")
    assignment = session.get(AssignmentDecision, assignment_id)
    if assignment is None:
        raise DomainInvariantError("Task current assignment is missing.")
    _refresh_entity(session, assignment)
    _validate_assignment(task=task, artifact=artifact, assignment=assignment)
    if assignment.assigned_user_id != task.assignee_user_id:
        raise DomainInvariantError("Task current assignment does not match task assignee.")
    return assignment


def _validate_assignment(
    *,
    task: _TaskContextState,
    artifact: _ArtifactContextState,
    assignment: _AssignmentContextState,
) -> None:
    if assignment.ownership_ended_at is not None or assignment.released_at is not None:
        raise DomainInvariantError("Task current assignment has already ended.")
    if assignment.task_id != task.id:
        raise DomainInvariantError("Task current assignment does not point to this task.")
    if assignment.task_work_artifact_id != artifact.id:
        raise DomainInvariantError("Task current assignment does not point to this artifact.")
    if assignment.case_id != task.case_id:
        raise DomainInvariantError("Task current assignment does not match task case.")
    if StudyRole(str(assignment.role)) != StudyRole(str(task.role)):
        raise DomainInvariantError("Task current assignment does not match task role.")


def _assert_no_active_ownership_for_pointer_clear(
    session: Session,
    *,
    work: TaskWorkContext,
) -> None:
    assignment = work.assignment
    if assignment is None and work.task.current_assignment_decision_id is not None:
        assignment = session.get(AssignmentDecision, work.task.current_assignment_decision_id)
    if assignment is None:
        return
    if assignment.ownership_ended_at is None and assignment.released_at is None:
        raise DomainInvariantError(
            "Task current assignment pointer cannot be cleared before ownership closeout."
        )
