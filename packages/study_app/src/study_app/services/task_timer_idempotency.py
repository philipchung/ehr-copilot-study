"""Logical duplicate checks for client-authored timer events."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, NoReturn, Protocol
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select
from study_app.domain_errors import DomainConflictError
from study_app.models import TaskEvent


class TimerEventRequestLike(Protocol):
    @property
    def event_type(self) -> object: ...

    @property
    def task_work_artifact_id(self) -> UUID: ...

    @property
    def raw_elapsed_seconds(self) -> int: ...

    @property
    def system_active_seconds(self) -> int: ...

    @property
    def metadata(self) -> Mapping[str, Any]: ...

    @property
    def activity_id(self) -> UUID | None: ...

    @property
    def client_event_id(self) -> str | None: ...

    @property
    def client_id(self) -> str | None: ...

    @property
    def client_session_id(self) -> str | None: ...

    @property
    def client_sequence(self) -> int | None: ...

    @property
    def client_occurred_at(self) -> object | None: ...

    @property
    def client_sent_at(self) -> object | None: ...


class TimerEventIdempotencyStatus(StrEnum):
    NEW = "new"
    EXACT_DUPLICATE = "exact_duplicate"
    COLLISION = "collision"


def _uuid_from_client_event_id(client_event_id: str | None) -> UUID | None:
    if client_event_id is None:
        return None
    try:
        return UUID(client_event_id)
    except ValueError:
        return None


def canonical_client_event_id_for(event: TimerEventRequestLike) -> str | None:
    """Return the durable client timer identity for new writes.

    ``client_event_id`` is the canonical identity. ``activity_id`` is retained
    as a legacy UUID alias; when an old client sends only ``activity_id``, the
    UUID string is safe to persist as the canonical client identity.
    """
    return canonical_timer_event_identity_for(event)


def _timer_event_value(event: Mapping[Any, Any] | object, field_name: str) -> Any:
    if isinstance(event, Mapping):
        return dict(event).get(field_name)
    return getattr(event, field_name, None)


def _model_dump_json(event: object) -> dict[str, Any] | None:
    model_dump = getattr(event, "model_dump", None)
    if not callable(model_dump):
        return None
    material = model_dump(mode="json", exclude_none=True)
    return material if isinstance(material, dict) else None


def canonical_timer_event_identity_for(event: Mapping[Any, Any] | object) -> str | None:
    """Return the canonical logical timer event identity for equality checks."""
    client_event_id = _timer_event_value(event, "client_event_id")
    if client_event_id is not None:
        return str(client_event_id)
    activity_id = _timer_event_value(event, "activity_id")
    if activity_id is not None:
        return str(activity_id)
    return None


def canonical_timer_event_equivalence_material(
    event: Mapping[Any, Any] | object,
) -> dict[str, Any]:
    """Normalize a client timer event for retry equality.

    ``client_event_id`` is canonical, ``activity_id`` is a legacy alias, and
    ``client_sent_at`` is retry-attempt metadata rather than logical event data.
    """
    if isinstance(event, Mapping):
        canonical = dict(event)
    elif (model_dumped := _model_dump_json(event)) is not None:
        canonical = model_dumped
    else:
        canonical = {
            field_name: getattr(event, field_name)
            for field_name in getattr(event, "__annotations__", {})
            if hasattr(event, field_name)
        }
    canonical.pop("client_sent_at", None)
    activity_id = canonical.get("activity_id")
    client_event_id = canonical.get("client_event_id")
    if activity_id is None and client_event_id is None:
        return canonical
    aliases_are_equivalent = str(activity_id) == str(client_event_id)
    if activity_id is None or client_event_id is None or aliases_are_equivalent:
        canonical["timer_event_identity"] = str(activity_id or client_event_id)
        canonical.pop("activity_id", None)
        canonical.pop("client_event_id", None)
    return canonical


def timer_event_retry_material(event: Mapping[Any, Any] | object) -> dict[str, Any]:
    """Return logical timer event data without retry attempt metadata."""
    if isinstance(event, Mapping):
        material = dict(event)
    elif (model_dumped := _model_dump_json(event)) is not None:
        material = model_dumped
    else:
        material = {
            field_name: getattr(event, field_name)
            for field_name in getattr(event, "__annotations__", {})
            if hasattr(event, field_name)
        }
    material.pop("client_sent_at", None)
    return material


def _timer_event_non_identity_retry_material(event: Mapping[Any, Any] | object) -> dict[str, Any]:
    material = timer_event_retry_material(event)
    material.pop("activity_id", None)
    material.pop("client_event_id", None)
    return material


def timer_event_identity_aliases_are_compatible(
    left: Mapping[Any, Any] | object,
    right: Mapping[Any, Any] | object,
) -> bool:
    """Return true when provided canonical and legacy timer aliases do not conflict."""
    left_activity_id = _timer_event_value(left, "activity_id")
    right_activity_id = _timer_event_value(right, "activity_id")
    if (
        left_activity_id is not None
        and right_activity_id is not None
        and str(left_activity_id) != str(right_activity_id)
    ):
        return False
    left_client_event_id = _timer_event_value(left, "client_event_id")
    right_client_event_id = _timer_event_value(right, "client_event_id")
    if (
        left_client_event_id is not None
        and right_client_event_id is not None
        and str(left_client_event_id) != str(right_client_event_id)
    ):
        return False
    return True


def timer_event_identity_aliases_overlap(
    left: Mapping[Any, Any] | object,
    right: Mapping[Any, Any] | object,
) -> bool:
    """Return true when retry candidates share at least one timer identity value."""

    def values(event: Mapping[Any, Any] | object) -> set[str]:
        identity_values: set[str] = set()
        activity_id = _timer_event_value(event, "activity_id")
        if activity_id is not None:
            identity_values.add(str(activity_id))
        client_event_id = _timer_event_value(event, "client_event_id")
        if client_event_id is not None:
            identity_values.add(str(client_event_id))
        return identity_values

    return bool(values(left) & values(right))


def timer_event_retry_materials_equivalent(
    left: Mapping[Any, Any] | object,
    right: Mapping[Any, Any] | object,
) -> bool:
    """Return true when two timer events are equivalent retry material."""
    return (
        timer_event_identity_aliases_are_compatible(left, right)
        and timer_event_identity_aliases_overlap(left, right)
        and _timer_event_non_identity_retry_material(left)
        == _timer_event_non_identity_retry_material(right)
    )


def _idempotency_key_matches(existing: TaskEvent, event: TimerEventRequestLike) -> bool:
    client_event_uuid = _uuid_from_client_event_id(event.client_event_id)
    return (
        (event.activity_id is not None and existing.activity_id == event.activity_id)
        or (event.client_event_id is not None and existing.client_event_id == event.client_event_id)
        or (event.activity_id is not None and existing.client_event_id == str(event.activity_id))
        or (client_event_uuid is not None and existing.activity_id == client_event_uuid)
    )


def _safe_client_event_id_backfill_for(
    existing: TaskEvent,
    event: TimerEventRequestLike,
) -> str | None:
    if existing.client_event_id is not None or existing.activity_id is None:
        return None
    return event.client_event_id or str(existing.activity_id)


def _safe_activity_id_backfill_for(
    existing: TaskEvent,
    event: TimerEventRequestLike,
) -> UUID | None:
    if existing.activity_id is not None or event.activity_id is None:
        return None
    return event.activity_id


def _safe_task_work_artifact_id_backfill_for(
    existing: TaskEvent,
    event: TimerEventRequestLike,
) -> UUID | None:
    if existing.task_work_artifact_id is not None:
        return None
    return event.task_work_artifact_id


def _raise_timer_idempotency_collision() -> NoReturn:
    raise DomainConflictError("Timer event idempotency key already exists for different data.")


def _request_timer_event_equivalence_material(event: TimerEventRequestLike) -> dict[str, Any]:
    return {
        "event_type": str(event.event_type),
        "task_work_artifact_id": event.task_work_artifact_id,
        "raw_elapsed_seconds": event.raw_elapsed_seconds,
        "system_active_seconds": event.system_active_seconds,
        "metadata": event.metadata,
        "activity_id": event.activity_id,
        "client_event_id": event.client_event_id,
        "client_id": event.client_id,
        "client_session_id": event.client_session_id,
        "client_sequence": event.client_sequence,
        "client_occurred_at": event.client_occurred_at,
        "client_sent_at": event.client_sent_at,
    }


def _existing_timer_event_equivalence_material(existing: TaskEvent) -> dict[str, Any]:
    payload = existing.payload_json or {}
    return {
        "event_type": str(existing.event_type),
        "task_work_artifact_id": existing.task_work_artifact_id,
        "raw_elapsed_seconds": payload.get("raw_elapsed_seconds"),
        "system_active_seconds": payload.get("system_active_seconds"),
        "metadata": payload.get("metadata"),
        "activity_id": existing.activity_id,
        "client_event_id": existing.client_event_id,
        "client_id": existing.client_id,
        "client_session_id": existing.client_session_id,
        "client_sequence": existing.client_sequence,
        "client_occurred_at": existing.client_occurred_at,
        "client_sent_at": existing.client_sent_at,
    }


def bind_safe_timer_idempotency_aliases(
    session: Session,
    *,
    existing_events: list[TaskEvent],
    event: TimerEventRequestLike,
) -> None:
    """Persist safe legacy aliases once a retry is proven to be exact.

    This closes the old ``activity_id``-only gap: after an exact duplicate is
    observed, later retries by canonical ``client_event_id`` resolve to the
    original row instead of creating a second timing event.
    """
    client_event_id_updates = [
        (existing, client_event_id)
        for existing in existing_events
        if (client_event_id := _safe_client_event_id_backfill_for(existing, event)) is not None
    ]
    activity_id_updates = [
        (existing, activity_id)
        for existing in existing_events
        if (activity_id := _safe_activity_id_backfill_for(existing, event)) is not None
    ]
    artifact_id_updates = [
        (existing, task_work_artifact_id)
        for existing in existing_events
        if (task_work_artifact_id := _safe_task_work_artifact_id_backfill_for(existing, event))
        is not None
    ]
    if not client_event_id_updates and not activity_id_updates and not artifact_id_updates:
        return
    artifact_id_by_existing_id = {
        existing.id: task_work_artifact_id
        for existing, task_work_artifact_id in artifact_id_updates
    }

    def scope_filters(existing: TaskEvent) -> list:
        task_work_artifact_id = artifact_id_by_existing_id.get(
            existing.id,
            existing.task_work_artifact_id,
        )
        filters = [
            TaskEvent.task_id == existing.task_id,
            TaskEvent.actor_user_id == existing.actor_user_id,
            TaskEvent.id != existing.id,
        ]
        if task_work_artifact_id is None:
            filters.append(col(TaskEvent.task_work_artifact_id).is_(None))
        else:
            filters.append(TaskEvent.task_work_artifact_id == task_work_artifact_id)
        return filters

    try:
        with session.begin_nested():
            for existing, task_work_artifact_id in artifact_id_updates:
                existing.task_work_artifact_id = task_work_artifact_id
                session.add(existing)
            for existing, client_event_id in client_event_id_updates:
                conflicting_event = session.exec(
                    select(TaskEvent)
                    .where(
                        *scope_filters(existing),
                        TaskEvent.client_event_id == client_event_id,
                    )
                    .limit(1)
                ).first()
                if conflicting_event is not None:
                    _raise_timer_idempotency_collision()
                existing.client_event_id = client_event_id
                session.add(existing)
            for existing, activity_id in activity_id_updates:
                conflicting_event = session.exec(
                    select(TaskEvent)
                    .where(
                        *scope_filters(existing),
                        TaskEvent.activity_id == activity_id,
                    )
                    .limit(1)
                ).first()
                if conflicting_event is not None:
                    _raise_timer_idempotency_collision()
                existing.activity_id = activity_id
                session.add(existing)
            session.flush()
    except IntegrityError as exc:
        raise DomainConflictError(
            "Timer event idempotency key already exists for different data."
        ) from exc


def task_timer_event_logical_match(
    existing: TaskEvent,
    *,
    actor_user_id: UUID,
    event: TimerEventRequestLike,
) -> bool:
    """Return true when matched idempotency aliases point at the same logical event.

    ``activity_id`` and ``client_event_id`` are alternate idempotency aliases, so
    a retry may add the other alias without changing the logical event.
    ``client_sent_at`` is attempt/audit metadata and is intentionally excluded.
    """
    existing_material = _existing_timer_event_equivalence_material(existing)
    request_material = _request_timer_event_equivalence_material(event)
    if existing.task_work_artifact_id is None:
        existing_material["task_work_artifact_id"] = event.task_work_artifact_id
    return (
        existing.actor_user_id == actor_user_id
        and _idempotency_key_matches(existing, event)
        and timer_event_retry_materials_equivalent(
            existing_material,
            request_material,
        )
    )


def _matching_timer_idempotency_events(
    session: Session,
    *,
    task_id: UUID,
    event: TimerEventRequestLike,
    allow_legacy_artifact_backfill: bool = False,
    actor_scoped: bool = False,
    actor_user_id: UUID | None = None,
) -> list[TaskEvent]:
    idempotency_conditions = []
    if event.activity_id is not None:
        idempotency_conditions.append(TaskEvent.activity_id == event.activity_id)
        idempotency_conditions.append(TaskEvent.client_event_id == str(event.activity_id))
    if event.client_event_id is not None:
        idempotency_conditions.append(TaskEvent.client_event_id == event.client_event_id)
        client_event_uuid = _uuid_from_client_event_id(event.client_event_id)
        if client_event_uuid is not None:
            idempotency_conditions.append(TaskEvent.activity_id == client_event_uuid)
    if not idempotency_conditions:
        return []

    artifact_filter = col(TaskEvent.task_work_artifact_id) == event.task_work_artifact_id
    if allow_legacy_artifact_backfill:
        artifact_filter = or_(
            artifact_filter,
            col(TaskEvent.task_work_artifact_id).is_(None),
        )
    filters = [TaskEvent.task_id == task_id, artifact_filter, or_(*idempotency_conditions)]
    if actor_scoped:
        filters.append(TaskEvent.actor_user_id == actor_user_id)
    return list(session.exec(select(TaskEvent).where(*filters)).all())


def classify_task_timer_event_idempotency(
    session: Session,
    *,
    task_id: UUID,
    actor_user_id: UUID,
    event: TimerEventRequestLike,
    allow_legacy_artifact_backfill: bool = False,
    actor_scoped: bool = False,
) -> tuple[TimerEventIdempotencyStatus, list[TaskEvent]]:
    """Classify timer idempotency keys as new, exact retry, or collision."""
    existing_events = _matching_timer_idempotency_events(
        session,
        task_id=task_id,
        event=event,
        allow_legacy_artifact_backfill=allow_legacy_artifact_backfill,
        actor_scoped=actor_scoped,
        actor_user_id=actor_user_id,
    )
    if not existing_events:
        return TimerEventIdempotencyStatus.NEW, []
    if all(
        task_timer_event_logical_match(existing, actor_user_id=actor_user_id, event=event)
        for existing in existing_events
    ):
        return TimerEventIdempotencyStatus.EXACT_DUPLICATE, existing_events
    return TimerEventIdempotencyStatus.COLLISION, existing_events


def task_timer_event_already_recorded(
    session: Session,
    *,
    task_id: UUID,
    actor_user_id: UUID,
    event: TimerEventRequestLike,
    logger: logging.Logger,
    log_message: str,
    allow_legacy_artifact_backfill: bool = False,
    actor_scoped: bool = False,
) -> bool:
    """Return true for an exact duplicate and reject idempotency collisions."""
    status, existing_events = classify_task_timer_event_idempotency(
        session,
        task_id=task_id,
        actor_user_id=actor_user_id,
        event=event,
        allow_legacy_artifact_backfill=allow_legacy_artifact_backfill,
        actor_scoped=actor_scoped,
    )
    if status == TimerEventIdempotencyStatus.NEW:
        return False
    if status == TimerEventIdempotencyStatus.EXACT_DUPLICATE:
        bind_safe_timer_idempotency_aliases(
            session,
            existing_events=existing_events,
            event=event,
        )
        return True

    logger.warning(
        log_message,
        extra={
            "task_id": str(task_id),
            "actor_user_id": str(actor_user_id),
            "event_type": str(event.event_type),
            "activity_id": str(event.activity_id) if event.activity_id else None,
            "client_event_id": event.client_event_id,
            "client_id": event.client_id,
            "client_session_id": event.client_session_id,
            "task_work_artifact_id": str(event.task_work_artifact_id),
            "existing_event_ids": [str(existing.id) for existing in existing_events],
            "existing_actor_user_ids": [
                str(existing.actor_user_id) if existing.actor_user_id else None
                for existing in existing_events
            ],
            "existing_task_work_artifact_ids": [
                str(existing.task_work_artifact_id) if existing.task_work_artifact_id else None
                for existing in existing_events
            ],
            "existing_activity_ids": [
                str(existing.activity_id) if existing.activity_id else None
                for existing in existing_events
            ],
            "existing_client_event_ids": [existing.client_event_id for existing in existing_events],
        },
    )
    _raise_timer_idempotency_collision()
