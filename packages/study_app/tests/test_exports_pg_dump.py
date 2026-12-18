from __future__ import annotations

import gzip
import io
import shutil
import stat
import subprocess
from datetime import UTC, datetime, timedelta

from sqlalchemy.engine.url import make_url
from sqlmodel import select
from study_app.models import (
    BackgroundJob,
    ExportRun,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    JobStatus,
)
from study_app.services.exports import (
    _pg_dump_command_and_env,
    export_pg_dump_backup,
)
from study_app.services.runtime_settings import get_or_create_runtime_settings


def test_pg_dump_command_passes_password_via_env_not_argv(app_client, monkeypatch) -> None:
    _app, _client, settings = app_client
    expected_password = make_url(settings.database_url).password

    monkeypatch.setattr("study_app.services.exports.shutil.which", lambda _name: "/usr/bin/pg_dump")

    command, env = _pg_dump_command_and_env(settings)

    assert all(expected_password not in str(argument) for argument in command)
    assert settings.database_url not in command
    assert env["PGPASSWORD"] == expected_password
    assert command[:2] == ["/usr/bin/pg_dump", "--dbname"]
    assert "--host" in command
    assert "--port" in command
    assert "--username" in command


def test_export_pg_dump_backup_uses_settings_secondary_backup_dir_fallback(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client
    secondary_root = settings.data_dir.parent / "study_app2"
    settings.secondary_backup_dir = secondary_root / "backups"

    try:

        def fake_write_pg_dump_backup_file(*, settings, output_dir, filename):
            path = output_dir / filename
            path.write_bytes(b"dump")
            return path

        def fake_write_pg_dump_custom_backup_file(*, settings, output_dir, filename):
            path = output_dir / filename
            path.write_bytes(b"custom dump")
            return path

        monkeypatch.setattr(
            "study_app.services.exports._write_pg_dump_backup_file",
            fake_write_pg_dump_backup_file,
        )
        monkeypatch.setattr(
            "study_app.services.exports._write_pg_dump_custom_backup_file",
            fake_write_pg_dump_custom_backup_file,
        )

        with app.state.session_factory() as session:
            runtime = get_or_create_runtime_settings(session, settings=settings)
            job = BackgroundJob(
                job_type="manual_pg_dump",
                status=JobStatus.SUCCEEDED,
                payload_json={"source": "test"},
                scheduled_at=datetime(2030, 5, 1, 9, 0, tzinfo=UTC),
                started_at=datetime(2030, 5, 1, 9, 5, tzinfo=UTC),
            )
            session.add(job)
            session.flush()
            runs = export_pg_dump_backup(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=job.id,
            )
            run_statuses = {run.export_type: run.status for run in runs}
            targets = {export_run.persistence_target for export_run in runs}
            job_id = job.id
            session.commit()

        assert all(status == ExportRunStatus.CREATED for status in run_statuses.values())
        assert targets == {ExportRunPersistenceTarget.PRIMARY, ExportRunPersistenceTarget.MIRROR}
        secondary_dir = settings.secondary_backup_dir
        assert secondary_dir is not None
        assert secondary_dir != settings.data_dir / "secondary-backups"
        assert secondary_dir.exists()
        sql_mirror_path = secondary_dir / f"pgdump-20300501T090000Z-{job_id}.sql.gz"
        custom_mirror_path = secondary_dir / f"pgdump-20300501T090000Z-{job_id}.pgdump"
        assert sql_mirror_path.exists()
        assert custom_mirror_path.exists()
        assert stat.S_IMODE(secondary_dir.stat().st_mode) == 0o750
        assert stat.S_IMODE(sql_mirror_path.stat().st_mode) == 0o640
        assert stat.S_IMODE(custom_mirror_path.stat().st_mode) == 0o640
    finally:
        shutil.rmtree(secondary_root, ignore_errors=True)


def test_export_pg_dump_failure_is_idempotent_for_background_job_retry(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client

    calls = 0

    def fail_pg_dump(*, settings, output_dir, filename):
        nonlocal calls
        calls += 1
        raise RuntimeError("pg_dump unavailable")

    monkeypatch.setattr("study_app.services.exports._write_pg_dump_backup_file", fail_pg_dump)
    monkeypatch.setattr(
        "study_app.services.exports._write_pg_dump_custom_backup_file", fail_pg_dump
    )

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        job = BackgroundJob(
            job_type="manual_pg_dump",
            status=JobStatus.RUNNING,
            payload_json={"source": "retry-test"},
        )
        session.add(job)
        session.flush()
        first_runs = export_pg_dump_backup(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        second_runs = export_pg_dump_backup(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        first_run_by_type = {run.export_type: run for run in first_runs}
        second_run_by_type = {run.export_type: run for run in second_runs}
        all_runs = list(
            session.exec(select(ExportRun).where(ExportRun.background_job_id == job.id)).all()
        )
        first_run_ids = {export_type: run.id for export_type, run in first_run_by_type.items()}
        second_run_ids = {export_type: run.id for export_type, run in second_run_by_type.items()}
        first_run_statuses = {run.status for run in first_runs}
        session.commit()

    assert first_run_ids == second_run_ids
    assert first_run_statuses == {ExportRunStatus.FAILED}
    assert calls == 2
    assert len(all_runs) == 2


def test_export_pg_dump_backup_streams_to_gzip_with_background_job_scheduled_at_filename(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 1, 9, 0, tzinfo=UTC)

    monkeypatch.setattr("study_app.services.exports.shutil.which", lambda _name: "/usr/bin/pg_dump")

    class FakePopen:
        def __init__(self, command, *, stdout, stderr, env):
            self.command = command
            self.stdout = io.BytesIO(b"dump")
            self.returncode = 0
            assert stdout is subprocess.PIPE
            assert stderr is not subprocess.PIPE
            assert env["PGPASSWORD"] == make_url(settings.database_url).password

        def wait(self):
            return self.returncode

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr("study_app.services.exports.subprocess.Popen", FakePopen)

    def fake_write_pg_dump_custom_backup_file(*, settings, output_dir, filename):
        path = output_dir / filename
        path.write_bytes(b"custom dump")
        return path

    monkeypatch.setattr(
        "study_app.services.exports._write_pg_dump_custom_backup_file",
        fake_write_pg_dump_custom_backup_file,
    )

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        job = BackgroundJob(
            job_type="manual_pg_dump",
            status=JobStatus.RUNNING,
            payload_json={"source": "test"},
            scheduled_at=scheduled_at,
            started_at=scheduled_at + timedelta(minutes=6),
        )
        session.add(job)
        session.flush()
        runs = export_pg_dump_backup(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        run = next(export_run for export_run in runs if export_run.export_type == "pg_dump_backup")
        custom_run = next(
            export_run for export_run in runs if export_run.export_type == "pg_dump_custom_backup"
        )
        job_id = job.id
        run_status = run.status
        artifact_path = run.artifact_path
        custom_artifact_path = custom_run.artifact_path
        session.commit()

    assert run_status == ExportRunStatus.CREATED
    expected_filename = f"pgdump-20300501T090000Z-{job_id}.sql.gz"
    assert artifact_path == str(settings.backup_dir / expected_filename)
    assert custom_artifact_path == str(
        settings.backup_dir / f"pgdump-20300501T090000Z-{job_id}.pgdump"
    )
    assert stat.S_IMODE((settings.backup_dir / expected_filename).stat().st_mode) == 0o640
    assert (
        stat.S_IMODE(
            (settings.backup_dir / f"pgdump-20300501T090000Z-{job_id}.pgdump").stat().st_mode
        )
        == 0o640
    )
    with gzip.open(settings.backup_dir / expected_filename, "rb") as handle:
        assert handle.read() == b"dump"
