"""Durable study-goal milestones and email delivery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import (
    BackgroundJob,
    NotificationSeverity,
    StudyGoalEmailDelivery,
    StudyGoalEmailDeliveryStatus,
    StudyGoalMilestone,
    User,
    UserRole,
    UserRoleLink,
    utcnow,
)
from study_app.services.email import EmailDeliveryError, EmailSender
from study_app.services.notifications import create_notification
from study_app.services.runtime_settings import (
    JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
    due_for_study_goal_email_dispatch,
    get_or_create_runtime_settings_for_update,
)
from study_app.services.study_clock import settings_for_session
from study_app.services.study_goals import (
    StudyGoalSnapshot,
    build_study_goal_snapshots,
    serialize_study_goal_snapshots,
)
from study_app.sqltypes import sql_attr

STUDY_GOAL_EMAIL_KIND = "study_goal_milestone"
DELIVERY_RETRY_DELAY = timedelta(minutes=30)
MAX_DELIVERY_ATTEMPTS = 3


@dataclass(frozen=True, slots=True)
class StudyGoalReconciliationResult:
    snapshots: tuple[StudyGoalSnapshot, ...]
    milestone_created_count: int
    delivery_created_count: int
    dispatch_job: BackgroundJob | None


@dataclass(frozen=True, slots=True)
class StudyGoalEmailDispatchResult:
    attempted_count: int
    sent_count: int
    skipped_count: int
    failed_count: int
    retry_scheduled_count: int


def _aware_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def normalize_recipient_email(email: str) -> str:
    return email.strip().casefold()


def _notification_recipients(session: Session, *, settings: Settings) -> dict[str, str]:
    recipients: dict[str, str] = {}
    admins = session.exec(
        select(User)
        .join(UserRoleLink, sql_attr(UserRoleLink.user_id) == sql_attr(User.id))
        .where(
            sql_attr(User.is_active).is_(True),
            UserRoleLink.role == UserRole.ADMIN,
        )
        .order_by(sql_attr(User.email))
    ).all()
    for email in [admin.email for admin in admins] + list(settings.support_alert_emails):
        normalized = normalize_recipient_email(email)
        if normalized:
            recipients.setdefault(normalized, email.strip())
    return recipients


def _goal_rows(progress_snapshot_json: dict[str, Any]) -> list[dict[str, Any]]:
    rows = progress_snapshot_json.get("goals", [])
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def render_study_goal_email(milestone: StudyGoalMilestone) -> tuple[str, str]:
    rows = _goal_rows(milestone.progress_snapshot_json)
    reached_row = next(
        (row for row in rows if row.get("key") == milestone.goal_key),
        {},
    )
    label = str(reached_row.get("label") or milestone.goal_key)
    subject_labels = {
        "anes_a_accrual": "Anes-A accrual",
        "component_1_anes_b": "Component 1 (Anes-B)",
        "component_2_anes_a": "Component 2 (Anes-A)",
        "component_3_anes_c": "Component 3 (Anes-C)",
        "component_4_anes_d": "Component 4 (Anes-D)",
    }
    subject_label = subject_labels.get(milestone.goal_key, label)
    subject = (
        f"[ChatEHR Preop] {subject_label} goal reached: "
        f"{milestone.reached_count}/{milestone.goal_value}"
    )
    lines = [
        "A study goal milestone has been reached.",
        "",
        "Milestone",
        f"{label}: {milestone.reached_count} completed / {milestone.goal_value} goal",
    ]
    if milestone.goal_key == "anes_a_accrual":
        lines.extend(
            [
                "",
                "Anes-A intake is paused at this goal latch.",
                "To continue accrual, raise the Component 1 goal above the current completed "
                "count, then resume Anes-A intake in Admin.",
            ]
        )
    lines.extend(["", "Aggregate study progress at detection"])
    for row in rows:
        lines.append(
            f"{row.get('label', row.get('key', 'Study goal'))}: "
            f"{row.get('completed_count', 0)} completed / {row.get('goal_count', 0)} goal"
        )
    lines.extend(
        [
            "",
            "This operational notice contains aggregate counts only and no case identifiers.",
        ]
    )
    return subject, "\n".join(lines)


def _milestone_for_goal(
    session: Session,
    *,
    goal_key: str,
    goal_value: int,
) -> StudyGoalMilestone | None:
    return session.exec(
        select(StudyGoalMilestone).where(
            StudyGoalMilestone.goal_key == goal_key,
            StudyGoalMilestone.goal_value == goal_value,
        )
    ).first()


def _create_milestone_once(
    session: Session,
    *,
    snapshot: StudyGoalSnapshot,
    progress_snapshot_json: dict[str, Any],
    source: str,
    actor_user_id: UUID | None,
    detected_at: datetime,
) -> tuple[StudyGoalMilestone, bool]:
    existing = _milestone_for_goal(
        session,
        goal_key=snapshot.key,
        goal_value=snapshot.goal_count,
    )
    if existing is not None:
        return existing, False
    milestone = StudyGoalMilestone(
        goal_key=snapshot.key,
        goal_value=snapshot.goal_count,
        reached_count=snapshot.completed_count,
        progress_snapshot_json=progress_snapshot_json,
        reached_at=detected_at,
        detected_at=detected_at,
        trigger_source=source,
        actor_user_id=actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(milestone)
            session.flush()
    except IntegrityError:
        existing = _milestone_for_goal(
            session,
            goal_key=snapshot.key,
            goal_value=snapshot.goal_count,
        )
        if existing is None:
            raise
        return existing, False
    return milestone, True


def _delivery_for_recipient(
    session: Session,
    *,
    milestone_id: UUID,
    normalized_recipient_email: str,
) -> StudyGoalEmailDelivery | None:
    return session.exec(
        select(StudyGoalEmailDelivery).where(
            StudyGoalEmailDelivery.milestone_id == milestone_id,
            StudyGoalEmailDelivery.normalized_recipient_email == normalized_recipient_email,
        )
    ).first()


def _create_delivery_once(
    session: Session,
    *,
    milestone: StudyGoalMilestone,
    recipient_email: str,
    normalized_recipient_email: str,
    now: datetime,
) -> tuple[StudyGoalEmailDelivery, bool]:
    existing = _delivery_for_recipient(
        session,
        milestone_id=milestone.id,
        normalized_recipient_email=normalized_recipient_email,
    )
    if existing is not None:
        return existing, False
    subject, text_body = render_study_goal_email(milestone)
    delivery = StudyGoalEmailDelivery(
        milestone_id=milestone.id,
        recipient_email=recipient_email,
        normalized_recipient_email=normalized_recipient_email,
        status=StudyGoalEmailDeliveryStatus.PENDING,
        next_attempt_at=now,
        subject=subject,
        text_body=text_body,
    )
    try:
        with session.begin_nested():
            session.add(delivery)
            session.flush()
    except IntegrityError:
        existing = _delivery_for_recipient(
            session,
            milestone_id=milestone.id,
            normalized_recipient_email=normalized_recipient_email,
        )
        if existing is None:
            raise
        return existing, False
    return delivery, True


def reconcile_study_goal_milestones(
    session: Session,
    settings: Settings | None = None,
    *,
    source: str,
    actor_user_id: UUID | None = None,
) -> StudyGoalReconciliationResult:
    resolved_settings = settings_for_session(session, settings=settings)
    runtime = get_or_create_runtime_settings_for_update(session)
    snapshots = build_study_goal_snapshots(session, settings=resolved_settings)
    progress_snapshot_json = serialize_study_goal_snapshots(snapshots)
    now = utcnow()

    anes_a_snapshot = next(snapshot for snapshot in snapshots if snapshot.key == "anes_a_accrual")
    if anes_a_snapshot.completed_count >= anes_a_snapshot.goal_count and (
        runtime.anes_a_goal_pause_goal_cases is None
        or anes_a_snapshot.goal_count > runtime.anes_a_goal_pause_goal_cases
    ):
        runtime.anes_a_goal_pause_goal_cases = anes_a_snapshot.goal_count
        runtime.updated_at = now
        runtime.updated_by_user_id = actor_user_id
        session.add(runtime)

    milestone_created_count = 0
    created_milestones: list[StudyGoalMilestone] = []
    for snapshot in snapshots:
        if snapshot.completed_count < snapshot.goal_count:
            continue
        milestone, created = _create_milestone_once(
            session,
            snapshot=snapshot,
            progress_snapshot_json=progress_snapshot_json,
            source=source,
            actor_user_id=actor_user_id,
            detected_at=now,
        )
        milestone_created_count += int(created)
        if created:
            created_milestones.append(milestone)

    delivery_created_count = 0
    dispatch_job: BackgroundJob | None = None
    recipients = _notification_recipients(session, settings=resolved_settings)
    for milestone in created_milestones:
        for normalized_email, recipient_email in recipients.items():
            _delivery, created = _create_delivery_once(
                session,
                milestone=milestone,
                recipient_email=recipient_email,
                normalized_recipient_email=normalized_email,
                now=now,
            )
            delivery_created_count += int(created)
    if runtime.study_goal_email_notifications_enabled and due_for_study_goal_email_dispatch(
        session
    ):
        from study_app.services.jobs import enqueue_active_job_once

        dispatch_job = enqueue_active_job_once(
            session,
            job_type=JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
            payload={"source": source},
        )

    return StudyGoalReconciliationResult(
        snapshots=snapshots,
        milestone_created_count=milestone_created_count,
        delivery_created_count=delivery_created_count,
        dispatch_job=dispatch_job,
    )


def _due_deliveries(session: Session, *, now: datetime) -> list[StudyGoalEmailDelivery]:
    deliveries = session.exec(
        select(StudyGoalEmailDelivery)
        .where(
            sql_attr(StudyGoalEmailDelivery.status).in_(
                [
                    StudyGoalEmailDeliveryStatus.PENDING.value,
                    StudyGoalEmailDeliveryStatus.FAILED.value,
                ]
            ),
            sql_attr(StudyGoalEmailDelivery.next_attempt_at).is_not(None),
        )
        .order_by(
            sql_attr(StudyGoalEmailDelivery.next_attempt_at),
            sql_attr(StudyGoalEmailDelivery.created_at),
        )
    ).all()
    return [
        delivery
        for delivery in deliveries
        if delivery.next_attempt_at is not None and _aware_utc(delivery.next_attempt_at) <= now
    ]


def _mark_delivery_failed(
    session: Session,
    *,
    delivery: StudyGoalEmailDelivery,
    error_text: str,
    now: datetime,
) -> bool:
    delivery.status = StudyGoalEmailDeliveryStatus.FAILED
    delivery.attempt_count += 1
    delivery.last_attempt_at = now
    delivery.error_text = error_text
    retry_scheduled = delivery.attempt_count < MAX_DELIVERY_ATTEMPTS
    delivery.next_attempt_at = now + DELIVERY_RETRY_DELAY if retry_scheduled else None
    delivery.updated_at = now
    session.add(delivery)
    if not retry_scheduled:
        create_notification(
            session,
            severity=NotificationSeverity.CRITICAL,
            category="study_goal_email",
            fingerprint=f"study-goal-email:{delivery.id}",
            title="Study goal email delivery failed",
            message=(
                "A study goal email could not be delivered after "
                f"{delivery.attempt_count} attempt(s)."
            ),
            action_path="/admin",
            entity_type="study_goal_email_delivery",
            entity_id=str(delivery.id),
        )
    return retry_scheduled


def dispatch_due_study_goal_emails(
    session: Session,
    *,
    settings: Settings,
    email_sender: EmailSender,
    commit_before_send: bool = False,
) -> StudyGoalEmailDispatchResult:
    runtime = get_or_create_runtime_settings_for_update(session)
    if not runtime.study_goal_email_notifications_enabled:
        return StudyGoalEmailDispatchResult(0, 0, 0, 0, 0)

    eligible_recipients = _notification_recipients(session, settings=settings)
    attempted_count = 0
    sent_count = 0
    skipped_count = 0
    failed_count = 0
    retry_scheduled_count = 0
    for candidate in _due_deliveries(session, now=utcnow()):
        if candidate.normalized_recipient_email not in eligible_recipients:
            skipped_at = utcnow()
            candidate.status = StudyGoalEmailDeliveryStatus.SKIPPED
            candidate.next_attempt_at = None
            candidate.error_text = "Recipient is no longer eligible for study goal email."
            candidate.updated_at = skipped_at
            session.add(candidate)
            skipped_count += 1
            continue
        delivery_id = candidate.id
        recipient_email = candidate.recipient_email
        subject = candidate.subject
        text_body = candidate.text_body
        if commit_before_send:
            session.commit()

        attempted_at = utcnow()
        attempted_count += 1
        try:
            email_sender.send_message(
                kind=STUDY_GOAL_EMAIL_KIND,
                to_email=recipient_email,
                subject=subject,
                text_body=text_body,
                message_id=f"<study-goal-{delivery_id}@ehr-copilot-study>",
            )
        except EmailDeliveryError as exc:
            failed_count += 1
            delivery = session.get(StudyGoalEmailDelivery, delivery_id)
            if delivery is None:
                raise RuntimeError(
                    "Study goal email delivery disappeared during dispatch."
                ) from exc
            if _mark_delivery_failed(
                session,
                delivery=delivery,
                error_text=str(exc) or "Email delivery failed.",
                now=attempted_at,
            ):
                retry_scheduled_count += 1
            continue

        delivery = session.get(StudyGoalEmailDelivery, delivery_id)
        if delivery is None:
            raise RuntimeError("Study goal email delivery disappeared during dispatch.")
        delivery.status = StudyGoalEmailDeliveryStatus.SENT
        delivery.attempt_count += 1
        delivery.last_attempt_at = attempted_at
        delivery.next_attempt_at = None
        delivery.sent_at = attempted_at
        delivery.error_text = None
        delivery.updated_at = attempted_at
        session.add(delivery)
        sent_count += 1

    return StudyGoalEmailDispatchResult(
        attempted_count=attempted_count,
        sent_count=sent_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        retry_scheduled_count=retry_scheduled_count,
    )


__all__ = [
    "STUDY_GOAL_EMAIL_KIND",
    "StudyGoalEmailDispatchResult",
    "StudyGoalReconciliationResult",
    "dispatch_due_study_goal_emails",
    "normalize_recipient_email",
    "reconcile_study_goal_milestones",
    "render_study_goal_email",
]
