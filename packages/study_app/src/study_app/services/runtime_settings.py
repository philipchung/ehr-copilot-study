"""Runtime settings helpers for scheduled operations and export configuration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import DomainBadRequestError, DomainConflictError
from study_app.models import (
    BackgroundJob,
    JobStatus,
    RaterStatusEmailDelivery,
    RaterStatusEmailDeliveryStatus,
    RuntimeSettings,
    StudyGoalEmailDelivery,
    StudyGoalEmailDeliveryStatus,
    utcnow,
)
from study_app.sqltypes import sql_attr

if TYPE_CHECKING:
    from study_app.schemas_operations import RuntimeSettingsUpdateRequest

RUNTIME_SETTINGS_KEY = "default"
DEFAULT_RUNTIME_SETTINGS_ID = uuid5(NAMESPACE_URL, "study_app/runtime_settings/default")
DEFAULT_RUNTIME_SETTINGS_UPDATED_AT = datetime(1970, 1, 1, tzinfo=UTC)
JOB_TYPE_OVERDUE_SCAN = "overdue_scan"
JOB_TYPE_NIGHTLY_EXPORTS = "nightly_exports"
JOB_TYPE_PG_DUMP_BACKUP = "pg_dump_backup"
JOB_TYPE_MANUAL_EXPORTS = "manual_exports"
JOB_TYPE_MANUAL_PG_DUMP_BACKUP = "manual_pg_dump_backup"
JOB_TYPE_BLOCK_LIFECYCLE_SCAN = "block_lifecycle_scan"
JOB_TYPE_ASSIGNMENT_CONCERN_SCAN = "assignment_concern_scan"
JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH = "rater_status_email_dispatch"
JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH = "study_goal_email_dispatch"
BLOCK_LIFECYCLE_SCAN_INTERVAL_MINUTES = 15
ASSIGNMENT_CONCERN_SCAN_INTERVAL_MINUTES = 60


class RuntimeSettingsStaleWriteError(DomainConflictError):
    def __init__(self, *, current_updated_at: datetime) -> None:
        super().__init__("Runtime settings were updated by another request. Refresh and retry.")
        self.current_updated_at = current_updated_at


def _job_status_value(status: JobStatus | str) -> str:
    return status.value if isinstance(status, JobStatus) else str(status)


def _aware_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


@dataclass(slots=True)
class OperationScheduleStatus:
    job_type: str
    label: str
    enabled: bool
    last_status: str | None
    last_run_at: datetime | None
    last_error: str | None
    next_run_at: datetime | None


def get_or_create_runtime_settings(
    session: Session,
    *,
    settings: Settings,
) -> RuntimeSettings:
    return _get_or_create_runtime_settings(session, for_update=False)


def get_or_create_runtime_settings_for_update(session: Session) -> RuntimeSettings:
    return _get_or_create_runtime_settings(session, for_update=True)


def _runtime_settings_statement(*, for_update: bool = False):
    statement = select(RuntimeSettings).where(RuntimeSettings.settings_key == RUNTIME_SETTINGS_KEY)
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return statement


def _new_default_runtime_settings() -> RuntimeSettings:
    return RuntimeSettings(
        id=DEFAULT_RUNTIME_SETTINGS_ID,
        settings_key=RUNTIME_SETTINGS_KEY,
        created_at=DEFAULT_RUNTIME_SETTINGS_UPDATED_AT,
        updated_at=DEFAULT_RUNTIME_SETTINGS_UPDATED_AT,
        primary_export_dir=None,
        backup_dir=None,
        secondary_export_dir=None,
        secondary_backup_dir=None,
        auto_rater_status_emails_enabled=True,
        study_goal_email_notifications_enabled=True,
        anes_a_goal_pause_goal_cases=None,
        future_auto_created_blocks_intake_enabled=True,
    )


def _get_or_create_runtime_settings(
    session: Session,
    *,
    for_update: bool,
) -> RuntimeSettings:
    statement = _runtime_settings_statement(for_update=for_update)
    runtime = session.exec(statement).first()
    if runtime is not None:
        return runtime

    try:
        with session.begin_nested():
            runtime = _new_default_runtime_settings()
            session.add(runtime)
            session.flush()
    except IntegrityError:
        runtime = session.exec(statement).first()
        if runtime is None:
            raise

    return runtime


def load_runtime_settings(session: Session) -> RuntimeSettings | None:
    return session.exec(
        select(RuntimeSettings).where(RuntimeSettings.settings_key == RUNTIME_SETTINGS_KEY)
    ).first()


def effective_runtime_settings(
    runtime: RuntimeSettings | None,
    *,
    settings: Settings,
) -> RuntimeSettings:
    if runtime is None:
        return RuntimeSettings(
            id=DEFAULT_RUNTIME_SETTINGS_ID,
            settings_key=RUNTIME_SETTINGS_KEY,
            created_at=DEFAULT_RUNTIME_SETTINGS_UPDATED_AT,
            updated_at=DEFAULT_RUNTIME_SETTINGS_UPDATED_AT,
            primary_export_dir=None,
            backup_dir=None,
            secondary_export_dir=None,
            secondary_backup_dir=None,
            auto_rater_status_emails_enabled=True,
            study_goal_email_notifications_enabled=True,
            anes_a_goal_pause_goal_cases=None,
            future_auto_created_blocks_intake_enabled=True,
        )
    return runtime


def normalize_optional_absolute_path(raw_path: str | None) -> str | None:
    if raw_path is None:
        return None
    trimmed = raw_path.strip()
    if not trimmed:
        return None
    return require_absolute_path(trimmed)


def require_absolute_path(raw_path: str) -> str:
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        raise DomainBadRequestError("Path must be absolute.")
    return str(candidate)


def ensure_directory(candidate: str) -> Path:
    path = Path(candidate).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def effective_primary_export_dir(*, runtime: RuntimeSettings, settings: Settings) -> str:
    return runtime.primary_export_dir or str(settings.exports_dir)


def effective_secondary_export_dir(
    *,
    runtime: RuntimeSettings,
    settings: Settings,
) -> str | None:
    if runtime.secondary_export_dir:
        return runtime.secondary_export_dir
    if settings.secondary_export_dir is None:
        return None
    return str(settings.secondary_export_dir)


def effective_backup_dir(*, runtime: RuntimeSettings, settings: Settings) -> str:
    return runtime.backup_dir or str(settings.backup_dir)


def effective_secondary_backup_dir(
    *,
    runtime: RuntimeSettings,
    settings: Settings,
) -> str | None:
    if runtime.secondary_backup_dir:
        return runtime.secondary_backup_dir
    if settings.secondary_backup_dir is None:
        return None
    return str(settings.secondary_backup_dir)


def apply_runtime_settings_update(
    session: Session,
    *,
    runtime: RuntimeSettings,
    payload: RuntimeSettingsUpdateRequest,
    actor_user_id,
) -> RuntimeSettings:
    update_data = payload.model_dump(exclude_unset=True)
    for field_name, value in update_data.items():
        if field_name == "reason":
            continue
        if field_name == "expected_updated_at":
            continue
        if field_name in {
            "primary_export_dir",
            "backup_dir",
            "secondary_export_dir",
            "secondary_backup_dir",
        }:
            setattr(runtime, field_name, normalize_optional_absolute_path(value))
            continue
        setattr(runtime, field_name, value)
        if field_name == "auto_rater_status_emails_enabled" and value is False:
            from study_app.services.rater_status_emails import (
                skip_pending_automatic_rater_status_email_deliveries,
            )

            skip_pending_automatic_rater_status_email_deliveries(session)
    runtime.updated_at = utcnow()
    runtime.updated_by_user_id = actor_user_id
    session.add(runtime)
    return runtime


def test_write_access(raw_path: str) -> tuple[bool, str]:
    try:
        path = ensure_directory(require_absolute_path(raw_path))
        probe = path / ".study_app_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, f"Write test succeeded for {path}"
    except Exception as exc:  # pragma: no cover - filesystem dependent
        return False, str(exc)


def _latest_job(session: Session, job_type: str) -> BackgroundJob | None:
    return session.exec(
        select(BackgroundJob)
        .where(BackgroundJob.job_type == job_type)
        .order_by(sql_attr(BackgroundJob.scheduled_at).desc())
    ).first()


def _job_pending_or_running(session: Session, job_type: str) -> bool:
    from study_app.services.jobs import reclaim_expired_running_jobs

    reclaim_expired_running_jobs(session)
    current = session.exec(
        select(BackgroundJob).where(
            BackgroundJob.job_type == job_type,
            sql_attr(BackgroundJob.status).in_([JobStatus.PENDING, JobStatus.RUNNING]),
        )
    ).first()
    return current is not None


def _parse_local_clock(value: str) -> time:
    if len(value) != 5 or value[2] != ":":
        raise DomainBadRequestError("Time must use HH:MM format.")
    hour_text, minute_text = value.split(":", 1)
    if not (hour_text.isdigit() and minute_text.isdigit()):
        raise DomainBadRequestError("Time must use HH:MM format.")
    hour = int(hour_text)
    minute = int(minute_text)
    if hour > 23 or minute > 59:
        raise DomainBadRequestError("Time must use HH:MM format.")
    return time(hour=hour, minute=minute)


def _default_local_clock(field_name: str) -> str:
    return str(RuntimeSettings.model_fields[field_name].default)


def _sanitize_local_clock(value: str, *, fallback: str) -> str:
    try:
        _parse_local_clock(value)
    except (TypeError, DomainBadRequestError):
        return fallback
    return value


def _local_now(settings: Settings) -> datetime:
    return utcnow().astimezone(ZoneInfo(settings.default_timezone))


def next_interval_run(
    *,
    session: Session,
    job_type: str,
    interval_minutes: int,
) -> datetime | None:
    last_job = _latest_job(session, job_type)
    if last_job is None:
        return utcnow()
    return _aware_utc(last_job.scheduled_at) + timedelta(minutes=interval_minutes)


def next_daily_run(
    *,
    session: Session,
    settings: Settings,
    job_type: str,
    local_clock: str,
) -> datetime:
    local_now = _local_now(settings)
    fallback_local_clock = (
        _default_local_clock("nightly_exports_time_local")
        if job_type == JOB_TYPE_NIGHTLY_EXPORTS
        else _default_local_clock("nightly_pg_dump_time_local")
    )
    scheduled_time = _parse_local_clock(
        _sanitize_local_clock(local_clock, fallback=fallback_local_clock)
    )
    scheduled_today = datetime.combine(
        local_now.date(),
        scheduled_time,
        tzinfo=ZoneInfo(settings.default_timezone),
    )
    latest = _latest_job(session, job_type)
    if latest is None and local_now <= scheduled_today:
        return scheduled_today.astimezone(UTC)
    if latest is None and local_now > scheduled_today:
        return scheduled_today.astimezone(UTC)
    if latest is None:  # pragma: no cover - guarded above for type narrowing
        return scheduled_today.astimezone(UTC)
    latest_local = _aware_utc(latest.scheduled_at).astimezone(ZoneInfo(settings.default_timezone))
    if latest_local.date() < local_now.date() and local_now >= scheduled_today:
        return local_now.astimezone(UTC)
    if local_now < scheduled_today:
        return scheduled_today.astimezone(UTC)
    return (scheduled_today + timedelta(days=1)).astimezone(UTC)


def due_for_interval(
    *,
    session: Session,
    job_type: str,
    interval_minutes: int,
) -> bool:
    if _job_pending_or_running(session, job_type):
        return False
    next_run = next_interval_run(
        session=session,
        job_type=job_type,
        interval_minutes=interval_minutes,
    )
    return next_run is not None and next_run <= utcnow()


def due_for_daily(
    *,
    session: Session,
    settings: Settings,
    job_type: str,
    local_clock: str,
) -> bool:
    if _job_pending_or_running(session, job_type):
        return False
    next_run = next_daily_run(
        session=session,
        settings=settings,
        job_type=job_type,
        local_clock=local_clock,
    )
    return next_run <= utcnow()


def _rater_status_delivery_has_manual_trigger(delivery: RaterStatusEmailDelivery) -> bool:
    return any(
        source.get("source") == "manual_trigger"
        for source in delivery.trigger_sources_json
        if isinstance(source, dict)
    )


def next_rater_status_email_dispatch_run(
    session: Session,
    *,
    include_automatic: bool = True,
) -> datetime | None:
    due_statuses = {
        RaterStatusEmailDeliveryStatus.PENDING.value,
        RaterStatusEmailDeliveryStatus.FAILED.value,
    }
    deliveries = session.exec(
        select(RaterStatusEmailDelivery).where(
            sql_attr(RaterStatusEmailDelivery.status).in_(due_statuses)
        )
    ).all()
    candidates: list[datetime] = []
    for delivery in deliveries:
        if not include_automatic and not _rater_status_delivery_has_manual_trigger(delivery):
            continue
        if (
            _job_status_value(delivery.status) == RaterStatusEmailDeliveryStatus.FAILED.value
            and delivery.next_attempt_at is None
        ):
            continue
        candidate = delivery.next_attempt_at or delivery.not_before
        if delivery.not_before > candidate:
            candidate = delivery.not_before
        candidates.append(_aware_utc(candidate))
    return min(candidates) if candidates else None


def due_for_rater_status_email_dispatch(
    session: Session,
    *,
    include_automatic: bool = True,
) -> bool:
    if _job_pending_or_running(session, JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH):
        return False
    next_run = next_rater_status_email_dispatch_run(
        session,
        include_automatic=include_automatic,
    )
    return next_run is not None and next_run <= utcnow()


def next_study_goal_email_dispatch_run(session: Session) -> datetime | None:
    deliveries = session.exec(
        select(StudyGoalEmailDelivery).where(
            sql_attr(StudyGoalEmailDelivery.status).in_(
                [
                    StudyGoalEmailDeliveryStatus.PENDING.value,
                    StudyGoalEmailDeliveryStatus.FAILED.value,
                ]
            ),
            sql_attr(StudyGoalEmailDelivery.next_attempt_at).is_not(None),
        )
    ).all()
    candidates = [
        _aware_utc(delivery.next_attempt_at)
        for delivery in deliveries
        if delivery.next_attempt_at is not None
    ]
    return min(candidates) if candidates else None


def due_for_study_goal_email_dispatch(session: Session) -> bool:
    if _job_pending_or_running(session, JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH):
        return False
    next_run = next_study_goal_email_dispatch_run(session)
    return next_run is not None and next_run <= utcnow()


def runtime_settings_updated_at(runtime: RuntimeSettings | None) -> datetime:
    if runtime is None:
        return DEFAULT_RUNTIME_SETTINGS_UPDATED_AT
    return _aware_utc(runtime.updated_at)


def assert_runtime_settings_update_version(
    runtime: RuntimeSettings | None,
    *,
    payload: RuntimeSettingsUpdateRequest,
) -> None:
    if payload.expected_updated_at is None:
        raise RuntimeSettingsStaleWriteError(
            current_updated_at=runtime_settings_updated_at(runtime)
        )
    expected_updated_at = _aware_utc(payload.expected_updated_at)
    current_updated_at = runtime_settings_updated_at(runtime)
    if expected_updated_at != current_updated_at:
        raise RuntimeSettingsStaleWriteError(current_updated_at=current_updated_at)


def operation_statuses(
    session: Session,
    *,
    settings: Settings,
    runtime: RuntimeSettings,
) -> list[OperationScheduleStatus]:
    def build(
        *,
        job_type: str,
        label: str,
        enabled: bool,
        next_run_at: datetime | None,
    ) -> OperationScheduleStatus:
        latest = _latest_job(session, job_type)
        return OperationScheduleStatus(
            job_type=job_type,
            label=label,
            enabled=enabled,
            last_status=_job_status_value(latest.status) if latest is not None else None,
            last_run_at=(
                _aware_utc(latest.finished_at or latest.started_at or latest.scheduled_at)
                if latest is not None
                else None
            ),
            last_error=latest.error_text if latest is not None else None,
            next_run_at=next_run_at,
        )

    scheduler_enabled = runtime.scheduler_enabled
    return [
        build(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            label="Overdue scan",
            enabled=scheduler_enabled and runtime.auto_overdue_scan_enabled,
            next_run_at=next_interval_run(
                session=session,
                job_type=JOB_TYPE_OVERDUE_SCAN,
                interval_minutes=runtime.overdue_scan_interval_minutes,
            )
            if scheduler_enabled and runtime.auto_overdue_scan_enabled
            else None,
        ),
        build(
            job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
            label="Assignment concern scan",
            enabled=scheduler_enabled,
            next_run_at=next_interval_run(
                session=session,
                job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
                interval_minutes=ASSIGNMENT_CONCERN_SCAN_INTERVAL_MINUTES,
            )
            if scheduler_enabled
            else None,
        ),
        build(
            job_type=JOB_TYPE_NIGHTLY_EXPORTS,
            label="Nightly exports",
            enabled=scheduler_enabled and runtime.auto_nightly_exports_enabled,
            next_run_at=next_daily_run(
                session=session,
                settings=settings,
                job_type=JOB_TYPE_NIGHTLY_EXPORTS,
                local_clock=runtime.nightly_exports_time_local,
            )
            if scheduler_enabled and runtime.auto_nightly_exports_enabled
            else None,
        ),
        build(
            job_type=JOB_TYPE_PG_DUMP_BACKUP,
            label="Nightly pg_dump backup",
            enabled=scheduler_enabled and runtime.auto_pg_dump_enabled and runtime.pg_dump_enabled,
            next_run_at=next_daily_run(
                session=session,
                settings=settings,
                job_type=JOB_TYPE_PG_DUMP_BACKUP,
                local_clock=runtime.nightly_pg_dump_time_local,
            )
            if scheduler_enabled and runtime.auto_pg_dump_enabled and runtime.pg_dump_enabled
            else None,
        ),
        build(
            job_type=JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
            label="Rater status emails",
            enabled=scheduler_enabled and runtime.auto_rater_status_emails_enabled,
            next_run_at=next_rater_status_email_dispatch_run(session)
            if scheduler_enabled and runtime.auto_rater_status_emails_enabled
            else None,
        ),
    ]
