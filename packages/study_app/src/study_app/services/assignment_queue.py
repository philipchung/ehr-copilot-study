"""Assignment queue lifecycle helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    StudyRole,
    Task,
)
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr

OPEN_CASE_ROLE_UNIQUE_INDEX_NAME = "uq_assignment_queue_items_open_case_role"


def _normalize_role(role: StudyRole | str) -> StudyRole:
    return role if isinstance(role, StudyRole) else StudyRole(str(role))


def _normalize_reason(reason: AssignmentQueueReason | str) -> AssignmentQueueReason:
    return (
        reason if isinstance(reason, AssignmentQueueReason) else AssignmentQueueReason(str(reason))
    )


def get_open_queue_items_for_task(
    session: Session,
    *,
    task_id: UUID,
) -> list[AssignmentQueueItem]:
    return list(
        session.exec(
            select(AssignmentQueueItem)
            .where(
                AssignmentQueueItem.task_id == task_id,
                AssignmentQueueItem.status == AssignmentQueueStatus.OPEN,
            )
            .order_by(sql_attr(AssignmentQueueItem.opened_at).desc())
        ).all()
    )


def get_open_queue_items_for_case_role(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole | str,
) -> list[AssignmentQueueItem]:
    normalized_role = _normalize_role(role)
    return list(
        session.exec(
            select(AssignmentQueueItem)
            .where(
                AssignmentQueueItem.case_id == case_id,
                AssignmentQueueItem.role == normalized_role,
                AssignmentQueueItem.status == AssignmentQueueStatus.OPEN,
            )
            .order_by(sql_attr(AssignmentQueueItem.opened_at).desc())
        ).all()
    )


def upsert_assignment_queue_item(
    session: Session,
    *,
    case_id: UUID,
    block_id: UUID,
    role: StudyRole | str,
    reason: AssignmentQueueReason | str,
    task_id: UUID | None = None,
    source_assignment_decision_id: UUID | None = None,
    source_snapshot_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> AssignmentQueueItem:
    normalized_role = _normalize_role(role)
    normalized_reason = _normalize_reason(reason)
    _validate_task_pointer(
        session,
        case_id=case_id,
        role=normalized_role,
        task_id=task_id,
    )
    now = study_now(session)
    existing = next(
        iter(
            get_open_queue_items_for_case_role(
                session,
                case_id=case_id,
                role=normalized_role,
            )
        ),
        None,
    )
    if existing is not None:
        return _update_open_assignment_queue_item(
            session,
            existing=existing,
            block_id=block_id,
            task_id=task_id,
            reason=normalized_reason,
            source_assignment_decision_id=source_assignment_decision_id,
            source_snapshot_id=source_snapshot_id,
            metadata=metadata,
            now=now,
        )

    item = AssignmentQueueItem(
        case_id=case_id,
        block_id=block_id,
        role=normalized_role,
        task_id=task_id,
        status=AssignmentQueueStatus.OPEN,
        reason=normalized_reason,
        source_assignment_decision_id=source_assignment_decision_id,
        source_snapshot_id=source_snapshot_id,
        metadata_json=metadata or {},
        opened_at=now,
        created_at=now,
        updated_at=now,
    )
    try:
        with session.begin_nested():
            session.add(item)
            session.flush()
        return item
    except IntegrityError as exc:
        if not _is_open_case_role_unique_integrity_error(exc):
            raise
        existing = next(
            iter(
                get_open_queue_items_for_case_role(
                    session,
                    case_id=case_id,
                    role=normalized_role,
                )
            ),
            None,
        )
        if existing is None:
            raise
        return _update_open_assignment_queue_item(
            session,
            existing=existing,
            block_id=block_id,
            task_id=task_id,
            reason=normalized_reason,
            source_assignment_decision_id=source_assignment_decision_id,
            source_snapshot_id=source_snapshot_id,
            metadata=metadata,
            now=now,
        )


def _update_open_assignment_queue_item(
    session: Session,
    *,
    existing: AssignmentQueueItem,
    block_id: UUID,
    task_id: UUID | None,
    reason: AssignmentQueueReason,
    source_assignment_decision_id: UUID | None,
    source_snapshot_id: UUID | None,
    metadata: dict[str, Any] | None,
    now,
) -> AssignmentQueueItem:
    _validate_task_pointer(
        session,
        case_id=existing.case_id,
        role=_normalize_role(existing.role),
        task_id=task_id,
    )
    existing.block_id = block_id
    existing.task_id = task_id
    existing.reason = reason
    existing.source_assignment_decision_id = source_assignment_decision_id
    existing.source_snapshot_id = source_snapshot_id
    existing.metadata_json = metadata or {}
    existing.updated_at = now
    existing.status = AssignmentQueueStatus.OPEN
    existing.resolved_at = None
    existing.resolved_by_snapshot_id = None
    session.add(existing)
    return existing


def _validate_task_pointer(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole,
    task_id: UUID | None,
) -> None:
    if task_id is None:
        return
    task = session.get(Task, task_id)
    if task is None:
        raise DomainConflictError("Assignment queue task pointer was not found.")
    if task.case_id != case_id or _normalize_role(task.role) != role:
        raise DomainConflictError(
            "Assignment queue task pointer must belong to the queued case and role."
        )


def _is_open_case_role_unique_integrity_error(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == OPEN_CASE_ROLE_UNIQUE_INDEX_NAME:
        return True

    message = str(exc.orig)
    if OPEN_CASE_ROLE_UNIQUE_INDEX_NAME in message:
        return True
    return (
        "UNIQUE constraint failed" in message
        and "assignment_queue_items.case_id" in message
        and "assignment_queue_items.role" in message
    )


def resolve_assignment_queue_items(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole | str,
    resolved_by_snapshot_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> list[AssignmentQueueItem]:
    items = get_open_queue_items_for_case_role(session, case_id=case_id, role=role)
    now = study_now(session)
    for item in items:
        item.status = AssignmentQueueStatus.RESOLVED
        item.resolved_at = now
        item.resolved_by_snapshot_id = resolved_by_snapshot_id
        if metadata:
            item.metadata_json = {**item.metadata_json, **metadata}
        item.updated_at = now
        session.add(item)
    return items
