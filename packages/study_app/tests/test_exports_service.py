from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlmodel import select
from study_app.cli import _move_smoke_artifact_to_tmp
from study_app.models import (
    BlockStatus,
    Case,
    StudyBlock,
    StudyRole,
    Task,
    TaskEventType,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.events import log_task_event
from study_app.services.exports import (
    export_configured_archives,
    export_pg_dump_backup,
)
from study_app.services.runtime_settings import get_or_create_runtime_settings


def test_block_and_export_unique_indexes_are_present(app_client) -> None:
    app, _client, _settings = app_client
    inspector = inspect(app.state.engine)

    study_block_indexes = {index["name"]: index for index in inspector.get_indexes("study_blocks")}
    assert study_block_indexes["ux_study_blocks_start_end"]["unique"] is True
    assert study_block_indexes["ux_study_blocks_start_end"]["column_names"] == [
        "start_at",
        "end_at",
    ]

    export_run_indexes = {index["name"]: index for index in inspector.get_indexes("export_runs")}
    assert export_run_indexes["ux_export_runs_background_job_type"]["unique"] is True
    assert export_run_indexes["ux_export_runs_background_job_type"]["column_names"] == [
        "background_job_id",
        "export_type",
        "persistence_target",
    ]


def test_log_task_event_rejects_unscoped_timing_events(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        with pytest.raises(ValueError, match="task_work_artifact_id"):
            log_task_event(
                session,
                task_id=uuid4(),
                event_type=TaskEventType.TASK_STARTED,
                actor_user_id=None,
            )


def test_log_task_event_rejects_mis_scoped_task_work_artifact_id(app_client) -> None:
    app, _client, _settings = app_client
    opened_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = _add_report_block(
            session,
            block_id="mis-scoped-task-event-artifact",
            start_at=opened_at,
            duration_days=7,
        )
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="MIS-SCOPED-EVENT",
            patient_first_name="Mis",
            patient_last_name="Scoped",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Mis-scoped event artifact",
        )
        session.add(case)
        session.flush()
        first_task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        second_task = Task(
            case_id=case.id,
            role=StudyRole.C,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add_all([first_task, second_task])
        session.flush()
        second_artifact = TaskWorkArtifact(
            task_id=second_task.id,
            case_id=case.id,
            role=StudyRole.C,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
        )
        session.add(second_artifact)
        session.flush()

        with pytest.raises(ValueError, match="task_work_artifact_id"):
            log_task_event(
                session,
                task_id=first_task.id,
                event_type=TaskEventType.TASK_OPENED,
                actor_user_id=rater.id,
                task_work_artifact_id=second_artifact.id,
            )


def _add_report_block(
    session,
    *,
    block_id: str,
    start_at: datetime,
    duration_days: int,
) -> StudyBlock:
    block = StudyBlock(
        block_id=block_id,
        display_label=block_id,
        start_at=start_at,
        end_at=start_at + timedelta(days=duration_days),
        intake_enabled=False,
        phase=BlockStatus.COMPLETE,
    )
    session.add(block)
    session.flush()
    return block


def test_move_smoke_artifact_to_tmp_preserves_relative_path(tmp_path) -> None:
    exports_root = tmp_path / "study_app" / "exports"
    smoke_file = exports_root / "20260510T101737Z-smoke" / "archive.jsonl"
    smoke_file.parent.mkdir(parents=True)
    smoke_file.write_text('{"record_type":"smoke"}\n', encoding="utf-8")

    moved_path = _move_smoke_artifact_to_tmp(
        artifact_path=smoke_file,
        roots=(exports_root,),
    )

    assert moved_path == (
        tmp_path / "study_app" / "tmp" / "exports" / "20260510T101737Z-smoke" / "archive.jsonl"
    )
    assert moved_path.read_text(encoding="utf-8") == '{"record_type":"smoke"}\n'
    assert not smoke_file.exists()
    assert not (exports_root / "20260510T101737Z-smoke").exists()


def test_export_services_require_background_job_link(app_client, monkeypatch) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)

        try:
            export_configured_archives(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=None,  # type: ignore[arg-type]
            )
        except ValueError as exc:
            assert "background_job_id is required" in str(exc)
        else:  # pragma: no cover - regression guard
            raise AssertionError("export_configured_archives should require background_job_id")

        try:
            export_pg_dump_backup(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=None,  # type: ignore[arg-type]
            )
        except ValueError as exc:
            assert "background_job_id is required" in str(exc)
        else:  # pragma: no cover - regression guard
            raise AssertionError("export_pg_dump_backup should require background_job_id")
