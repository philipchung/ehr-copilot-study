"""Queued delivery for rater status emails."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.auth.policies import has_user_role
from study_app.config import Settings
from study_app.models import (
    BackgroundJob,
    NotificationSeverity,
    RaterStatusEmailDelivery,
    RaterStatusEmailDeliveryStatus,
    SystemEvent,
    SystemEventType,
    User,
    UserNotificationPreference,
    UserRole,
    utcnow,
)
from study_app.services.block_timing import study_week_window
from study_app.services.email import EmailDeliveryError, EmailSender
from study_app.services.notifications import create_notification
from study_app.services.rater_status_email_reports import (
    RATER_STATUS_EMAIL_KIND,
    build_rater_status_email_summary,
    render_rater_status_email,
)
from study_app.services.runtime_settings import (
    JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
    get_or_create_runtime_settings,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import settings_for_session
from study_app.sqltypes import sql_attr

AUTOMATIC_DELIVERY_DELAY = timedelta(minutes=15)
DELIVERY_RETRY_DELAY = timedelta(minutes=30)
MAX_DELIVERY_ATTEMPTS = 3
AUTOMATIC_TRIGGER_SOURCE = "assignment_publish"
MANUAL_TRIGGER_SOURCE = "manual_trigger"


@dataclass(frozen=True, slots=True)
class RaterStatusEmailQueueResult:
    delivery_count: int
    created_count: int
    existing_count: int
    reactivated_count: int
    job: BackgroundJob | None = None


@dataclass(frozen=True, slots=True)
class RaterStatusEmailDispatchResult:
    attempted_count: int
    sent_count: int
    skipped_count: int
    failed_count: int
    retry_scheduled_count: int


def _aware_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _status_value(status: RaterStatusEmailDeliveryStatus | str) -> str:
    return status.value if isinstance(status, RaterStatusEmailDeliveryStatus) else str(status)


def _source_record(
    *,
    source: str,
    actor_user_id: UUID | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "source": source,
        "triggered_at": utcnow().isoformat().replace("+00:00", "Z"),
    }
    if actor_user_id is not None:
        record["actor_user_id"] = str(actor_user_id)
    if metadata:
        record["metadata"] = metadata
    return record


def _append_trigger_source(
    delivery: RaterStatusEmailDelivery,
    *,
    source: str,
    actor_user_id: UUID | None,
    metadata: dict[str, Any] | None,
) -> None:
    delivery.trigger_sources_json = [
        *delivery.trigger_sources_json,
        _source_record(source=source, actor_user_id=actor_user_id, metadata=metadata),
    ]


def _is_manual_delivery(delivery: RaterStatusEmailDelivery) -> bool:
    return any(
        source.get("source") == MANUAL_TRIGGER_SOURCE
        for source in delivery.trigger_sources_json
        if isinstance(source, dict)
    )


def _current_week_key(
    session: Session,
    *,
    settings: Settings,
) -> tuple[datetime, datetime, str]:
    now = study_now(session, settings=settings)
    period_start, period_end = study_week_window(now, settings=settings)
    return period_start, period_end, settings.default_timezone


def _eligible_rater_status_email_users(session: Session) -> list[User]:
    users = session.exec(
        select(User)
        .join(
            UserNotificationPreference,
            sql_attr(UserNotificationPreference.user_id) == sql_attr(User.id),
        )
        .where(
            sql_attr(User.is_active).is_(True),
            sql_attr(UserNotificationPreference.weekly_rater_status_email_enabled).is_(True),
        )
        .order_by(sql_attr(User.display_name), sql_attr(User.username))
    ).all()
    return [user for user in users if has_user_role(session, user.id, UserRole.RATER)]


def _delivery_for_user_period(
    session: Session,
    *,
    user_id: UUID,
    period_start_local,
    period_end_local_exclusive,
) -> RaterStatusEmailDelivery | None:
    return session.exec(
        select(RaterStatusEmailDelivery).where(
            RaterStatusEmailDelivery.user_id == user_id,
            RaterStatusEmailDelivery.period_start_local == period_start_local,
            RaterStatusEmailDelivery.period_end_local_exclusive == period_end_local_exclusive,
        )
    ).first()


def _queue_delivery_for_user(
    session: Session,
    *,
    user: User,
    period_start: datetime,
    period_end: datetime,
    timezone_name: str,
    not_before: datetime,
    source: str,
    actor_user_id: UUID | None,
    metadata: dict[str, Any] | None,
) -> tuple[RaterStatusEmailDelivery, bool, bool]:
    tz = ZoneInfo(timezone_name)
    period_start_local = period_start.astimezone(tz).date()
    period_end_local_exclusive = period_end.astimezone(tz).date()
    existing = _delivery_for_user_period(
        session,
        user_id=user.id,
        period_start_local=period_start_local,
        period_end_local_exclusive=period_end_local_exclusive,
    )
    if existing is not None:
        reactivated = False
        existing_status = _status_value(existing.status)
        if existing_status != RaterStatusEmailDeliveryStatus.SENT.value:
            _append_trigger_source(
                existing,
                source=source,
                actor_user_id=actor_user_id,
                metadata=metadata,
            )
        should_reactivate = (
            source == MANUAL_TRIGGER_SOURCE
            and existing_status != RaterStatusEmailDeliveryStatus.SENT.value
        ) or (
            source == AUTOMATIC_TRIGGER_SOURCE
            and existing_status == RaterStatusEmailDeliveryStatus.SKIPPED.value
        )
        if should_reactivate:
            existing.status = RaterStatusEmailDeliveryStatus.PENDING
            existing.not_before = not_before
            existing.next_attempt_at = not_before
            existing.attempt_count = 0
            existing.last_attempt_at = None
            existing.sent_at = None
            existing.error_text = None
            reactivated = True
        session.add(existing)
        return existing, False, reactivated

    delivery = RaterStatusEmailDelivery(
        user_id=user.id,
        period_start_local=period_start_local,
        period_end_local_exclusive=period_end_local_exclusive,
        timezone=timezone_name,
        status=RaterStatusEmailDeliveryStatus.PENDING,
        not_before=not_before,
        next_attempt_at=not_before,
        trigger_sources_json=[
            _source_record(source=source, actor_user_id=actor_user_id, metadata=metadata)
        ],
    )
    try:
        with session.begin_nested():
            session.add(delivery)
            session.flush()
    except IntegrityError:
        existing = _delivery_for_user_period(
            session,
            user_id=user.id,
            period_start_local=period_start_local,
            period_end_local_exclusive=period_end_local_exclusive,
        )
        if existing is None:
            raise
        return existing, False, False
    return delivery, True, False


def _assignment_count_from_event(event: SystemEvent) -> int:
    value = (event.payload_json or {}).get("assignment_count", 0)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _empty_queue_result() -> RaterStatusEmailQueueResult:
    return RaterStatusEmailQueueResult(
        delivery_count=0,
        created_count=0,
        existing_count=0,
        reactivated_count=0,
    )


def _latest_current_week_assignment_publish_event(
    session: Session,
    *,
    settings: Settings,
) -> SystemEvent | None:
    period_start, period_end, _timezone_name = _current_week_key(session, settings=settings)
    events = session.exec(
        select(SystemEvent)
        .where(
            SystemEvent.event_type == SystemEventType.ASSIGNMENTS_PUBLISHED,
            SystemEvent.occurred_at >= period_start,
            SystemEvent.occurred_at < period_end,
        )
        .order_by(sql_attr(SystemEvent.occurred_at).desc(), sql_attr(SystemEvent.id).desc())
    ).all()
    return next((event for event in events if _assignment_count_from_event(event) > 0), None)


def _enqueue_dispatch_job(
    session: Session,
    *,
    source: str,
    requested_by_user_id: UUID | None,
) -> BackgroundJob:
    from study_app.services.jobs import enqueue_active_job_once

    payload: dict[str, object] = {"source": source}
    if requested_by_user_id is not None:
        payload["requested_by_user_id"] = str(requested_by_user_id)
    return enqueue_active_job_once(
        session,
        job_type=JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH,
        payload=payload,
    )


def queue_current_week_rater_status_email_deliveries(
    session: Session,
    *,
    settings: Settings | None = None,
    source: str,
    actor_user_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
    enqueue_dispatch: bool = False,
) -> RaterStatusEmailQueueResult:
    resolved_settings = settings_for_session(session, settings=settings)
    runtime = get_or_create_runtime_settings(session, settings=resolved_settings)
    is_manual = source == MANUAL_TRIGGER_SOURCE
    if not is_manual and not (
        runtime.scheduler_enabled and runtime.auto_rater_status_emails_enabled
    ):
        return RaterStatusEmailQueueResult(
            delivery_count=0,
            created_count=0,
            existing_count=0,
            reactivated_count=0,
        )

    period_start, period_end, timezone_name = _current_week_key(
        session,
        settings=resolved_settings,
    )
    not_before = utcnow() if is_manual else utcnow() + AUTOMATIC_DELIVERY_DELAY
    created_count = 0
    existing_count = 0
    reactivated_count = 0
    for user in _eligible_rater_status_email_users(session):
        _delivery, created, reactivated = _queue_delivery_for_user(
            session,
            user=user,
            period_start=period_start,
            period_end=period_end,
            timezone_name=timezone_name,
            not_before=not_before,
            source=source,
            actor_user_id=actor_user_id,
            metadata=metadata,
        )
        if created:
            created_count += 1
        elif reactivated:
            reactivated_count += 1
        else:
            existing_count += 1

    delivery_count = created_count + reactivated_count
    job = (
        _enqueue_dispatch_job(
            session,
            source="manual" if is_manual else "scheduler",
            requested_by_user_id=actor_user_id,
        )
        if enqueue_dispatch and delivery_count
        else None
    )
    return RaterStatusEmailQueueResult(
        delivery_count=delivery_count,
        created_count=created_count,
        existing_count=existing_count,
        reactivated_count=reactivated_count,
        job=job,
    )


def reconcile_automatic_rater_status_email_deliveries_for_published_assignments(
    session: Session,
    *,
    settings: Settings,
) -> RaterStatusEmailQueueResult:
    runtime = get_or_create_runtime_settings(session, settings=settings)
    if not (runtime.scheduler_enabled and runtime.auto_rater_status_emails_enabled):
        return _empty_queue_result()
    event = _latest_current_week_assignment_publish_event(session, settings=settings)
    if event is None:
        return _empty_queue_result()
    return queue_current_week_rater_status_email_deliveries(
        session,
        settings=settings,
        source=AUTOMATIC_TRIGGER_SOURCE,
        actor_user_id=event.actor_user_id,
        metadata={
            "system_event_id": str(event.id),
            "block_id": str(event.block_id) if event.block_id is not None else None,
            "assignment_count": _assignment_count_from_event(event),
            "accepted_version_id": event.payload_json.get("accepted_version_id"),
            "source": "assignment_publish_event",
        },
        enqueue_dispatch=False,
    )


def queue_manual_rater_status_email_deliveries(
    session: Session,
    *,
    settings: Settings,
    actor_user_id: UUID,
) -> RaterStatusEmailQueueResult:
    return queue_current_week_rater_status_email_deliveries(
        session,
        settings=settings,
        source=MANUAL_TRIGGER_SOURCE,
        actor_user_id=actor_user_id,
        metadata={"reason": "admin_manual_trigger"},
        enqueue_dispatch=True,
    )


def _preference_enabled(session: Session, *, user_id: UUID) -> bool:
    preference = session.exec(
        select(UserNotificationPreference).where(UserNotificationPreference.user_id == user_id)
    ).first()
    return bool(preference and preference.weekly_rater_status_email_enabled)


def _delivery_user(session: Session, delivery: RaterStatusEmailDelivery) -> User | None:
    user = session.get(User, delivery.user_id)
    if user is None:
        return None
    if not user.is_active:
        return None
    if not has_user_role(session, user.id, UserRole.RATER):
        return None
    if not _preference_enabled(session, user_id=user.id):
        return None
    return user


def _due_delivery_candidates(
    session: Session,
    *,
    now: datetime,
) -> list[RaterStatusEmailDelivery]:
    deliveries = session.exec(
        select(RaterStatusEmailDelivery)
        .where(
            sql_attr(RaterStatusEmailDelivery.status).in_(
                [
                    RaterStatusEmailDeliveryStatus.PENDING.value,
                    RaterStatusEmailDeliveryStatus.FAILED.value,
                ]
            )
        )
        .order_by(
            sql_attr(RaterStatusEmailDelivery.next_attempt_at),
            sql_attr(RaterStatusEmailDelivery.created_at),
        )
    ).all()
    due: list[RaterStatusEmailDelivery] = []
    for delivery in deliveries:
        if (
            _status_value(delivery.status) == RaterStatusEmailDeliveryStatus.FAILED.value
            and delivery.next_attempt_at is None
        ):
            continue
        next_attempt = delivery.next_attempt_at or delivery.not_before
        due_at = max(_aware_utc(delivery.not_before), _aware_utc(next_attempt))
        if due_at <= now:
            due.append(delivery)
    return due


def _skip_delivery(
    session: Session,
    delivery: RaterStatusEmailDelivery,
    *,
    reason: str,
) -> None:
    delivery.status = RaterStatusEmailDeliveryStatus.SKIPPED
    delivery.error_text = reason
    delivery.next_attempt_at = None
    session.add(delivery)


def _mark_delivery_failed(
    session: Session,
    delivery: RaterStatusEmailDelivery,
    *,
    error_text: str,
    now: datetime,
) -> bool:
    delivery.status = RaterStatusEmailDeliveryStatus.FAILED
    delivery.attempt_count += 1
    delivery.last_attempt_at = now
    delivery.error_text = error_text
    if delivery.attempt_count >= MAX_DELIVERY_ATTEMPTS:
        delivery.next_attempt_at = None
        create_notification(
            session,
            severity=NotificationSeverity.CRITICAL,
            category="rater_status_email",
            fingerprint=f"rater-status-email:{delivery.id}",
            title="Rater status email delivery failed",
            message=(
                "A rater status email could not be delivered after "
                f"{delivery.attempt_count} attempt(s)."
            ),
            action_path="/admin/exports",
            entity_type="rater_status_email_delivery",
            entity_id=str(delivery.id),
        )
        session.add(delivery)
        return False
    delivery.next_attempt_at = now + DELIVERY_RETRY_DELAY
    session.add(delivery)
    return True


def _send_delivery(
    session: Session,
    *,
    delivery: RaterStatusEmailDelivery,
    user: User,
    settings: Settings,
    email_sender: EmailSender,
    now: datetime,
) -> None:
    summary = build_rater_status_email_summary(
        session,
        user_id=user.id,
        settings=settings,
        generated_at=study_now(session, settings=settings),
    )
    subject, text_body, html_body = render_rater_status_email(summary)
    email_sender.send_message(
        kind=RATER_STATUS_EMAIL_KIND,
        to_email=user.email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
    delivery.status = RaterStatusEmailDeliveryStatus.SENT
    delivery.sent_at = now
    delivery.last_attempt_at = now
    delivery.attempt_count += 1
    delivery.next_attempt_at = None
    delivery.subject = subject
    delivery.text_body = text_body
    delivery.error_text = None
    session.add(delivery)


def dispatch_due_rater_status_emails(
    session: Session,
    *,
    settings: Settings,
    email_sender: EmailSender,
) -> RaterStatusEmailDispatchResult:
    runtime = get_or_create_runtime_settings(session, settings=settings)
    current_time = utcnow()
    attempted_count = 0
    sent_count = 0
    skipped_count = 0
    failed_count = 0
    retry_scheduled_count = 0
    for delivery in _due_delivery_candidates(session, now=current_time):
        if not runtime.auto_rater_status_emails_enabled and not _is_manual_delivery(delivery):
            _skip_delivery(
                session,
                delivery,
                reason="Automated rater status emails are disabled.",
            )
            skipped_count += 1
            continue
        user = _delivery_user(session, delivery)
        if user is None:
            _skip_delivery(
                session,
                delivery,
                reason="User is no longer eligible for rater status emails.",
            )
            skipped_count += 1
            continue
        attempted_count += 1
        try:
            _send_delivery(
                session,
                delivery=delivery,
                user=user,
                settings=settings,
                email_sender=email_sender,
                now=current_time,
            )
            sent_count += 1
        except EmailDeliveryError as exc:
            failed_count += 1
            if _mark_delivery_failed(
                session,
                delivery,
                error_text=str(exc) or "Email delivery failed.",
                now=current_time,
            ):
                retry_scheduled_count += 1
    return RaterStatusEmailDispatchResult(
        attempted_count=attempted_count,
        sent_count=sent_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        retry_scheduled_count=retry_scheduled_count,
    )


def skip_pending_automatic_rater_status_email_deliveries(
    session: Session,
    *,
    reason: str = "Automated rater status emails were disabled.",
) -> int:
    skipped = 0
    deliveries = session.exec(
        select(RaterStatusEmailDelivery).where(
            sql_attr(RaterStatusEmailDelivery.status).in_(
                [
                    RaterStatusEmailDeliveryStatus.PENDING.value,
                    RaterStatusEmailDeliveryStatus.FAILED.value,
                ]
            )
        )
    ).all()
    for delivery in deliveries:
        if _is_manual_delivery(delivery):
            continue
        _skip_delivery(session, delivery, reason=reason)
        skipped += 1
    return skipped


__all__ = [
    "AUTOMATIC_TRIGGER_SOURCE",
    "MANUAL_TRIGGER_SOURCE",
    "RaterStatusEmailDispatchResult",
    "RaterStatusEmailQueueResult",
    "dispatch_due_rater_status_emails",
    "queue_manual_rater_status_email_deliveries",
    "reconcile_automatic_rater_status_email_deliveries_for_published_assignments",
    "skip_pending_automatic_rater_status_email_deliveries",
]
