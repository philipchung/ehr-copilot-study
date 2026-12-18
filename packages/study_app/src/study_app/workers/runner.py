"""Simple Postgres-backed job worker."""

from __future__ import annotations

import logging
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from logging import getLogger
from multiprocessing import get_context
from multiprocessing.context import SpawnProcess
from threading import Event as ThreadEvent
from threading import Lock, Thread
from typing import Any, Protocol, cast
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from study_app.config import Settings, build_settings, get_settings
from study_app.db import (
    create_engine_for_settings,
    create_session_factory,
    ensure_database_ready,
    log_database_startup,
)
from study_app.models import BackgroundJob, ExportRun, ExportRunStatus, NotificationSeverity
from study_app.services.blocks import advance_block_lifecycle
from study_app.services.email import build_email_sender
from study_app.services.exports import export_configured_archives, export_pg_dump_backup
from study_app.services.jobs import (
    BackgroundJobLeaseLostError,
    claim_next_pending_job,
    enqueue_due_jobs,
    heartbeat_job_lease,
    job_lease_heartbeat_interval_seconds,
    mark_job_failed,
    mark_job_succeeded,
    scan_assignment_concerns,
    scan_overdue_tasks,
)
from study_app.services.notifications import create_notification
from study_app.services.rater_status_emails import dispatch_due_rater_status_emails
from study_app.services.runtime_settings import (
    JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
    JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
    JOB_TYPE_MANUAL_EXPORTS,
    JOB_TYPE_MANUAL_PG_DUMP_BACKUP,
    JOB_TYPE_NIGHTLY_EXPORTS,
    JOB_TYPE_OVERDUE_SCAN,
    JOB_TYPE_PG_DUMP_BACKUP,
    JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
    JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
    get_or_create_runtime_settings,
)
from study_app.services.study_goal_emails import dispatch_due_study_goal_emails

logger = getLogger(__name__)


class StopSignal(Protocol):
    def is_set(self) -> bool: ...

    def wait(self, timeout: float | None = None) -> bool: ...


@dataclass(frozen=True, slots=True)
class JobCompletionResult:
    failed: bool = False
    error_text: str | None = None


def _job_succeeded() -> JobCompletionResult:
    return JobCompletionResult()


def _job_failed(error_text: str) -> JobCompletionResult:
    return JobCompletionResult(failed=True, error_text=error_text)


def _export_status_value(status: object) -> str:
    raw_status = getattr(status, "value", status)
    return str(raw_status)


def _job_source(payload: dict[str, object]) -> str:
    raw_source = payload.get("source")
    return str(raw_source) if raw_source else "scheduler"


def _requested_by_user_id(payload: dict[str, object]) -> UUID | None:
    raw_user_id = payload.get("requested_by_user_id")
    if raw_user_id is None:
        return None
    try:
        return UUID(str(raw_user_id))
    except (TypeError, ValueError):
        return None


def _failed_export_runs(runs: list[ExportRun]) -> list[ExportRun]:
    return [run for run in runs if _export_status_value(run.status) == ExportRunStatus.FAILED.value]


def _export_failure_error_text(runs: list[ExportRun], *, fallback: str) -> str:
    failed_runs = _failed_export_runs(runs)
    if not failed_runs:
        return fallback
    details = []
    for run in failed_runs:
        detail = run.export_type
        persistence_target = getattr(run, "persistence_target", None)
        if persistence_target is not None:
            detail = f"{detail} ({getattr(persistence_target, 'value', persistence_target)})"
        if run.error_text:
            detail = f"{detail}: {run.error_text}"
        details.append(detail)
    return f"{len(failed_runs)} export output(s) failed: {'; '.join(details)}"


