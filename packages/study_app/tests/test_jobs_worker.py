from __future__ import annotations

import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.db import advisory_lock, stable_advisory_lock_key
from study_app.models import (
    BackgroundJob,
    ExportRun,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    JobStatus,
)
from study_app.services import jobs as jobs_service
from study_app.services.assignments import ASSIGNMENT_ROLE_LOCK_NAMESPACE
from study_app.services.jobs import (
    JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
    JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
    JOB_TYPE_OVERDUE_SCAN,
    SCHEDULER_ENQUEUE_LOCK_KEY,
    BackgroundJobLeaseLostError,
    claim_next_pending_job,
    enqueue_active_job_once,
    enqueue_due_jobs,
    heartbeat_job_lease,
    mark_job_failed,
    mark_job_succeeded,
)
from study_app.services.runtime_settings import (
    JOB_TYPE_MANUAL_EXPORTS,
    JOB_TYPE_MANUAL_PG_DUMP_BACKUP,
    JOB_TYPE_PG_DUMP_BACKUP,
    get_or_create_runtime_settings,
)
from study_app.sqltypes import sql_attr
from study_app.workers import runner
from study_app.workers.runner import run_pending_jobs


def _jobs(session: Session) -> list[BackgroundJob]:
    return list(
        session.exec(
            select(BackgroundJob).order_by(
                sql_attr(BackgroundJob.scheduled_at),
                sql_attr(BackgroundJob.created_at),
            )
        ).all()
    )


def test_stable_advisory_lock_key_is_deterministic_across_python_processes() -> None:
    script = (
        "from study_app.db import stable_advisory_lock_key;"
        " from study_app.services.assignments import ASSIGNMENT_ROLE_LOCK_NAMESPACE;"
        " print(stable_advisory_lock_key("
        "ASSIGNMENT_ROLE_LOCK_NAMESPACE, '00000000-0000-0000-0000-000000000000', 'B'))"
    )
    outputs = []
    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.strip())

    assert outputs[0] == outputs[1]
    assert int(outputs[0]) == stable_advisory_lock_key(
        ASSIGNMENT_ROLE_LOCK_NAMESPACE,
        "00000000-0000-0000-0000-000000000000",
        "B",
    )


def test_claim_next_pending_job_marks_oldest_job_running(app_client) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        first_job = BackgroundJob(job_type=JOB_TYPE_OVERDUE_SCAN, payload_json={"job": 1})
        second_job = BackgroundJob(
            job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
            payload_json={"job": 2},
        )
        session.add(first_job)
        session.add(second_job)
        session.commit()

    with app.state.session_factory() as session:
        claimed = claim_next_pending_job(session, lease_owner="worker-1")
        session.commit()

    assert claimed is not None
    assert claimed.id == first_job.id
    assert claimed.status == JobStatus.RUNNING

    with app.state.session_factory() as session:
        refreshed_first = session.get(BackgroundJob, first_job.id)
        refreshed_second = session.get(BackgroundJob, second_job.id)

    assert refreshed_first is not None and refreshed_first.status == JobStatus.RUNNING
    assert refreshed_first.lease_owner is not None
    assert refreshed_first.lease_expires_at is not None
    assert refreshed_first.lease_heartbeat_at is not None
    assert refreshed_second is not None and refreshed_second.status == JobStatus.PENDING


def test_claim_next_pending_job_reclaims_expired_running_job(app_client) -> None:
    app, _client, _settings = app_client
    expired_at = datetime(2020, 3, 20, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        expired = BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            status=JobStatus.RUNNING,
            payload_json={"job": "expired"},
            scheduled_at=expired_at,
            started_at=expired_at - timedelta(hours=1),
            lease_owner="stale-worker",
            lease_expires_at=expired_at - timedelta(minutes=1),
            lease_heartbeat_at=expired_at - timedelta(minutes=31),
        )
        later = BackgroundJob(
            job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
            payload_json={"job": "later"},
            scheduled_at=expired_at + timedelta(minutes=1),
        )
        session.add(expired)
        session.add(later)
        session.commit()
        expired_id = expired.id

    with app.state.session_factory() as session:
        claimed = claim_next_pending_job(session, lease_owner="worker-2")
        session.commit()

    assert claimed is not None
    assert claimed.id == expired_id
    assert claimed.status == JobStatus.RUNNING
    assert claimed.lease_owner is not None and claimed.lease_owner != "stale-worker"


