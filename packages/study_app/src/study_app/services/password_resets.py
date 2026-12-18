"""Password reset token lifecycle helpers."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote
from uuid import UUID

from sqlmodel import Session, delete, select
from study_app.auth.security import generate_password_reset_token, hash_password_reset_token
from study_app.auth.session_service import complete_password_reset
from study_app.config import Settings
from study_app.db import advisory_lock, stable_advisory_lock_key
from study_app.models import PasswordResetToken, User, utcnow
from study_app.sqltypes import sql_attr

INVALID_RESET_TOKEN_DETAIL = "Invalid or expired reset link"


class InvalidPasswordResetTokenError(Exception):
    """Raised when a password reset token cannot be consumed."""


def _user_lock_key(user_id: UUID) -> int:
    return stable_advisory_lock_key("password-reset-user", user_id)


def _token_lock_key(token_hash: str) -> int:
    return stable_advisory_lock_key("password-reset-token", token_hash)


def build_reset_url(*, token: str, settings: Settings) -> str:
    base_url = settings.public_app_base_url.rstrip("/")
    return f"{base_url}/reset-password#token={quote(token, safe='')}"


def create_reset_token(
    session: Session,
    *,
    user: User,
    settings: Settings,
    issued_by_user_id: UUID | None,
) -> str:
    now = utcnow()
    expires_at = now + timedelta(minutes=settings.password_reset_token_ttl_minutes)
    with advisory_lock(session, _user_lock_key(user.id)):
        session.exec(
            delete(PasswordResetToken).where(
                sql_attr(PasswordResetToken.user_id) == user.id,
                sql_attr(PasswordResetToken.used_at).is_(None),
                sql_attr(PasswordResetToken.expires_at) > now,
            )
        )
        raw_token = generate_password_reset_token()
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_password_reset_token(raw_token),
                expires_at=expires_at,
                issued_by_user_id=issued_by_user_id,
            )
        )
    return raw_token


def validate_reset_token(session: Session, *, raw_token: str) -> bool:
    token_hash = hash_password_reset_token(raw_token)
    now = utcnow()
    token = session.exec(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == token_hash,
            sql_attr(PasswordResetToken.used_at).is_(None),
            PasswordResetToken.expires_at > now,
        )
    ).first()
    return token is not None


def consume_reset_token(
    session: Session,
    *,
    raw_token: str,
    new_password: str,
    settings: Settings,
) -> User:
    token_hash = hash_password_reset_token(raw_token)
    now = utcnow()
    with advisory_lock(session, _token_lock_key(token_hash)):
        token = session.exec(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == token_hash,
                sql_attr(PasswordResetToken.used_at).is_(None),
                PasswordResetToken.expires_at > now,
            )
        ).first()
        if token is None:
            raise InvalidPasswordResetTokenError(INVALID_RESET_TOKEN_DETAIL)
        user = session.get(User, token.user_id)
        if user is None or not user.is_active:
            raise InvalidPasswordResetTokenError(INVALID_RESET_TOKEN_DETAIL)
        complete_password_reset(session, user=user, new_password=new_password, settings=settings)
        token.used_at = now
        session.add(token)
        return user