def _run_pending_jobs_with_session_factory(
    session_factory: Callable[[], Session],
    *,
    settings: Settings,
) -> int:
    processed = 0
    with session_factory() as session:
        enqueue_due_jobs(session, settings=settings)
        session.commit()
    while True:
        with session_factory() as session:
            lease_owner = uuid4().hex
            job = claim_next_pending_job(session, lease_owner=lease_owner)
            if job is None:
                break
            session.commit()
            processed += 1
            heartbeat_stop = ThreadEvent()
            heartbeat_thread = _start_job_heartbeat(
                session_factory,
                job=job,
                lease_owner=lease_owner,
                stop_event=heartbeat_stop,
            )
            try:
                if not heartbeat_job_lease(session, job_id=job.id, lease_owner=lease_owner):
                    raise BackgroundJobLeaseLostError("Background job lease is no longer current.")
                session.commit()
                result = _handle_job(session, settings, job)
                if not heartbeat_job_lease(session, job_id=job.id, lease_owner=lease_owner):
                    raise BackgroundJobLeaseLostError("Background job lease is no longer current.")
                if result.failed:
                    mark_job_failed(
                        session,
                        job,
                        error_text=result.error_text or "Background job failed.",
                        lease_owner=lease_owner,
                    )
                else:
                    mark_job_succeeded(session, job, lease_owner=lease_owner)
                session.commit()
            except BackgroundJobLeaseLostError:
                session.rollback()
                logger.warning("Background job %s lost its lease before completion.", job.id)
            except Exception as exc:  # pragma: no cover - defensive worker path
                session.rollback()
                failed_job = session.get(type(job), job.id)
                if failed_job is not None:
                    try:
                        mark_job_failed(
                            session,
                            failed_job,
                            error_text=str(exc),
                            lease_owner=lease_owner,
                        )
                        session.commit()
                    except BackgroundJobLeaseLostError:
                        session.rollback()
                        logger.warning(
                            "Background job %s failed after its lease was lost.",
                            job.id,
                        )
            finally:
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=2.0)
    return processed


def _start_job_heartbeat(
    session_factory: Callable[[], Session],
    *,
    job: BackgroundJob,
    lease_owner: str,
    stop_event: ThreadEvent,
) -> Thread:
    interval_seconds = job_lease_heartbeat_interval_seconds()

    def beat() -> None:
        while not stop_event.wait(interval_seconds):
            try:
                with session_factory() as heartbeat_session:
                    if not heartbeat_job_lease(
                        heartbeat_session,
                        job_id=job.id,
                        lease_owner=lease_owner,
                    ):
                        return
                    heartbeat_session.commit()
            except Exception:  # pragma: no cover - defensive worker path
                logger.exception("Background job heartbeat failed for %s.", job.id)
                return

    heartbeat_thread = Thread(
        target=beat,
        name=f"study-app-job-heartbeat-{job.id}",
        daemon=True,
    )
    heartbeat_thread.start()
    return heartbeat_thread


