"""User serialization and write helpers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, delete, select
from study_app.auth.security import hash_password
from study_app.auth.session_service import admin_reset_user_password
from study_app.config import Settings
from study_app.domain_errors import (
    DomainConflictError,
    DomainInvariantError,
    DomainNotFoundError,
)
from study_app.models import (
    NotificationSeverity,
    SystemEventType,
    User,
    UserNotificationPreference,
    UserRole,
    UserRoleEligibility,
    UserRoleLink,
    utcnow,
)
from study_app.schemas_auth import (
    PasswordResetRequest,
    UserCreateRequest,
    UserSummary,
    UserUpdateRequest,
    normalize_email,
)
from study_app.services.email import EmailSender, build_password_reset_email
from study_app.services.events import log_system_event
from study_app.services.notifications import create_notification
from study_app.services.password_resets import build_reset_url, create_reset_token
from study_app.services.study_clock import build_study_clock_summary, settings_for_session
from study_app.sqltypes import sql_attr


@dataclass(frozen=True)
class PasswordResetEmailMessage:
    user: User
    subject: str
    text_body: str


def _normalize_study_assignment(
    *,
    roles: Sequence[UserRole | str],
    active_secondary_review_pool: bool,
) -> bool:
    if not _has_rater_role(roles):
        return False
    return active_secondary_review_pool


def _has_rater_role(roles: Sequence[UserRole | str]) -> bool:
    return UserRole.RATER in roles or UserRole.RATER.value in roles


def _default_weekly_rater_status_email(
    *,
    roles: Sequence[UserRole | str],
    is_active: bool,
) -> bool:
    return is_active and _has_rater_role(roles)


def _normalize_weekly_rater_status_email(
    *,
    roles: Sequence[UserRole | str],
    enabled: bool,
) -> bool:
    if not _has_rater_role(roles):
        return False
    return enabled


def _email_conflict_exists(
    session: Session,
    *,
    normalized_email: str,
    user_id: UUID | None = None,
) -> bool:
    existing = session.exec(select(User).where(func.lower(User.email) == normalized_email)).first()
    if existing is None:
        return False
    if user_id is not None and existing.id == user_id:
        return False
    return True


def create_user_account(
    session: Session,
    *,
    payload: UserCreateRequest,
    settings: Settings,
) -> User:
    if (
        session.exec(
            select(User).where(func.lower(User.username) == payload.username.lower())
        ).first()
        is not None
    ):
        raise DomainConflictError("Username already exists")
    if _email_conflict_exists(session, normalized_email=normalize_email(payload.email)):
        raise DomainConflictError("Email already exists")
    user = User(
        username=payload.username,
        email=normalize_email(payload.email),
        display_name=payload.display_name,
        password_hash=hash_password(payload.password, settings=settings),
        force_password_reset=True,
    )
    session.add(user)
    session.flush()
    for role in payload.roles:
        session.add(UserRoleLink(user_id=user.id, role=role))
    session.add(
        UserRoleEligibility(
            user_id=user.id,
            active_secondary_review_pool=_normalize_study_assignment(
                roles=payload.roles,
                active_secondary_review_pool=payload.active_secondary_review_pool,
            ),
        )
    )
    session.add(
        UserNotificationPreference(
            user_id=user.id,
            weekly_rater_status_email_enabled=_normalize_weekly_rater_status_email(
                roles=payload.roles,
                enabled=payload.weekly_rater_status_email_enabled,
            ),
        )
    )
    return user


def update_user_account(
    session: Session,
    *,
    user_id: UUID,
    payload: UserUpdateRequest,
    actor_user_id: UUID | None,
) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise DomainNotFoundError("User not found")
    next_email = user.email
    if "email" in payload.model_fields_set:
        if payload.email is None:
            raise DomainInvariantError("User update accepted a null email unexpectedly.")
        next_email = normalize_email(payload.email)
    if _email_conflict_exists(session, normalized_email=next_email, user_id=user_id):
        raise DomainConflictError("Email already exists")
    user.email = next_email
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.is_active is not None:
        user.is_active = payload.is_active
    eligibility = session.exec(
        select(UserRoleEligibility).where(UserRoleEligibility.user_id == user_id)
    ).first()
    if eligibility is None:
        eligibility = UserRoleEligibility(user_id=user_id)
    notification_preference = session.exec(
        select(UserNotificationPreference).where(UserNotificationPreference.user_id == user_id)
    ).first()
    notification_preference_was_missing = notification_preference is None
    if notification_preference is None:
        notification_preference = UserNotificationPreference(user_id=user_id)
    current_roles = session.exec(
        select(UserRoleLink.role).where(UserRoleLink.user_id == user_id)
    ).all()
    next_roles = (
        list(payload.roles)
        if payload.roles is not None
        else [role if isinstance(role, UserRole) else UserRole(str(role)) for role in current_roles]
    )
    next_secondary_review_pool = (
        payload.active_secondary_review_pool
        if "active_secondary_review_pool" in payload.model_fields_set
        else bool(eligibility.active_secondary_review_pool)
    )
    eligibility.active_secondary_review_pool = _normalize_study_assignment(
        roles=next_roles,
        active_secondary_review_pool=bool(next_secondary_review_pool),
    )
    next_weekly_rater_status_email = (
        payload.weekly_rater_status_email_enabled
        if "weekly_rater_status_email_enabled" in payload.model_fields_set
        else (
            _default_weekly_rater_status_email(roles=next_roles, is_active=user.is_active)
            if notification_preference_was_missing
            else bool(notification_preference.weekly_rater_status_email_enabled)
        )
    )
    notification_preference.weekly_rater_status_email_enabled = (
        _normalize_weekly_rater_status_email(
            roles=next_roles,
            enabled=bool(next_weekly_rater_status_email),
        )
    )
    notification_preference.updated_at = utcnow()
    notification_preference.updated_by_user_id = actor_user_id
    session.add(user)
    session.add(eligibility)
    session.add(notification_preference)
    if payload.roles is not None:
        session.exec(delete(UserRoleLink).where(sql_attr(UserRoleLink.user_id) == user_id))
        for role in payload.roles:
            session.add(UserRoleLink(user_id=user_id, role=role))
    log_system_event(
        session,
        event_type=SystemEventType.USER_UPDATED,
        actor_user_id=actor_user_id,
        payload={"user_id": str(user_id), "email": user.email, "reason": payload.reason},
    )
    return user


def reset_user_password(
    session: Session,
    *,
    user_id: UUID,
    payload: PasswordResetRequest,
    actor_user_id: UUID | None,
    settings: Settings,
) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise DomainNotFoundError("User not found")
    admin_reset_user_password(
        session,
        user=user,
        new_password=payload.new_password,
        settings=settings,
    )
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_ISSUED,
        actor_user_id=actor_user_id,
        payload={
            "user_id": str(user_id),
            "email": user.email,
            "issued_by_user_id": str(actor_user_id) if actor_user_id is not None else None,
            "requested_by": "admin",
            "reason": payload.reason,
        },
    )
    create_notification(
        session,
        severity=NotificationSeverity.INFO,
        category="user_management",
        title=f"Password updated for {user.username}",
        message="An admin set a new password for this user. They must change it on next sign-in.",
        action_path="/admin/users",
        entity_type="user",
        entity_id=str(user.id),
        created_by_user_id=actor_user_id,
    )
    return user


def build_trigger_password_reset_email(
    session: Session,
    *,
    user_id: UUID,
    actor_user_id: UUID | None,
    settings: Settings,
) -> PasswordResetEmailMessage:
    user = session.get(User, user_id)
    if user is None:
        raise DomainNotFoundError("User not found")
    if not user.is_active:
        raise DomainConflictError("Inactive users cannot receive password reset emails")
    raw_token = create_reset_token(
        session,
        user=user,
        settings=settings,
        issued_by_user_id=actor_user_id,
    )
    reset_url = build_reset_url(token=raw_token, settings=settings)
    subject, text_body = build_password_reset_email(
        display_name=user.display_name,
        reset_url=reset_url,
        ttl_minutes=settings.password_reset_token_ttl_minutes,
    )
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_REQUESTED,
        actor_user_id=actor_user_id,
        payload={
            "user_id": str(user.id),
            "email": user.email,
            "issued_by_user_id": str(actor_user_id) if actor_user_id is not None else None,
            "requested_by": "admin",
            "reason": "admin_trigger",
        },
    )
    return PasswordResetEmailMessage(user=user, subject=subject, text_body=text_body)


def send_trigger_password_reset_email(
    session: Session,
    *,
    email_sender: EmailSender,
    message: PasswordResetEmailMessage,
    actor_user_id: UUID | None,
) -> None:
    email_sender.send_message(
        kind="password_reset",
        to_email=message.user.email,
        subject=message.subject,
        text_body=message.text_body,
    )
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_LINK_SENT,
        actor_user_id=actor_user_id,
        payload={
            "user_id": str(message.user.id),
            "email": message.user.email,
            "issued_by_user_id": str(actor_user_id) if actor_user_id is not None else None,
            "requested_by": "admin",
            "reason": "admin_trigger",
        },
    )
    create_notification(
        session,
        severity=NotificationSeverity.INFO,
        category="user_management",
        title=f"Password reset email sent to {message.user.username}",
        message=(
            "The user received a password reset link by email. "
            "Their current password remains unchanged until they use it."
        ),
        action_path="/admin/users",
        entity_type="user",
        entity_id=str(message.user.id),
        created_by_user_id=actor_user_id,
    )


def build_user_summary(
    session: Session,
    *,
    user: User,
    settings: Settings | None = None,
    session_expires_at: datetime | None = None,
) -> UserSummary:
    eligibility = session.exec(
        select(UserRoleEligibility).where(UserRoleEligibility.user_id == user.id)
    ).first()
    notification_preference = session.exec(
        select(UserNotificationPreference).where(UserNotificationPreference.user_id == user.id)
    ).first()
    roles = session.exec(select(UserRoleLink).where(UserRoleLink.user_id == user.id)).all()
    role_values = [row.role for row in roles]
    resolved_settings = settings_for_session(session, settings=settings)
    study_clock = build_study_clock_summary(session, settings=resolved_settings)
    return UserSummary(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        force_password_reset=user.force_password_reset,
        roles=role_values,
        active_secondary_review_pool=eligibility.active_secondary_review_pool
        if eligibility
        else False,
        weekly_rater_status_email_enabled=(
            notification_preference.weekly_rater_status_email_enabled
            if notification_preference
            else _default_weekly_rater_status_email(
                roles=role_values,
                is_active=user.is_active,
            )
        ),
        display_timezone=user.display_timezone,
        study_timezone=resolved_settings.default_timezone,
        study_clock_available=study_clock.available,
        study_clock_active=study_clock.active,
        study_clock_effective_now_utc=(
            study_clock.effective_now_utc if study_clock.active else None
        ),
        study_clock_real_now_utc=study_clock.real_now_utc if study_clock.active else None,
        session_expires_at=session_expires_at,
    )
