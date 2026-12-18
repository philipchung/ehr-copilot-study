# ruff: noqa: I001

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from study_app.models import (
    AssignmentOwnershipEndReason,
    TaskEventType,
    TaskTimerState,
    TaskWorkArtifactStatus,
)
from study_app.schemas_workflow import TaskTimerSnapshot
from study_app.services import task_ownership as task_ownership_service
from study_app.services.task_timer_events import (
    TimerEventIngestionMode,
    canonical_timing_has_client_authored_task_start_through_event,
    compute_canonical_timing,
    compute_canonical_timing_through_event,
)


def test_canonical_timer_timing_uses_heartbeat_gaps_and_caps_inactivity() -> None:
    task_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=anchor,
            occurred_at=anchor,
            server_received_at=anchor,
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            client_occurred_at=anchor + timedelta(seconds=10),
            occurred_at=anchor + timedelta(seconds=10),
            server_received_at=anchor + timedelta(seconds=10),
            client_sequence=2,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            client_occurred_at=anchor + timedelta(seconds=20),
            occurred_at=anchor + timedelta(seconds=20),
            server_received_at=anchor + timedelta(seconds=20),
            client_sequence=3,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=anchor + timedelta(seconds=55),
            occurred_at=anchor + timedelta(seconds=55),
            server_received_at=anchor + timedelta(seconds=55),
            client_sequence=4,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 55
    assert timing.system_active_seconds == 50
    assert [segment.active_seconds for segment in timing.active_segments] == [10, 10, 30]
    assert timing.active_segments[-1].capped is True


def test_canonical_timer_timing_ignores_non_timing_events_for_raw_elapsed() -> None:
    task_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=anchor,
            occurred_at=anchor,
            server_received_at=anchor,
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=anchor + timedelta(seconds=10),
            occurred_at=anchor + timedelta(seconds=10),
            server_received_at=anchor + timedelta(seconds=10),
            client_sequence=2,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.REVIEWER_ELIGIBILITY_RECORDED,
            client_occurred_at=anchor + timedelta(seconds=100),
            occurred_at=anchor + timedelta(seconds=100),
            server_received_at=anchor + timedelta(seconds=100),
            client_sequence=3,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 10
    assert timing.system_active_seconds == 10
    assert [segment.active_seconds for segment in timing.active_segments] == [10]


def test_canonical_timer_timing_uses_plausible_client_timestamps() -> None:
    task_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=anchor,
            occurred_at=anchor,
            server_received_at=anchor + timedelta(seconds=2),
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=anchor + timedelta(seconds=60),
            occurred_at=anchor + timedelta(seconds=60),
            server_received_at=anchor + timedelta(seconds=62),
            client_sequence=2,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 60
    assert timing.system_active_seconds == 30
    assert timing.active_segments[0].capped is True


def test_canonical_timer_timing_rejects_implausible_client_timestamps() -> None:
    task_id = uuid4()
    server_anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    client_anchor = server_anchor + timedelta(days=365)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=client_anchor,
            occurred_at=client_anchor,
            server_received_at=server_anchor,
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=client_anchor + timedelta(hours=4),
            occurred_at=client_anchor + timedelta(hours=4),
            server_received_at=server_anchor + timedelta(seconds=2),
            client_sequence=2,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 2
    assert timing.system_active_seconds == 2
    assert [segment.active_seconds for segment in timing.active_segments] == [2]


def test_canonical_timer_timing_accepts_delayed_queued_client_timestamps() -> None:
    task_id = uuid4()
    client_anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    server_anchor = client_anchor + timedelta(days=2)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=client_anchor,
            client_sent_at=server_anchor,
            occurred_at=client_anchor,
            server_received_at=server_anchor + timedelta(seconds=1),
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=client_anchor + timedelta(seconds=45),
            client_sent_at=server_anchor + timedelta(seconds=1),
            occurred_at=client_anchor + timedelta(seconds=45),
            server_received_at=server_anchor + timedelta(seconds=2),
            client_sequence=2,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 45
    assert timing.system_active_seconds == 30
    assert timing.active_segments[0].capped is True


def test_canonical_timer_timing_uses_server_received_at_for_server_authored_events() -> None:
    task_id = uuid4()
    receipt_anchor = datetime(2026, 3, 16, 12, 0, tzinfo=UTC)
    study_clock_anchor = receipt_anchor + timedelta(days=365 * 4)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=receipt_anchor,
            occurred_at=receipt_anchor,
            server_received_at=receipt_anchor + timedelta(seconds=1),
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            client_occurred_at=None,
            occurred_at=study_clock_anchor,
            server_received_at=receipt_anchor + timedelta(seconds=20),
            client_sequence=None,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == 20
    assert timing.system_active_seconds == 20