def test_only_current_job_lease_owner_can_finish_job(app_client) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        job = BackgroundJob(job_type=JOB_TYPE_OVERDUE_SCAN, payload_json={"job": 1})
        session.add(job)
        session.commit()

    with app.state.session_factory() as session:
        claimed = claim_next_pending_job(session, lease_owner="worker-3")
        session.commit()
        assert claimed is not None
        lease_owner = claimed.lease_owner
        assert lease_owner is not None
        with pytest.raises(BackgroundJobLeaseLostError):
            mark_job_succeeded(session, claimed, lease_owner="other-worker")
        session.rollback()
        mark_job_failed(session, claimed, error_text="boom", lease_owner=lease_owner)
        session.commit()
        job_id = claimed.id

    with app.state.session_factory() as session:
        refreshed = session.get(BackgroundJob, job_id)

    assert refreshed is not None
    assert refreshed.status == JobStatus.FAILED
    assert refreshed.lease_owner is None
    assert refreshed.lease_expires_at is None
    assert refreshed.lease_heartbeat_at is None


def test_claim_next_pending_job_skips_locked_pending_rows(app_client) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        first_job = BackgroundJob(job_type=JOB_TYPE_OVERDUE_SCAN, payload_json={"job": 1})
        second_job = BackgroundJob(
            job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
            payload_json={"job": 2},
        )
        session.add(first_job)
        session.add(second_job)
        session.commit()

    with app.state.session_factory() as locker:
        locked_job = locker.exec(
            sql_attr(
                select(BackgroundJob).where(BackgroundJob.id == first_job.id).with_for_update()
            )
        ).one()
        assert locked_job.id == first_job.id

        with app.state.session_factory() as claimer:
            claimed = claim_next_pending_job(claimer, lease_owner="worker-4")
            claimer.commit()

        assert claimed is not None
        assert claimed.id == second_job.id
        locker.rollback()


def test_heartbeat_does_not_revive_expired_job_lease(app_client) -> None:
    app, _client, _settings = app_client
    expired_at = datetime(2020, 3, 20, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        job = BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            status=JobStatus.RUNNING,
            payload_json={"job": "expired"},
            started_at=expired_at - timedelta(hours=1),
            lease_owner="worker-expired",
            lease_expires_at=expired_at,
            lease_heartbeat_at=expired_at - timedelta(minutes=30),
        )
        session.add(job)
        session.commit()
        job_id = job.id

    with app.state.session_factory() as session:
        assert (
            heartbeat_job_lease(
                session,
                job_id=job_id,
                lease_owner="worker-expired",
            )
            is False
        )
        session.commit()

    with app.state.session_factory() as session:
        refreshed = session.get(BackgroundJob, job_id)

    assert refreshed is not None
    assert refreshed.status == JobStatus.RUNNING
    assert refreshed.lease_owner == "worker-expired"
    assert refreshed.lease_expires_at == expired_at


def test_finishing_expired_job_lease_is_rejected(app_client) -> None:
    app, _client, _settings = app_client
    expired_at = datetime(2020, 3, 20, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        job = BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            status=JobStatus.RUNNING,
            payload_json={"job": "expired"},
            started_at=expired_at - timedelta(hours=1),
            lease_owner="worker-expired",
            lease_expires_at=expired_at,
            lease_heartbeat_at=expired_at - timedelta(minutes=30),
        )
        session.add(job)
        session.commit()
        job_id = job.id

    with app.state.session_factory() as session:
        job = session.get(BackgroundJob, job_id)
        assert job is not None
        with pytest.raises(BackgroundJobLeaseLostError):
            mark_job_succeeded(session, job, lease_owner="worker-expired")


