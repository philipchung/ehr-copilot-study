from __future__ import annotations

import json
import stat
import warnings
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select
from study_app.models import (
    BackgroundJob,
    ExportRun,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    JobStatus,
    SystemEvent,
    SystemEventType,
)
from study_app.services.exports import (
    ExportArtifact,
    _record_export_run,
    export_configured_archives,
)
from study_app.services.runtime_settings import get_or_create_runtime_settings


def test_export_configured_archives_uses_settings_secondary_export_dir_fallback(
    app_client,
) -> None:
    app, _client, settings = app_client
    settings.secondary_export_dir = settings.exports_dir.parent / "secondary-exports"

    with app.state.session_factory() as session:
        session.add(
            SystemEvent(
                event_type=SystemEventType.BLOCK_INTAKE_CLOSED,
                payload_json={"source": "test"},
            )
        )
        session.flush()
        session.expire_all()
        runtime = get_or_create_runtime_settings(session, settings=settings)
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            payload_json={"source": "test"},
        )
        session.add(job)
        session.flush()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            runs = export_configured_archives(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=job.id,
            )
        session.commit()

    assert runs
    warning_messages = [str(warning.message) for warning in caught]
    assert not any(
        "Pydantic serializer warnings" in message
        or "PydanticSerializationUnexpectedValue" in message
        for message in warning_messages
    ), warning_messages
    assert {run.persistence_target for run in runs} == {
        ExportRunPersistenceTarget.PRIMARY,
        ExportRunPersistenceTarget.MIRROR,
    }
    assert not any(run.status == ExportRunStatus.FAILED for run in runs)
    secondary_dir = settings.secondary_export_dir
    assert secondary_dir is not None
    assert secondary_dir.exists()
    export_dirs = [path for path in secondary_dir.iterdir() if path.is_dir()]
    assert len(export_dirs) == 1
    assert (export_dirs[0] / "archive.json").exists()
    assert stat.S_IMODE(export_dirs[0].stat().st_mode) == 0o750
    assert stat.S_IMODE((export_dirs[0] / "archive.json").stat().st_mode) == 0o640
    assert (export_dirs[0] / "archive.jsonl").exists()
    assert (export_dirs[0] / "cases.csv").exists()
    assert (export_dirs[0] / "task-final-utility-questionnaire-responses.csv").exists()
    assert (export_dirs[0] / "task-timing-summaries.csv").exists()
    assert (export_dirs[0] / "study-component-4-timing.csv").exists()
    assert (export_dirs[0] / "rater-role-case-counts-weekly.csv").exists()

    archive_payload = json.loads((export_dirs[0] / "archive.json").read_text(encoding="utf-8"))
    assert archive_payload["system_events"][0]["event_type"] == "BLOCK_INTAKE_CLOSED"
    assert set(archive_payload) >= {
        "cases",
        "tasks",
        "task_work_artifacts",
        "task_finals",
        "task_correction_requests",
        "case_artifacts",
        "task_drafts",
        "assignment_decisions",
        "case_participants",
        "subset_decisions",
        "reviewer_assignment_concerns",
        "case_events",
        "task_events",
        "system_events",
    }


def test_export_configured_archives_writes_study_parquet_exports_when_enabled(
    app_client,
) -> None:
    pytest.importorskip("pyarrow")
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 4, 9, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.parquet_export_enabled = True
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.RUNNING,
            payload_json={"source": "parquet-enabled-test"},
            scheduled_at=scheduled_at,
        )
        session.add(job)
        session.flush()

        runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        job_id = job.id
        session.commit()

    run_directory = settings.exports_dir / f"20300504T090000Z-{job_id}"
    assert not [run for run in runs if run.status == ExportRunStatus.FAILED]
    assert (run_directory / "cases.parquet").exists()
    assert (run_directory / "task-final-utility-questionnaire-responses.parquet").exists()
    assert (run_directory / "task-timing-summaries.parquet").exists()
    assert (run_directory / "study-component-4-timing.parquet").exists()
    assert not (run_directory / "review-annotations.parquet").exists()


