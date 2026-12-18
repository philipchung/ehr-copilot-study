"""Server-side edit leases for active task work."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError, DomainInvariantError
from study_app.models import Case, Task, TaskWorkArtifactStatus, TaskWorkEditLease, User
from study_app.schemas_workflow import (
    TaskEditLeaseIdentity,
    TaskEditLeaseResponse,
    TaskEditLeaseSummary,
)
from study_app.services.public_ids import task_public_id
from study_app.services.task_ownership import task_work_artifact_lock
from study_app.services.task_work_context import TaskWorkContext, require_task_work_context

TASK_EDIT_LEASE_TTL_SECONDS = 60


@dataclass(frozen=True)
class TaskEditLeaseScope:
    task: Task
    task_public_id: str
    task_work_artifact_id: UUID


def get_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity | None = None,
    now: datetime | None = None,
) -> TaskEditLeaseResponse:
    current_time = now or _utcnow()
    scope = _require_edit_lease_scope(session, task=task, actor=actor)
    lease = _current_lease(session, scope=scope, lock=False)
    return _response(scope=scope, lease=lease, actor=actor, identity=identity, now=current_time)


def acquire_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime | None = None,
) -> TaskEditLeaseResponse:
    with task_work_artifact_lock(session, task=task):
        current_time = now or _utcnow()
        scope = _require_edit_lease_scope(session, task=task, actor=actor)
        _require_matching_artifact(scope=scope, identity=identity)
        lease = _current_lease(session, scope=scope, lock=True)
        expires_at = _expires_at(current_time)

        if lease is None:
            lease = _new_lease(scope=scope, actor=actor, identity=identity, now=current_time)
            try:
                with session.begin_nested():
                    session.add(lease)
                    session.flush([lease])
            except IntegrityError as exc:
                lease = _lease_after_insert_conflict(
                    session,
                    scope=scope,
                    actor=actor,
                    identity=identity,
                    now=current_time,
                    exc=exc,
                )
        elif _is_same_owner(lease, actor=actor, identity=identity) and not _is_expired(
            lease,
            now=current_time,
        ):
            _assign_owner(
                lease,
                actor=actor,
                identity=identity,
                now=current_time,
                advance_generation=False,
            )
        elif _is_expired(lease, now=current_time):
            _assign_owner(
                lease,
                actor=actor,
                identity=identity,
                now=current_time,
                advance_generation=True,
            )
        else:
            raise DomainConflictError("Task edit lease is currently held by another session.")

        lease.renewed_at = current_time
        lease.expires_at = expires_at
        lease.updated_at = current_time
        session.add(lease)
        session.flush()
        return _response(
            scope=scope,
            lease=lease,
            actor=actor,
            identity=_identity_with_generation(identity, lease),
            now=current_time,
        )


def renew_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime | None = None,
) -> TaskEditLeaseResponse:
    current_time = now or _utcnow()
    scope = _require_edit_lease_scope(session, task=task, actor=actor)
    _require_matching_artifact(scope=scope, identity=identity)
    lease = _current_lease(session, scope=scope, lock=True)
    _require_owned_active_lease(lease, actor=actor, identity=identity, now=current_time)
    assert lease is not None
    lease.renewed_at = current_time
    lease.expires_at = _expires_at(current_time)
    lease.updated_at = current_time
    session.add(lease)
    session.flush()
    return _response(
        scope=scope,
        lease=lease,
        actor=actor,
        identity=_identity_with_generation(identity, lease),
        now=current_time,
    )


def release_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    lease_acquired_at: datetime | None = None,
    now: datetime | None = None,
) -> TaskEditLeaseResponse:
    current_time = now or _utcnow()
    scope = _require_edit_lease_scope(session, task=task, actor=actor)
    _require_matching_artifact(scope=scope, identity=identity)
    lease = _current_lease(session, scope=scope, lock=True)
    if lease is None:
        return _response(scope=scope, lease=None, actor=actor, identity=identity, now=current_time)
    if not _is_same_owner(lease, actor=actor, identity=identity) and not _is_expired(
        lease,
        now=current_time,
    ):
        raise DomainConflictError("Only the edit lease owner may release this lease.")
    if _is_same_owner(lease, actor=actor, identity=identity):
        _require_matching_lease_generation(lease, identity=identity)
        _require_matching_lease_acquisition(lease, lease_acquired_at=lease_acquired_at)
    lease.renewed_at = current_time
    lease.expires_at = current_time
    lease.updated_at = current_time
    session.add(lease)
    session.flush()
    return _response(
        scope=scope,
        lease=lease,
        actor=actor,
        identity=_identity_with_generation(identity, lease),
        now=current_time,
    )


def takeover_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    takeover_reason: str | None = None,
    now: datetime | None = None,
) -> TaskEditLeaseResponse:
    with task_work_artifact_lock(session, task=task):
        current_time = now or _utcnow()
        scope = _require_edit_lease_scope(session, task=task, actor=actor)
        _require_matching_artifact(scope=scope, identity=identity)
        lease = _current_lease(session, scope=scope, lock=True)

        if lease is None:
            lease = _new_lease(scope=scope, actor=actor, identity=identity, now=current_time)
            session.add(lease)
        elif _is_same_owner(lease, actor=actor, identity=identity):
            lease.renewed_at = current_time
            lease.expires_at = _expires_at(current_time)
        else:
            lease.last_takeover_at = current_time
            lease.last_takeover_by_user_id = actor.id
            lease.last_takeover_from_user_id = lease.owner_user_id
            lease.last_takeover_from_client_device_id = lease.client_device_id
            lease.last_takeover_from_client_session_id = lease.client_session_id
            lease.last_takeover_from_tab_instance_id = lease.tab_instance_id
            lease.last_takeover_reason = takeover_reason
            lease.takeover_count += 1
            _assign_owner(
                lease,
                actor=actor,
                identity=identity,
                now=current_time,
                advance_generation=True,
            )
            lease.renewed_at = current_time
            lease.expires_at = _expires_at(current_time)

        lease.updated_at = current_time
        session.add(lease)
        session.flush()
        return _response(
            scope=scope,
            lease=lease,
            actor=actor,
            identity=_identity_with_generation(identity, lease),
            now=current_time,
        )


def require_owned_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime | None = None,
) -> TaskEditLeaseScope:
    work = require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=identity,
        permission_message="Only the current assignee may edit this task.",
        locked_message="Completed tasks may not be edited.",
        now=now,
    )
    return _edit_lease_scope_for_work(session, work=work)


def require_admitted_task_work_context(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    permission_message: str,
    locked_message: str,
) -> TaskWorkContext:
    """Validate workflow ownership for a command whose edit lease was already admitted."""
    work = require_task_work_context(
        session,
        task=task,
        actor=actor,
        permission_message=permission_message,
        locked_message=locked_message,
    )
    if TaskWorkArtifactStatus(str(work.artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        raise DomainConflictError("Task current work artifact is not active.")
    scope = _edit_lease_scope_for_work(session, work=work)
    _require_matching_artifact(scope=scope, identity=identity)
    return replace(work, edit_lease_identity=identity)


def require_admitted_task_edit_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
) -> TaskEditLeaseScope:
    work = require_admitted_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=identity,
        permission_message="Only the current assignee may edit this task.",
        locked_message="Completed tasks may not be edited.",
    )
    return _edit_lease_scope_for_work(session, work=work)


def require_lease_validated_task_work_context(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    permission_message: str,
    locked_message: str,
    now: datetime | None = None,
) -> TaskWorkContext:
    current_time = now or _utcnow()
    work = require_task_work_context(
        session,
        task=task,
        actor=actor,
        permission_message=permission_message,
        locked_message=locked_message,
    )
    if TaskWorkArtifactStatus(str(work.artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        raise DomainConflictError("Task current work artifact is not active.")
    scope = _edit_lease_scope_for_work(session, work=work)
    _require_matching_artifact(scope=scope, identity=identity)
    lease = _current_lease(session, scope=scope, lock=True)
    _require_owned_active_lease(lease, actor=actor, identity=identity, now=current_time)
    return replace(work, edit_lease_identity=identity)


def _require_edit_lease_scope(
    session: Session,
    *,
    task: Task,
    actor: User,
) -> TaskEditLeaseScope:
    work = require_task_work_context(
        session,
        task=task,
        actor=actor,
        permission_message="Only the current assignee may edit this task.",
        locked_message="Completed tasks may not be edited.",
    )
    if TaskWorkArtifactStatus(str(work.artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        raise DomainConflictError("Task current work artifact is not active.")
    return _edit_lease_scope_for_work(session, work=work)


def _edit_lease_scope_for_work(
    session: Session,
    *,
    work: TaskWorkContext,
) -> TaskEditLeaseScope:
    case = session.get(Case, work.task.case_id)
    if case is None:
        raise DomainInvariantError("Task case is missing.")
    if case.public_id_root is None:
        raise DomainInvariantError("Task case public ID root is missing.")
    return TaskEditLeaseScope(
        task=work.task,
        task_public_id=task_public_id(work.task, case_root=case.public_id_root),
        task_work_artifact_id=work.artifact.id,
    )


def _require_matching_artifact(
    *,
    scope: TaskEditLeaseScope,
    identity: TaskEditLeaseIdentity,
) -> None:
    if identity.task_work_artifact_id != scope.task_work_artifact_id:
        raise DomainConflictError("Task edit lease does not match the active work artifact.")


def _current_lease(
    session: Session,
    *,
    scope: TaskEditLeaseScope,
    lock: bool,
) -> TaskWorkEditLease | None:
    statement = select(TaskWorkEditLease).where(
        TaskWorkEditLease.task_id == scope.task.id,
        TaskWorkEditLease.task_work_artifact_id == scope.task_work_artifact_id,
    )
    if lock:
        statement = statement.with_for_update()
    return session.exec(statement).one_or_none()


def _lease_after_insert_conflict(
    session: Session,
    *,
    scope: TaskEditLeaseScope,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime,
    exc: IntegrityError,
) -> TaskWorkEditLease:
    lease = _current_lease(session, scope=scope, lock=True)
    if lease is None:
        raise DomainConflictError("Task edit lease changed before acquisition.") from exc
    if _is_same_owner(lease, actor=actor, identity=identity) and not _is_expired(
        lease,
        now=now,
    ):
        _assign_owner(lease, actor=actor, identity=identity, now=now, advance_generation=False)
        return lease
    if _is_expired(lease, now=now):
        _assign_owner(lease, actor=actor, identity=identity, now=now, advance_generation=True)
        return lease
    raise DomainConflictError("Task edit lease is currently held by another session.") from exc


def _new_lease(
    *,
    scope: TaskEditLeaseScope,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime,
) -> TaskWorkEditLease:
    return TaskWorkEditLease(
        task_id=scope.task.id,
        task_work_artifact_id=scope.task_work_artifact_id,
        owner_user_id=actor.id,
        client_device_id=identity.client_device_id,
        client_session_id=identity.client_session_id,
        tab_instance_id=identity.tab_instance_id,
        lease_generation=1,
        acquired_at=now,
        renewed_at=now,
        expires_at=_expires_at(now),
        created_at=now,
        updated_at=now,
    )


def _assign_owner(
    lease: TaskWorkEditLease,
    *,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime,
    advance_generation: bool = False,
) -> None:
    lease.owner_user_id = actor.id
    lease.client_device_id = identity.client_device_id
    lease.client_session_id = identity.client_session_id
    lease.tab_instance_id = identity.tab_instance_id
    if advance_generation:
        lease.lease_generation += 1
    lease.acquired_at = now


def _require_owned_active_lease(
    lease: TaskWorkEditLease | None,
    *,
    actor: User,
    identity: TaskEditLeaseIdentity,
    now: datetime,
) -> None:
    if lease is None:
        raise DomainConflictError("Task edit lease is not held.")
    if _is_expired(lease, now=now):
        raise DomainConflictError("Task edit lease has expired.")
    if not _is_same_owner(lease, actor=actor, identity=identity):
        raise DomainConflictError("Task edit lease is held by another session.")
    _require_matching_lease_generation(lease, identity=identity)


def _require_matching_lease_generation(
    lease: TaskWorkEditLease,
    *,
    identity: TaskEditLeaseIdentity,
) -> None:
    if identity.lease_generation is None:
        raise DomainConflictError("Task edit lease generation is required.")
    if identity.lease_generation != lease.lease_generation:
        raise DomainConflictError("Task edit lease generation does not match.")


def _require_matching_lease_acquisition(
    lease: TaskWorkEditLease,
    *,
    lease_acquired_at: datetime | None,
) -> None:
    if lease_acquired_at is None:
        return
    if _normalize_timestamp(lease_acquired_at) != _normalize_timestamp(lease.acquired_at):
        raise DomainConflictError("Task edit lease acquisition timestamp does not match.")


def _normalize_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _identity_with_generation(
    identity: TaskEditLeaseIdentity,
    lease: TaskWorkEditLease,
) -> TaskEditLeaseIdentity:
    return identity.model_copy(update={"lease_generation": lease.lease_generation})


def _is_same_owner(
    lease: TaskWorkEditLease,
    *,
    actor: User,
    identity: TaskEditLeaseIdentity,
) -> bool:
    return (
        lease.owner_user_id == actor.id
        and lease.client_device_id == identity.client_device_id
        and lease.client_session_id == identity.client_session_id
        and lease.tab_instance_id == identity.tab_instance_id
        and lease.task_work_artifact_id == identity.task_work_artifact_id
    )


def _is_expired(lease: TaskWorkEditLease, *, now: datetime) -> bool:
    return lease.expires_at <= now


def _expires_at(now: datetime) -> datetime:
    return now + timedelta(seconds=TASK_EDIT_LEASE_TTL_SECONDS)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _response(
    *,
    scope: TaskEditLeaseScope,
    lease: TaskWorkEditLease | None,
    actor: User,
    identity: TaskEditLeaseIdentity | None,
    now: datetime,
) -> TaskEditLeaseResponse:
    return TaskEditLeaseResponse(
        task_id=scope.task_public_id,
        task_uuid=scope.task.id,
        task_work_artifact_id=scope.task_work_artifact_id,
        ttl_seconds=TASK_EDIT_LEASE_TTL_SECONDS,
        server_now=now,
        lease=_summary(lease, actor=actor, identity=identity, now=now)
        if lease is not None
        else None,
    )


def _summary(
    lease: TaskWorkEditLease,
    *,
    actor: User,
    identity: TaskEditLeaseIdentity | None,
    now: datetime,
) -> TaskEditLeaseSummary:
    is_current_owner = (
        identity is not None
        and lease.owner_user_id == actor.id
        and _identity_matches_lease(lease, identity=identity)
        and (
            identity.lease_generation is None or identity.lease_generation == lease.lease_generation
        )
        and not _is_expired(lease, now=now)
    )
    return TaskEditLeaseSummary(
        id=lease.id,
        task_uuid=lease.task_id,
        task_work_artifact_id=lease.task_work_artifact_id,
        owner_user_id=lease.owner_user_id,
        lease_generation=lease.lease_generation,
        client_device_id=lease.client_device_id,
        client_session_id=lease.client_session_id,
        tab_instance_id=lease.tab_instance_id,
        acquired_at=lease.acquired_at,
        renewed_at=lease.renewed_at,
        expires_at=lease.expires_at,
        is_expired=_is_expired(lease, now=now),
        is_current_owner=is_current_owner,
        takeover_count=lease.takeover_count,
        last_takeover_at=lease.last_takeover_at,
        last_takeover_by_user_id=lease.last_takeover_by_user_id,
        last_takeover_from_user_id=lease.last_takeover_from_user_id,
        last_takeover_from_client_device_id=lease.last_takeover_from_client_device_id,
        last_takeover_from_client_session_id=lease.last_takeover_from_client_session_id,
        last_takeover_from_tab_instance_id=lease.last_takeover_from_tab_instance_id,
        last_takeover_reason=lease.last_takeover_reason,
    )


def _identity_matches_lease(
    lease: TaskWorkEditLease,
    *,
    identity: TaskEditLeaseIdentity,
) -> bool:
    return (
        lease.client_device_id == identity.client_device_id
        and lease.client_session_id == identity.client_session_id
        and lease.tab_instance_id == identity.tab_instance_id
        and lease.task_work_artifact_id == identity.task_work_artifact_id
    )
