"""Admin user-management routes."""

from __future__ import annotations

from logging import getLogger
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session, select

from study_app.auth.deps import require_role
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import User, UserRole
from study_app.routes._helpers import run_domain_action
from study_app.schemas_auth import (
    PasswordResetRequest,
    UserCreateRequest,
    UserSummary,
    UserUpdateRequest,
)
from study_app.services.email import EmailDeliveryError, EmailSender
from study_app.services.users import (
    build_trigger_password_reset_email,
    build_user_summary,
    create_user_account,
    reset_user_password,
    send_trigger_password_reset_email,
    update_user_account,
)

router = APIRouter(prefix="/admin/users", tags=["admin_users"])
logger = getLogger(__name__)


def _email_sender(request: Request) -> EmailSender:
    sender = getattr(request.app.state, "email_sender", None)
    if not isinstance(sender, EmailSender):
        raise RuntimeError("Email sender is not configured")
    return sender


@router.get("", response_model=list[UserSummary])
def list_users(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> list[UserSummary]:
    return [
        build_user_summary(session, user=user)
        for user in session.exec(select(User).order_by(User.username)).all()
    ]


@router.post("", response_model=UserSummary, status_code=201)
def create_user(
    payload: UserCreateRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> UserSummary:
    user = run_domain_action(
        session,
        lambda: create_user_account(session, payload=payload, settings=settings),
        commit=True,
        refresh=[],
    )
    return build_user_summary(session, user=user)


@router.patch("/{user_id}", response_model=UserSummary)
def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> UserSummary:
    user = run_domain_action(
        session,
        lambda: update_user_account(
            session,
            user_id=user_id,
            payload=payload,
            actor_user_id=admin.id,
        ),
        commit=True,
        refresh=[],
    )
    return build_user_summary(session, user=user)


@router.post("/{user_id}/reset-password", status_code=204)
def reset_password(
    user_id: UUID,
    payload: PasswordResetRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    run_domain_action(
        session,
        lambda: reset_user_password(
            session,
            user_id=user_id,
            payload=payload,
            actor_user_id=admin.id,
            settings=settings,
        ),
        commit=True,
    )


@router.post("/{user_id}/trigger-password-reset", status_code=204)
def trigger_password_reset(
    user_id: UUID,
    request: Request,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> None:
    message = run_domain_action(
        session,
        lambda: build_trigger_password_reset_email(
            session,
            user_id=user_id,
            actor_user_id=admin.id,
            settings=settings,
        ),
    )
    try:
        run_domain_action(
            session,
            lambda: send_trigger_password_reset_email(
                session,
                email_sender=_email_sender(request),
                message=message,
                actor_user_id=admin.id,
            ),
            commit=True,
        )
    except EmailDeliveryError as exc:
        session.rollback()
        logger.exception(
            (
                "Admin-triggered password reset email delivery failed "
                "for user_id=%s email=%s admin_id=%s"
            ),
            message.user.id,
            message.user.email,
            admin.id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Password reset email could not be sent right now. "
                "Verify SMTP settings and try again."
            ),
        ) from exc