def test_export_configured_archives_records_mirror_failures_without_rolling_back_primary(
    app_client,
    tmp_path,
) -> None:
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 3, 9, 0, tzinfo=UTC)
    secondary_root = tmp_path / "secondary-exports"
    secondary_root.mkdir()

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.secondary_export_dir = str(secondary_root)
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.RUNNING,
            payload_json={"source": "mirror-failure-test"},
            scheduled_at=scheduled_at,
        )
        session.add(job)
        session.flush()
        blocked_mirror_dir = secondary_root / f"20300503T090000Z-{job.id}"
        blocked_mirror_dir.write_text("not a directory", encoding="utf-8")

        runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        rows = list(session.exec(select(ExportRun).where(ExportRun.background_job_id == job.id)))
        job_id = job.id
        session.commit()

    primary_rows = [
        run for run in rows if run.persistence_target == ExportRunPersistenceTarget.PRIMARY
    ]
    mirror_rows = [
        run for run in rows if run.persistence_target == ExportRunPersistenceTarget.MIRROR
    ]
    assert runs
    assert primary_rows
    assert mirror_rows
    assert all(run.status != ExportRunStatus.FAILED for run in primary_rows)
    assert all(run.status == ExportRunStatus.FAILED for run in mirror_rows)
    assert (settings.exports_dir / f"20300503T090000Z-{job_id}" / "archive.json").exists()


def test_export_configured_archives_use_background_job_scheduled_at_for_run_directory(
    app_client,
) -> None:
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 1, 9, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.RUNNING,
            payload_json={"source": "test"},
            scheduled_at=scheduled_at,
            started_at=scheduled_at + timedelta(minutes=7),
        )
        session.add(job)
        session.flush()
        runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        job_id = job.id
        created_paths = {run.artifact_path for run in runs if run.status == ExportRunStatus.CREATED}
        session.commit()

    assert runs
    run_directory = settings.exports_dir / f"20300501T090000Z-{job_id}"
    assert run_directory.is_dir()
    assert (run_directory / "archive.json").exists()
    assert stat.S_IMODE(run_directory.stat().st_mode) == 0o750
    assert stat.S_IMODE((run_directory / "archive.json").stat().st_mode) == 0o640
    assert str(run_directory / "archive.json") in created_paths


def test_export_configured_archives_are_idempotent_for_background_job_retry(app_client) -> None:
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 2, 9, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.RUNNING,
            payload_json={"source": "retry-test"},
            scheduled_at=scheduled_at,
            started_at=scheduled_at + timedelta(minutes=8),
        )
        session.add(job)
        session.flush()

        first_runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        first_ids_by_type = {run.export_type: run.id for run in first_runs}
        second_runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        second_ids_by_type = {run.export_type: run.id for run in second_runs}
        all_runs = list(
            session.exec(select(ExportRun).where(ExportRun.background_job_id == job.id)).all()
        )
        job_id = job.id
        session.commit()

    assert second_ids_by_type == first_ids_by_type
    assert Counter(run.export_type for run in all_runs) == Counter(first_ids_by_type.keys())
    assert (settings.exports_dir / f"20300502T090000Z-{job_id}" / "archive.json").exists()


def test_export_run_dedupe_is_target_aware(app_client) -> None:
    app, _client, settings = app_client
    artifact = ExportArtifact(
        export_type="target_aware_dedupe_probe",
        filename="dedupe-probe.txt",
        content=b"same content",
    )

    with app.state.session_factory() as session:
        first_job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            payload_json={"source": "dedupe-test"},
            scheduled_at=datetime(2030, 5, 4, 9, 0, tzinfo=UTC),
        )
        second_job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            payload_json={"source": "dedupe-test"},
            scheduled_at=datetime(2030, 5, 4, 10, 0, tzinfo=UTC),
        )
        session.add(first_job)
        session.flush()
        first_primary = _record_export_run(
            session,
            artifact=artifact,
            output_dir=settings.exports_dir / "first-primary",
            background_job_id=first_job.id,
        )
        first_mirror = _record_export_run(
            session,
            artifact=artifact,
            output_dir=settings.exports_dir / "first-mirror",
            background_job_id=first_job.id,
            persistence_target=ExportRunPersistenceTarget.MIRROR,
        )
        session.add(second_job)
        session.flush()
        second_primary = _record_export_run(
            session,
            artifact=artifact,
            output_dir=settings.exports_dir / "second-primary",
            background_job_id=second_job.id,
        )
        second_mirror = _record_export_run(
            session,
            artifact=artifact,
            output_dir=settings.exports_dir / "second-mirror",
            background_job_id=second_job.id,
            persistence_target=ExportRunPersistenceTarget.MIRROR,
        )
        session.commit()

    assert first_primary.persistence_target == ExportRunPersistenceTarget.PRIMARY
    assert first_mirror.persistence_target == ExportRunPersistenceTarget.MIRROR
    assert second_primary.status == ExportRunStatus.SKIPPED
    assert second_primary.previous_export_run_id == first_primary.id
    assert second_primary.artifact_path == first_primary.artifact_path
    assert second_mirror.status == ExportRunStatus.SKIPPED
    assert second_mirror.previous_export_run_id == first_mirror.id
    assert second_mirror.artifact_path == first_mirror.artifact_path
