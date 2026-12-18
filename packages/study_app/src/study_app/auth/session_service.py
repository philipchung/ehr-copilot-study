"""Session lifecycle and password-management services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlmodel import Session, select
from study_app.auth.security import (
    generate_session_token,
    hash_password,
    hash_session_token,
    verify_password,
)
from study_app.config import Settings
from study_app.models import SessionToken, User, UserRole, UserRoleLink, utcnow
from study_app.sqltypes import sql_attr


@dataclass(frozen=True)
class AuthContext:
    user: User
    roles: frozenset[UserRole]
    session_token: SessionToken
    password_change_required: bool


@dataclass(frozen=True)
class SessionTouch:
    session_token_id: UUID
    revoke_at: datetime | None = None
    update_last_seen_at: datetime | None = None


@dataclass(frozen=True)
class CreatedLoginSession:
    raw_token: str
    expires_at: datetime


@dataclass(frozen=True)
class RefreshedLoginSession:
    expires_at: datetime


class SessionAuthorizationError(HTTPException):
    def __init__(
        self,
        *,
        touch: SessionTouch | None = None,
        detail: str = "Authentication required",
    ) -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
        self.touch = touch


def _unauthorized(detail: str = "Authentication required") -> HTTPException:
    return SessionAuthorizationError(detail=detail)


def load_user_roles(session: Session, user_id: UUID) -> frozenset[UserRole]:
    return frozenset(
        UserRole(link.role)
        for link in session.exec(select(UserRoleLink).where(UserRoleLink.user_id == user_id)).all()
    )


def resolve_auth_context(
    session: Session,
    *,
    raw_token: str | None,
    settings: Settings,
) -> tuple[AuthContext, SessionTouch | None]:
    if not raw_token:
        raise _unauthorized()
    token_hash = hash_session_token(raw_token)
    now = datetime.now(UTC)
    session_token = session.exec(
        select(SessionToken).where(
            SessionToken.token_hash == token_hash,
            sql_attr(SessionToken.revoked_at).is_(None),
            SessionToken.expires_at > now,
        )
    ).first()
    if session_token is None:
        raise _unauthorized()

    idle_timeout = timedelta(minutes=settings.session_idle_minutes)
    last_seen_at = (
        session_token.last_seen_at
        if session_token.last_seen_at.tzinfo is not None
        else session_token.last_seen_at.replace(tzinfo=UTC)
    )
    if now - last_seen_at > idle_timeout:
        raise SessionAuthorizationError(
            touch=SessionTouch(session_token_id=session_token.id, revoke_at=now)
        )

    user = session.get(User, session_token.user_id)
    if user is None or not user.is_active:
        raise _unauthorized()

    session_touch = (
        SessionTouch(session_token_id=session_token.id, update_last_seen_at=now)
        if now - last_seen_at > timedelta(minutes=1)
        else None
    )
    return (
        AuthContext(
            user=user,
            roles=load_user_roles(session, user.id),
            session_token=session_token,
            password_change_required=bool(user.force_password_reset),
        ),
        session_touch,
    )


def session_token_expiry(settings: Settings) -> datetime:
    return utcnow() + timedelta(hours=settings.session_ttl_hours)


def create_login_session_record(
    session: Session,
    *,
    user: User,
    settings: Settings,
) -> CreatedLoginSession:
    token = generate_session_token()
    expires_at = session_token_expiry(settings)
    revoke_user_sessions(session, user_id=user.id)
    session.add(
        SessionToken(
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=expires_at,
        )
    )
    return CreatedLoginSession(raw_token=token, expires_at=expires_at)


def create_login_session(
    session: Session,
    *,
    user: User,
    settings: Settings,
) -> str:
    return create_login_session_record(session, user=user, settings=settings).raw_token


def refresh_login_session(
    session: Session,
    *,
    auth_context: AuthContext,
    settings: Settings,
) -> RefreshedLoginSession:
    now = utcnow()
    expires_at = session_token_expiry(settings)
    auth_context.session_token.expires_at = expires_at
    auth_context.session_token.last_seen_at = now
    session.add(auth_context.session_token)
    return RefreshedLoginSession(expires_at=expires_at)


def revoke_user_sessions(
    session: Session,
    *,
    user_id: UUID,
    except_session_id: UUID | None = None,
    revoked_at: datetime | None = None,
) -> None:
    effective_revoked_at = revoked_at or utcnow()
    for active_session in session.exec(
        select(SessionToken).where(
            SessionToken.user_id == user_id,
            sql_attr(SessionToken.revoked_at).is_(None),
        )
    ).all():
        if except_session_id is not None and active_session.id == except_session_id:
            continue
        active_session.revoked_at = effective_revoked_at
        session.add(active_session)


def revoke_session_by_raw_token(
    session: Session,
    *,
    raw_token: str | None,
    revoked_at: datetime | None = None,
) -> None:
    if not raw_token:
        return
    effective_revoked_at = revoked_at or utcnow()
    token_hash = hash_session_token(raw_token)
    for active_session in session.exec(
        select(SessionToken).where(SessionToken.token_hash == token_hash)
    ).all():
        active_session.revoked_at = active_session.revoked_at or effective_revoked_at
        session.add(active_session)


def change_user_password(
    session: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
    current_session_id: UUID | None,
    settings: Settings,
) -> None:
    if not verify_password(current_password, user.password_hash, settings=settings):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")
    user.password_hash = hash_password(new_password, settings=settings)
    user.force_password_reset = False
    session.add(user)
    revoke_user_sessions(
        session,
        user_id=user.id,
        except_session_id=current_session_id,
    )


def admin_reset_user_password(
    session: Session,
    *,
    user: User,
    new_password: str,
    settings: Settings,
) -> None:
    user.password_hash = hash_password(new_password, settings=settings)
    user.force_password_reset = True
    session.add(user)
    revoke_user_sessions(session, user_id=user.id)


def complete_password_reset(
    session: Session,
    *,
    user: User,
    new_password: str,
    settings: Settings,
) -> None:
    user.password_hash = hash_password(new_password, settings=settings)
    user.force_password_reset = False
    session.add(user)
    revoke_user_sessions(session, user_id=user.id)


def persist_session_touch(session: Session, touch: SessionTouch) -> None:
    session_token = session.get(SessionToken, touch.session_token_id)
    if session_token is None:
        return
    if touch.revoke_at is not None and session_token.revoked_at is None:
        session_token.revoked_at = touch.revoke_at
    if touch.update_last_seen_at is not None and session_token.revoked_at is None:
        session_token.last_seen_at = touch.update_last_seen_at
    session.add(session_token)
