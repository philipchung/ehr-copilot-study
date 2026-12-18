"""Protocol deviation persistence and read helpers."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError
from study_app.models import Case, CaseEventType, SystemEvent, SystemEventType, Task
from study_app.services.events import log_case_event, log_system_event
from study_app.sqltypes import sql_attr


@dataclass(frozen=True, slots=True)
class ProtocolDeviationScope:
    task_ids: set[UUID]
    case_ids: set[UUID]
    case_level_case_ids: set[UUID]


def record_protocol_deviation(
    session: Session,
    *,
    case: Case,
    task: Task | None = None,
    actor_user_id: UUID | None,
    reason: str,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> SystemEvent:
    """Record canonical protocol deviation events.

    Pass a task for task-level deviations. Omit it for case-level deviations.
    Protocol deviations are audit/admin signals only; this helper does not create
    a close/resolve command surface or a task release target.
    """
    if task is not None and task.case_id != case.id:
        raise DomainConflictError("Protocol deviation task must belong to the case.")

    event_payload = {**(payload or {}), "reason": reason}
    if task is not None:
        event_payload["task_id"] = str(task.id)
    log_case_event(
        session,
        case_id=case.id,
        event_type=CaseEventType.PROTOCOL_DEVIATION_RECORDED,
        actor_user_id=actor_user_id,
        payload=event_payload,
        occurred_at=occurred_at,
    )
    event = log_system_event(
        session,
        event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
        actor_user_id=actor_user_id,
        case_id=case.id,
        task_id=task.id if task is not None else None,
        block_id=case.block_id,
        payload=event_payload,
        occurred_at=occurred_at,
    )
    if task is not None:
        from study_app.services.secondary_workflow_lifecycle import (
            refresh_secondary_workflow_query_summary_for_tasks,
        )

        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return event


def protocol_deviation_case_ids_subquery():
    """Return canonical protocol deviation case ids.

    Stage 3 canonical readers use `SystemEvent.case_id` directly. Legacy task-only
    rows are handled by the backfill migration instead of normal read compatibility.
    """
    return (
        sa_select(sql_attr(SystemEvent.case_id).label("case_id"))
        .where(
            sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            sql_attr(SystemEvent.case_id).is_not(None),
            canonical_protocol_deviation_event_predicate(),
        )
        .distinct()
        .subquery()
    )


def protocol_deviation_task_ids_subquery():
    return (
        sa_select(sql_attr(SystemEvent.task_id).label("task_id"))
        .where(
            sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            sql_attr(SystemEvent.case_id).is_not(None),
            sql_attr(SystemEvent.task_id).is_not(None),
            canonical_protocol_deviation_event_predicate(),
        )
        .distinct()
        .subquery()
    )


def protocol_deviation_task_ids_for_tasks(
    session: Session,
    *,
    task_ids: Iterable[UUID],
) -> set[UUID]:
    requested_task_ids = set(task_ids)
    if not requested_task_ids:
        return set()
    return {
        task_id
        for task_id in session.exec(
            select(SystemEvent.task_id).where(
                sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                sql_attr(SystemEvent.case_id).is_not(None),
                sql_attr(SystemEvent.task_id).in_(requested_task_ids),
                canonical_protocol_deviation_event_predicate(),
            )
        ).all()
        if task_id is not None
    }


def protocol_deviation_case_ids_for_cases(
    session: Session,
    *,
    case_ids: Iterable[UUID] | None = None,
) -> set[UUID]:
    requested_case_ids = set(case_ids) if case_ids is not None else None
    statement = select(SystemEvent.case_id).where(
        sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
        sql_attr(SystemEvent.case_id).is_not(None),
        canonical_protocol_deviation_event_predicate(),
    )
    if requested_case_ids is not None:
        if not requested_case_ids:
            return set()
        statement = statement.where(sql_attr(SystemEvent.case_id).in_(requested_case_ids))
    return {case_id for case_id in session.exec(statement).all() if case_id is not None}


def protocol_deviation_event_count_for_case(session: Session, *, case_id: UUID) -> int:
    value = session.exec(
        sa_select(func.count()).where(
            sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            sql_attr(SystemEvent.case_id) == case_id,
            canonical_protocol_deviation_event_predicate(),
        )
    ).one()
    try:
        scalar = value[0]
    except (TypeError, KeyError, IndexError):
        scalar = value
    return int(scalar or 0)


def case_level_protocol_deviation_case_ids_for_cases(
    session: Session,
    *,
    case_ids: Iterable[UUID],
) -> set[UUID]:
    requested_case_ids = set(case_ids)
    if not requested_case_ids:
        return set()
    return {
        case_id
        for case_id in session.exec(
            select(SystemEvent.case_id).where(
                sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                sql_attr(SystemEvent.case_id).in_(requested_case_ids),
                sql_attr(SystemEvent.task_id).is_(None),
            )
        ).all()
        if case_id is not None
    }


def protocol_deviation_scope_for_cases(
    session: Session,
    *,
    case_ids: Iterable[UUID],
    task_ids: Iterable[UUID],
) -> ProtocolDeviationScope:
    requested_case_ids = set(case_ids)
    return ProtocolDeviationScope(
        task_ids=protocol_deviation_task_ids_for_tasks(session, task_ids=task_ids),
        case_ids=protocol_deviation_case_ids_for_cases(
            session,
            case_ids=requested_case_ids,
        ),
        case_level_case_ids=case_level_protocol_deviation_case_ids_for_cases(
            session,
            case_ids=requested_case_ids,
        ),
    )


def protocol_deviation_case_count_statement():
    return sa_select(func.count()).select_from(protocol_deviation_case_ids_subquery())


def canonical_protocol_deviation_event_predicate():
    """Return the canonical protocol event scope predicate for SystemEvent queries."""
    matching_task_case = (
        sa_select(sql_attr(Task.id))
        .where(
            sql_attr(Task.id) == sql_attr(SystemEvent.task_id),
            sql_attr(Task.case_id) == sql_attr(SystemEvent.case_id),
        )
        .exists()
    )
    return or_(sql_attr(SystemEvent.task_id).is_(None), matching_task_case)
