from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from sqlmodel import select
from study_app.cli import app as cli_app
from study_app.models import (
    Case,
    CaseClassification,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskEvent,
    TaskEventType,
    TaskStatus,
    TaskTimingEvidenceContract,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.legacy_timing_acceptance import (
    DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON,
    accept_legacy_timing_evidence,
)
from study_app.services.timing_recovery_audit import build_timing_recovery_audit
from typer.testing import CliRunner


def _legacy_case_artifact(
    session,
    *,
    block: StudyBlock,
    owner: User,
    role: StudyRole,
    public_id_root: int,
    status: TaskWorkArtifactStatus,
    task_status: TaskStatus,
    anchor: datetime,
) -> tuple[Task, TaskWorkArtifact]:
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=owner.id,
        rater_service=RaterService.OR,
        patient_mrn=f"LEGACY-{public_id_root}",
        procedure_date=date(2030, 1, 1),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="general",
        procedure_name="Legacy timing acceptance test",
    )
    session.add(case)
    session.flush()
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=owner.id,
        status=task_status,
    )
    session.add(task)
    session.flush()
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=role,
        owner_user_id=owner.id,
        attribution_block_id=block.id,
        status=status,
        timing_evidence_contract=TaskTimingEvidenceContract.STRICT,
        reason="legacy_server_start_unproven",
    )
    if status in {TaskWorkArtifactStatus.SUBMITTED, TaskWorkArtifactStatus.LOCKED}:
        artifact.submitted_at = anchor + timedelta(minutes=5)
        if role == StudyRole.A:
            artifact.initial_plan_raw_elapsed_seconds = 300
            artifact.initial_plan_active_seconds = 240
        else:
            artifact.plan_completion_raw_elapsed_seconds = 300
            artifact.plan_completion_active_seconds = 240
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)
    session.flush()
    return task, artifact


def _server_timing_event(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner: User,
    event_type: TaskEventType,
    occurred_at: datetime,
    phase: str | None = None,
) -> TaskEvent:
    payload = {} if phase is None else {"phase": phase}
    return TaskEvent(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        actor_user_id=owner.id,
        event_type=event_type,
        occurred_at=occurred_at,
        server_received_at=occurred_at,
        payload_json=payload,
    )


def _client_task_started_event(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner: User,
    occurred_at: datetime,
) -> TaskEvent:
    return TaskEvent(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        actor_user_id=owner.id,
        event_type=TaskEventType.TASK_STARTED,
        occurred_at=occurred_at,
        server_received_at=occurred_at,
        activity_id=artifact.id,
        client_id="client",
        client_session_id="session",
        client_sequence=1,
        client_occurred_at=occurred_at,
    )


