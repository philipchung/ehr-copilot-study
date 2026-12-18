from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from study_app.models import (
    StudyRole,
    TaskEventType,
    TaskTimingEvidenceContract,
    TaskTimingEvidenceIssue,
)
from study_app.services.task_timing_evidence import (
    ArtifactTimingEvidenceSource,
    ArtifactTimingEvidenceStatusCode,
    analysis_timing_command_for_task,
    task_work_artifact_timing_evidence_status,
)


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class _Session:
    def __init__(self, rows, *, issues=None):
        self._rows = rows
        self._issues = issues or []
        self._exec_count = 0

    def flush(self):
        pass

    def exec(self, _statement):
        self._exec_count += 1
        if self._exec_count == 1:
            return _Rows(self._rows)
        return _Rows(self._issues)


def _scope():
    task_id = uuid4()
    actor_id = uuid4()
    artifact_id = uuid4()
    task = SimpleNamespace(id=task_id, role=StudyRole.B)
    actor = SimpleNamespace(id=actor_id)
    artifact = SimpleNamespace(
        id=artifact_id,
        role=StudyRole.B,
        status="submitted",
        timing_evidence_contract=TaskTimingEvidenceContract.STRICT,
        assigned_at=None,
        reason=None,
        legacy_timing_export_run_id=None,
        legacy_timing_exported_at=None,
        legacy_timing_accepted_at=None,
        legacy_timing_accepted_by_user_id=None,
        legacy_timing_acceptance_source=None,
        legacy_timing_acceptance_reason=None,
        initial_plan_raw_elapsed_seconds=0,
        initial_plan_active_seconds=0,
        plan_completion_raw_elapsed_seconds=0,
        plan_completion_active_seconds=0,
    )
    return task, actor, artifact


def _event(
    *,
    event_type: TaskEventType,
    occurred_at: datetime,
    actor_id,
    client_authored: bool,
    payload: dict | None = None,
):
    return SimpleNamespace(
        id=uuid4(),
        event_type=event_type,
        actor_user_id=actor_id,
        activity_id=uuid4() if client_authored else None,
        client_event_id=None,
        client_id="device" if client_authored else None,
        client_session_id="session" if client_authored else None,
        client_sequence=1 if client_authored else None,
        client_occurred_at=occurred_at if client_authored else None,
        occurred_at=occurred_at,
        server_received_at=occurred_at,
        payload_json=payload or {},
    )


