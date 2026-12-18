"""Background job helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.db import advisory_lock
from study_app.models import (
    BackgroundJob,
    JobStatus,
    NotificationSeverity,
    Task,
    TaskStatus,
    utcnow,
)
from study_app.services.assignment_exposure import escalate_stale_assignment_concerns
from study_app.services.notifications import create_notification
from study_app.services.rater_status_emails import (
    reconcile_automatic_rater_status_email_deliveries_for_published_assignments,
)
from study_app.services.runtime_settings import (
    ASSIGNMENT_CONCERN_SCAN_INTERVAL_MINUTES,
    BLOCK_LIFECYCLE_SCAN_INTERVAL_MINUTES,
    JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
    JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
    JOB_TYPE_NIGHTLY_EXPORTS,
    JOB_TYPE_OVERDUE_SCAN,
    JOB_TYPE_PG_DUMP_BACKUP,
    JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
    JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
    due_for_daily,
    due_for_interval,
    due_for_rater_status_email_dispatch,
    due_for_study_goal_email_dispatch,
    get_or_create_runtime_settings,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_goals import reconcile_study_goal_milestones
from study_app.sqltypes import sql_attr

SCHEDULER_ENQUEUE_LOCK_KEY = 17_031_002
ACTIVE_JOB_STATUSES = (JobStatus.PENDING, JobStatus.RUNNING)
ACTIVE_JOB_UNIQUE_CONSTRAINT_NAME = "uq_background_jobs_active_job_type"
BACKGROUND_JOB_LEASE_TTL_SECONDS = 30 * 60


class BackgroundJobLeaseLostError(RuntimeError):
    pass


def _task_status_value(status: TaskStatus | str) -> str:
    return status.value if isinstance(status, TaskStatus) else str(status)


def _format_day_count(days: int) -> str:
    suffix = "" if days == 1 else "s"
    return f"{days} day{suffix}"


def _job_source(payload: dict[str, object]) -> str | None:
    source = payload.get("source")
    return str(source) if isinstance(source, str) and source.strip() else None


def enqueue_job(session: Session, *, job_type: str, payload: dict[str, object]) -> BackgroundJob:
    job = BackgroundJob(job_type=job_type, source=_job_source(payload), payload_json=payload)
    session.add(job)
    return job


def reclaim_expired_running_jobs(
    session: Session,
    *,
    now: datetime | None = None,
) -> int:
    current_time = now or utcnow()
    result = session.exec(
        sql_attr(
            update(BackgroundJob)
            .where(
                sql_attr(BackgroundJob.status) == JobStatus.RUNNING,
                (
                    sql_attr(BackgroundJob.lease_expires_at).is_(None)
                    | (sql_attr(BackgroundJob.lease_expires_at) <= current_time)
                ),
            )
            .values(
                status=JobStatus.PENDING,
                started_at=None,
                lease_owner=None,
                lease_expires_at=None,
                lease_heartbeat_at=None,
                updated_at=current_time,
            )
        )
    )
    return int(result.rowcount or 0)


def find_active_job(session: Session, *, job_type: str) -> BackgroundJob | None:
    reclaim_expired_running_jobs(session)
    return session.exec(
        sql_attr(
            select(BackgroundJob)
            .where(
                BackgroundJob.job_type == job_type,
                sql_attr(BackgroundJob.status).in_(ACTIVE_JOB_STATUSES),
            )
            .order_by(
                case((sql_attr(BackgroundJob.status) == JobStatus.RUNNING, 0), else_=1),
                sql_attr(BackgroundJob.scheduled_at),
                sql_attr(BackgroundJob.created_at),
            )
            .limit(1)
        )
    ).first()


def _is_active_job_unique_integrity_error(session: Session, exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == ACTIVE_JOB_UNIQUE_CONSTRAINT_NAME:
        return True

    message = str(exc.orig)
    if ACTIVE_JOB_UNIQUE_CONSTRAINT_NAME in message:
        return True

    bind = session.get_bind()
    if bind.dialect.name != "sqlite":
        return False
    return "UNIQUE constraint failed" in message and "background_jobs.job_type" in message


def enqueue_active_job_once(
    session: Session,
    *,
    job_type: str,
    payload: dict[str, object],
) -> BackgroundJob:
    existing = find_active_job(session, job_type=job_type)
    if existing is not None:
        return existing

    job = BackgroundJob(job_type=job_type, source=_job_source(payload), payload_json=payload)
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError as exc:
        if not _is_active_job_unique_integrity_error(session, exc):
            raise
        existing = find_active_job(session, job_type=job_type)
        if existing is not None:
            return existing
        raise
    return job


def enqueue_due_jobs(session: Session, *, settings: Settings) -> list[BackgroundJob]:
    with advisory_lock(session, SCHEDULER_ENQUEUE_LOCK_KEY):
        runtime = get_or_create_runtime_settings(session, settings=settings)
        queued: list[BackgroundJob] = []
        if not runtime.scheduler_enabled:
            if runtime.study_goal_email_notifications_enabled and due_for_study_goal_email_dispatch(
                session
            ):
                queued.append(
                    enqueue_active_job_once(
                        session,
                        job_type=JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
                        payload={"source": "scheduler_disabled_retry"},
                    )
                )
            return queued
        if runtime.auto_overdue_scan_enabled and due_for_interval(
            session=session,
            job_type=JOB_TYPE_OVERDUE_SCAN,
            interval_minutes=runtime.overdue_scan_interval_minutes,
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_OVERDUE_SCAN,
                    payload={"source": "scheduler"},
                )
            )
        if runtime.auto_nightly_exports_enabled and due_for_daily(
            session=session,
            settings=settings,
            job_type=JOB_TYPE_NIGHTLY_EXPORTS,
            local_clock=runtime.nightly_exports_time_local,
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_NIGHTLY_EXPORTS,
                    payload={"source": "scheduler"},
                )
            )
        if (
            runtime.pg_dump_enabled
            and runtime.auto_pg_dump_enabled
            and due_for_daily(
                session=session,
                settings=settings,
                job_type=JOB_TYPE_PG_DUMP_BACKUP,
                local_clock=runtime.nightly_pg_dump_time_local,
            )
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_PG_DUMP_BACKUP,
                    payload={"source": "scheduler"},
                )
            )
        if due_for_interval(
            session=session,
            job_type=JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
            interval_minutes=BLOCK_LIFECYCLE_SCAN_INTERVAL_MINUTES,
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_BLOCK_LIFECYCLE_SCAN,
                    payload={"source": "scheduler"},
                )
            )
        if due_for_interval(
            session=session,
            job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
            interval_minutes=ASSIGNMENT_CONCERN_SCAN_INTERVAL_MINUTES,
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
                    payload={"source": "scheduler"},
                )
            )
        if runtime.auto_rater_status_emails_enabled:
            reconcile_automatic_rater_status_email_deliveries_for_published_assignments(
                session,
                settings=settings,
            )
        if due_for_rater_status_email_dispatch(
            session,
            include_automatic=runtime.auto_rater_status_emails_enabled,
        ):
            queued.append(
                enqueue_active_job_once(
                    session,
                    job_type=JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
                    payload={"source": "scheduler"},
                )
            )
        goal_reconciliation = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="scheduler",
        )
        if goal_reconciliation.dispatch_job is not None:
            queued.append(goal_reconciliation.dispatch_job)
        return queued


def claim_next_pending_job(session: Session, *, lease_owner: str) -> BackgroundJob | None:
    reclaim_expired_running_jobs(session)
    statement = (
        select(BackgroundJob)
        .where(BackgroundJob.status == JobStatus.PENDING)
        .order_by(
            sql_attr(BackgroundJob.scheduled_at),
            sql_attr(BackgroundJob.created_at),
        )
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = session.exec(sql_attr(statement)).first()
    if job is None:
        return None
    mark_job_running(session, job, lease_owner=lease_owner)
    return job


def mark_job_running(
    session: Session,
    job: BackgroundJob,
    *,
    lease_owner: str,
    lease_ttl_seconds: int = BACKGROUND_JOB_LEASE_TTL_SECONDS,
) -> None:
    now = utcnow()
    job.status = JobStatus.RUNNING
    job.started_at = now
    job.lease_owner = lease_owner
    job.lease_heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_ttl_seconds)
    session.add(job)


def _current_leased_job(
    session: Session,
    *,
    job: BackgroundJob,
    lease_owner: str,
) -> BackgroundJob:
    current = session.exec(
        sql_attr(select(BackgroundJob).where(BackgroundJob.id == job.id).with_for_update())
    ).one()
    session.refresh(current)
    now = utcnow()
    if (
        current.status != JobStatus.RUNNING
        or current.lease_owner != lease_owner
        or current.lease_expires_at is None
        or current.lease_expires_at <= now
    ):
        raise BackgroundJobLeaseLostError("Background job lease is no longer current.")
    return current


def heartbeat_job_lease(
    session: Session,
    *,
    job_id: UUID,
    lease_owner: str,
    lease_ttl_seconds: int = BACKGROUND_JOB_LEASE_TTL_SECONDS,
) -> bool:
    now = utcnow()
    result = session.exec(
        sql_attr(
            update(BackgroundJob)
            .where(
                sql_attr(BackgroundJob.id) == job_id,
                sql_attr(BackgroundJob.status) == JobStatus.RUNNING,
                sql_attr(BackgroundJob.lease_owner) == lease_owner,
                sql_attr(BackgroundJob.lease_expires_at).is_not(None),
                sql_attr(BackgroundJob.lease_expires_at) > now,
            )
            .values(
                lease_heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=lease_ttl_seconds),
                updated_at=now,
            )
        )
    )
    return int(result.rowcount or 0) == 1


def mark_job_succeeded(
    session: Session,
    job: BackgroundJob,
    *,
    lease_owner: str,
) -> None:
    current = _current_leased_job(session, job=job, lease_owner=lease_owner)
    now = utcnow()
    current.status = JobStatus.SUCCEEDED
    current.finished_at = now
    current.lease_owner = None
    current.lease_expires_at = None
    current.lease_heartbeat_at = None
    current.updated_at = now
    session.add(current)


def mark_job_failed(
    session: Session,
    job: BackgroundJob,
    *,
    error_text: str,
    lease_owner: str,
) -> None:
    current = _current_leased_job(session, job=job, lease_owner=lease_owner)
    now = utcnow()
    current.status = JobStatus.FAILED
    current.finished_at = now
    current.error_text = error_text
    current.lease_owner = None
    current.lease_expires_at = None
    current.lease_heartbeat_at = None
    current.updated_at = now
    session.add(current)


def job_lease_heartbeat_interval_seconds(
    *,
    lease_ttl_seconds: int = BACKGROUND_JOB_LEASE_TTL_SECONDS,
) -> float:
    return max(min(lease_ttl_seconds / 3, 60), 1)


def scan_overdue_tasks(
    session: Session,
    *,
    warning_after_days: int,
    escalation_after_days: int,
    settings: Settings | None = None,
) -> dict[str, int]:
    now = study_now(session, settings=settings)
    warned = 0
    escalated = 0
    open_statuses = {
        TaskStatus.TASK_ASSIGNED.value,
        TaskStatus.TASK_IN_PROGRESS.value,
        TaskStatus.TASK_OVERDUE_WARNING.value,
    }
    tasks = list(session.exec(select(Task).where(sql_attr(Task.due_at).is_not(None))).all())
    for task in tasks:
        if task.due_at is None or _task_status_value(task.status) not in open_statuses:
            continue
        due_at = task.due_at if task.due_at.tzinfo is not None else task.due_at.replace(tzinfo=UTC)
        overdue_for = now - due_at
        if (
            overdue_for >= timedelta(days=escalation_after_days)
            and _task_status_value(task.status) != TaskStatus.TASK_OVERDUE_ESCALATED.value
        ):
            task.status = TaskStatus.TASK_OVERDUE_ESCALATED
            task.updated_at = now
            session.add(task)
            escalated += 1
        elif (
            overdue_for >= timedelta(days=warning_after_days)
            and _task_status_value(task.status) != TaskStatus.TASK_OVERDUE_WARNING.value
        ):
            task.status = TaskStatus.TASK_OVERDUE_WARNING
            task.updated_at = now
            session.add(task)
            warned += 1
    if warned:
        create_notification(
            session,
            severity=NotificationSeverity.WARNING,
            category="overdue_scan",
            fingerprint="overdue_scan:warning",
            title="Tasks reached the overdue warning threshold",
            message=(
                f"{warned} task(s) crossed the overdue-warning threshold "
                f"({_format_day_count(warning_after_days)})."
            ),
            action_path="/admin",
        )
    if escalated:
        create_notification(
            session,
            severity=NotificationSeverity.CRITICAL,
            category="overdue_scan",
            fingerprint="overdue_scan:critical",
            title="Tasks reached the overdue escalation threshold",
            message=(
                f"{escalated} task(s) crossed the overdue-escalation threshold "
                f"({_format_day_count(escalation_after_days)})."
            ),
            action_path="/admin",
        )
    return {"warned": warned, "escalated": escalated}


def scan_assignment_concerns(
    session: Session,
    *,
    settings: Settings | None = None,
) -> dict[str, int]:
    return escalate_stale_assignment_concerns(session, settings=settings)
