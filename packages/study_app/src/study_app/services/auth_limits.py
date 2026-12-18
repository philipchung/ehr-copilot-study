"""DB-backed auth rate limit helper."""

from __future__ import annotations

import hashlib
from datetime import timedelta

from sqlalchemy import delete, func
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import AuthLoginAttempt, utcnow
from study_app.sqltypes import sql_attr


def _rate_limit_key(namespace: str, key: str) -> str:
    digest = hashlib.sha256(f"{namespace}:{key.strip().lower()}".encode()).hexdigest()
    return f"{namespace}:{digest}"


def _cutoff(*, settings: Settings):
    return utcnow() - timedelta(minutes=settings.auth_rate_limit_window_minutes)


def _prune(session: Session, *, settings: Settings) -> None:
    session.exec(
        delete(AuthLoginAttempt).where(
            sql_attr(AuthLoginAttempt.occurred_at) < _cutoff(settings=settings)
        )
    )


def allow_login(session: Session, key: str, *, settings: Settings) -> bool:
    return allow_auth_action(session, "login", key, settings=settings)


def allow_auth_action(session: Session, namespace: str, key: str, *, settings: Settings) -> bool:
    _prune(session, settings=settings)
    attempt_count = session.exec(
        select(func.count())
        .select_from(AuthLoginAttempt)
        .where(
            AuthLoginAttempt.key == _rate_limit_key(namespace, key),
            sql_attr(AuthLoginAttempt.occurred_at) >= _cutoff(settings=settings),
        )
    ).one()
    return int(attempt_count) < settings.auth_rate_limit_max_attempts


def record_failed_login(session: Session, key: str, *, settings: Settings) -> None:
    record_auth_action(session, "login", key, settings=settings)


def record_auth_action(session: Session, namespace: str, key: str, *, settings: Settings) -> None:
    _prune(session, settings=settings)
    session.add(AuthLoginAttempt(key=_rate_limit_key(namespace, key)))


def clear_failed_logins(session: Session, key: str) -> None:
    clear_auth_actions(session, "login", key)


def clear_auth_actions(session: Session, namespace: str, key: str) -> None:
    session.exec(
        delete(AuthLoginAttempt).where(
            sql_attr(AuthLoginAttempt.key) == _rate_limit_key(namespace, key)
        )
    )
