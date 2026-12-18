"""Authentication routes."""

from __future__ import annotations

from logging import getLogger

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, or_
from sqlmodel import Session, select

from study_app.auth.deps import get_auth_context, get_current_user
from study_app.auth.security import verify_password
from study_app.auth.session_service import (
    AuthContext,
    change_user_password,
    create_login_session_record,
    refresh_login_session,
    revoke_session_by_raw_token,
)
from study_app.config import Settings
from study_app.config import session_cookie_secure as resolve_session_cookie_secure
from study_app.dependencies import get_app_settings, get_session
from study_app.models import SessionToken, SystemEventType, User
from study_app.schemas_auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    ResetPasswordTokenStatus,
    ResetPasswordTokenValidationRequest,
    ResetPasswordWithTokenRequest,
    UserSummary,
)
from study_app.services.auth_limits import (
    allow_auth_action,
    allow_login,
    clear_failed_logins,
    record_auth_action,
    record_failed_login,
)
from study_app.services.email import EmailDeliveryError, EmailSender, build_password_reset_email
from study_app.services.events import log_system_event
from study_app.services.password_resets import (
    INVALID_RESET_TOKEN_DETAIL,
    InvalidPasswordResetTokenError,
    build_reset_url,
    consume_reset_token,
    create_reset_token,
    validate_reset_token,
)
from study_app.services.users import build_user_summary

router = APIRouter(prefix="/auth", tags=["auth"])
logger = getLogger(__name__)


def _set_session_cookie(
    response: Response,
    *,
    settings: Settings,
    token: str,
) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        httponly=True,
        secure=resolve_session_cookie_secure(settings),
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
    )


@router.post("/login", response_model=UserSummary)
def login(
    payload: LoginRequest,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> UserSummary:
    rate_limit_key = payload.username
    if not allow_login(session, rate_limit_key, settings=settings):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait and try again.",
        )
    user = session.exec(
        select(User).where(
            or_(
                func.lower(User.username) == payload.username,
                func.lower(User.email) == payload.username,
            )
        )
    ).first()
    if user is None or not verify_password(payload.password, user.password_hash, settings=settings):
        record_failed_login(session, rate_limit_key, settings=settings)
        session.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    clear_failed_logins(session, rate_limit_key)
    created_session = create_login_session_record(session, user=user, settings=settings)
    session.commit()
    _set_session_cookie(response, settings=settings, token=created_session.raw_token)
    return build_user_summary(
        session,
        user=user,
        settings=settings,
        session_expires_at=created_session.expires_at,
    )


