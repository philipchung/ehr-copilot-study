from datetime import UTC, datetime, timedelta
from uuid import uuid4

from study_app.models import StudyRole, TaskEvent, TaskEventType, TaskWorkArtifact
from study_app.services.task_timer_events import (
    UNATTRIBUTED_TIMING_STEP_KEY,
    CanonicalTaskArtifactTiming,
    apply_canonical_artifact_timing,
    compute_canonical_artifact_timing,
    compute_canonical_timing,
    compute_step_timing_summary,
    recompute_task_artifact_timing_batch_from_events,
    repair_task_artifact_timing,
)


def _event(
    *,
    task_id,
    artifact_id,
    event_type: TaskEventType,
    occurred_at: datetime,
    sequence: int,
    payload: dict | None = None,
) -> TaskEvent:
    return TaskEvent(
        id=uuid4(),
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        event_type=event_type,
        client_sequence=sequence,
        client_occurred_at=occurred_at,
        occurred_at=occurred_at,
        server_received_at=occurred_at,
        payload_json=payload or {},
    )


class _ExecResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _SequencedSession:
    def __init__(self, results):
        self._results = list(results)
        self.added = []

    def exec(self, _statement):
        if not self._results:
            raise AssertionError("Unexpected session.exec call.")
        return _ExecResult(self._results.pop(0))

    def add(self, value):
        self.added.append(value)


def test_canonical_artifact_timing_replays_overall_and_plan_milestones() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            occurred_at=anchor + timedelta(seconds=10),
            sequence=2,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(seconds=20),
            sequence=3,
            payload={"phase": "initial_plan"},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_RESUMED,
            occurred_at=anchor + timedelta(seconds=200),
            sequence=4,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            occurred_at=anchor + timedelta(seconds=210),
            sequence=5,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(seconds=240),
            sequence=6,
            payload={"phase": "updated_plan"},
        ),
    ]

    timing = compute_canonical_artifact_timing(
        events,
        self_reported_inactive_seconds=15,
    )

    assert timing.raw_elapsed_seconds == 240
    assert timing.system_active_seconds == 60
    assert timing.adjusted_active_seconds == 45
    assert timing.initial_plan_raw_elapsed_seconds == 20
    assert timing.initial_plan_active_seconds == 20
    assert timing.plan_completion_raw_elapsed_seconds == 240
    assert timing.plan_completion_active_seconds == 60


def test_canonical_artifact_timing_uses_first_plan_as_initial_plan_fallback() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(seconds=25),
            sequence=2,
            payload={"phase": "task_plan"},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_RESUMED,
            occurred_at=anchor + timedelta(seconds=40),
            sequence=3,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(seconds=55),
            sequence=4,
            payload={"phase": "updated_plan"},
        ),
    ]

    timing = compute_canonical_artifact_timing(events)

    assert timing.initial_plan_raw_elapsed_seconds == 25
    assert timing.initial_plan_active_seconds == 25
    assert timing.plan_completion_raw_elapsed_seconds == 55
    assert timing.plan_completion_active_seconds == 40


def test_apply_canonical_artifact_timing_replaces_all_persisted_counters() -> None:
    work_item = TaskWorkArtifact(
        task_id=uuid4(),
        case_id=uuid4(),
        role=StudyRole.B,
        owner_user_id=uuid4(),
        attribution_block_id=uuid4(),
        raw_elapsed_seconds=999,
        system_active_seconds=888,
        adjusted_active_seconds=777,
        initial_plan_raw_elapsed_seconds=666,
        initial_plan_active_seconds=555,
        plan_completion_raw_elapsed_seconds=444,
        plan_completion_active_seconds=333,
    )
    timing = CanonicalTaskArtifactTiming(
        raw_elapsed_seconds=120,
        system_active_seconds=90,
        adjusted_active_seconds=75,
        initial_plan_raw_elapsed_seconds=40,
        initial_plan_active_seconds=35,
        plan_completion_raw_elapsed_seconds=110,
        plan_completion_active_seconds=80,
    )

    apply_canonical_artifact_timing(work_item, timing)

    assert work_item.raw_elapsed_seconds == 120
    assert work_item.system_active_seconds == 90
    assert work_item.adjusted_active_seconds == 75
    assert work_item.initial_plan_raw_elapsed_seconds == 40
    assert work_item.initial_plan_active_seconds == 35
    assert work_item.plan_completion_raw_elapsed_seconds == 110
    assert work_item.plan_completion_active_seconds == 80


def test_batch_recompute_replays_artifact_events() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    work_item = TaskWorkArtifact(
        id=artifact_id,
        task_id=task_id,
        case_id=uuid4(),
        role=StudyRole.B,
        owner_user_id=uuid4(),
        attribution_block_id=uuid4(),
        raw_elapsed_seconds=999,
        system_active_seconds=888,
    )
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    session = _SequencedSession(
        [
            [work_item],
            [
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                    sequence=1,
                ),
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_PAUSED,
                    occurred_at=anchor + timedelta(seconds=30),
                    sequence=2,
                ),
            ],
        ]
    )

    count = recompute_task_artifact_timing_batch_from_events(session)

    assert count == 1
    assert work_item.raw_elapsed_seconds == 30
    assert work_item.system_active_seconds == 30