def test_enqueue_active_job_once_returns_existing_active_job(app_client) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        existing = BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            payload_json={"source": "first"},
        )
        session.add(existing)
        session.commit()
        existing_id = existing.id

    with app.state.session_factory() as session:
        returned = enqueue_active_job_once(
            session,
            job_type=JOB_TYPE_OVERDUE_SCAN,
            payload={"source": "second"},
        )
        session.commit()

    assert returned.id == existing_id

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].id == existing_id
    assert jobs[0].payload_json == {"source": "first"}


def test_enqueue_active_job_once_returns_existing_job_after_unique_race(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        existing = BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            payload_json={"source": "winner"},
        )
        session.add(existing)
        session.commit()
        existing_id = existing.id

    real_find_active_job = jobs_service.find_active_job
    find_calls = 0

    def stale_then_current(session: Session, *, job_type: str) -> BackgroundJob | None:
        nonlocal find_calls
        find_calls += 1
        if find_calls == 1:
            return None
        return real_find_active_job(session, job_type=job_type)

    monkeypatch.setattr(jobs_service, "find_active_job", stale_then_current)

    with app.state.session_factory() as session:
        returned = jobs_service.enqueue_active_job_once(
            session,
            job_type=JOB_TYPE_OVERDUE_SCAN,
            payload={"source": "loser"},
        )
        session.commit()

    assert returned.id == existing_id
    assert find_calls == 2

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].id == existing_id