def test_terminal_bundle_source_without_client_contract_is_not_start_evidence() -> None:
    task_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            activity_id=None,
            client_event_id="terminal-start",
            client_id=None,
            client_session_id=None,
            client_sequence=1,
            client_occurred_at=anchor,
            client_sent_at=anchor + timedelta(seconds=1),
            occurred_at=anchor,
            server_received_at=anchor + timedelta(seconds=2),
            payload_json={"source": TimerEventIngestionMode.TERMINAL_BUNDLE.value},
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            activity_id=None,
            client_event_id="terminal-plan",
            client_id="timer-client",
            client_session_id="timer-session",
            client_sequence=2,
            client_occurred_at=anchor + timedelta(seconds=20),
            client_sent_at=anchor + timedelta(seconds=21),
            occurred_at=anchor + timedelta(seconds=20),
            server_received_at=anchor + timedelta(seconds=22),
            payload_json={"phase": "task_plan"},
        ),
    ]

    has_start_evidence = canonical_timing_has_client_authored_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
    )

    assert has_start_evidence is False


def test_server_created_task_started_is_not_client_authored_start_evidence() -> None:
    task_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            activity_id=None,
            client_event_id=None,
            client_id=None,
            client_session_id=None,
            client_sequence=None,
            client_occurred_at=None,
            client_sent_at=None,
            occurred_at=anchor,
            server_received_at=anchor,
            payload_json={},
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            activity_id=None,
            client_event_id="server-plan",
            client_id="timer-client",
            client_session_id="timer-session",
            client_sequence=1,
            client_occurred_at=anchor + timedelta(seconds=20),
            client_sent_at=anchor + timedelta(seconds=21),
            occurred_at=anchor + timedelta(seconds=20),
            server_received_at=anchor + timedelta(seconds=22),
            payload_json={"phase": "task_plan"},
        ),
    ]

    has_start_evidence = canonical_timing_has_client_authored_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
    )

    assert has_start_evidence is False


def test_canonical_timer_timing_through_event_uses_elapsed_timestamps() -> None:
    task_id = uuid4()
    receipt_anchor = datetime(2026, 3, 16, 12, 0, tzinfo=UTC)
    study_clock_anchor = receipt_anchor + timedelta(days=365 * 4)
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=receipt_anchor,
            occurred_at=receipt_anchor,
            server_received_at=receipt_anchor + timedelta(seconds=1),
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            client_occurred_at=None,
            occurred_at=study_clock_anchor,
            server_received_at=receipt_anchor + timedelta(seconds=20),
            client_sequence=None,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_RELEASED,
            client_occurred_at=None,
            occurred_at=study_clock_anchor + timedelta(days=1),
            server_received_at=receipt_anchor + timedelta(seconds=40),
            client_sequence=None,
        ),
    ]

    timing = compute_canonical_timing_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
    )

    assert timing.raw_elapsed_seconds == 20
    assert timing.system_active_seconds == 20


@pytest.mark.parametrize(
    ("client_offset", "expected_elapsed"),
    [
        (timedelta(days=1), 2),
        (-timedelta(days=2), 2),
    ],
)
def test_canonical_timer_timing_falls_back_for_implausible_client_timestamps(
    client_offset: timedelta,
    expected_elapsed: int,
) -> None:
    task_id = uuid4()
    server_anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    client_anchor = server_anchor + client_offset
    events = [
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_STARTED,
            client_occurred_at=client_anchor,
            occurred_at=client_anchor,
            server_received_at=server_anchor,
            client_sequence=1,
        ),
        SimpleNamespace(
            id=uuid4(),
            task_id=task_id,
            event_type=TaskEventType.TASK_PAUSED,
            client_occurred_at=client_anchor + timedelta(hours=4),
            occurred_at=client_anchor + timedelta(hours=4),
            server_received_at=server_anchor + timedelta(seconds=expected_elapsed),
            client_sequence=2,
        ),
    ]

    timing = compute_canonical_timing(events)

    assert timing.raw_elapsed_seconds == expected_elapsed
    assert timing.system_active_seconds == expected_elapsed


def test_ownership_close_recomputes_adjusted_active_seconds(monkeypatch) -> None:
    task = SimpleNamespace(id=uuid4())
    artifact = SimpleNamespace(
        id=uuid4(),
        raw_elapsed_seconds=30,
        system_active_seconds=20,
        self_reported_inactive_seconds=7,
        adjusted_active_seconds=13,
        timer_state=TaskTimerState.RUNNING,
        status=TaskWorkArtifactStatus.ACTIVE,
        current_assignment_id=uuid4(),
        last_released_at=None,
        updated_at=None,
    )
    session = SimpleNamespace(added=[], add=lambda item: session.added.append(item))
    occurred_at = datetime(2030, 3, 16, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(
        task_ownership_service,
        "current_task_work_artifact",
        lambda session, *, task: artifact,
    )

    closed = task_ownership_service.close_task_work_artifact_for_ownership_end(
        session,
        task=task,
        end_reason=AssignmentOwnershipEndReason.RELEASED,
        timer_snapshot=TaskTimerSnapshot(raw_elapsed_seconds=90, system_active_seconds=70),
        occurred_at=occurred_at,
        actor_user_id=None,
    )

    assert closed is artifact
    assert artifact.raw_elapsed_seconds == 30
    assert artifact.system_active_seconds == 20
    assert artifact.adjusted_active_seconds == 13
    assert artifact.timer_state == TaskTimerState.PAUSED
    assert artifact.last_released_at == occurred_at