def test_timing_evidence_status_accepts_strict_client_authored_interval() -> None:
    task, actor, artifact = _scope()
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            actor_id=actor.id,
            client_authored=True,
        ),
        _event(
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(minutes=5),
            actor_id=actor.id,
            client_authored=True,
            payload={"phase": "task_plan"},
        ),
    ]

    status = task_work_artifact_timing_evidence_status(
        _Session(events),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert status.status == ArtifactTimingEvidenceStatusCode.SATISFIED
    assert status.source == ArtifactTimingEvidenceSource.STRICT
    assert status.has_client_authored_task_started is True


def test_timing_evidence_status_requires_legacy_contract_for_server_start_fallback() -> None:
    task, actor, artifact = _scope()
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            actor_id=actor.id,
            client_authored=False,
        )
    ]

    strict_status = task_work_artifact_timing_evidence_status(
        _Session(events),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    artifact.timing_evidence_contract = TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1
    artifact.legacy_timing_export_run_id = uuid4()
    artifact.legacy_timing_exported_at = anchor + timedelta(minutes=30)
    legacy_status = task_work_artifact_timing_evidence_status(
        _Session(events),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert strict_status.status == ArtifactTimingEvidenceStatusCode.MISSING
    assert strict_status.reason_code == "timing_evidence_missing"
    assert strict_status.has_client_authored_task_started is False
    assert legacy_status.status == ArtifactTimingEvidenceStatusCode.SATISFIED
    assert legacy_status.source == ArtifactTimingEvidenceSource.LEGACY_EXPORTED_SERVER_START_V1
    assert legacy_status.has_client_authored_task_started is False


def test_timing_evidence_status_rejects_unproven_legacy_server_start_fallback() -> None:
    task, actor, artifact = _scope()
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    artifact.timing_evidence_contract = TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1
    events = [
        _event(
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            actor_id=actor.id,
            client_authored=False,
        )
    ]

    status = task_work_artifact_timing_evidence_status(
        _Session(events),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert status.status == ArtifactTimingEvidenceStatusCode.MISSING
    assert status.reason_code == "legacy_server_start_unproven"
    assert status.source == ArtifactTimingEvidenceSource.NONE


def test_timing_evidence_status_accepts_reviewed_legacy_server_start() -> None:
    task, actor, artifact = _scope()
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    artifact.timing_evidence_contract = TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1
    artifact.legacy_timing_accepted_at = anchor + timedelta(minutes=30)
    artifact.legacy_timing_acceptance_source = "migration"
    artifact.legacy_timing_acceptance_reason = (
        "legacy_server_start_accepted_by_compatibility_policy"
    )
    artifact.plan_completion_raw_elapsed_seconds = 300
    artifact.plan_completion_active_seconds = 240
    events = [
        _event(
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            actor_id=actor.id,
            client_authored=False,
        ),
        _event(
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(minutes=5),
            actor_id=actor.id,
            client_authored=False,
            payload={"phase": "task_plan"},
        ),
    ]

    status = task_work_artifact_timing_evidence_status(
        _Session(events),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert status.status == ArtifactTimingEvidenceStatusCode.SATISFIED
    assert status.source == ArtifactTimingEvidenceSource.LEGACY_SERVER_START_ACCEPTED_V1
    assert status.has_client_authored_task_started is False
    assert status.legacy_timing_accepted_at == anchor + timedelta(minutes=30)
    assert status.legacy_timing_acceptance_source == "migration"


def test_analysis_timing_command_for_task_matches_role_requirement() -> None:
    task, _actor, _artifact = _scope()

    task.role = StudyRole.A
    assert analysis_timing_command_for_task(task) == "TASK_SUBMIT"

    task.role = StudyRole.D
    assert analysis_timing_command_for_task(task) == "TASK_PLAN_COMPLETE"


def test_timing_evidence_status_reports_degraded_phase_issue() -> None:
    task, actor, artifact = _scope()
    issue = TaskTimingEvidenceIssue(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        actor_user_id=actor.id,
        command_id="degraded-command",
        command_type="TASK_PLAN_COMPLETE",
        timing_phase="task_plan",
        reason="timer queue flush failed",
        diagnostic_counts_json={"total": 1},
        diagnostics_json=[{"code": "timer_flush_failed"}],
    )

    status = task_work_artifact_timing_evidence_status(
        _Session([], issues=[issue]),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert status.status == ArtifactTimingEvidenceStatusCode.DEGRADED
    assert status.source == ArtifactTimingEvidenceSource.DEGRADED_ISSUE
    assert status.reason_code == "timing_evidence_degraded"
    assert status.degradation_issue_id == issue.id
    assert status.degradation_command_id == "degraded-command"


def test_timing_evidence_status_prefers_degraded_issue_over_strict_events() -> None:
    task, actor, artifact = _scope()
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    events = [
        _event(
            event_type=TaskEventType.TASK_STARTED,
            occurred_at=anchor,
            actor_id=actor.id,
            client_authored=True,
        ),
        _event(
            event_type=TaskEventType.PLAN_COMPLETED,
            occurred_at=anchor + timedelta(minutes=5),
            actor_id=actor.id,
            client_authored=True,
            payload={"phase": "task_plan"},
        ),
    ]
    issue = TaskTimingEvidenceIssue(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        actor_user_id=actor.id,
        command_id="degraded-command",
        command_type="TASK_PLAN_COMPLETE",
        timing_phase="task_plan",
        reason="malformed_same_scope_timer_evidence",
        diagnostic_counts_json={"total": 1},
        diagnostics_json=[{"code": "timer_event_queue_corrupt"}],
    )

    status = task_work_artifact_timing_evidence_status(
        _Session(events, issues=[issue]),
        task=task,
        artifact=artifact,
        actor=actor,
        command_type="TASK_PLAN_COMPLETE",
    )

    assert status.status == ArtifactTimingEvidenceStatusCode.DEGRADED
    assert status.source == ArtifactTimingEvidenceSource.DEGRADED_ISSUE
    assert status.has_client_authored_task_started is True
    assert status.degradation_command_id == "degraded-command"