@router.post("/refresh", response_model=UserSummary)
def refresh_session(
    request: Request,
    response: Response,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> UserSummary:
    created_session = refresh_login_session(
        session,
        auth_context=auth_context,
        settings=settings,
    )
    session.commit()
    raw_token = request.cookies.get(settings.session_cookie_name)
    if raw_token:
        _set_session_cookie(response, settings=settings, token=raw_token)
    return build_user_summary(
        session,
        user=auth_context.user,
        settings=settings,
        session_expires_at=created_session.expires_at,
    )


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    raw_token = request.cookies.get(settings.session_cookie_name)
    response.delete_cookie(settings.session_cookie_name)
    revoke_session_by_raw_token(session, raw_token=raw_token)
    session.commit()
    return response


def _email_sender(request: Request) -> EmailSender:
    sender = getattr(request.app.state, "email_sender", None)
    if not isinstance(sender, EmailSender):
        raise RuntimeError("Email sender is not configured")
    return sender


def _forgot_password_success_response() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _rate_limit_requester(request: Request, settings: Settings) -> str:
    if settings.trusted_proxy_hops > 0:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        forwarded_chain = [
            part.strip().lower() for part in forwarded_for.split(",") if part.strip()
        ]
        if forwarded_chain:
            if len(forwarded_chain) > settings.trusted_proxy_hops:
                return forwarded_chain[-(settings.trusted_proxy_hops + 1)]
            return forwarded_chain[0]
    if request.client is not None and request.client.host:
        return request.client.host.lower()
    return "unknown"


@router.post("/forgot-password", status_code=204)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    requester_ip = _rate_limit_requester(request, settings)
    identifier_allowed = allow_auth_action(
        session, "forgot-password:identifier", payload.identifier, settings=settings
    )
    requester_allowed = allow_auth_action(
        session, "forgot-password:requester", requester_ip, settings=settings
    )
    record_auth_action(session, "forgot-password:identifier", payload.identifier, settings=settings)
    record_auth_action(session, "forgot-password:requester", requester_ip, settings=settings)
    session.commit()

    user = session.exec(
        select(User).where(
            or_(
                func.lower(User.username) == payload.identifier,
                func.lower(User.email) == payload.identifier,
            )
        )
    ).first()
    if user is not None and user.is_active and not user.email:
        logger.error(
            "Active user %s is missing email during forgot-password flow",
            user.id,
        )
        session.commit()
        return _forgot_password_success_response()
    if not identifier_allowed or not requester_allowed or user is None or not user.is_active:
        session.commit()
        return _forgot_password_success_response()

    raw_token = create_reset_token(session, user=user, settings=settings, issued_by_user_id=None)
    reset_url = build_reset_url(token=raw_token, settings=settings)
    subject, text_body = build_password_reset_email(
        display_name=user.display_name,
        reset_url=reset_url,
        ttl_minutes=settings.password_reset_token_ttl_minutes,
    )
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_REQUESTED,
        actor_user_id=None,
        payload={
            "user_id": str(user.id),
            "email": user.email,
            "issued_by_user_id": None,
            "requested_by": "self",
        },
    )
    try:
        _email_sender(request).send_message(
            kind="password_reset",
            to_email=user.email,
            subject=subject,
            text_body=text_body,
        )
    except EmailDeliveryError:
        session.rollback()
        logger.exception(
            "Forgot-password email delivery failed for user_id=%s email=%s",
            user.id,
            user.email,
        )
        return _forgot_password_success_response()
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_LINK_SENT,
        actor_user_id=None,
        payload={
            "user_id": str(user.id),
            "email": user.email,
            "issued_by_user_id": None,
            "requested_by": "self",
        },
    )
    session.commit()
    return _forgot_password_success_response()


@router.post("/reset-password/validate", response_model=ResetPasswordTokenStatus)
def validate_reset_password_token_status(
    payload: ResetPasswordTokenValidationRequest,
    session: Session = Depends(get_session),
) -> ResetPasswordTokenStatus:
    return ResetPasswordTokenStatus(valid=validate_reset_token(session, raw_token=payload.token))


@router.post("/reset-password", status_code=204)
def reset_password_with_token(
    payload: ResetPasswordWithTokenRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    if payload.new_password != payload.confirm_password:
        raise HTTPException(status_code=422, detail="Passwords must match.")
    try:
        user = consume_reset_token(
            session,
            raw_token=payload.token,
            new_password=payload.new_password,
            settings=settings,
        )
    except InvalidPasswordResetTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_TOKEN_DETAIL,
        ) from exc
    log_system_event(
        session,
        event_type=SystemEventType.PASSWORD_RESET_COMPLETED,
        actor_user_id=None,
        payload={
            "user_id": str(user.id),
            "email": user.email,
            "issued_by_user_id": None,
            "requested_by": "self",
        },
    )
    session.commit()
    return Response(status_code=204)


@router.post("/change-password", status_code=204)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    current_session_token = (
        request.state.session_token
        if isinstance(getattr(request.state, "session_token", None), SessionToken)
        else None
    )
    change_user_password(
        session,
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        current_session_id=current_session_token.id if current_session_token is not None else None,
        settings=settings,
    )
    session.commit()
    return Response(status_code=204)