def run_pending_jobs(*, settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    engine = create_engine_for_settings(settings)
    try:
        session_factory = create_session_factory(engine, settings=settings)
        return _run_pending_jobs_with_session_factory(session_factory, settings=settings)
    finally:
        engine.dispose()


def dispatch_pending_jobs_in_background(*, settings: Settings) -> None:
    if settings.environment == "test" or not settings.immediate_job_dispatch_enabled:
        return

    def worker() -> None:
        try:
            run_pending_jobs(settings=settings)
        except Exception:  # pragma: no cover - defensive async dispatch path
            logger.exception("Immediate worker dispatch failed.")

    dispatch_thread = Thread(
        target=worker,
        name="study-app-manual-job-dispatch",
        daemon=True,
    )
    dispatch_thread.start()


def _handle_job(
    session: Session,
    settings: Settings,
    job: BackgroundJob,
) -> JobCompletionResult:
    runtime = get_or_create_runtime_settings(session, settings=settings)
    job_source = _job_source(job.payload_json)
    requested_by_user_id = _requested_by_user_id(job.payload_json)
    job_type = job.job_type
    if job_type in {JOB_TYPE_NIGHTLY_EXPORTS, JOB_TYPE_MANUAL_EXPORTS}:
        runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        failed_runs = _failed_export_runs(runs)
        failure_count = len(failed_runs)
        create_notification(
            session,
            severity=NotificationSeverity.CRITICAL if failure_count else NotificationSeverity.INFO,
            category="exports",
            fingerprint="exports:manual" if job_source == "manual" else "exports:nightly",
            title=(
                "Manual exports completed"
                if job_source == "manual"
                else "Nightly exports completed"
            ),
            message=(
                f"{len(runs) - failure_count} export artifact(s) completed and "
                f"{failure_count} failed."
            ),
            action_path="/admin/exports",
            created_by_user_id=requested_by_user_id,
        )
        if failed_runs:
            return _job_failed(
                _export_failure_error_text(
                    runs,
                    fallback="One or more configured export outputs failed.",
                )
            )
        return _job_succeeded()
    if job_type in {JOB_TYPE_PG_DUMP_BACKUP, JOB_TYPE_MANUAL_PG_DUMP_BACKUP}:
        runs = export_pg_dump_backup(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        failed_runs = _failed_export_runs(runs)
        status_value = (
            ExportRunStatus.FAILED.value if failed_runs else ExportRunStatus.CREATED.value
        )
        error_text = (
            _export_failure_error_text(
                runs,
                fallback="pg_dump backup failed.",
            )
            if failed_runs
            else None
        )
        create_notification(
            session,
            severity=(
                NotificationSeverity.CRITICAL
                if status_value == ExportRunStatus.FAILED.value
                else NotificationSeverity.INFO
            ),
            category="exports",
            fingerprint="pg_dump:manual" if job_source == "manual" else "pg_dump:nightly",
            title=(
                "Manual pg_dump backup failed"
                if job_source == "manual" and status_value == ExportRunStatus.FAILED.value
                else "Manual pg_dump backup completed"
                if job_source == "manual"
                else "Nightly pg_dump backup failed"
                if status_value == ExportRunStatus.FAILED.value
                else "Nightly pg_dump backup completed"
            ),
            message=(
                f"pg_dump backup status: {status_value}."
                + (f" Error: {error_text}" if error_text else "")
            ),
            action_path="/admin/exports",
            created_by_user_id=requested_by_user_id,
        )
        if failed_runs:
            return _job_failed(error_text or "pg_dump backup failed.")
        return _job_succeeded()
    if job_type == JOB_TYPE_BLOCK_LIFECYCLE_SCAN:
        result = advance_block_lifecycle(session)
        if result["closed"] or result["created"]:
            create_notification(
                session,
                severity=NotificationSeverity.INFO,
                category="block_lifecycle",
                fingerprint="block_lifecycle:auto",
                title="Automatic block lifecycle updated",
                message=(
                    f"Closed {result['closed']} block(s) and created "
                    f"{result['created']} new block(s)."
                ),
                action_path="/admin/cases",
            )
        return _job_succeeded()
    if job_type == JOB_TYPE_OVERDUE_SCAN:
        scan_overdue_tasks(
            session,
            warning_after_days=settings.overdue_warning_days,
            escalation_after_days=settings.overdue_escalation_days,
        )
        return _job_succeeded()
    if job_type == JOB_TYPE_ASSIGNMENT_CONCERN_SCAN:
        scan_assignment_concerns(session)
        return _job_succeeded()
    if job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH:
        result = dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=build_email_sender(settings, outbox=[]),
        )
        if result.failed_count:
            return _job_failed(
                f"Rater status email dispatch failed for {result.failed_count} delivery attempt(s)."
            )
        return _job_succeeded()
    if job_type == JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH:
        result = dispatch_due_study_goal_emails(
            session,
            settings=settings,
            email_sender=build_email_sender(settings, outbox=[]),
            commit_before_send=True,
        )
        if result.failed_count:
            return _job_failed(
                f"Study goal email dispatch failed for {result.failed_count} delivery attempt(s)."
            )
        return _job_succeeded()
    raise ValueError(f"Unsupported job type: {job_type}")


def run_forever(*, settings: Settings | None = None) -> None:
    run_forever_with_stop(settings=settings)


def run_forever_with_stop(
    *, settings: Settings | None = None, stop_event: StopSignal | None = None
) -> None:
    settings = settings or get_settings()
    startup_logged = False
    retry_delay_seconds = settings.worker_poll_seconds
    engine = create_engine_for_settings(settings)
    try:
        session_factory = create_session_factory(engine, settings=settings)
        while not (stop_event and stop_event.is_set()):  # pragma: no cover - runtime loop
            try:
                ensure_database_ready(engine, settings=settings)
                if not startup_logged:
                    log_database_startup(component="run-worker", settings=settings)
                    startup_logged = True
                _run_pending_jobs_with_session_factory(session_factory, settings=settings)
                retry_delay_seconds = settings.worker_poll_seconds
            except (RuntimeError, SQLAlchemyError) as exc:
                logger.warning(
                    "Background worker is waiting for the database: %s Retrying in %ss.",
                    exc,
                    retry_delay_seconds,
                )
                if stop_event:
                    stop_event.wait(retry_delay_seconds)
                else:
                    time.sleep(retry_delay_seconds)
                retry_delay_seconds = min(retry_delay_seconds * 2, 60)
                continue
            if stop_event:
                stop_event.wait(settings.worker_poll_seconds)
            else:
                time.sleep(settings.worker_poll_seconds)
    finally:
        engine.dispose()
    logger.info("Background worker loop stopped.")


def _configure_worker_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _worker_process_main(settings_payload: dict[str, object], stop_event: StopSignal) -> None:
    _configure_worker_logging()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    settings = build_settings(**cast(dict[str, Any], settings_payload))
    run_forever_with_stop(settings=settings, stop_event=stop_event)


class WorkerProcessSupervisor:
    def __init__(
        self,
        *,
        settings: Settings,
        process_factory: Callable[..., SpawnProcess] | None = None,
        monitor_interval_seconds: float = 1.0,
    ) -> None:
        self._settings = settings
        self._monitor_interval_seconds = monitor_interval_seconds
        self._context = get_context("spawn")
        self._process_factory = process_factory or cast(
            Callable[..., SpawnProcess],
            self._context.Process,
        )
        self._shutdown_event = ThreadEvent()
        self._lock = Lock()
        self._stop_event = self._context.Event()
        self._process: SpawnProcess | None = None
        self._monitor_thread: Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._process is not None and self._process.is_alive():
                return
            self._stop_event = self._context.Event()
            self._process = self._spawn_process(self._stop_event)
            if self._monitor_thread is None or not self._monitor_thread.is_alive():
                self._monitor_thread = Thread(
                    target=self._monitor_loop,
                    name="study-app-worker-monitor",
                    daemon=True,
                )
                self._monitor_thread.start()
        logger.info("Background worker process started.")

    def stop(self) -> None:
        self._shutdown_event.set()
        with self._lock:
            self._stop_child_locked(force_terminate=True)
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=self._monitor_interval_seconds + 1)
        logger.info("Background worker supervisor stopped.")

    def _spawn_process(self, stop_event: StopSignal) -> SpawnProcess:
        payload = cast(dict[str, object], self._settings.model_dump(mode="json"))
        process = self._process_factory(
            target=_worker_process_main,
            args=(payload, stop_event),
            name="study-app-worker-process",
            daemon=True,
        )
        process.start()
        return process

    def _monitor_loop(self) -> None:
        while not self._shutdown_event.wait(self._monitor_interval_seconds):
            with self._lock:
                process = self._process
                if process is None:
                    continue
                if process.is_alive():
                    continue
                if self._shutdown_event.is_set():
                    return
                logger.warning(
                    "Background worker process exited unexpectedly with code %s; restarting.",
                    process.exitcode,
                )
                self._stop_event = self._context.Event()
                self._process = self._spawn_process(self._stop_event)

    def _stop_child_locked(self, *, force_terminate: bool) -> None:
        process = self._process
        if process is None:
            return
        self._stop_event.set()
        process.join(timeout=self._settings.worker_poll_seconds + 1)
        if force_terminate and process.is_alive():
            process.terminate()
            process.join(timeout=5)
        self._process = None


def start_worker_process_supervisor(*, settings: Settings) -> WorkerProcessSupervisor:
    supervisor = WorkerProcessSupervisor(settings=settings)
    supervisor.start()
    return supervisor