def test_timing_repair_dry_run_reports_changes_without_mutating() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    work_item = TaskWorkArtifact(
        id=artifact_id,
        task_id=task_id,
        case_id=uuid4(),
        role=StudyRole.B,
        owner_user_id=uuid4(),
        attribution_block_id=uuid4(),
        raw_elapsed_seconds=999,
        system_active_seconds=888,
    )
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    session = _SequencedSession(
        [
            [work_item],
            [
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                    sequence=1,
                ),
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_PAUSED,
                    occurred_at=anchor + timedelta(seconds=30),
                    sequence=2,
                ),
            ],
        ]
    )

    result = repair_task_artifact_timing(session, dry_run=True)

    assert result.scanned_count == 1
    assert result.changed_count == 1
    assert result.changes[0].artifact_id == artifact_id
    assert result.changes[0].before["raw_elapsed_seconds"] == 999
    assert result.changes[0].after["raw_elapsed_seconds"] == 30
    assert work_item.raw_elapsed_seconds == 999
    assert session.added == []


def test_timing_repair_apply_updates_changed_artifacts() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    work_item = TaskWorkArtifact(
        id=artifact_id,
        task_id=task_id,
        case_id=uuid4(),
        role=StudyRole.B,
        owner_user_id=uuid4(),
        attribution_block_id=uuid4(),
        raw_elapsed_seconds=999,
        system_active_seconds=888,
    )
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    session = _SequencedSession(
        [
            [work_item],
            [
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                    sequence=1,
                ),
                _event(
                    task_id=task_id,
                    artifact_id=artifact_id,
                    event_type=TaskEventType.TASK_PAUSED,
                    occurred_at=anchor + timedelta(seconds=30),
                    sequence=2,
                ),
            ],
        ]
    )

    result = repair_task_artifact_timing(session, dry_run=False)

    assert result.scanned_count == 1
    assert result.changed_count == 1
    assert work_item.raw_elapsed_seconds == 30
    assert work_item.system_active_seconds == 30
    assert session.added == [work_item]


def test_step_timing_replay_attributes_boundary_interval_to_prior_step() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            occurred_at=anchor + timedelta(seconds=20),
            sequence=2,
            payload={
                "metadata": {
                    "timing_step_key": "manual_chart_review",
                    "next_timing_step_key": "chat_ehr_chart_review",
                }
            },
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_PAUSED,
            occurred_at=anchor + timedelta(seconds=50),
            sequence=3,
            payload={"metadata": {"reason": "submit"}},
        ),
    ]

    canonical = compute_canonical_timing(events)
    step_timing = compute_step_timing_summary(events)

    assert canonical.raw_elapsed_seconds == 50
    assert canonical.system_active_seconds == 50
    assert step_timing.by_step["manual_chart_review"].raw_elapsed_seconds == 20
    assert step_timing.by_step["manual_chart_review"].system_active_seconds == 20
    assert step_timing.by_step["chat_ehr_chart_review"].raw_elapsed_seconds == 30
    assert step_timing.by_step["chat_ehr_chart_review"].system_active_seconds == 30
    assert step_timing.unattributed_raw_elapsed_seconds == 0
    assert step_timing.unattributed_system_active_seconds == 0


def test_step_timing_replay_marks_legacy_events_unattributed() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_PAUSED,
            occurred_at=anchor + timedelta(seconds=15),
            sequence=2,
        ),
    ]

    step_timing = compute_step_timing_summary(events)

    assert step_timing.by_step[UNATTRIBUTED_TIMING_STEP_KEY].raw_elapsed_seconds == 15
    assert step_timing.by_step[UNATTRIBUTED_TIMING_STEP_KEY].system_active_seconds == 15
    assert step_timing.has_step_timing is False
    assert step_timing.has_unattributed_timing is True


def test_step_timing_replay_marks_mixed_missing_metadata_interval_unattributed() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_HEARTBEAT,
            occurred_at=anchor + timedelta(seconds=10),
            sequence=2,
            payload={"metadata": {"timing_step_key": "unexpected_step"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_PAUSED,
            occurred_at=anchor + timedelta(seconds=25),
            sequence=3,
        ),
    ]

    step_timing = compute_step_timing_summary(events)

    assert step_timing.by_step["manual_chart_review"].raw_elapsed_seconds == 10
    assert step_timing.by_step["manual_chart_review"].system_active_seconds == 10
    assert step_timing.by_step[UNATTRIBUTED_TIMING_STEP_KEY].raw_elapsed_seconds == 15
    assert step_timing.by_step[UNATTRIBUTED_TIMING_STEP_KEY].system_active_seconds == 15
    assert step_timing.has_step_timing is True
    assert step_timing.has_unattributed_timing is True


def test_step_timing_replay_keeps_step_raw_elapsed_across_pause_resume() -> None:
    task_id = uuid4()
    artifact_id = uuid4()
    anchor = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            sequence=1,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_PAUSED,
            occurred_at=anchor + timedelta(seconds=10),
            sequence=2,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_RESUMED,
            occurred_at=anchor + timedelta(seconds=40),
            sequence=3,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
        _event(
            task_id=task_id,
            artifact_id=artifact_id,
            event_type=TaskEventType.TASK_PAUSED,
            occurred_at=anchor + timedelta(seconds=50),
            sequence=4,
            payload={"metadata": {"timing_step_key": "manual_chart_review"}},
        ),
    ]

    canonical = compute_canonical_timing(events)
    step_timing = compute_step_timing_summary(events)

    assert canonical.raw_elapsed_seconds == 50
    assert canonical.system_active_seconds == 20
    assert step_timing.by_step["manual_chart_review"].raw_elapsed_seconds == 50
    assert step_timing.by_step["manual_chart_review"].system_active_seconds == 20
