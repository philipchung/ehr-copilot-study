"""Authentication and authorization dependencies."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from sqlmodel import Session
from study_app.auth.policies import require_any_role
from study_app.auth.session_service import (
    AuthContext,
    SessionAuthorizationError,
    resolve_auth_context,
)
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import User, UserRole

PASSWORD_CHANGE_REQUIRED_DETAIL = "Password change required"
PASSWORD_CHANGE_ALLOWED_PATHS = frozenset(
    {
        "/api/me",
        "/api/auth/forgot-password",
        "/api/auth/reset-password/validate",
        "/api/auth/reset-password",
        "/api/auth/change-password",
        "/api/auth/refresh",
        "/api/auth/logout",
    }
)


def get_auth_context(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> AuthContext:
    cached = getattr(request.state, "auth_context", None)
    if isinstance(cached, AuthContext):
        return cached
    try:
        context, session_touch = resolve_auth_context(
            session,
            raw_token=request.cookies.get(settings.session_cookie_name),
            settings=settings,
        )
    except SessionAuthorizationError as exc:
        if exc.touch is not None:
            request.state.auth_session_touch = exc.touch
        raise exc
    request.state.auth_context = context
    request.state.session_token = context.session_token
    if session_touch is not None:
        request.state.auth_session_touch = session_touch
    if (
        context.password_change_required
        and request.url.path.startswith("/api")
        and request.url.path not in PASSWORD_CHANGE_ALLOWED_PATHS
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=PASSWORD_CHANGE_REQUIRED_DETAIL,
        )
    return context


def get_current_user(
    auth_context: AuthContext = Depends(get_auth_context),
) -> User:
    return auth_context.user


def require_role(*roles: UserRole):
    def dependency(
        auth_context: AuthContext = Depends(get_auth_context),
    ) -> User:
        return require_any_role(auth_context, *roles).user

    return dependency
