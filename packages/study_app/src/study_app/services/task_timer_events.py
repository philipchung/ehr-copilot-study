"""Canonical task timer replay.

Durable ``TaskEvent`` rows are the source of truth for timing exports and
persisted artifact counters. Client-submitted ``TaskTimerSnapshot`` values are
terminal corroboration/diagnostics unless a transition explicitly records a
timing-relevant task event that can be replayed here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select
from study_app.domain_errors import DomainConflictError
from study_app.models import TaskEvent, TaskEventType, TaskWorkArtifact
from study_app.services.task_timer_idempotency import (
    canonical_client_event_id_for,
    task_timer_event_already_recorded,
)

HEARTBEAT_INTERVAL_SECONDS = 10
ACTIVE_GAP_CAP_SECONDS = 30
CLIENT_TIMESTAMP_MAX_DIRECT_PAST_SKEW = timedelta(hours=12)
CLIENT_TIMESTAMP_MAX_FUTURE_SKEW = timedelta(minutes=5)
CLIENT_TIMESTAMP_MAX_QUEUE_DELAY = timedelta(days=7)

_RUNNING_EVENT_TYPES = {
    TaskEventType.TASK_STARTED,
    TaskEventType.TASK_RESUMED,
    TaskEventType.TASK_HEARTBEAT,
    TaskEventType.QUESTIONNAIRE_STARTED,
}
_PAUSING_EVENT_TYPES = {
    TaskEventType.TASK_PAUSED,
    TaskEventType.PLAN_COMPLETED,
    TaskEventType.TASK_LOCKED,
    TaskEventType.TASK_RELEASED,
}
TIMING_RELEVANT_EVENT_TYPES = frozenset(_RUNNING_EVENT_TYPES | _PAUSING_EVENT_TYPES)
_START_REQUIRED_ACTIVITY_EVENTS = {
    TaskEventType.TASK_HEARTBEAT,
    TaskEventType.TASK_PAUSED,
    TaskEventType.QUESTIONNAIRE_STARTED,
}
TIMING_STEP_METADATA_KEY = "timing_step_key"
NEXT_TIMING_STEP_METADATA_KEY = "next_timing_step_key"
UNATTRIBUTED_TIMING_STEP_KEY = "unattributed"
TIMING_STEP_KEYS = frozenset(
    {
        "manual_chart_review",
        "chat_ehr_chart_review",
        "updated_plan",
        "utility_questionnaire",
        "efficiency_questionnaire",
        "initial_plan",
        "plan",
        "task_plan",
    }
)


class TimerEventIngestionMode(StrEnum):
    ACTIVE_ACTIVITY = "active_activity"
    TERMINAL_BUNDLE = "terminal_bundle"


class TimerEventIngestionStatus(StrEnum):
    RECORDED = "recorded"
    DUPLICATE = "duplicate"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class ActiveTimeSegment:
    started_at: datetime
    ended_at: datetime
    active_seconds: int
    capped: bool = False


@dataclass(frozen=True)
class CanonicalTaskTiming:
    raw_elapsed_seconds: int
    system_active_seconds: int
    active_segments: tuple[ActiveTimeSegment, ...]


@dataclass(frozen=True)
class CanonicalTaskArtifactTiming:
    raw_elapsed_seconds: int
    system_active_seconds: int
    adjusted_active_seconds: int
    initial_plan_raw_elapsed_seconds: int
    initial_plan_active_seconds: int
    plan_completion_raw_elapsed_seconds: int
    plan_completion_active_seconds: int


@dataclass(frozen=True)
class CanonicalStepTiming:
    raw_elapsed_seconds: int
    system_active_seconds: int
    event_count: int


@dataclass(frozen=True)
class CanonicalStepTimingReplay:
    by_step: dict[str, CanonicalStepTiming]
    tagged_event_count: int
    unattributed_raw_elapsed_seconds: int
    unattributed_system_active_seconds: int

    @property
    def has_step_timing(self) -> bool:
        return any(
            step_key != UNATTRIBUTED_TIMING_STEP_KEY
            and (
                timing.raw_elapsed_seconds > 0
                or timing.system_active_seconds > 0
                or timing.event_count > 0
            )
            for step_key, timing in self.by_step.items()
        )

    @property
    def has_unattributed_timing(self) -> bool:
        return (
            self.unattributed_raw_elapsed_seconds > 0 or self.unattributed_system_active_seconds > 0
        )


@dataclass(frozen=True)
class TimingRepairChange:
    artifact_id: UUID
    task_id: UUID
    before: dict[str, int]
    after: dict[str, int]


@dataclass(frozen=True)
class TimingRepairResult:
    scanned_count: int
    changed_count: int
    changes: tuple[TimingRepairChange, ...]


@dataclass(frozen=True)
class TimerEventIngestionOutcome:
    status: TimerEventIngestionStatus
    event_type: TaskEventType
    activity_id: UUID | None
    client_event_id: str | None


TIMING_COUNTER_FIELD_NAMES = (
    "raw_elapsed_seconds",
    "system_active_seconds",
    "adjusted_active_seconds",
    "initial_plan_raw_elapsed_seconds",
    "initial_plan_active_seconds",
    "plan_completion_raw_elapsed_seconds",
    "plan_completion_active_seconds",
)


def _coerce_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _server_received_timestamp(event: TaskEvent) -> datetime:
    return _coerce_utc(event.server_received_at)


def _client_sent_timestamp(event: TaskEvent) -> datetime | None:
    value = getattr(event, "client_sent_at", None)
    return _coerce_utc(value) if value is not None else None


def _client_timestamp_is_plausible(event: TaskEvent, client_timestamp: datetime) -> bool:
    server_timestamp = _server_received_timestamp(event)
    latest_allowed = server_timestamp + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW
    if client_timestamp > latest_allowed:
        return False
    client_sent_at = _client_sent_timestamp(event)
    if client_sent_at is not None:
        sent_latest_allowed = server_timestamp + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW
        sent_earliest_allowed = server_timestamp - CLIENT_TIMESTAMP_MAX_DIRECT_PAST_SKEW
        if not sent_earliest_allowed <= client_sent_at <= sent_latest_allowed:
            return False
        if client_timestamp > client_sent_at + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW:
            return False
        return (client_sent_at - client_timestamp) <= CLIENT_TIMESTAMP_MAX_QUEUE_DELAY
    earliest_allowed = server_timestamp - CLIENT_TIMESTAMP_MAX_DIRECT_PAST_SKEW
    return earliest_allowed <= client_timestamp


def _client_timestamp_pair_is_plausible(
    *,
    server_received_at: datetime,
    client_occurred_at: datetime | None,
    client_sent_at: datetime | None,
) -> bool:
    server_timestamp = _coerce_utc(server_received_at)
    sent_timestamp = _coerce_utc(client_sent_at) if client_sent_at is not None else None
    occurred_timestamp = _coerce_utc(client_occurred_at) if client_occurred_at is not None else None
    latest_allowed = server_timestamp + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW

    if sent_timestamp is not None:
        sent_earliest_allowed = server_timestamp - CLIENT_TIMESTAMP_MAX_DIRECT_PAST_SKEW
        if not sent_earliest_allowed <= sent_timestamp <= latest_allowed:
            return False

    if occurred_timestamp is None:
        return True
    if occurred_timestamp > latest_allowed:
        return False
    if sent_timestamp is None:
        earliest_allowed = server_timestamp - CLIENT_TIMESTAMP_MAX_DIRECT_PAST_SKEW
        return earliest_allowed <= occurred_timestamp
    if occurred_timestamp > sent_timestamp + CLIENT_TIMESTAMP_MAX_FUTURE_SKEW:
        return False
    return (sent_timestamp - occurred_timestamp) <= CLIENT_TIMESTAMP_MAX_QUEUE_DELAY


def validate_timer_event_client_timestamps(
    *,
    event,
    server_received_at: datetime,
) -> None:
    if _client_timestamp_pair_is_plausible(
        server_received_at=server_received_at,
        client_occurred_at=event.client_occurred_at,
        client_sent_at=event.client_sent_at,
    ):
        return
    raise DomainConflictError("Timer event client timestamps are outside the allowed clock skew.")


def validate_client_timer_event_contract(event) -> None:
    """Require stable client provenance for newly persisted timer events."""
    if event.activity_id is None and event.client_event_id is None:
        raise DomainConflictError("Timer event client identity is required.")
    if (
        event.client_id is None
        or event.client_session_id is None
        or event.client_sequence is None
        or event.client_occurred_at is None
    ):
        raise DomainConflictError("Timer event client provenance is required.")


def task_timer_event_requires_started(event_type: TaskEventType) -> bool:
    return event_type in _START_REQUIRED_ACTIVITY_EVENTS


def durable_task_started_exists(
    session: Session,
    *,
    task_id: UUID,
    artifact_id: UUID,
    actor_user_id: UUID | None = None,
) -> bool:
    filters = [
        TaskEvent.task_id == task_id,
        col(TaskEvent.task_work_artifact_id) == artifact_id,
        TaskEvent.event_type == TaskEventType.TASK_STARTED,
    ]
    if actor_user_id is not None:
        filters.append(TaskEvent.actor_user_id == actor_user_id)
    existing_id = session.exec(select(TaskEvent.id).where(*filters).limit(1)).first()
    return existing_id is not None


def validate_timer_event_lifecycle(
    *,
    event_type: TaskEventType,
    has_started: bool,
) -> None:
    if task_timer_event_requires_started(event_type) and not has_started:
        raise DomainConflictError(
            f"{event_type.value} requires TASK_STARTED before it can be recorded."
        )


def ingest_task_timer_event(
    session: Session,
    *,
    mode: TimerEventIngestionMode,
    task_id: UUID,
    work_item: TaskWorkArtifact,
    actor_user_id: UUID,
    event,
    logger: logging.Logger,
    log_message: str,
    server_received_at: datetime,
    has_started: bool,
    occurred_at: datetime | None = None,
    actor_scoped_idempotency: bool = True,
) -> TimerEventIngestionOutcome:
    """Validate, de-duplicate, and persist one client-authored timer event."""
    event_type = TaskEventType(str(event.event_type))
    if work_item.task_id != task_id:
        raise DomainConflictError("Timer event work artifact does not belong to the task.")
    if event.task_work_artifact_id != work_item.id:
        raise DomainConflictError("Timer event does not match expected work artifact.")
    if task_timer_event_already_recorded(
        session,
        task_id=task_id,
        actor_user_id=actor_user_id,
        event=event,
        logger=logger,
        log_message=log_message,
        allow_legacy_artifact_backfill=True,
        actor_scoped=actor_scoped_idempotency,
    ):
        return TimerEventIngestionOutcome(
            status=TimerEventIngestionStatus.DUPLICATE,
            event_type=event_type,
            activity_id=event.activity_id,
            client_event_id=canonical_client_event_id_for(event),
        )

    validate_timer_event_client_timestamps(event=event, server_received_at=server_received_at)
    validate_client_timer_event_contract(event)
    validate_timer_event_lifecycle(event_type=event_type, has_started=has_started)
    client_event_id = canonical_client_event_id_for(event)

    try:
        with session.begin_nested():
            record_artifact_timing_event(
                session,
                task_id=task_id,
                work_item=work_item,
                event_type=event_type,
                actor_user_id=actor_user_id,
                activity_id=event.activity_id,
                client_event_id=client_event_id,
                client_id=event.client_id,
                client_session_id=event.client_session_id,
                client_sequence=event.client_sequence,
                client_occurred_at=event.client_occurred_at,
                client_sent_at=event.client_sent_at,
                server_received_at=server_received_at,
                occurred_at=occurred_at or event.client_occurred_at or server_received_at,
                payload={
                    "raw_elapsed_seconds": event.raw_elapsed_seconds,
                    "system_active_seconds": event.system_active_seconds,
                    "metadata": event.metadata,
                    "source": mode.value,
                },
            )
            session.flush()
    except IntegrityError:
        if task_timer_event_already_recorded(
            session,
            task_id=task_id,
            actor_user_id=actor_user_id,
            event=event,
            logger=logger,
            log_message=log_message,
            allow_legacy_artifact_backfill=True,
            actor_scoped=actor_scoped_idempotency,
        ):
            return TimerEventIngestionOutcome(
                status=TimerEventIngestionStatus.DUPLICATE,
                event_type=event_type,
                activity_id=event.activity_id,
                client_event_id=canonical_client_event_id_for(event),
            )
        raise

    return TimerEventIngestionOutcome(
        status=TimerEventIngestionStatus.RECORDED,
        event_type=event_type,
        activity_id=event.activity_id,
        client_event_id=client_event_id,
    )


def _elapsed_event_timestamp(event: TaskEvent) -> datetime:
    if event.client_occurred_at is not None:
        client_timestamp = _coerce_utc(event.client_occurred_at)
        if _client_timestamp_is_plausible(event, client_timestamp):
            return client_timestamp
    return _server_received_timestamp(event)


def _sort_key(event: TaskEvent) -> tuple[datetime, int, datetime, UUID]:
    client_sequence = event.client_sequence if event.client_sequence is not None else 2**31 - 1
    return (
        _elapsed_event_timestamp(event),
        client_sequence,
        _server_received_timestamp(event),
        event.id,
    )


def _event_type(event: TaskEvent) -> TaskEventType | None:
    try:
        return TaskEventType(str(event.event_type))
    except ValueError:
        return None


def _capped_delta_seconds(started_at: datetime, ended_at: datetime) -> tuple[int, bool]:
    elapsed_seconds = int(max((ended_at - started_at).total_seconds(), 0))
    capped_seconds = min(elapsed_seconds, ACTIVE_GAP_CAP_SECONDS)
    return capped_seconds, elapsed_seconds > ACTIVE_GAP_CAP_SECONDS


def _event_payload(event: TaskEvent) -> dict[str, Any]:
    payload = event.payload_json or {}
    return payload if isinstance(payload, dict) else {}


def _event_metadata(event: TaskEvent) -> dict[str, Any]:
    metadata = _event_payload(event).get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _normalize_timing_step_key(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    step_key = value.strip()
    return step_key if step_key in TIMING_STEP_KEYS else None


def _timing_step_key_for_event(event: TaskEvent) -> str | None:
    return _normalize_timing_step_key(_event_metadata(event).get(TIMING_STEP_METADATA_KEY))


def _next_timing_step_key_for_event(event: TaskEvent) -> str | None:
    return _normalize_timing_step_key(_event_metadata(event).get(NEXT_TIMING_STEP_METADATA_KEY))


def compute_step_timing_summary(events: Iterable[TaskEvent]) -> CanonicalStepTimingReplay:
    """Replay timing events into step-level elapsed and active intervals.

    This is intentionally separate from canonical artifact timing. Step
    metadata is an analysis allocation layer for Anes-A corrections; existing
    canonical raw/active counters still come from ``compute_canonical_timing``.
    """
    mutable_by_step: dict[str, dict[str, int]] = {}
    active_anchor_at: datetime | None = None
    active_anchor_step_key: str | None = None
    raw_anchor_at: datetime | None = None
    raw_anchor_step_key: str | None = None
    last_elapsed_at: datetime | None = None
    tagged_event_count = 0

    def add_event_count(step_key: str) -> None:
        bucket = mutable_by_step.setdefault(
            step_key,
            {"raw_elapsed_seconds": 0, "system_active_seconds": 0, "event_count": 0},
        )
        bucket["event_count"] += 1

    def bucket_for(step_key: str | None) -> dict[str, int]:
        resolved_step_key = step_key or UNATTRIBUTED_TIMING_STEP_KEY
        return mutable_by_step.setdefault(
            resolved_step_key,
            {"raw_elapsed_seconds": 0, "system_active_seconds": 0, "event_count": 0},
        )

    def add_raw_interval(step_key: str | None, started_at: datetime, ended_at: datetime) -> None:
        raw_elapsed_seconds = int(max((ended_at - started_at).total_seconds(), 0))
        bucket = bucket_for(step_key)
        bucket["raw_elapsed_seconds"] += raw_elapsed_seconds

    def add_active_interval(step_key: str | None, started_at: datetime, ended_at: datetime) -> None:
        system_active_seconds, _capped = _capped_delta_seconds(started_at, ended_at)
        bucket = bucket_for(step_key)
        bucket["system_active_seconds"] += system_active_seconds

    for event in sorted(events, key=_sort_key):
        event_type = _event_type(event)
        if event_type is None:
            continue
        event_step_key = _timing_step_key_for_event(event)
        next_step_key = _next_timing_step_key_for_event(event)
        if event_step_key is not None:
            tagged_event_count += 1
            add_event_count(event_step_key)
        if next_step_key is not None and next_step_key != event_step_key:
            tagged_event_count += 1
            add_event_count(next_step_key)
        elapsed_at = _elapsed_event_timestamp(event)
        last_elapsed_at = elapsed_at

        if event_type in _RUNNING_EVENT_TYPES:
            next_anchor_step_key = next_step_key or event_step_key or UNATTRIBUTED_TIMING_STEP_KEY
            if raw_anchor_at is None:
                raw_anchor_at = elapsed_at
                raw_anchor_step_key = next_anchor_step_key
            elif raw_anchor_step_key != next_anchor_step_key:
                add_raw_interval(raw_anchor_step_key, raw_anchor_at, elapsed_at)
                raw_anchor_at = elapsed_at
                raw_anchor_step_key = next_anchor_step_key

            if active_anchor_at is None:
                active_anchor_at = elapsed_at
                active_anchor_step_key = next_anchor_step_key
                continue
            add_active_interval(active_anchor_step_key, active_anchor_at, elapsed_at)
            active_anchor_at = elapsed_at
            active_anchor_step_key = next_anchor_step_key
            continue

        if event_type in _PAUSING_EVENT_TYPES:
            if active_anchor_at is not None:
                add_active_interval(active_anchor_step_key, active_anchor_at, elapsed_at)
            active_anchor_at = None
            active_anchor_step_key = None

    if raw_anchor_at is not None and last_elapsed_at is not None:
        add_raw_interval(raw_anchor_step_key, raw_anchor_at, last_elapsed_at)

    by_step = {
        step_key: CanonicalStepTiming(
            raw_elapsed_seconds=values["raw_elapsed_seconds"],
            system_active_seconds=values["system_active_seconds"],
            event_count=values["event_count"],
        )
        for step_key, values in sorted(mutable_by_step.items())
    }
    unattributed = by_step.get(UNATTRIBUTED_TIMING_STEP_KEY)
    return CanonicalStepTimingReplay(
        by_step=by_step,
        tagged_event_count=tagged_event_count,
        unattributed_raw_elapsed_seconds=unattributed.raw_elapsed_seconds
        if unattributed is not None
        else 0,
        unattributed_system_active_seconds=unattributed.system_active_seconds
        if unattributed is not None
        else 0,
    )


def compute_canonical_timing(events: Iterable[TaskEvent]) -> CanonicalTaskTiming:
    """Replay timing-relevant task events into canonical elapsed/active time.

    Plausible client occurrence timestamps may order user-authored events, but
    server receipt time remains the fallback audit clock. Snapshot payload
    counters are intentionally ignored by this replay path.
    """
    raw_started_at: datetime | None = None
    raw_ended_at: datetime | None = None
    active_anchor_at: datetime | None = None
    active_seconds = 0
    active_segments: list[ActiveTimeSegment] = []

    for event in sorted(events, key=_sort_key):
        event_type = _event_type(event)
        if event_type is None:
            continue
        elapsed_at = _elapsed_event_timestamp(event)

        if event_type in _RUNNING_EVENT_TYPES:
            raw_started_at = raw_started_at or elapsed_at
            raw_ended_at = elapsed_at
            if active_anchor_at is None:
                active_anchor_at = elapsed_at
                continue
            seconds, capped = _capped_delta_seconds(active_anchor_at, elapsed_at)
            active_seconds += seconds
            active_segments.append(
                ActiveTimeSegment(
                    started_at=active_anchor_at,
                    ended_at=active_anchor_at + timedelta(seconds=seconds),
                    active_seconds=seconds,
                    capped=capped,
                )
            )
            active_anchor_at = elapsed_at
            continue

        if event_type in _PAUSING_EVENT_TYPES:
            raw_ended_at = elapsed_at
            if active_anchor_at is not None:
                seconds, capped = _capped_delta_seconds(active_anchor_at, elapsed_at)
                active_seconds += seconds
                active_segments.append(
                    ActiveTimeSegment(
                        started_at=active_anchor_at,
                        ended_at=active_anchor_at + timedelta(seconds=seconds),
                        active_seconds=seconds,
                        capped=capped,
                    )
                )
            active_anchor_at = None
            continue

    raw_elapsed_seconds = 0
    if raw_started_at is not None and raw_ended_at is not None:
        raw_elapsed_seconds = int(max((raw_ended_at - raw_started_at).total_seconds(), 0))
    return CanonicalTaskTiming(
        raw_elapsed_seconds=raw_elapsed_seconds,
        system_active_seconds=active_seconds,
        active_segments=tuple(active_segments),
    )


def compute_canonical_timing_through_event(
    events: Iterable[TaskEvent],
    *,
    event_type: TaskEventType,
    occurrence: str = "last",
    predicate: Callable[[TaskEvent], bool] | None = None,
) -> CanonicalTaskTiming:
    timing = _compute_canonical_timing_through_event_or_none(
        events,
        event_type=event_type,
        occurrence=occurrence,
        predicate=predicate,
    )
    if timing is not None:
        return timing
    return CanonicalTaskTiming(
        raw_elapsed_seconds=0,
        system_active_seconds=0,
        active_segments=(),
    )


def _compute_canonical_timing_through_event_or_none(
    events: Iterable[TaskEvent],
    *,
    event_type: TaskEventType,
    occurrence: str = "last",
    predicate: Callable[[TaskEvent], bool] | None = None,
) -> CanonicalTaskTiming | None:
    ordered_events = sorted(events, key=_sort_key)
    matching_indexes = [
        index
        for index, event in enumerate(ordered_events)
        if _event_type(event) == event_type and (predicate is None or predicate(event))
    ]
    if not matching_indexes:
        return None
    if occurrence == "first":
        selected_index = matching_indexes[0]
    elif occurrence == "last":
        selected_index = matching_indexes[-1]
    else:
        raise ValueError("occurrence must be 'first' or 'last'.")
    return compute_canonical_timing(ordered_events[: selected_index + 1])


def canonical_timing_has_task_start_through_event(
    events: Iterable[TaskEvent],
    *,
    event_type: TaskEventType,
    occurrence: str = "last",
    predicate: Callable[[TaskEvent], bool] | None = None,
) -> bool:
    ordered_events = sorted(events, key=_sort_key)
    matching_indexes = [
        index
        for index, event in enumerate(ordered_events)
        if _event_type(event) == event_type and (predicate is None or predicate(event))
    ]
    if not matching_indexes:
        return False
    if occurrence == "first":
        selected_index = matching_indexes[0]
    elif occurrence == "last":
        selected_index = matching_indexes[-1]
    else:
        raise ValueError("occurrence must be 'first' or 'last'.")
    return any(
        _event_type(event) == TaskEventType.TASK_STARTED
        for event in ordered_events[: selected_index + 1]
    )


def is_client_authored_timer_event(event: TaskEvent) -> bool:
    return timer_event_has_client_authored_evidence(event)


def timer_event_has_stable_client_id(event: TaskEvent) -> bool:
    return event.activity_id is not None or event.client_event_id is not None


def timer_event_has_client_authored_evidence(event: TaskEvent) -> bool:
    """Return true only for replayable client-authored timer evidence.

    Source metadata can describe the ingestion path, but it is not sufficient
    timing evidence on its own. Evidence needs a stable event id and the client
    provenance needed to order and audit the event.
    """
    return (
        timer_event_has_stable_client_id(event)
        and event.client_id is not None
        and event.client_session_id is not None
        and event.client_sequence is not None
        and event.client_occurred_at is not None
    )


def canonical_timing_has_client_authored_task_start_through_event(
    events: Iterable[TaskEvent],
    *,
    event_type: TaskEventType,
    occurrence: str = "last",
    predicate: Callable[[TaskEvent], bool] | None = None,
) -> bool:
    ordered_events = sorted(events, key=_sort_key)
    matching_indexes = [
        index
        for index, event in enumerate(ordered_events)
        if _event_type(event) == event_type and (predicate is None or predicate(event))
    ]
    if not matching_indexes:
        return False
    if occurrence == "first":
        selected_index = matching_indexes[0]
    elif occurrence == "last":
        selected_index = matching_indexes[-1]
    else:
        raise ValueError("occurrence must be 'first' or 'last'.")
    return any(
        _event_type(event) == TaskEventType.TASK_STARTED and is_client_authored_timer_event(event)
        for event in ordered_events[: selected_index + 1]
    )


def _canonical_raw_active(timing: CanonicalTaskTiming) -> tuple[int, int]:
    raw_elapsed_seconds = max(timing.raw_elapsed_seconds, 0)
    system_active_seconds = min(max(timing.system_active_seconds, 0), raw_elapsed_seconds)
    return raw_elapsed_seconds, system_active_seconds


def _adjusted_active_seconds(
    *,
    system_active_seconds: int,
    self_reported_inactive_seconds: int,
) -> int:
    return max(system_active_seconds - max(self_reported_inactive_seconds, 0), 0)


def _compute_initial_plan_timing(events: Iterable[TaskEvent]) -> CanonicalTaskTiming:
    initial_plan_timing = _compute_canonical_timing_through_event_or_none(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="first",
        predicate=lambda event: (event.payload_json or {}).get("phase") == "initial_plan",
    )
    if initial_plan_timing is not None:
        return initial_plan_timing
    fallback_timing = _compute_canonical_timing_through_event_or_none(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="first",
    )
    if fallback_timing is not None:
        return fallback_timing
    return CanonicalTaskTiming(
        raw_elapsed_seconds=0,
        system_active_seconds=0,
        active_segments=(),
    )


def compute_canonical_artifact_timing(
    events: Iterable[TaskEvent],
    *,
    self_reported_inactive_seconds: int = 0,
) -> CanonicalTaskArtifactTiming:
    """Replay TaskEvent rows into all persisted artifact timing counters."""
    event_list = list(events)
    raw_elapsed_seconds, system_active_seconds = _canonical_raw_active(
        compute_canonical_timing(event_list)
    )
    initial_plan_raw_elapsed_seconds, initial_plan_active_seconds = _canonical_raw_active(
        _compute_initial_plan_timing(event_list)
    )
    plan_completion_raw_elapsed_seconds, plan_completion_active_seconds = _canonical_raw_active(
        compute_canonical_timing_through_event(
            event_list,
            event_type=TaskEventType.PLAN_COMPLETED,
            occurrence="last",
        )
    )
    return CanonicalTaskArtifactTiming(
        raw_elapsed_seconds=raw_elapsed_seconds,
        system_active_seconds=system_active_seconds,
        adjusted_active_seconds=_adjusted_active_seconds(
            system_active_seconds=system_active_seconds,
            self_reported_inactive_seconds=self_reported_inactive_seconds,
        ),
        initial_plan_raw_elapsed_seconds=initial_plan_raw_elapsed_seconds,
        initial_plan_active_seconds=initial_plan_active_seconds,
        plan_completion_raw_elapsed_seconds=plan_completion_raw_elapsed_seconds,
        plan_completion_active_seconds=plan_completion_active_seconds,
    )


def recompute_adjusted_active_seconds(work_item: TaskWorkArtifact) -> None:
    work_item.adjusted_active_seconds = max(
        work_item.system_active_seconds - work_item.self_reported_inactive_seconds,
        0,
    )


def apply_canonical_artifact_timing(
    work_item: TaskWorkArtifact,
    timing: CanonicalTaskArtifactTiming,
) -> None:
    work_item.raw_elapsed_seconds = timing.raw_elapsed_seconds
    work_item.system_active_seconds = timing.system_active_seconds
    work_item.adjusted_active_seconds = timing.adjusted_active_seconds
    work_item.initial_plan_raw_elapsed_seconds = timing.initial_plan_raw_elapsed_seconds
    work_item.initial_plan_active_seconds = timing.initial_plan_active_seconds
    work_item.plan_completion_raw_elapsed_seconds = timing.plan_completion_raw_elapsed_seconds
    work_item.plan_completion_active_seconds = timing.plan_completion_active_seconds


def _artifact_timing_values(work_item: TaskWorkArtifact) -> dict[str, int]:
    return {
        field_name: int(getattr(work_item, field_name) or 0)
        for field_name in TIMING_COUNTER_FIELD_NAMES
    }


def _canonical_timing_values(timing: CanonicalTaskArtifactTiming) -> dict[str, int]:
    return {
        field_name: int(getattr(timing, field_name)) for field_name in TIMING_COUNTER_FIELD_NAMES
    }


def recompute_task_artifact_timing_from_events(
    session: Session,
    *,
    task_id: UUID,
    work_item: TaskWorkArtifact,
) -> CanonicalTaskArtifactTiming:
    events = session.exec(
        select(TaskEvent).where(
            TaskEvent.task_id == task_id,
            col(TaskEvent.task_work_artifact_id) == work_item.id,
        )
    ).all()
    timing = compute_canonical_artifact_timing(
        events,
        self_reported_inactive_seconds=work_item.self_reported_inactive_seconds,
    )
    apply_canonical_artifact_timing(work_item, timing)
    return timing


def recompute_task_artifact_timing_batch_from_events(
    session: Session,
    *,
    artifact_ids: Iterable[UUID] | None = None,
) -> int:
    statement = select(TaskWorkArtifact)
    if artifact_ids is not None:
        artifact_id_set = set(artifact_ids)
        if not artifact_id_set:
            return 0
        statement = statement.where(col(TaskWorkArtifact.id).in_(artifact_id_set))

    count = 0
    for work_item in session.exec(statement).all():
        recompute_task_artifact_timing_from_events(
            session,
            task_id=work_item.task_id,
            work_item=work_item,
        )
        count += 1
    return count


def repair_task_artifact_timing(
    session: Session,
    *,
    artifact_ids: Iterable[UUID] | None = None,
    dry_run: bool = True,
) -> TimingRepairResult:
    """Inspect or repair persisted artifact counters from canonical TaskEvent replay."""
    statement = select(TaskWorkArtifact)
    if artifact_ids is not None:
        artifact_id_set = set(artifact_ids)
        if not artifact_id_set:
            return TimingRepairResult(scanned_count=0, changed_count=0, changes=())
        statement = statement.where(col(TaskWorkArtifact.id).in_(artifact_id_set))

    scanned_count = 0
    changes: list[TimingRepairChange] = []
    for work_item in session.exec(statement).all():
        scanned_count += 1
        events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == work_item.task_id,
                col(TaskEvent.task_work_artifact_id) == work_item.id,
            )
        ).all()
        timing = compute_canonical_artifact_timing(
            events,
            self_reported_inactive_seconds=work_item.self_reported_inactive_seconds,
        )
        before = _artifact_timing_values(work_item)
        after = _canonical_timing_values(timing)
        if before == after:
            continue
        changes.append(
            TimingRepairChange(
                artifact_id=work_item.id,
                task_id=work_item.task_id,
                before=before,
                after=after,
            )
        )
        if not dry_run:
            apply_canonical_artifact_timing(work_item, timing)
            session.add(work_item)

    return TimingRepairResult(
        scanned_count=scanned_count,
        changed_count=len(changes),
        changes=tuple(changes),
    )


def closeout_artifact_timing_from_events(
    session: Session,
    *,
    task_id: UUID,
    work_item: TaskWorkArtifact,
) -> CanonicalTaskArtifactTiming:
    session.flush()
    return recompute_task_artifact_timing_from_events(
        session,
        task_id=task_id,
        work_item=work_item,
    )


def record_artifact_timing_event(
    session: Session,
    *,
    task_id: UUID,
    work_item: TaskWorkArtifact,
    event_type: TaskEventType,
    actor_user_id: UUID | None,
    payload: dict | None = None,
    occurred_at: datetime | None = None,
    activity_id: UUID | None = None,
    client_event_id: str | None = None,
    client_id: str | None = None,
    client_session_id: str | None = None,
    client_sequence: int | None = None,
    client_occurred_at: datetime | None = None,
    client_sent_at: datetime | None = None,
    server_received_at: datetime | None = None,
) -> TaskEvent:
    from study_app.services.events import log_task_event

    event = log_task_event(
        session,
        task_id=task_id,
        event_type=event_type,
        actor_user_id=actor_user_id,
        payload=payload,
        occurred_at=occurred_at,
        activity_id=activity_id,
        client_event_id=client_event_id,
        client_id=client_id,
        client_session_id=client_session_id,
        client_sequence=client_sequence,
        client_occurred_at=client_occurred_at,
        client_sent_at=client_sent_at,
        server_received_at=server_received_at,
        task_work_artifact_id=work_item.id,
    )
    if event_type in TIMING_RELEVANT_EVENT_TYPES:
        if work_item.elapsed_timer_anchor_at is None:
            work_item.elapsed_timer_anchor_at = event.server_received_at
        closeout_artifact_timing_from_events(
            session,
            task_id=task_id,
            work_item=work_item,
        )
    return event
