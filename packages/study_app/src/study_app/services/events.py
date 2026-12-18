"""Event logging helpers."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlmodel import Session
from study_app.models import (
    CaseEvent,
    CaseEventType,
    SystemEvent,
    SystemEventType,
    Task,
    TaskEvent,
    TaskEventType,
    TaskWorkArtifact,
    utcnow,
)
from study_app.services.task_timer_events import TIMING_RELEVANT_EVENT_TYPES


def log_case_event(
    session: Session,
    *,
    case_id: UUID,
    event_type: CaseEventType,
    actor_user_id: UUID | None,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> CaseEvent:
    kwargs: dict[str, Any] = {
        "case_id": case_id,
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "payload_json": payload or {},
    }
    if occurred_at is not None:
        kwargs["occurred_at"] = occurred_at
    event = CaseEvent(**kwargs)
    session.add(event)
    return event


def log_task_event(
    session: Session,
    *,
    task_id: UUID,
    event_type: TaskEventType,
    actor_user_id: UUID | None,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
    activity_id: UUID | None = None,
    client_event_id: str | None = None,
    client_id: str | None = None,
    client_session_id: str | None = None,
    client_sequence: int | None = None,
    client_occurred_at: datetime | None = None,
    client_sent_at: datetime | None = None,
    server_received_at: datetime | None = None,
    task_work_artifact_id: UUID | None = None,
) -> TaskEvent:
    try:
        normalized_event_type = TaskEventType(str(event_type))
    except ValueError:
        normalized_event_type = event_type
    if normalized_event_type in TIMING_RELEVANT_EVENT_TYPES and task_work_artifact_id is None:
        raise ValueError(f"{event_type} events must be explicitly scoped to task_work_artifact_id.")
    if task_work_artifact_id is None and hasattr(session, "get"):
        task = session.get(Task, task_id)
        if task is not None:
            task_work_artifact_id = task.current_work_artifact_id
    if task_work_artifact_id is not None and hasattr(session, "get"):
        artifact = session.get(TaskWorkArtifact, task_work_artifact_id)
        if artifact is None or artifact.task_id != task_id:
            raise ValueError("task_work_artifact_id must belong to task_id.")
    kwargs: dict[str, Any] = {
        "task_id": task_id,
        "task_work_artifact_id": task_work_artifact_id,
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "activity_id": activity_id,
        "client_event_id": client_event_id,
        "client_id": client_id,
        "client_session_id": client_session_id,
        "client_sequence": client_sequence,
        "client_occurred_at": client_occurred_at,
        "client_sent_at": client_sent_at,
        "payload_json": payload or {},
        "server_received_at": server_received_at or utcnow(),
    }
    if occurred_at is not None:
        kwargs["occurred_at"] = occurred_at
    event = TaskEvent(**kwargs)
    session.add(event)
    return event


def log_system_event(
    session: Session,
    *,
    event_type: SystemEventType,
    actor_user_id: UUID | None,
    case_id: UUID | None = None,
    task_id: UUID | None = None,
    block_id: UUID | None = None,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> SystemEvent:
    kwargs: dict[str, Any] = {
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "case_id": case_id,
        "task_id": task_id,
        "block_id": block_id,
        "payload_json": payload or {},
    }
    if occurred_at is not None:
        kwargs["occurred_at"] = occurred_at
    event = SystemEvent(**kwargs)
    session.add(event)
    return event