def test_enqueue_active_job_once_reraises_unrelated_integrity_error(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client

    with app.state.session_factory() as session:
        monkeypatch.setattr(
            session,
            "flush",
            lambda: (_ for _ in ()).throw(
                IntegrityError(
                    "INSERT INTO background_jobs",
                    {},
                    Exception("UNIQUE constraint failed: unrelated_table.name"),
                )
            ),
        )

        with pytest.raises(IntegrityError):
            enqueue_active_job_once(
                session,
                job_type=JOB_TYPE_OVERDUE_SCAN,
                payload={"source": "test"},
            )


def test_enqueue_due_jobs_does_not_duplicate_when_scheduler_lock_serializes(app_client) -> None:
    app, _client, settings = app_client
    session_factory = app.state.session_factory

    with session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = True
        runtime.auto_overdue_scan_enabled = True
        runtime.auto_nightly_exports_enabled = False
        runtime.auto_pg_dump_enabled = False
        session.add(runtime)
        session.commit()

    thread_started = Event()
    thread_finished = Event()
    thread_errors: list[Exception] = []

    def enqueue_in_thread() -> None:
        try:
            with session_factory() as session:
                thread_started.set()
                enqueue_due_jobs(session, settings=settings)
                session.commit()
        except Exception as exc:  # pragma: no cover
            thread_errors.append(exc)
        finally:
            thread_finished.set()

    with session_factory() as session:
        with advisory_lock(session, SCHEDULER_ENQUEUE_LOCK_KEY):
            worker = Thread(target=enqueue_in_thread, name=f"enqueue-{uuid4().hex[:8]}")
            worker.start()
            assert thread_started.wait(timeout=1.0)
            time.sleep(0.2)

            with session_factory() as inspect_session:
                assert _jobs(inspect_session) == []

            enqueue_due_jobs(session, settings=settings)
            session.commit()

        worker.join(timeout=2.0)

    assert thread_finished.is_set()
    assert thread_errors == []

    with session_factory() as session:
        jobs = _jobs(session)

    assert [job.job_type for job in jobs] == [
        JOB_TYPE_OVERDUE_SCAN,
        JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
        JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
    ]


def test_enqueue_due_jobs_respects_pg_dump_master_switch(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = True
        runtime.auto_overdue_scan_enabled = False
        runtime.auto_nightly_exports_enabled = False
        runtime.auto_pg_dump_enabled = True
        runtime.pg_dump_enabled = False
        session.add(runtime)
        session.commit()

    with app.state.session_factory() as session:
        enqueue_due_jobs(session, settings=settings)
        session.commit()
        jobs = _jobs(session)

    assert JOB_TYPE_PG_DUMP_BACKUP not in {job.job_type for job in jobs}


def test_run_pending_jobs_processes_manual_pending_job_without_scheduler(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
                payload_json={"source": "pytest"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.SUCCEEDED


def test_run_pending_jobs_rolls_back_job_work_when_final_lease_check_fails(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client
    heartbeat_calls = 0

    def fake_heartbeat_job_lease(*args, **kwargs) -> bool:
        nonlocal heartbeat_calls
        heartbeat_calls += 1
        return heartbeat_calls == 1

    def create_side_effect(session: Session, *, settings=None) -> dict[str, int]:
        session.add(
            BackgroundJob(
                job_type="lease-lost-side-effect",
                payload_json={"source": "lease-lost-test"},
            )
        )
        return {"escalated": 0}

    monkeypatch.setattr(runner, "heartbeat_job_lease", fake_heartbeat_job_lease)
    monkeypatch.setattr(runner, "scan_assignment_concerns", create_side_effect)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
                payload_json={"source": "pytest"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1
    assert heartbeat_calls == 2

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].job_type == JOB_TYPE_ASSIGNMENT_CONCERN_SCAN
    assert jobs[0].status == JobStatus.RUNNING


def test_run_pending_jobs_processes_manual_export_job_without_scheduler(
    app_client, monkeypatch
) -> None:
    app, _client, settings = app_client
    monkeypatch.setattr(
        runner,
        "export_configured_archives",
        lambda session, *, settings, runtime, background_job_id: [
            SimpleNamespace(status="created")
        ],
    )

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_MANUAL_EXPORTS,
                payload_json={"source": "manual"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.SUCCEEDED


def test_run_pending_jobs_marks_manual_export_job_failed_when_output_failed(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client

    def failed_export_run(session, *, settings, runtime, background_job_id):
        run = ExportRun(
            export_type="cases_parquet",
            status=ExportRunStatus.FAILED,
            artifact_path=None,
            content_hash="",
            size_bytes=0,
            background_job_id=background_job_id,
            error_text="pyarrow is required",
        )
        session.add(run)
        session.flush()
        return [run]

    monkeypatch.setattr(runner, "export_configured_archives", failed_export_run)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_MANUAL_EXPORTS,
                payload_json={"source": "manual"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)
        runs = list(session.exec(select(ExportRun)).all())

    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.FAILED
    assert jobs[0].error_text is not None
    assert "cases_parquet" in jobs[0].error_text
    assert "pyarrow is required" in jobs[0].error_text
    assert len(runs) == 1
    assert runs[0].background_job_id == jobs[0].id
    assert runs[0].status == ExportRunStatus.FAILED
    assert runs[0].error_text == "pyarrow is required"


def test_run_pending_jobs_fails_manual_export_job_when_mirror_output_failed(
    app_client,
    tmp_path,
) -> None:
    app, _client, settings = app_client
    scheduled_at = datetime(2030, 5, 5, 9, 0, tzinfo=UTC)
    job_id = uuid4()
    secondary_root = tmp_path / "secondary-exports"
    secondary_root.mkdir()
    (secondary_root / f"20300505T090000Z-{job_id}").write_text(
        "not a directory",
        encoding="utf-8",
    )

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        runtime.secondary_export_dir = str(secondary_root)
        session.add(runtime)
        session.add(
            BackgroundJob(
                id=job_id,
                job_type=JOB_TYPE_MANUAL_EXPORTS,
                payload_json={"source": "manual"},
                scheduled_at=scheduled_at,
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)
        runs = list(session.exec(select(ExportRun)).all())

    primary_runs = [
        run for run in runs if run.persistence_target == ExportRunPersistenceTarget.PRIMARY
    ]
    mirror_runs = [
        run for run in runs if run.persistence_target == ExportRunPersistenceTarget.MIRROR
    ]
    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.FAILED
    assert jobs[0].error_text is not None
    assert "export output(s) failed" in jobs[0].error_text
    assert primary_runs
    assert mirror_runs
    assert all(run.status != ExportRunStatus.FAILED for run in primary_runs)
    assert all(run.status == ExportRunStatus.FAILED for run in mirror_runs)
    assert (settings.exports_dir / f"20300505T090000Z-{job_id}" / "archive.json").exists()


def test_run_pending_jobs_processes_manual_pg_dump_job_without_scheduler(
    app_client, monkeypatch
) -> None:
    app, _client, settings = app_client
    monkeypatch.setattr(
        runner,
        "export_pg_dump_backup",
        lambda session, *, settings, runtime, background_job_id: [
            SimpleNamespace(status="created", error_text=None)
        ],
    )

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_MANUAL_PG_DUMP_BACKUP,
                payload_json={"source": "manual"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)

    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.SUCCEEDED


def test_run_pending_jobs_marks_manual_pg_dump_job_failed_when_output_failed(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client

    def failed_pg_dump_run(session, *, settings, runtime, background_job_id):
        run = ExportRun(
            export_type="pg_dump_backup",
            status=ExportRunStatus.FAILED,
            artifact_path=None,
            content_hash="",
            size_bytes=0,
            background_job_id=background_job_id,
            error_text="pg_dump is not installed",
        )
        session.add(run)
        session.flush()
        return [run]

    monkeypatch.setattr(runner, "export_pg_dump_backup", failed_pg_dump_run)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.scheduler_enabled = False
        session.add(runtime)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_MANUAL_PG_DUMP_BACKUP,
                payload_json={"source": "manual"},
            )
        )
        session.commit()

    processed = run_pending_jobs(settings=settings)

    assert processed == 1

    with app.state.session_factory() as session:
        jobs = _jobs(session)
        runs = list(session.exec(select(ExportRun)).all())

    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.FAILED
    assert jobs[0].error_text is not None
    assert "pg_dump_backup" in jobs[0].error_text
    assert "pg_dump is not installed" in jobs[0].error_text
    assert len(runs) == 1
    assert runs[0].background_job_id == jobs[0].id
    assert runs[0].status == ExportRunStatus.FAILED
    assert runs[0].error_text == "pg_dump is not installed"


def test_run_forever_with_stop_reuses_single_engine_and_disposes_on_exit(
    app_client, monkeypatch
) -> None:
    _app, _client, settings = app_client
    stop_event = Event()
    create_engine_calls: list[object] = []
    session_factory_calls: list[object] = []
    ready_checks: list[object] = []
    run_calls: list[object] = []

    class FakeEngine:
        def __init__(self) -> None:
            self.dispose_calls = 0

        def dispose(self) -> None:
            self.dispose_calls += 1

    fake_engine = FakeEngine()
    session_factory = object()

    def fake_create_engine_for_settings(_settings):
        create_engine_calls.append(_settings)
        return fake_engine

    def fake_create_session_factory(engine, *, settings=None):
        session_factory_calls.append((engine, settings))
        return session_factory

    def fake_ensure_database_ready(engine, *, settings):
        ready_checks.append((engine, settings))

    def fake_run_pending_jobs_with_session_factory(factory, *, settings):
        run_calls.append((factory, settings))
        stop_event.set()
        return 0

    monkeypatch.setattr(runner, "create_engine_for_settings", fake_create_engine_for_settings)
    monkeypatch.setattr(runner, "create_session_factory", fake_create_session_factory)
    monkeypatch.setattr(runner, "ensure_database_ready", fake_ensure_database_ready)
    monkeypatch.setattr(
        runner,
        "_run_pending_jobs_with_session_factory",
        fake_run_pending_jobs_with_session_factory,
    )

    runner.run_forever_with_stop(settings=settings, stop_event=stop_event)

    assert create_engine_calls == [settings]
    assert session_factory_calls == [(fake_engine, settings)]
    assert ready_checks == [(fake_engine, settings)]
    assert run_calls == [(session_factory, settings)]
    assert fake_engine.dispose_calls == 1