def test_accept_legacy_timing_evidence_dry_run_then_apply_role_general(
    app_client,
) -> None:
    app, _client, settings = app_client
    anchor = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        owner = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).one()
        submitted_a_task, submitted_a = _legacy_case_artifact(
            session,
            block=block,
            owner=owner,
            role=StudyRole.A,
            public_id_root=920001,
            status=TaskWorkArtifactStatus.SUBMITTED,
            task_status=TaskStatus.TASK_LOCKED,
            anchor=anchor,
        )
        submitted_d_task, submitted_d = _legacy_case_artifact(
            session,
            block=block,
            owner=owner,
            role=StudyRole.D,
            public_id_root=920002,
            status=TaskWorkArtifactStatus.SUBMITTED,
            task_status=TaskStatus.TASK_LOCKED,
            anchor=anchor,
        )
        active_b_task, active_b = _legacy_case_artifact(
            session,
            block=block,
            owner=owner,
            role=StudyRole.B,
            public_id_root=920003,
            status=TaskWorkArtifactStatus.ACTIVE,
            task_status=TaskStatus.TASK_IN_PROGRESS,
            anchor=anchor,
        )
        client_started_task, client_started_artifact = _legacy_case_artifact(
            session,
            block=block,
            owner=owner,
            role=StudyRole.C,
            public_id_root=920004,
            status=TaskWorkArtifactStatus.SUBMITTED,
            task_status=TaskStatus.TASK_LOCKED,
            anchor=anchor,
        )
        session.add_all(
            [
                _server_timing_event(
                    task=submitted_a_task,
                    artifact=submitted_a,
                    owner=owner,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                ),
                _server_timing_event(
                    task=submitted_a_task,
                    artifact=submitted_a,
                    owner=owner,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    occurred_at=anchor + timedelta(minutes=5),
                    phase="initial_plan",
                ),
                _server_timing_event(
                    task=submitted_d_task,
                    artifact=submitted_d,
                    owner=owner,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                ),
                _server_timing_event(
                    task=submitted_d_task,
                    artifact=submitted_d,
                    owner=owner,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    occurred_at=anchor + timedelta(minutes=5),
                    phase="task_plan",
                ),
                _server_timing_event(
                    task=active_b_task,
                    artifact=active_b,
                    owner=owner,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                ),
                _server_timing_event(
                    task=client_started_task,
                    artifact=client_started_artifact,
                    owner=owner,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                ),
                _client_task_started_event(
                    task=client_started_task,
                    artifact=client_started_artifact,
                    owner=owner,
                    occurred_at=anchor,
                ),
                _server_timing_event(
                    task=client_started_task,
                    artifact=client_started_artifact,
                    owner=owner,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    occurred_at=anchor + timedelta(minutes=5),
                    phase="task_plan",
                ),
            ]
        )
        session.commit()

        dry_run = accept_legacy_timing_evidence(session, apply=False, now=anchor)
        assert dry_run.scanned_count == 4
        assert dry_run.eligible_count == 3
        assert dry_run.accepted_count == 0
        assert dry_run.by_role == {"A": 1, "B": 1, "D": 1}
        assert dry_run.by_status == {"active": 1, "submitted": 2}
        assert dry_run.by_reason.get("has_client_authored_start") == 1, dry_run.by_reason
        assert (
            session.get(TaskWorkArtifact, submitted_a.id).timing_evidence_contract
            == TaskTimingEvidenceContract.STRICT
        )

        applied = accept_legacy_timing_evidence(session, apply=True, now=anchor)
        session.commit()

        assert applied.eligible_count == 3
        assert applied.accepted_count == 3
        accepted_a = session.get(TaskWorkArtifact, submitted_a.id)
        accepted_d = session.get(TaskWorkArtifact, submitted_d.id)
        accepted_b = session.get(TaskWorkArtifact, active_b.id)
        untouched_c = session.get(TaskWorkArtifact, client_started_artifact.id)
        for artifact in (accepted_a, accepted_d, accepted_b):
            assert artifact is not None
            assert (
                artifact.timing_evidence_contract
                == TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1
            )
            assert artifact.legacy_timing_accepted_at == anchor
            assert artifact.legacy_timing_accepted_by_user_id is None
            assert artifact.legacy_timing_acceptance_source == "admin_cli"
            assert artifact.legacy_timing_acceptance_reason == (
                DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON
            )
        assert untouched_c is not None
        assert untouched_c.timing_evidence_contract == TaskTimingEvidenceContract.STRICT

        payload = build_timing_recovery_audit(
            session,
            settings=settings,
            include_examples=True,
            now=anchor + timedelta(minutes=10),
        )

    assert payload["ok"] is True
    assert payload["analysis_readiness"]["analysis_not_ready_count"] == 0
    assert payload["data_shape"]["task_work_artifacts"]["accepted_legacy_contract_count"] == 3
    assert payload["data_shape"]["task_work_artifacts"]["legacy_acceptance_candidate_count"] == 0


def test_accept_legacy_timing_evidence_cli_defaults_to_dry_run(app_client) -> None:
    app, _client, settings = app_client
    anchor = datetime(2030, 1, 2, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        owner = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).one()
        task, artifact = _legacy_case_artifact(
            session,
            block=block,
            owner=owner,
            role=StudyRole.A,
            public_id_root=920005,
            status=TaskWorkArtifactStatus.SUBMITTED,
            task_status=TaskStatus.TASK_LOCKED,
            anchor=anchor,
        )
        session.add_all(
            [
                _server_timing_event(
                    task=task,
                    artifact=artifact,
                    owner=owner,
                    event_type=TaskEventType.TASK_STARTED,
                    occurred_at=anchor,
                ),
                _server_timing_event(
                    task=task,
                    artifact=artifact,
                    owner=owner,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    occurred_at=anchor + timedelta(minutes=5),
                    phase="initial_plan",
                ),
            ]
        )
        session.commit()
        artifact_id = artifact.id

    result = CliRunner().invoke(
        cli_app,
        [
            "accept-legacy-timing-evidence",
            "--database-url",
            settings.database_url,
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output[result.output.index("{") :])
    assert payload["mode"] == "dry_run"
    assert payload["eligible_count"] == 1
    assert payload["accepted_count"] == 0
    with app.state.session_factory() as session:
        artifact = session.get(TaskWorkArtifact, artifact_id)
        assert artifact is not None
        assert artifact.timing_evidence_contract == TaskTimingEvidenceContract.STRICT
