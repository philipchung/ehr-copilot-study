"""Study-domain clock helpers and admin mutations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlmodel import Session
from study_app.config import Settings, get_settings
from study_app.domain_errors import DomainBadRequestError
from study_app.models import RuntimeSettings, SystemEventType, User, utcnow
from study_app.schemas_operations import (
    StudyClockReconciliationSummary,
    StudyClockResponse,
    StudyClockSummary,
)
from study_app.services.events import log_system_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.runtime_settings import (
    get_or_create_runtime_settings_for_update,
    load_runtime_settings,
)

SUPPORTED_STUDY_CLOCK_ENVIRONMENTS = {"development", "test"}


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def settings_for_session(
    session: Session,
    *,
    settings: Settings | None = None,
) -> Settings:
    if settings is not None:
        return settings
    configured = session.info.get("settings")
    if isinstance(configured, Settings):
        return configured
    return get_settings()


def study_clock_available(*, settings: Settings) -> bool:
    return settings.environment in SUPPORTED_STUDY_CLOCK_ENVIRONMENTS


def real_now_utc() -> datetime:
    return utcnow()


def now(
    session: Session,
    *,
    settings: Settings | None = None,
    runtime: RuntimeSettings | None = None,
) -> datetime:
    resolved_settings = settings_for_session(session, settings=settings)
    if not study_clock_available(settings=resolved_settings):
        return real_now_utc()
    runtime = runtime if runtime is not None else load_runtime_settings(session)
    if runtime is None or runtime.study_time_override_utc is None:
        return real_now_utc()
    return _coerce_utc(runtime.study_time_override_utc)


def active(
    session: Session,
    *,
    settings: Settings | None = None,
) -> bool:
    resolved_settings = settings_for_session(session, settings=settings)
    if not study_clock_available(settings=resolved_settings):
        return False
    runtime = load_runtime_settings(session)
    return runtime is not None and runtime.study_time_override_utc is not None


def build_study_clock_summary(
    session: Session,
    *,
    settings: Settings | None = None,
) -> StudyClockSummary:
    resolved_settings = settings_for_session(session, settings=settings)
    real_now = real_now_utc()
    if not study_clock_available(settings=resolved_settings):
        return StudyClockSummary(
            available=False,
            active=False,
            timezone=resolved_settings.default_timezone,
            real_now_utc=real_now,
            effective_now_utc=real_now,
            override_utc=None,
            last_changed_at_real_utc=None,
            last_changed_by_user_id=None,
            last_changed_by_display_name=None,
        )
    runtime = load_runtime_settings(session)
    changed_by = (
        session.get(User, runtime.study_time_changed_by_user_id)
        if runtime is not None and runtime.study_time_changed_by_user_id is not None
        else None
    )
    effective_now = now(session, settings=resolved_settings, runtime=runtime)
    return StudyClockSummary(
        available=True,
        active=runtime is not None and runtime.study_time_override_utc is not None,
        timezone=resolved_settings.default_timezone,
        real_now_utc=real_now,
        effective_now_utc=effective_now,
        override_utc=runtime.study_time_override_utc if runtime is not None else None,
        last_changed_at_real_utc=(
            runtime.study_time_changed_at_real_utc if runtime is not None else None
        ),
        last_changed_by_user_id=(
            runtime.study_time_changed_by_user_id if runtime is not None else None
        ),
        last_changed_by_display_name=changed_by.display_name if changed_by is not None else None,
    )


def build_study_clock_response(
    session: Session,
    *,
    settings: Settings | None = None,
    reconciliation: StudyClockReconciliationSummary | None = None,
) -> StudyClockResponse:
    return StudyClockResponse(
        clock=build_study_clock_summary(session, settings=settings),
        reconciliation=reconciliation or StudyClockReconciliationSummary(),
    )


def _ensure_available(settings: Settings) -> None:
    if study_clock_available(settings=settings):
        return
    raise DomainBadRequestError(
        "Study Clock is available only in development and test environments."
    )


def _update_runtime_audit_fields(
    runtime: RuntimeSettings,
    *,
    actor_user_id: UUID | None,
    occurred_at_real_utc: datetime,
) -> None:
    runtime.study_time_changed_at_real_utc = occurred_at_real_utc
    runtime.study_time_changed_by_user_id = actor_user_id
    runtime.updated_by_user_id = actor_user_id
    runtime.updated_at = occurred_at_real_utc


def _reconcile(
    session: Session,
    *,
    settings: Settings,
    actor_user_id: UUID | None,
) -> StudyClockReconciliationSummary:
    from study_app.services.blocks import advance_block_lifecycle

    block_result = advance_block_lifecycle(
        session,
        actor_user_id=actor_user_id,
        settings=settings,
    )
    return _reconcile_after_block_lifecycle(
        session,
        settings=settings,
        block_result=block_result,
    )


def _reconcile_locked(
    session: Session,
    *,
    settings: Settings,
    actor_user_id: UUID | None,
) -> StudyClockReconciliationSummary:
    from study_app.services.blocks import _advance_block_lifecycle_locked

    block_result = _advance_block_lifecycle_locked(
        session,
        actor_user_id=actor_user_id,
        settings=settings,
    )
    return _reconcile_after_block_lifecycle(
        session,
        settings=settings,
        block_result=block_result,
    )


def _reconcile_after_block_lifecycle(
    session: Session,
    *,
    settings: Settings,
    block_result: dict[str, int],
) -> StudyClockReconciliationSummary:
    from study_app.services.assignment_exposure import escalate_stale_assignment_concerns
    from study_app.services.jobs import scan_overdue_tasks

    overdue_result = scan_overdue_tasks(
        session,
        warning_after_days=settings.overdue_warning_days,
        escalation_after_days=settings.overdue_escalation_days,
        settings=settings,
    )
    assignment_concern_result = escalate_stale_assignment_concerns(session, settings=settings)
    return StudyClockReconciliationSummary(
        closed_blocks=int(block_result["closed"]),
        created_blocks=int(block_result["created"]),
        warned_tasks=int(overdue_result["warned"]),
        escalated_tasks=int(overdue_result["escalated"]),
        escalated_assignment_concerns=int(assignment_concern_result["escalated"]),
    )


def set_study_clock(
    session: Session,
    *,
    override_utc: datetime,
    actor_user_id: UUID | None,
    reason: str | None,
    settings: Settings | None = None,
) -> StudyClockReconciliationSummary:
    resolved_settings = settings_for_session(session, settings=settings)
    _ensure_available(resolved_settings)
    with intake_lifecycle_lock(session):
        return _set_study_clock_locked(
            session,
            override_utc=override_utc,
            actor_user_id=actor_user_id,
            reason=reason,
            settings=resolved_settings,
        )


def _set_study_clock_locked(
    session: Session,
    *,
    override_utc: datetime,
    actor_user_id: UUID | None,
    reason: str | None,
    settings: Settings,
) -> StudyClockReconciliationSummary:
    runtime = get_or_create_runtime_settings_for_update(session)
    target_utc = _coerce_utc(override_utc)
    current_effective_now = now(session, settings=settings, runtime=runtime)
    if target_utc < current_effective_now:
        raise DomainBadRequestError(
            "Study Clock may only move forward from the current effective study time."
        )
    occurred_at_real_utc = real_now_utc()
    runtime.study_time_override_utc = target_utc
    _update_runtime_audit_fields(
        runtime,
        actor_user_id=actor_user_id,
        occurred_at_real_utc=occurred_at_real_utc,
    )
    session.add(runtime)
    session.flush()
    reconciliation = _reconcile_locked(
        session,
        settings=settings,
        actor_user_id=actor_user_id,
    )
    log_system_event(
        session,
        event_type=SystemEventType.STUDY_CLOCK_UPDATED,
        actor_user_id=actor_user_id,
        payload={
            "action": "set",
            "override_utc": target_utc.isoformat(),
            "reason": reason,
            "reconciliation": reconciliation.model_dump(),
        },
        occurred_at=occurred_at_real_utc,
    )
    return reconciliation


def advance_study_clock(
    session: Session,
    *,
    minutes: int,
    actor_user_id: UUID | None,
    reason: str | None,
    settings: Settings | None = None,
) -> StudyClockReconciliationSummary:
    resolved_settings = settings_for_session(session, settings=settings)
    _ensure_available(resolved_settings)
    with intake_lifecycle_lock(session):
        current_effective_now = now(session, settings=resolved_settings)
        return _set_study_clock_locked(
            session,
            override_utc=current_effective_now + timedelta(minutes=minutes),
            actor_user_id=actor_user_id,
            reason=reason,
            settings=resolved_settings,
        )


def reset_study_clock(
    session: Session,
    *,
    actor_user_id: UUID | None,
    reason: str | None,
    settings: Settings | None = None,
) -> StudyClockReconciliationSummary:
    resolved_settings = settings_for_session(session, settings=settings)
    _ensure_available(resolved_settings)
    with intake_lifecycle_lock(session):
        return _reset_study_clock_locked(
            session,
            actor_user_id=actor_user_id,
            reason=reason,
            settings=resolved_settings,
        )


def _reset_study_clock_locked(
    session: Session,
    *,
    actor_user_id: UUID | None,
    reason: str | None,
    settings: Settings,
) -> StudyClockReconciliationSummary:
    runtime = get_or_create_runtime_settings_for_update(session)
    occurred_at_real_utc = real_now_utc()
    runtime.study_time_override_utc = None
    _update_runtime_audit_fields(
        runtime,
        actor_user_id=actor_user_id,
        occurred_at_real_utc=occurred_at_real_utc,
    )
    session.add(runtime)
    log_system_event(
        session,
        event_type=SystemEventType.STUDY_CLOCK_UPDATED,
        actor_user_id=actor_user_id,
        payload={"action": "reset", "reason": reason},
        occurred_at=occurred_at_real_utc,
    )
    return StudyClockReconciliationSummary()
